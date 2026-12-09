"""Isolated protocol fixture: no Desktop messages, credentials or model calls."""
import copy
import hashlib
import http.client
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from desktop_relay import Relay, RelayAdapter, RelayError, RelayHTTP, GATES, load_plan, pump, run_relay, write_all


def reject(action):
    try:
        action()
    except RelayError:
        return
    raise AssertionError('Expected rejection')


def request(request_id=7, method='item/commandExecution/requestApproval', **params):
    return {'id': request_id, 'method': method,
            'params': {'threadId': 'thread-fixture', 'turnId': 'turn-fixture', **params}}


def body(relay, request_id=7, response=None):
    entry = next((v for v in relay.snapshot()['pending']
                  if type(v['request_id']) is type(request_id) and v['request_id'] == request_id), {})
    return {'epoch': relay.epoch, 'thread_id': 'thread-fixture', 'turn_id': 'turn-fixture',
            'request_instance': entry.get('request_instance'),
            'request_id': request_id, 'response': response or {'decision': 'accept'}}


def unit():
    writes = []
    relay = Relay(writes.append)
    relay.observe(request(availableDecisions=['decline', 'cancel']))
    reject(lambda: relay.respond(body(relay)))
    for field in ('epoch', 'thread_id', 'turn_id', 'request_id', 'request_instance'):
        wrong = body(relay, response={'decision': 'decline'})
        wrong[field] = 'wrong'
        reject(lambda: relay.respond(wrong))
    relay.respond(body(relay, response={'decision': 'decline'}))
    assert json.loads(writes[-1]) == {'jsonrpc': '2.0', 'id': 7, 'result': {'decision': 'decline'}}
    assert relay.desktop_message(b'{"id":7,"result":{"decision":"accept"}}\n') is False
    reject(lambda: relay.respond(body(relay)))
    relay.observe({'method': 'serverRequest/resolved', 'params': {'requestId': 7}})
    assert not relay.snapshot()['pending']
    old = body(relay)
    relay.observe(request(7, availableDecisions=['cancel']))
    reject(lambda: relay.respond(old))
    assert relay.desktop_message(b'{"id":7,"result":{"decision":"cancel"}}\n')
    assert json.loads(writes[-1])['result']['decision'] == 'cancel'
    # Native wins, string/int IDs remain distinct, same-ID Desktop requests pass.
    relay.observe(request('7'))
    assert relay.desktop_message(b'{"id":"7","result":{"decision":"cancel"}}\n')
    reject(lambda: relay.respond(body(relay, '7')))
    assert relay.desktop_message(b'{"id":7,"method":"thread/read","params":{}}\n')
    # Exact question ids and typed answers.
    relay.observe(request('q', 'item/tool/requestUserInput', questions=[{'id': 'choice'}]))
    before = body(relay, 'q')
    relay.observe(request('q', 'item/tool/requestUserInput', questions=[{'id': 'choice'}]))
    assert body(relay, 'q')['request_instance'] == before['request_instance']
    reject(lambda: relay.respond(body(relay, 'q', {'answers': {'other': {'answers': ['a']}}})))
    relay.respond(body(relay, 'q', {'answers': {'choice': {'answers': ['a']}}}))
    # Accepting a file change requires actual matching item details.
    relay.observe(request('f', 'item/fileChange/requestApproval', itemId='file-item'))
    reject(lambda: relay.respond(body(relay, 'f')))
    relay.observe({'method': 'item/started', 'params': {'threadId': 'thread-fixture', 'turnId': 'turn-fixture',
                   'item': {'id': 'file-item', 'type': 'fileChange', 'changes': [{'path': '/fixture', 'diff': '+a'}]}}})
    relay.observe(request('f', 'item/fileChange/requestApproval', itemId='file-item'))
    relay.respond(body(relay, 'f'))
    relay.observe(request('p', 'item/permissions/requestApproval', permissions={'network': {'enabled': False}}))
    reject(lambda: relay.respond(body(relay, 'p', {'permissions': {'network': {'enabled': True}}, 'scope': 'turn'})))
    relay.respond(body(relay, 'p', {'permissions': {}, 'scope': 'turn'}))
    relay.observe(request('m', 'mcpServer/elicitation/request', mode='form', requestedSchema={'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']}))
    reject(lambda: relay.respond(body(relay, 'm', {'action': 'accept', 'content': {'ok': 'yes'}})))
    relay.respond(body(relay, 'm', {'action': 'accept', 'content': {'ok': True}}))
    relay.observe(request('nullable-form', 'mcpServer/elicitation/request', mode='form',
                          requestedSchema={'type': 'object', 'required': None, 'properties': {
                              'name': {'type': 'string', 'minLength': None, 'maxLength': None},
                              'count': {'type': 'number', 'minimum': None, 'maximum': None}}}))
    relay.respond(body(relay, 'nullable-form', {'action': 'accept', 'content': {'name': 'valid', 'count': 1}}))
    relay.observe(request('private', 'mcpServer/elicitation/request', mode='url'))
    reject(lambda: relay.respond(body(relay, 'private', {'action': 'accept'})))
    relay.observe(request('expired'))
    relay.observe({'method': 'turn/completed', 'params': {'threadId': 'thread-fixture', 'turn': {'id': 'turn-fixture'}}})
    reject(lambda: relay.respond(body(relay, 'expired')))
    # Two actual concurrent responders: exactly one writes to core.
    relay.observe(request('race'))
    start = threading.Barrier(3)
    outcomes = []
    def race():
        start.wait()
        try:
            relay.respond(body(relay, 'race'))
            outcomes.append(True)
        except RelayError:
            outcomes.append(False)
    workers = [threading.Thread(target=race) for _ in range(2)]
    for worker in workers:
        worker.start()
    start.wait()
    for worker in workers:
        worker.join(3)
    assert sorted(outcomes) == [False, True]
    # Large raw frames are transparent while mirror memory stays bounded.
    raw = b'a' * (9 * 1024 * 1024) + b'\n' + b'{"id":1}\n'
    parts = []
    pump(io.BytesIO(raw), lambda data, parse: parts.append((data, parse)))
    assert b''.join(v[0] for v in parts) == raw and parts[-1][1]
    print('PASS: typed protocol, exact identity, native/remote races, resolve, oversized transport')


def http_security():
    relay = Relay(lambda raw: None)
    server = RelayHTTP(relay, 'a' * 64)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for headers in ({}, {'Authorization': 'Bearer ' + 'a' * 64, 'Origin': 'https://evil.example'},
                        {'Authorization': 'Bearer ' + 'a' * 64, 'Host': 'evil.example'},
                        {'Authorization': 'Bearer ' + 'a' * 64, 'Sec-Fetch-Site': 'cross-site'}):
            connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=3)
            connection.request('GET', '/v1/status', headers=headers)
            assert connection.getresponse().status == 403
            connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
    print('PASS: loopback authentication, Host, Origin, fetch-site')


def process_fixture():
    with tempfile.TemporaryDirectory(prefix='cockpit-relay-fixture-') as folder:
        folder = Path(folder)
        fixture = folder / 'core.py'
        fixture.write_text('''import json, sys
print(json.dumps({"method":"thread/fixture","params":{"verbatim":"α"}}),flush=True)
print(json.dumps({"id":17,"method":"item/commandExecution/requestApproval","params":{"threadId":"thread-fixture","turnId":"turn-fixture","command":"fixture-only"}}),flush=True)
answer=json.loads(sys.stdin.readline())
assert answer == {"jsonrpc":"2.0","id":17,"result":{"decision":"decline"}}
print(json.dumps({"method":"serverRequest/resolved","params":{"requestId":17}}),flush=True)
sentinel=json.loads(sys.stdin.readline())
assert sentinel == {"id":99,"method":"fixture/done"},sentinel
print(json.dumps({"id":99,"result":{"closed":True}}),flush=True)
''', encoding='utf-8')
        registry, plan_path = folder / 'active.json', folder / 'review.json'
        with Path(sys.executable).open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        plan = {'schemaVersion': 1, 'enabled': False, 'reviewed': False, 'engine': sys.executable,
                'engineSha256': digest, 'registry': str(registry), 'gates': {key: False for key in GATES}}
        plan_path.write_text(json.dumps(plan), encoding='utf-8')
        reject(lambda: load_plan(plan_path))
        assert not RelayAdapter(registry).capabilities('thread-fixture')['can_respond']
        # This synthetic plan authorizes only an isolated Python fixture executable.
        plan.update(enabled=True, reviewed=True, gates={key: True for key in GATES})
        plan_path.write_text(json.dumps(plan), encoding='utf-8')
        process = subprocess.Popen([sys.executable, str(ROOT / 'app' / 'desktop_relay.py'), '--plan', str(plan_path),
                                    '--', str(fixture), 'app-server'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        adapter = RelayAdapter(registry)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    output, error = process.communicate(timeout=3)
                    raise AssertionError(error.decode(errors='replace'))
                try:
                    pending = adapter.pending()['pending']
                    if pending:
                        break
                except RelayError:
                    pass
                time.sleep(.05)
            else:
                raise AssertionError('Fixture did not publish pending request')
            assert adapter.capabilities('thread-fixture')['can_respond']
            assert not adapter.capabilities('different-thread')['can_respond']
            entry = pending[0]
            answer = {key: entry[key] for key in ('epoch', 'request_id', 'thread_id', 'turn_id', 'request_instance')}
            answer['response'] = {'decision': 'decline'}
            assert adapter.respond(answer)['submitted']
            reject(lambda: adapter.respond(answer))
            # A late native duplicate must not reach the fixture core.
            process.stdin.write(b'{"id":17,"result":{"decision":"accept"}}\n{"id":99,"method":"fixture/done"}\n')
            process.stdin.flush()
            output, error = process.communicate(timeout=10)
            assert process.returncode == 0, error.decode(errors='replace')
            frames = [json.loads(line) for line in output.splitlines()]
            assert frames[0]['params']['verbatim'] == 'α'
            assert frames[-1] == {'id': 99, 'result': {'closed': True}}
            assert not registry.exists()
            assert not adapter.capabilities('thread-fixture')['can_respond']
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)
    print('PASS: real subprocess relay + HTTP adapter + no duplicate response + complete shutdown')


def fallback_fixture():
    from unittest.mock import patch
    import desktop_relay
    with tempfile.TemporaryDirectory(prefix='cockpit-relay-fallback-') as folder:
        folder = Path(folder)
        registry = folder / 'active.json'
        registry.write_bytes(b'owned-by-other-fixture')
        counter = folder / 'counter.txt'
        script = 'import sys;from pathlib import Path;Path(sys.argv[1]).open("a").write("1");sys.stdout.buffer.write(sys.stdin.buffer.read())'
        original = b'{"id":1,"method":"fixture/native-passthrough"}\n'
        output = io.BytesIO()
        assert run_relay([sys.executable, '-c', script, str(counter)], registry,
                         stdin=io.BytesIO(original), stdout=output) == 0
        assert output.getvalue() == original and counter.read_text() == '1'
        assert registry.read_bytes() == b'owned-by-other-fixture'
        # A bind failure also keeps one native engine, without writing a registry.
        registry.unlink()
        output = io.BytesIO()
        with patch.object(desktop_relay, 'RelayHTTP', side_effect=OSError('fixture bind failure')):
            assert run_relay([sys.executable, '-c', script, str(counter)], registry,
                             stdin=io.BytesIO(original), stdout=output) == 0
        assert output.getvalue() == original and counter.read_text() == '11' and not registry.exists()
        # Unreviewed package update uses only the current OS-resolved engine.
        current = folder / 'current-engine.exe'
        with patch.object(desktop_relay, 'resolve_parent_engine', return_value=current), \
             patch.object(desktop_relay, 'load_plan', side_effect=RelayError('new package')), \
             patch.object(desktop_relay.subprocess, 'call', return_value=0) as call:
            assert desktop_relay.main(['--version']) == 0
            assert call.call_args.args[0] == [str(current), '--version']
        if sys.platform == 'win32':
            current = folder / 'new-package' / 'codex.exe'
            with patch.object(desktop_relay, 'resolve_parent_engine', return_value=current), \
                 patch.object(desktop_relay, 'load_plan', side_effect=RelayError('new package')), \
                 patch.object(desktop_relay, 'run_relay', return_value=0) as run:
                assert desktop_relay.main(['app-server', '--analytics-default-enabled']) == 0
                assert run.call_args.args[0] == [str(current), '-c', 'features.windows_sandbox_service=true',
                                                'app-server', '--analytics-default-enabled']
                assert run.call_args.kwargs['mirror'] is False
                assert desktop_relay.main(['-c', 'features.windows_sandbox_service=false', 'app-server']) == 0
                assert run.call_args.args[0] == [str(current), '-c', 'features.windows_sandbox_service=false', 'app-server']
    print('PASS: stale registry/bind failure same-child passthrough + updated package version fallback')


def pipe_pressure():
    # Simulate short raw Windows pipe writes and zero-progress failures.
    class ShortWriter:
        def __init__(self):
            self.data = bytearray()
            self.flushed = False
        def write(self, value):
            count = min(37, len(value))
            self.data.extend(value[:count])
            return count
        def flush(self):
            self.flushed = True
    writer = ShortWriter()
    original = b'full-native-frame-' * 20000
    write_all(writer, original)
    assert bytes(writer.data) == original and writer.flushed
    class Stalled(ShortWriter):
        def write(self, value):
            return 0
    try:
        write_all(Stalled(), b'x')
        raise AssertionError('Zero-progress write was accepted')
    except OSError:
        pass
    # A native line exceeding the mirror cap streams in pieces under one writer
    # mutex. A concurrent remote answer is serialized after the terminating LF.
    write_lock = threading.RLock()
    output = bytearray()
    overflow_written, remote_waiting = threading.Event(), threading.Event()
    native = b'{"fixture":"' + b'x' * (9 * 1024 * 1024) + b'"}\n'
    remote = b'{"id":"remote","result":{"decision":"decline"}}\n'
    def native_consume(raw, parse):
        with write_lock:
            output.extend(raw)
            if not parse and not overflow_written.is_set():
                overflow_written.set()
                assert remote_waiting.wait(2)
    def remote_send():
        assert overflow_written.wait(2)
        remote_waiting.set()
        with write_lock:
            output.extend(remote)
    remote_worker = threading.Thread(target=remote_send)
    remote_worker.start()
    pump(io.BytesIO(native), native_consume, frame_lock=write_lock)
    remote_worker.join(3)
    assert not remote_worker.is_alive() and bytes(output) == native + remote
    # Both native and remote responders reserve first-wins before blocking IO.
    for remote in (False, True):
        entered, release, observed = threading.Event(), threading.Event(), threading.Event()
        writes = []
        def blocked(raw):
            entered.set()
            assert release.wait(3), 'Test write was not released'
            writes.append(raw)
        relay = Relay(blocked)
        relay.observe(request('pressure'))
        response = body(relay, 'pressure')
        errors = []
        def send():
            try:
                if remote:
                    relay.respond(response)
                else:
                    relay.desktop_message(b'{"id":"pressure","result":{"decision":"decline"}}\n')
            except Exception as error:
                errors.append(error)
        worker = threading.Thread(target=send)
        worker.start()
        assert entered.wait(2)
        def observe():
            relay.observe({'method': 'serverRequest/resolved', 'params': {'requestId': 'pressure'}})
            observed.set()
        reader = threading.Thread(target=observe)
        reader.start()
        assert observed.wait(1), 'Blocked input IO holds the outgoing state lock'
        reject(lambda: relay.respond(response))
        if remote:
            assert not relay.desktop_message(b'{"id":"pressure","result":{"decision":"accept"}}\n')
        release.set()
        worker.join(3)
        reader.join(3)
        assert not worker.is_alive() and not reader.is_alive() and not errors and len(writes) == 1
    # Real child fills stdout before reading a large stdin message. This would
    # deadlock if the input writer prevented the output observer from running.
    with tempfile.TemporaryDirectory(prefix='cockpit-relay-pressure-') as folder:
        folder = Path(folder)
        child = folder / 'pressure_core.py'
        child.write_text('''import json, sys
sys.stdout.write(json.dumps({"method":"fixture/pressure","params":{"pad":"o"*2097152}})+"\\n")
sys.stdout.flush()
value=json.loads(sys.stdin.buffer.readline())
assert len(value["params"]["pad"]) == 2097152
print(json.dumps({"id":value["id"],"result":{"complete":True}}),flush=True)
''', encoding='utf-8')
        bootstrap = ('import sys;sys.path.insert(0,sys.argv[1]);from desktop_relay import run_relay;'
                     'raise SystemExit(run_relay([sys.executable,sys.argv[2]],sys.argv[3]))')
        process = subprocess.Popen([sys.executable, '-c', bootstrap, str(ROOT / 'app'), str(child),
                                    str(folder / 'pressure-active.json')], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            incoming = json.dumps({'id': 'large', 'method': 'fixture/input', 'params': {'pad': 'i' * 2097152}}).encode() + b'\n'
            output, error = process.communicate(incoming, timeout=12)
            assert process.returncode == 0, error.decode(errors='replace')
            frames = [json.loads(line) for line in output.splitlines()]
            assert len(frames[0]['params']['pad']) == 2097152 and frames[-1]['result']['complete']
            assert not (folder / 'pressure-active.json').exists()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=3)
    print('PASS: complete short writes + native/remote locks release before IO + real bidirectional pipe pressure')


if __name__ == '__main__':
    unit()
    http_security()
    process_fixture()
    fallback_fixture()
    pipe_pressure()

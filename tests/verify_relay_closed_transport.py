"""Closed owned streams and HTTP dispatch boundaries, using isolated fixtures."""
import http.client
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import desktop_relay as relay


def rejected(call, status):
    try: call()
    except relay.RelayError as error:
        assert error.status == status, (error.status, str(error))
        assert not getattr(error, 'native_rejected', False)
        return error
    raise AssertionError('Expected typed failure')


closed = io.BytesIO(); closed.close()
try: relay.write_all(closed, b'fixture')
except OSError: pass
else: raise AssertionError('Closed stream ValueError was not normalized')
owner = relay.Relay(lambda raw: closed.write(raw))
rejected(lambda: owner.call_owner('fixture/read', {}), 504)
assert len(owner.internal_calls) == 1
assert next(iter(owner.internal_calls.values()))['expired']
owner.transport_closed()
rejected(lambda: owner.call_owner('fixture/read', {}), 503)
assert len(owner.internal_calls) == 1

# Metadata failure cannot dispatch a user turn and releases its operation slot.
owner = relay.Relay(lambda raw: closed.write(raw))
body = {'epoch': owner.epoch, 'thread_id': '11111111-1111-4111-8111-111111111111', 'operation_id': '22222222-2222-4222-8222-222222222222', 'text': 'fixture only'}
rejected(lambda: owner.send_message(body), 504)
assert not owner.message_operations

# Once native turn write is attempted, a closed stream must retain the exact
# operation tombstone. A second call must not write the user input again.
frames = []
def writer(raw):
    frame = json.loads(raw); frames.append(frame['method'])
    if frame['method'] == 'thread/read':
        owner.observe({'id': frame['id'], 'result': {'thread': {'id': '11111111-1111-4111-8111-111111111111', 'status': {'type': 'idle'}}}})
    else:
        raise ValueError('I/O operation on closed file')
owner = relay.Relay(writer)
body['epoch'] = owner.epoch
rejected(lambda: owner.send_message(body), 504)
assert '22222222-2222-4222-8222-222222222222' in owner.message_operations
rejected(lambda: owner.send_message(body), 409)
assert frames == ['thread/read', 'turn/start']

# EOF wakes already-waiting callers as uncertain instead of timing out or
# publishing an accepted result; future calls are unavailable before write.
written = threading.Event()
owner = relay.Relay(lambda raw: written.set())
errors = []
def pending():
    errors.append(rejected(lambda: owner.call_owner('fixture/read', {}, timeout=2), 504))
thread = threading.Thread(target=pending); thread.start()
assert written.wait(1)
owner.transport_closed(); thread.join(1)
assert not thread.is_alive() and errors and not owner.snapshot()['alive']

owner = relay.Relay(lambda raw: None, worker_events=True)
server = relay.RelayHTTP(owner, 'fixture-http-token')
serving = threading.Thread(target=server.serve_forever, daemon=True); serving.start()
def request(path, body):
    connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=3)
    try:
        connection.request('POST', path, body, {'Content-Type': 'application/json',
            'Authorization': 'Bearer fixture-http-token', 'X-Relay-CSRF': 'fixture-http-token'})
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally: connection.close()
try:
    status, value = request('/v1/message', '{invalid')
    assert status == 400 and value['error'] == 'Invalid JSON or length'
    with patch.object(owner, 'send_message', side_effect=ValueError('closed fixture')):
        status, value = request('/v1/message', '{}')
        assert status == 504 and 'uncertain' in value['error'] and 'no_dispatch' not in value
    status, value = request('/v1/worker/event', '{invalid')
    assert status == 400 and value['no_dispatch'] and value['delivery_rejected']
    with patch.object(owner.worker_event_relay, 'submit', side_effect=ValueError('after entry fixture')):
        status, value = request('/v1/worker/event', '{}')
        assert status == 504 and set(value) == {'error'}
    with patch.object(owner, 'send_message', side_effect=OSError('closed pipe fixture')):
        status, value = request('/v1/message', '{}')
        assert status == 504 and 'uncertain' in value['error']
finally:
    server.shutdown(); server.server_close(); serving.join(2)

# Real input EOF must become observable even if the same engine has not exited
# yet. Gate only this fixture child; no process discovery or model invocation.
with tempfile.TemporaryDirectory(prefix='cockdex-closed-input-') as directory:
    registry, gate = Path(directory) / 'active.json', Path(directory) / 'exit-gate'
    failures = []
    def running():
        try:
            relay.run_relay([sys.executable, '-c',
                'import sys,time;from pathlib import Path;sys.stdin.buffer.read();'
                '\nwhile not Path(sys.argv[1]).exists(): time.sleep(.01)', str(gate)],
                registry, stdin=io.BytesIO(b''), stdout=io.BytesIO())
        except BaseException as error:
            failures.append(type(error).__name__)
    thread = threading.Thread(target=running); thread.start()
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                status = relay.RelayAdapter(registry).features()
                if status['alive'] is False:
                    break
            except relay.RelayError:
                pass
            time.sleep(.01)
        else:
            raise AssertionError('Desktop input EOF left live capability advertised')
        assert thread.is_alive(), 'Gate fixture did not preserve child for EOF observation'
    finally:
        gate.touch(); thread.join(4)
    assert not thread.is_alive() and not failures and not registry.exists()
print('PASS closed transport: typed unavailable/uncertain, no fake native rejection, metadata slot release, attempted-turn tombstone/no resend, EOF waiter wake, HTTP decode400 vs entered-handler504, worker flags preserved')


"""Persistent startup indexes: exact history, incremental append and invalidation."""
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import uuid
import hashlib
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('monitor_cache_test', ROOT / 'server.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def encode(row):
    return (json.dumps({'timestamp': '2026-12-09T10:00:00Z', **row}) + '\n').encode()

def message(text):
    return {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': [{'text': text}]}}

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    path = root / ('rollout-' + str(uuid.uuid4()) + '.jsonl')
    rows = [{'type': 'session_meta', 'payload': {'id': path.stem[-36:], 'cwd': temp, 'originator': 'codex-tui'}}]
    for i in range(12000):
        rows.append(message('fixture message %d ' % i + 'x' * 1500))
        if i % 100 == 0:
            rows.extend([
                {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'exec_command', 'arguments': json.dumps({'cmd': 'unique-tool-body-' + 'y' * 10000}), 'call_id': 'tool-%d' % i}},
                {'type': 'response_item', 'payload': {'type': 'function_call_output', 'output': 'fixture output', 'call_id': 'tool-%d' % i}}])
    rows.extend([
        {'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': 'active'}},
        {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'sleep', 'arguments': '{"duration_ms":12345}', 'call_id': 'wait'}}])
    path.write_bytes(b''.join(map(encode, rows)))
    stat = path.stat()
    cache = m.SessionCache(root / 'cache')
    start = time.perf_counter()
    cold = m.Session(path, stat)
    cold.read(stat)
    cold_ms = (time.perf_counter() - start) * 1000
    cache.save(cold, stat)
    blob = cache.path(path).read_bytes()
    assert b'y' * 1000 not in blob
    start = time.perf_counter()
    warm = cache.load(path, stat)
    warm_ms = (time.perf_counter() - start) * 1000
    assert warm and warm.caught_up
    assert warm.entry_offsets == cold.entry_offsets
    assert warm.entries_seen == cold.entries_seen and warm.title == cold.title
    assert warm.history_version == cold.history_version
    assert warm.live('running')['pending_call']['wait_seconds'] == 12.345
    for before in [1, 201, 5500, cold.entries_seen]:
        a, s, e = cold.history(before, 150)
        b, ss, ee = warm.history(before, 150)
        assert (s, e, list(a.timeline)) == (ss, ee, list(b.timeline))
    monitor = m.Monitor()
    monitor.start = lambda: None
    monitor.files = {path: warm}
    monitor.lock_ids = set()
    monitor.discovered = True
    start = time.perf_counter()
    state = monitor.state('2d', '', False)
    state_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    detail = monitor.detail(warm.id, '2d')
    detail_ms = (time.perf_counter() - start) * 1000
    assert detail['session']['entries_seen'] == cold.entries_seen
    assert 'unique-tool-body-' in monitor.full_call(warm.id, 'tool-11900')['call']['text']
    calls = []
    consume = warm.consume
    warm.consume = lambda item: (calls.append(item), consume(item))[1]
    warm.read(stat)
    assert not calls, 'unchanged source must not replay any source record'
    with path.open('ab') as f:
        f.write(encode(message('only new append')))
    resumed = cache.load(path, path.stat())
    assert resumed and not resumed.caught_up and resumed.offset == stat.st_size
    resumed.read(path.stat())
    assert resumed.entries_seen == cold.entries_seen + 1
    assert resumed.timeline[-1]['text'] == 'only new append'
    # Background append does not rewrite an entire checkpoint each one-second poll.
    before_checkpoint = cache.path(path).read_bytes()
    cache.save(resumed, path.stat())
    assert cache.path(path).read_bytes() == before_checkpoint
    resumed.cache_saved_at -= 11
    cache.save(resumed, path.stat())
    assert cache.load(path, path.stat()).live('running')['pending_call']['wait_seconds'] == 12.345
    with path.open('ab') as f:
        f.write(b'{"type":')
    partial = cache.load(path, path.stat())
    partial.read(path.stat())
    assert not partial.caught_up and partial.offset == resumed.offset
    # Changing the parsed-prefix boundary while growing must invalidate append.
    with path.open('r+b') as f:
        f.seek(resumed.offset - 20)
        f.write(b'z')
    assert cache.load(path, path.stat()) is None
    # Discovery hydrates history before its bounded parser loop needs a turn.
    folder = root / 'sessions' / m.datetime.now().strftime('%Y/%m/%d')
    folder.mkdir(parents=True)
    discovered = folder / ('rollout-' + str(uuid.uuid4()) + '.jsonl')
    discovered.write_bytes(encode(message('cached sidebar immediately')))
    initial = m.Session(discovered, discovered.stat())
    initial.read(discovered.stat())
    cache.save(initial, discovered.stat())
    old_root, old_locks = m.SESSION_ROOT, m.LOCK_ROOT
    m.SESSION_ROOT, m.LOCK_ROOT = root / 'sessions', root / 'locks'
    collector = m.Monitor()
    collector.session_cache = cache
    collector.logs = lambda now: None
    original_consume = m.Session.consume
    def no_parse(*args):
        raise AssertionError('cached discovery reparsed an unchanged source')
    m.Session.consume = no_parse
    try:
        collector.refresh('2d')
        hydrated = collector.files[discovered]
        assert hydrated.caught_up and hydrated.title == initial.title
        assert hydrated.entry_offsets == initial.entry_offsets
    finally:
        m.Session.consume = original_consume
        m.SESSION_ROOT, m.LOCK_ROOT = old_root, old_locks
        collector.stop()
    path.write_bytes(encode(message('truncated')))
    assert cache.load(path, path.stat()) is None
    replacement = m.Session(path, path.stat())
    replacement.read(path.stat())
    cache.save(replacement, path.stat())
    previous_stat = path.stat()
    path.write_bytes(path.read_bytes().replace(b'truncated', b'rewritten'))
    os.utime(path, ns=(previous_stat.st_atime_ns, previous_stat.st_mtime_ns + 1000000))
    assert cache.load(path, path.stat()) is None
    # Same path replacement changes the file identity.
    rewritten = m.Session(path, path.stat())
    rewritten.read(path.stat())
    cache.save(rewritten, path.stat())
    old_stat = path.stat()
    replacement_path = path.with_suffix('.replacement')
    replacement_path.write_bytes(path.read_bytes())
    os.utime(replacement_path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
    os.replace(replacement_path, path)
    assert path.stat().st_ino != old_stat.st_ino
    assert cache.load(path, path.stat()) is None
    clean = m.Session(path, path.stat())
    clean.read(path.stat())
    cache.save(clean, path.stat())
    valid = cache.path(path).read_bytes()
    cache.path(path).write_bytes(valid[:len(valid)//2])
    assert cache.load(path, path.stat()) is None
    length = struct.unpack('<I', valid[40:44])[0]
    data = json.loads(valid[44:44+length])
    data['version'] = -1
    meta = json.dumps(data).encode()
    payload = struct.pack('<I', len(meta)) + meta + valid[44+length:]
    cache.path(path).write_bytes(cache.MAGIC + hashlib.sha256(payload).digest() + payload)
    assert cache.load(path, path.stat()) is None
    result = {'source_bytes': stat.st_size, 'cache_bytes': len(blob), 'entries': cold.entries_seen,
              'cold_parse_ms': round(cold_ms, 2), 'warm_restore_ms': round(warm_ms, 2),
              'first_state_ms': round(state_ms, 2), 'first_detail_ms': round(detail_ms, 2)}
    print(json.dumps(result))
    Path(__file__).with_name('session-cache-benchmark.json').write_text(json.dumps(result, indent=2))
    monitor.stop()
for route, mime in [('/monitor.svg', 'image/svg+xml'), ('/monitor.png', 'image/png'), ('/monitor.ico', 'image/x-icon'), ('/favicon.ico', 'image/x-icon')]:
    handler = object.__new__(m.Handler)
    handler.path = route
    from email.message import Message
    handler.headers = Message()
    handler.headers['Host'] = '127.0.0.1:19999'
    handler.client_address = ('127.0.0.1', 1)
    handler.server = SimpleNamespace(server_port=19999)
    sent = []
    handler.send_body = lambda *args: sent.append(args)
    handler.do_GET()
    assert sent[0][0] == 200 and sent[0][1] and sent[0][2] == mime
m.NOTIFIER.close()
print('PASS persistent index restore, exact history/full tool, incremental append, partial line, invalidation, corruption, schema, compact tools.')

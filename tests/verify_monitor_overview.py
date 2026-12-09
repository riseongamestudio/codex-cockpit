"""Overview snippets, inherited session identity, safe cache migration and probe origin."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('overview_test', ROOT / 'server.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
now = time.time()
stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now))


def record(kind, payload):
    return {'timestamp': stamp, 'type': kind, 'payload': payload}


def message(role, text):
    return record('response_item', {'type': 'message', 'role': role, 'content': [{'text': text}]})


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    child, parent = str(uuid.uuid4()), str(uuid.uuid4())
    path = root / ('rollout-' + child + '.jsonl')
    own = record('session_meta', {'id': child, 'cwd': temp, 'originator': 'Codex Desktop',
                                 'source': {'subagent': {'thread_spawn': {'parent_thread_id': parent}}},
                                 'agent_nickname': 'Halley'})
    inherited = record('session_meta', {'id': parent, 'cwd': 'D:/Parent',
                                       'originator': 'codex-tui', 'source': 'vscode'})
    rows = [own, inherited, message('user', 'Please verify this implementation.'),
            message('assistant', 'I am checking it. ' + 'x' * 1000)]
    for i in range(400):
        rows.append(record('response_item', {'type': 'function_call', 'name': 'exec_command',
                                            'call_id': str(i), 'arguments': '{"cmd":"echo tool"}'}))
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
    session = m.Session(path, path.stat())
    session.read(path.stat())
    summary = session.summary(now, {child})
    assert summary['id'] == child and summary['cwd'] == temp
    assert summary['source'] == 'subagent' and summary['title'] == 'Agent · Halley'
    assert summary['agent_name'] == 'Halley' and summary['parent_id'] == parent
    assert not any(e['kind'] in {'user', 'assistant'} for e in session.timeline)
    preview = m.Monitor.conversation_preview(session)
    assert [e['kind'] for e in preview] == ['user', 'assistant']
    assert preview[0]['text'] == 'Please verify this implementation.'
    assert max(len(e['text']) for e in preview) <= 641  # bounded text plus ellipsis

    cache = m.SessionCache(root / 'cache')
    cache.save(session, path.stat())
    restored = cache.load(path, path.stat())
    assert restored.id == child and restored.parent_id == parent
    assert m.Monitor.conversation_preview(restored) == preview
    # Model a real v1 checkpoint that had adopted inherited parent metadata.
    blob = cache.path(path).read_bytes()
    length = struct.unpack('<I', blob[40:44])[0]
    data = json.loads(blob[44:44 + length])
    data['version'] = 1
    for key in ('agent_name', 'parent_id', 'conversation_tail'):
        data['state'].pop(key)
    data['state'].update(id=parent, cwd='D:/Parent', source='vscode', originator='codex-tui')
    metadata = json.dumps(data).encode()
    payload = struct.pack('<I', len(metadata)) + metadata + blob[44 + length:]
    cache.path(path).write_bytes(cache.MAGIC + hashlib.sha256(payload).digest() + payload)
    consume = m.Session.consume
    parsed = []
    def header_only(self, item):
        parsed.append(item['type'])
        return consume(self, item)
    m.Session.consume = header_only
    try:
        migrated = cache.load(path, path.stat())
    finally:
        m.Session.consume = consume
    assert migrated.id == child and migrated.source == 'subagent' and migrated.agent_name == 'Halley'
    assert migrated.cwd == temp and migrated.parent_id == parent and migrated.caught_up
    assert migrated.offset == session.offset and migrated.entry_offsets == session.entry_offsets
    assert parsed == ['session_meta'], 'legacy migration reads only its bounded owner header'

    monitor = m.Monitor()
    monitor.start = lambda: None
    monitor.files = {path: restored}
    monitor.lock_ids = {child}
    unknown = str(uuid.uuid4())
    def log(thread):
        return {'thread_id': thread, 'timestamp': now, 'model': 'test', 'account': 'Account A',
                'account_key': 'a', 'total_tokens': 17, 'error': False}
    monitor.requests = [log(child), log(''), log(unknown)]
    monitor.latest_requests = {r['thread_id']: r for r in monitor.requests}
    monitor.log_updated = now
    monitor.account_stats = lambda _: []
    original_history = restored.history
    restored.history = lambda *a, **k: (_ for _ in ()).throw(AssertionError('overview read full history'))
    no_feeds = monitor.state('2d', '', False, feeds_none=True)
    assert all('conversation_preview' not in s for s in no_feeds['sessions'])
    state = monitor.state('2d', '', False)
    by_id = {s['id']: s for s in state['sessions']}
    assert by_id[child]['conversation_preview'] == preview
    assert by_id[child]['requests'] == 1 and not by_id[child].get('request_only')
    assert by_id['unknown']['request_only'] and by_id[unknown]['request_only']
    assert by_id[unknown]['title'].startswith('Log API · ')
    assert state['stats']['1h']['requests'] == 3 and state['stats']['1h']['tokens'] == 51
    restored.history = original_history
    detail = monitor.detail(child, '2d', recent=60, entries_only=True)
    assert len(detail['history_entries']) == detail['raw_count'] == 60
    assert detail['history_before'] == restored.entries_seen - 60
    assert detail['history_entries'][0]['sequence'] == detail['history_before'] + 1
    older = monitor.history_page(child, detail['history_before'])
    assert older['end'] == detail['history_before']
    assert older['entries'][-1]['sequence'] + 1 == detail['history_entries'][0]['sequence']
    assert detail['parsed_bytes'] == restored.offset and detail['entries_seen'] == restored.entries_seen
    assert all(unit['kind'] == 'live' for unit in detail['timeline']), 'raw detail avoids duplicate transcript serialization'
    cached_preview = restored.preview_cache
    monitor.conversation_preview = lambda *_: (_ for _ in ()).throw(AssertionError('unchanged preview rebuilt'))
    assert next(s for s in monitor.state('2d', '', False)['sessions'] if s['id'] == child)['conversation_preview'] is cached_preview
    monitor.stop()

    helper = root / 'Temp' / 'claude' / 'b10fa7703a65ae45' / str(uuid.uuid4()) / 'scratchpad' / 'codex'
    helper.mkdir(parents=True)
    (helper / 'run-job.sh').write_text('until echo "Reply with the single word OK." | codex exec --skip-git-repo-check -s read-only -; do sleep 1; done\n')
    probe = m.Session(path, path.stat())
    probe.title = m.HEALTH_PROBE_PROMPT
    probe.cwd, probe.source, probe.originator = str(helper), 'exec', 'codex_exec'
    assert probe.summary(now)['system_probe']
    for field, value in [('originator', 'Codex Desktop'), ('source', 'vscode'), ('cwd', temp), ('title', 'Normal task')]:
        original = getattr(probe, field)
        setattr(probe, field, value)
        assert not probe.summary(now)['system_probe'], (field, value)
        setattr(probe, field, original)

m.NOTIFIER.close()
print('PASS overview bounded snippets/cache; inherited owner identity; v1 header-only migration; probe origin; API log totals retained.')

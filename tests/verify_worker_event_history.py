"""Worker reports remain visible tool-origin context, bound to their recipient."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import struct
import hashlib
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from desktop_messages import extract_worker_event
from worker_events import envelope_hash

target, worker, event, registration = [str(uuid.uuid4()) for _ in range(4)]
envelope = {'schema_version': 1, 'event_id': event, 'registration_id': registration,
            'worker_thread_id': worker, 'main_thread_id': target, 'kind': 'completed',
            'text': 'Worker report & literal <quoted>\n' + 'Result line\n' * 500, 'created_at': 123.5}
item = {'type': 'function_call_output', 'id': 'fco_worker_original', 'namespace': 'cockdex',
        'name': 'worker_event', 'output': json.dumps(envelope)}
row = {'type': 'response_item', 'payload': item}
mirror = {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {**item, 'type': 'FunctionCallOutput'}}}
found = extract_worker_event(row, target)
assert found == extract_worker_event(mirror, target)
assert found['text'] == envelope['text'] and found['message_source'] == 'cockdex_worker'
assert found['source_thread_id'] == worker and found['worker_payload_hash'] == envelope_hash(envelope)
assert 'human' not in found and 'author' not in found
assert extract_worker_event(row, worker) is None, 'Inherited worker history must not appear in another recipient'
for candidate in (
    {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': item['output']}},
    {**row, 'payload': {**item, 'name': 'read_thread'}},
    {**row, 'payload': {**item, 'namespace': 'codex_app'}},
    {**row, 'payload': {**item, 'output': 'Quoted output: ' + item['output']}},
    {**row, 'payload': {**item, 'output': item['output'][:-1] + ',"event_id":"' + event + '"}'}},
    {'type': 'event_msg', 'payload': {'type': 'item_started', 'item': mirror['payload']['item']}},
):
    assert extract_worker_event(candidate, target) is None
bad = copy.deepcopy(envelope);bad['human_authorized'] = True
assert extract_worker_event({**row, 'payload': {**item, 'output': json.dumps(bad)}}, target) is None

with tempfile.TemporaryDirectory(prefix='cockdex-worker-history-') as temporary, patch.dict(os.environ, {'LOCALAPPDATA': temporary}):
    spec = importlib.util.spec_from_file_location('worker_history_server', ROOT / 'app/server.py')
    server = importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    path = Path(temporary) / ('rollout-' + target + '.jsonl')
    header = {'type': 'session_meta', 'payload': {'id': target, 'source': 'desktop', 'originator': 'Codex Desktop'}}
    path.write_text(''.join(json.dumps(record) + '\n' for record in (header, row, mirror)), encoding='utf-8')
    session = server.Session(path, path.stat());session.read(path.stat())
    assert len(session.timeline) == 1 and session.timeline[0]['kind'] == 'collaborator'
    assert not session.user_messages and session.tool_count == 0
    monitor = server.Monitor();monitor.start = lambda: None;monitor.files[path] = session
    unit = monitor.rendered_units(session, include_live=False)[0]
    assert unit['worker_event_kind'] == 'completed' and unit['worker_event_id'] == event
    assert unit['message_source'] == 'cockdex_worker' and unit['text_more']
    full = monitor.chat_message(target, 1, session.history_version)['message']
    assert full['text'] == envelope['text'] and full['kind'] == 'collaborator'
    for key in ('source_thread_id', 'message_source', 'worker_event_id', 'worker_event_kind',
                'worker_registration_id', 'worker_payload_hash'):
        assert full[key] == unit[key]
    # A repeated native write cannot create two displayed reports for one event.
    duplicate = copy.deepcopy(row);duplicate['payload']['id'] = 'different_native_item'
    session.consume(duplicate);assert len(session.timeline) == 1
    # A normal020 checkpoint already knows about inter-chat messages, but not
    # worker outputs. Upgrade its bounded indexed tail instead of rescanning.
    with patch.object(server, 'extract_worker_event', lambda *_: None):
        legacy = server.Session(path, path.stat());legacy.read(path.stat())
    assert legacy.timeline[0]['kind'] == 'tool_output'
    cache = server.SessionCache(Path(temporary) / 'cache');cache.save(legacy, path.stat())
    saved = cache.path(path);blob = saved.read_bytes();size = struct.unpack('<I', blob[40:44])[0]
    document = json.loads(blob[44:44 + size]);document.pop('worker_event_metadata')
    assert document['incoming_messages_metadata'] is True
    payload = json.dumps(document).encode();framed = struct.pack('<I', len(payload)) + payload + blob[44 + size:]
    saved.write_bytes(blob[:8] + hashlib.sha256(framed).digest() + framed)
    restored = cache.load(path, path.stat())
    assert restored and restored.timeline[0]['kind'] == 'collaborator'
    assert restored.timeline[0]['worker_event_id'] == event and restored.offset == legacy.offset
    monitor.stop();server.MONITOR.stop()

print('PASS worker history: exact native namespace, recipient binding, literal text, mirror/event dedup, long content and tool-origin metadata; no user authority')

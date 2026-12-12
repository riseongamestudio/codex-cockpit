"""Incoming native messages are conversation entries, not collapsed tool output."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
with tempfile.TemporaryDirectory(prefix='cockdex-incoming-history-') as temporary, patch.dict(os.environ, {'LOCALAPPDATA': temporary}):
    spec = importlib.util.spec_from_file_location('incoming_history_test', ROOT / 'app/server.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    folder = Path(temporary)
    identifier, source_id = str(uuid.uuid4()), str(uuid.uuid4())
    path = folder / ('rollout-' + identifier + '.jsonl')
    def records(key, text):
        output = '<codex_delegation>\n<source_thread_id>' + source_id + '</source_thread_id>\n<input>' + text + '</input>\n</codex_delegation>'
        common = {'id': key, 'name': 'send_message_to_thread', 'namespace': 'codex_app', 'output': output}
        return [
            {'type': 'event_msg', 'timestamp': '2026-12-12T10:00:00Z', 'payload': {'type': 'item_completed', 'item': {**common, 'type': 'FunctionCallOutput'}}},
            {'type': 'response_item', 'timestamp': '2026-12-12T10:00:00Z', 'payload': {**common, 'type': 'function_call_output'}}
        ]
    header = {'type': 'session_meta', 'payload': {'id': identifier, 'source': 'desktop', 'originator': 'Codex Desktop', 'cwd': temporary}}
    long_text = 'Received from the other chat &amp; kept as transport context.\n' + 'Visible long incoming content\n' * 200
    all_records = [header, *records('fco_first', long_text), *records('fco_distinct', long_text)]
    path.write_text(''.join(json.dumps(row) + '\n' for row in all_records), encoding='utf-8')
    session = m.Session(path, path.stat())
    session.read(path.stat())
    assert [entry['kind'] for entry in session.timeline] == ['collaborator', 'collaborator']
    assert session.entries_seen == 2 and session.tool_count == 0 and not session.user_messages
    assert session.timeline[0]['message_id'] != session.timeline[1]['message_id']
    assert session.timeline[0]['source_thread_id'] == source_id
    assert session.timeline[0]['text_more'] and '& kept' in session.timeline[0]['text']
    original_seen = dict(session.collaborator_seen)
    session.snapshot().collaborator_seen['new'] = True
    assert session.collaborator_seen == original_seen
    monitor = m.Monitor();monitor.start = lambda: None;monitor.files[path] = session
    full = monitor.chat_message(identifier, 1, session.history_version)
    assert full['message']['kind'] == 'collaborator' and full['message']['text'].count('Visible long incoming content') == 200
    assert [entry['kind'] for entry in monitor.history_page(identifier)['entries']] == ['collaborator', 'collaborator']
    assert all(unit['kind'] == 'collaborator' for unit in monitor.rendered_units(session, include_live=False))
    assert all(unit['kind'] == 'collaborator' for unit in monitor.conversation_preview(session))

    # Simulate an old checkpoint that indexed only response output records.
    legacy_path = folder / ('legacy-rollout-' + str(uuid.uuid4()) + '.jsonl')
    legacy_records = records('fco_legacy', 'Original incoming message')
    legacy_path.write_text(''.join(json.dumps(row) + '\n' for row in legacy_records), encoding='utf-8')
    with patch.object(m, 'extract_incoming', lambda row: None):
        legacy = m.Session(legacy_path, legacy_path.stat());legacy.read(legacy_path.stat())
    assert legacy.entries_seen == 1 and legacy.timeline[0]['kind'] == 'tool_output'
    cache = m.SessionCache(folder / 'cache');cache.save(legacy, legacy_path.stat())
    cache_path = cache.path(legacy_path);blob = cache_path.read_bytes();size = struct.unpack('<I', blob[40:44])[0]
    document = json.loads(blob[44:44 + size]);document.pop('incoming_messages_metadata');document['state'].pop('collaborator_seen')
    raw = json.dumps(document).encode();payload = struct.pack('<I', len(raw)) + raw + blob[44 + size:]
    cache_path.write_bytes(blob[:8] + hashlib.sha256(payload).digest() + payload)
    restored = cache.load(legacy_path, legacy_path.stat())
    assert restored and restored.entries_seen == 1
    assert restored.timeline[0]['kind'] == 'collaborator' and restored.timeline[0]['text'] == 'Original incoming message'
    assert restored.conversation_tail[0]['kind'] == 'collaborator'
    restored.consume(legacy_records[0]);assert restored.entries_seen == 1, 'Mirror after warm checkpoint must not duplicate'
    monitor.stop();m.MONITOR.stop()
print('PASS incoming conversation: native mirror identity, distinct equal messages, safe long expansion, lazy history and legacy checkpoint projection')

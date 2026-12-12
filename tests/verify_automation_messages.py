"""Native automation envelopes become presentation metadata, never authority."""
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
from automation_messages import automation_message, MAX_ENVELOPE

key, other, thread = [str(uuid.uuid4()) for _ in range(3)]
request = ('<external_automation_run><heartbeat><automation_id>' + key + '</automation_id>'
           '<current_time_iso>2026-12-12T11:00:00+07:00</current_time_iso><instructions>'
           'Check current status &amp; summarize.\nDo not execute this fixture.'
           '</instructions></heartbeat></external_automation_run>')
response = '<heartbeat><automation_id>' + key + '</automation_id><decision>DONT_NOTIFY</decision><message>No changes &amp; no notification.</message></heartbeat>'
assert automation_message('user', request)['text'] == 'Check current status & summarize.\nDo not execute this fixture.'
assert automation_message('assistant', response)['automation']['decision'] == 'DONT_NOTIFY'
for role, text in [('assistant', request), ('user', response), ('user', '> ' + request),
                   ('user', '```xml\n' + request + '\n```'), ('user', 'Example:\n' + request),
                   ('user', request.replace(key, 'not-a-uuid')), ('user', request.replace('+07:00', '')),
                   ('user', request.replace('T11:', 'X11:')),
                   ('user', request.replace('</instructions>', '</instructions><extra>x</extra>')),
                   ('assistant', response.replace('DONT_NOTIFY', 'DO_ANYTHING')),
                   ('assistant', response + response), ('user', request.replace('Check current', '<heartbeat>Check current')),
                   ('user', 'x' * (MAX_ENVELOPE + 1))]:
    assert automation_message(role, text) is None, (role, text[:100])

with tempfile.TemporaryDirectory(prefix='cockdex-automation-view-') as temporary:
    folder = Path(temporary)
    with patch.dict(os.environ, {'LOCALAPPDATA': str(folder / 'profile')}):
        spec = importlib.util.spec_from_file_location('automation_view_server', ROOT / 'app/server.py')
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    def message(role, value):
        return {'timestamp': '2026-12-12T04:00:00Z', 'type': 'response_item', 'payload': {
            'type': 'message', 'role': role, 'content': [{'type': 'input_text' if role == 'user' else 'output_text', 'text': value}]}}
    path = folder / ('rollout-' + thread + '.jsonl')
    rows = [message('user', request), message('assistant', response),
            message('user', 'Literal example:\n```xml\n' + request + '\n```'),
            message('assistant', response.replace(key, other))]
    source = ''.join(json.dumps(row) + '\n' for row in rows).encode()
    path.write_bytes(source)
    session = m.Session(path, path.stat());session.read(path.stat());session.id = thread
    entries = list(session.timeline)
    assert entries[0]['kind'] == 'user' and entries[1]['kind'] == 'assistant'
    assert entries[0]['text_digest'] == hashlib.sha256(request.encode()).hexdigest()
    assert entries[1]['automation']['input_automation_id'] == key
    assert 'automation' not in entries[2] and request in entries[2]['text']
    assert 'input_automation_id' not in entries[3]['automation']
    monitor = m.Monitor();monitor.start = lambda: None;monitor.files = {path: session}
    monitor.ensure_selected_session = lambda _: True
    rendered = monitor.rendered_units(session, include_live=False)
    assert rendered[0]['automation']['phase'] == 'request' and '<external_' not in rendered[0]['text']
    history = monitor.history_page(thread)['entries']
    assert history[1]['automation']['input_automation_id'] == key
    full = monitor.chat_message(thread, 2, session.history_version)['message']
    assert full['text'] == entries[1]['text'] and full['automation'] == entries[1]['automation']
    preview = monitor.conversation_preview(session)
    assert preview[-1]['automation']['automation_id'] == other
    cache = m.SessionCache(folder / 'cache');cache.save(session, path.stat())
    warm = cache.load(path, path.stat())
    assert list(warm.timeline) == entries and warm.automation_input_id is None
    # Simulate a pre-feature cache with raw protocol text; the bounded indexed
    # backfill must upgrade display without rewriting source or invalidating IDs.
    blob = cache.path(path).read_bytes();length = struct.unpack('<I', blob[40:44])[0]
    saved = json.loads(blob[44:44 + length]);saved.pop('automation_message_metadata')
    for row in saved['timeline']:
        if row['sequence'] == 1:row['text'] = request;row.pop('automation', None)
        if row['sequence'] == 2:row['text'] = response;row.pop('automation', None)
    metadata = json.dumps(saved, separators=(',', ':')).encode()
    payload = struct.pack('<I', len(metadata)) + metadata + blob[44 + length:]
    cache.path(path).write_bytes(cache.MAGIC + hashlib.sha256(payload).digest() + payload)
    upgraded = cache.load(path, path.stat())
    assert upgraded.history_version == session.history_version and upgraded.entry_offsets == session.entry_offsets
    assert list(upgraded.timeline)[0]['text'] == entries[0]['text']
    assert list(upgraded.timeline)[1]['automation']['input_automation_id'] == key
    assert path.read_bytes() == source, 'Presentation never modifies the authoritative transcript'
    long_path = folder / ('rollout-' + str(uuid.uuid4()) + '.jsonl')
    prose = 'Long human automation instructions.\n' * 2400
    long_request = request.replace('Check current status &amp; summarize.\nDo not execute this fixture.', prose)
    long_path.write_text(json.dumps(message('user', long_request)) + '\n', encoding='utf-8')
    long_session = m.Session(long_path, long_path.stat());long_session.read(long_path.stat())
    assert long_session.timeline[0]['text_more'] and long_session.timeline[0]['automation']['phase'] == 'request'
    full_parser = m.Session(long_path, long_path.stat(), text_limit=m.MAX_LINE);full_parser.read(long_path.stat())
    assert full_parser.timeline[0]['text'] == prose.strip(), 'Recognize before ordinary message preview truncation'
    empty = m.Session(long_path, long_path.stat());empty.message('assistant', response.replace('No changes &amp; no notification.', ''), 1)
    assert empty.timeline[0]['text'] == '' and empty.timeline[0]['automation']['phase'] == 'response'
    m.MONITOR.stop();m.NOTIFIER.close()

print('PASS automation presentation: strict native schemas, quoted/fenced literals, original roles/digests/source, response association, full/history/preview/cache migration')

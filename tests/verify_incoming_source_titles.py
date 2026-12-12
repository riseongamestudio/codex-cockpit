"""Incoming source labels use exact chat IDs; titles never identify the author."""
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))


def uid():
    return str(uuid.uuid4())


with tempfile.TemporaryDirectory(prefix='cockdex-incoming-titles-') as temporary:
    home = Path(temporary)
    with patch.dict(os.environ, {'LOCALAPPDATA': str(home / 'profile')}):
        spec = importlib.util.spec_from_file_location('incoming_source_title_server', ROOT / 'app/server.py')
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    m.SESSION_ROOT = home / 'sessions'; m.SESSION_ROOT.mkdir()
    root_id, named, known_id, absent, deleted, worker = [uid() for _ in range(6)]
    db = sqlite3.connect(home / 'state_5.sqlite')
    db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,name TEXT,title TEXT,archived INTEGER)')
    db.executemany('INSERT INTO threads VALUES(?,?,?,0)', [(named, 'Fish Sort • publication', 'Wrong old prompt'),
                                                         (deleted, 'Deleted native title', '')])
    db.commit()
    stamp = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    def native(kind, payload):
        return {'timestamp': stamp, 'type': kind, 'payload': payload}
    def header(identifier, desktop=True):
        return native('session_meta', {'id': identifier, 'source': 'desktop' if desktop else 'exec',
                      'originator': 'Codex Desktop' if desktop else 'codex_exec', 'cwd': str(home)})
    def incoming(source, number, text='A genuine collaborator report'):
        return native('response_item', {'type': 'function_call_output', 'id': 'fco-source-' + str(number),
            'name': 'send_message_to_thread', 'namespace': 'codex_app',
            'output': '<codex_delegation><source_thread_id>' + source + '</source_thread_id><input>' + text + '</input></codex_delegation>'})
    path = m.SESSION_ROOT / ('rollout-' + root_id + '.jsonl')
    reports = [incoming(named, 1, '[From Claude] Carrier title must remain Fish Sort.\n' + 'Long result\n' * 500),
               incoming(known_id, 2), incoming(absent, 3), incoming(deleted, 4)]
    path.write_text(''.join(json.dumps(row) + '\n' for row in [header(root_id), *reports]), encoding='utf-8')
    known_path = m.SESSION_ROOT / ('rollout-' + known_id + '.jsonl')
    known_path.write_text(json.dumps(header(known_id, desktop=False)) + '\n' + json.dumps(native('response_item',
        {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'Known CLI source title'}]})) + '\n')
    session = m.Session(path, path.stat()); session.read(path.stat())
    known = m.Session(known_path, known_path.stat()); known.read(known_path.stat())
    monitor = m.Monitor(); monitor.start = lambda: None; monitor.files = {path: session, known_path: known}
    original_catalog = m.desktop_catalog
    source_queries = []
    def catalog(root, ids, bucket):
        if set(ids) & {named, known_id, absent, deleted}:
            source_queries.append(tuple(ids))
        return original_catalog(root, ids, bucket)
    clock, wall = [100.0], time.time()
    with patch.object(m, 'desktop_catalog', side_effect=catalog), patch.object(m.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(m.time, 'time', side_effect=lambda: wall + clock[0] - 100):
        detail = monitor.detail(root_id, '2d')
        ordinary = [entry for entry in detail['history_entries'] if entry['kind'] == 'collaborator']
        expected = {named: 'Fish Sort • publication', known_id: 'Known CLI source title', absent: absent[:8], deleted: 'Deleted native title'}
        assert {entry['source_thread_id']: entry['source_title'] for entry in ordinary} == expected
        assert all(not any(key in entry for key in ('author', 'human', 'from_claude')) for entry in ordinary)
        timeline = [entry for entry in detail['timeline'] if entry['kind'] == 'collaborator']
        assert {entry['source_thread_id']: entry['source_title'] for entry in timeline} == expected
        full = monitor.chat_message(root_id, 1, session.history_version)['message']
        assert full['source_title'] == expected[named] and full['source_thread_id'] == named and len(full['text']) > 4000
        older = monitor.history_page(root_id)['entries']
        assert {entry['source_thread_id']: entry['source_title'] for entry in older} == expected
        overview = monitor.state('2d', '', False)
        card = next(item for item in overview['sessions'] if item['id'] == root_id)
        assert all(entry['source_title'] == expected[entry['source_thread_id']] for entry in card['conversation_preview'])
        assert all(entry['source_title'] == expected[entry['source_thread_id']] for entry in card['timeline'] if entry['kind'] == 'collaborator')
        assert len(source_queries) == 1, 'Detail/history/full/preview share one exact-ID source batch within the TTL'
        assert not any('source_title' in entry for entry in session.timeline), 'Presentation enrichment never changes transcript/checkpoints'

        db.execute('UPDATE threads SET name=? WHERE id=?', ('Renamed source chat', named))
        db.execute('DELETE FROM threads WHERE id=?', (deleted,)); db.commit()
        clock[0] += 3.1
        fresh = monitor.detail(root_id, '2d')['history_entries']
        names = {entry['source_thread_id']: entry['source_title'] for entry in fresh}
        assert names[named] == 'Renamed source chat' and names[deleted] == deleted[:8]
        card = next(item for item in monitor.state('2d', '', False)['sessions'] if item['id'] == root_id)
        assert all(entry['source_title'] == names[entry['source_thread_id']] for entry in card['timeline'] if entry['kind'] == 'collaborator')
        known_path.unlink(); clock[0] += 3.1
        assert monitor.enrich_source_titles([{'kind': 'collaborator', 'source_thread_id': known_id}])[0]['source_title'] == known_id[:8]
        malformed = {'kind': 'collaborator', 'source_thread_id': ['not-a-uuid']}
        worker_row = {'kind': 'collaborator', 'source_thread_id': worker, 'message_source': 'cockdex_worker'}
        assert monitor.enrich_source_titles([malformed, worker_row]) == [malformed, worker_row]
        assert 'source_title' not in worker_row, 'Worker events keep their explicit worker identity'
    db.close(); monitor.stop(); m.MONITOR.stop()

print('PASS incoming source titles: exact native UUID/title, known-session and missing fallback, rename/delete refresh, batched TTL, immutable history, detail/history/full/overview parity and explicit worker identity')

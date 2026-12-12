"""Native agent graph reads old metadata without JSON1, model calls or transcripts."""
import importlib.util
from email.message import Message
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from agent_threads import AgentThreads, MAX_AGENTS
from control import ControlAuth


def uid():
    return str(uuid.uuid4())


def source(parent, name='Worker', path='/root/worker'):
    return json.dumps({'subagent': {'thread_spawn': {'parent_thread_id': parent, 'agent_nickname': name, 'agent_path': path, 'agent_role': 'reviewer'}}})


with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary)
    db = home / 'state_5.sqlite'
    connection = sqlite3.connect(db)
    connection.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,source TEXT,thread_source TEXT,attached_thread_parent_id TEXT,agent_path TEXT,agent_nickname TEXT,agent_role TEXT,title TEXT,name TEXT,updated_at INTEGER,updated_at_ms INTEGER,archived INTEGER,originator TEXT)')
    def insert(identifier, parent=None, *, archived=0, updated=1, malformed=False):
        connection.execute('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (identifier, '{malformed' if malformed else source(parent) if parent else 'vscode', 'subagent' if parent else 'user', parent if malformed else None, '/root/worker' if parent else None, 'Worker' if parent else None, 'reviewer' if parent else None, 'Old task' if parent else 'Parent title', None, updated, updated*1000, archived, 'codex_exec' if parent else 'Codex Desktop'))
    root, child, grandchild, archived, attached, user_fork = [uid() for _ in range(6)]
    insert(root);insert(child, root);insert(grandchild, child);insert(archived, root, archived=1)
    insert(attached, root, malformed=True)
    connection.execute('INSERT INTO threads(id,source,thread_source,attached_thread_parent_id,title) VALUES(?,?,?,?,?)', (user_fork, 'vscode', 'user', root, 'User fork, not an agent'))
    connection.commit()
    clock = [0]
    provider = AgentThreads(home, clock=lambda: clock[0])
    original = provider.snapshot(root)
    assert {row['id'] for row in original['agents']} == {child, grandchild, archived, attached}
    assert all(row['updated_at'] == 1 for row in original['agents']), 'Old DB agents are independent of any2day history filter'
    assert next(row for row in original['agents'] if row['id'] == archived)['status'] == 'archived'
    assert all(row['status'] == 'unknown' for row in original['agents'] if row['id'] != archived), 'DB recency never invents running state'
    assert next(row for row in original['agents'] if row['id'] == grandchild)['depth'] == 2
    live = provider.snapshot(root, [{'id': child, 'source': 'subagent', 'parent_id': root, 'agent_name': 'cached', 'status': 'running', 'last_activity': 99}])
    assert next(row for row in live['agents'] if row['id'] == child)['status'] == 'running'
    assert provider.snapshot(child)['parent'] == {'id': root, 'title': 'Parent title'}
    assert provider.metadata(grandchild)['parent_id'] == child
    assert provider.snapshot(uid()) is None and provider.metadata('../outside') is None
    cached_child = uid()
    fallback = provider.snapshot(root, [{'id': cached_child, 'source': 'subagent', 'parent_id': root, 'agent_name': 'Cache only', 'title': 'Monitor fallback', 'status': 'idle', 'last_activity': 50}])
    assert next(row for row in fallback['agents'] if row['id'] == cached_child)['status'] == 'idle'
    new_child = uid();insert(new_child, root);connection.commit()
    assert new_child not in {row['id'] for row in provider.snapshot(root)['agents']}, 'Native catalog is cached for3seconds'
    clock[0] = 3.1
    assert new_child in {row['id'] for row in provider.snapshot(root)['agents']}
    # Genuine cycle around the selected root terminates without emitting root as child.
    connection.execute('UPDATE threads SET source=?,thread_source=? WHERE id=?', (source(grandchild), 'subagent', root));connection.commit();clock[0] += 3.1
    cycle = provider.snapshot(root)
    assert cycle['truncated'] and root not in {row['id'] for row in cycle['agents']}
    connection.execute('UPDATE threads SET source=?,thread_source=? WHERE id=?', ('vscode', 'user', root));connection.commit()
    previous = root
    deep_ids = []
    for _ in range(10):
        current = uid();insert(current, previous);previous = current;deep_ids.append(current)
    connection.commit();clock[0] += 3.1
    deep = provider.snapshot(root)
    assert deep['truncated'] and max(row['depth'] for row in deep['agents']) == 8
    assert deep_ids[7] in {row['id'] for row in deep['agents']} and deep_ids[8] not in {row['id'] for row in deep['agents']}
    for _ in range(MAX_AGENTS + 5):
        insert(uid(), root)
    connection.commit();clock[0] += 3.1
    capped = provider.snapshot(root)
    assert len(capped['agents']) == MAX_AGENTS and capped['truncated']
    assert max(row['depth'] for row in capped['agents']) <= 8
    assert capped == provider.snapshot(root), 'Capped graph order is deterministic'

    spec = importlib.util.spec_from_file_location('agents_handler_fixture', ROOT / 'app/server.py')
    server = importlib.util.module_from_spec(spec)
    with patch.dict('os.environ', {'LOCALAPPDATA': str(home / 'profile')}):
        spec.loader.exec_module(server)
    server.AGENT_THREADS = provider
    server.MONITOR = SimpleNamespace(lock=threading.Lock(), files={}, lock_ids=set())
    server.CONTROL_AUTH = ControlAuth(home / 'auth', persistent=False)
    token, _ = server.CONTROL_AUTH.login(local=True)
    def get(path, *, authenticated=True):
        handler = object.__new__(server.Handler);handler.path = path;handler.headers = Message();handler.headers['Host'] = '127.0.0.1:8765'
        if authenticated:handler.headers['Cookie'] = 'monitor_control=' + token
        handler.client_address = ('127.0.0.1', 1);handler.server = SimpleNamespace(server_port=8765)
        replies=[];handler.json=lambda status, data, **kw:replies.append((status,data));handler.do_GET();return replies[0]
    assert get('/api/control/agents?thread_id='+root, authenticated=False)[0] == 401
    assert get('/api/control/agents?thread_id='+root)[0] == 200
    assert get('/api/control/agents?thread_id='+root)[1]['thread_id'] == root
    assert get('/api/control/agents?thread_id='+uid())[0] == 404
    for query in ('thread_id=../escape', 'thread_id='+root+'&thread_id='+child, 'thread_id='+root+'&path=private'):
        assert get('/api/control/agents?'+query)[0] == 400
    connection.close()

# Older DB schema does not need JSON1 or newer agent columns.
with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary);root, child = uid(), uid()
    connection = sqlite3.connect(home / 'state_4.sqlite')
    connection.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,source TEXT,title TEXT,updated_at INTEGER,archived INTEGER)')
    connection.execute('INSERT INTO threads VALUES(?,?,?,?,?)',(root,'vscode','Older parent',0,0))
    connection.execute('INSERT INTO threads VALUES(?,?,?,?,?)',(child,source(root),'Older child',0,0));connection.commit();connection.close()
    result = AgentThreads(home).snapshot(root)
    assert len(result['agents']) == 1 and result['agents'][0]['id'] == child

print('PASS agent hierarchy: old native SQLite metadata/legacy schemas, exact ancestry and fallback, honest live status, cycles/depth/cap/cache, authenticated strict-ID endpoint')

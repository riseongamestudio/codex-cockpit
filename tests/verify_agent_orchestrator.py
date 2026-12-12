"""Agent input routing requires a matching native catalog and owner-rollout chain."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from agent_threads import AgentThreads

with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary)
    spec = importlib.util.spec_from_file_location('agent_orchestrator_fixture', ROOT / 'app/server.py')
    m = importlib.util.module_from_spec(spec)
    with patch.dict('os.environ', {'LOCALAPPDATA': str(home / 'profile')}):
        spec.loader.exec_module(m)
    m.SESSION_ROOT = home / 'sessions'
    m.SESSION_ROOT.mkdir()
    m.MONITOR = m.Monitor()
    db = sqlite3.connect(home / 'state_5.sqlite')
    db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,rollout_path TEXT,source TEXT,title TEXT,cwd TEXT,updated_at INTEGER,archived INTEGER,originator TEXT)')

    def make(parent=None, *, desktop=True, header_parent=None, missing=False, wrong_header=False):
        identifier = str(uuid.uuid4())
        path = m.SESSION_ROOT / ('rollout-test-' + identifier + '.jsonl')
        def source(value):
            return {'subagent': {'thread_spawn': {'parent_thread_id': value,
                    'agent_nickname': 'Fixture', 'agent_path': '/root/fixture'}}} if value else 'vscode'
        header = {'id': str(uuid.uuid4()) if wrong_header else identifier, 'source': source(header_parent or parent),
                  'cwd': 'C:/fixture', 'originator': 'Codex Desktop' if desktop else 'codex_exec'}
        if not missing:
            path.write_text(json.dumps({'type': 'session_meta', 'payload': header}) + '\n', encoding='utf-8')
        db.execute('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)', (identifier, str(path),
                   json.dumps(source(parent)) if parent else 'vscode', 'Owner ' + identifier[:8],
                   'C:/fixture', 1, 0, header['originator']))
        return identifier, path

    def owner(identifier):
        db.commit()
        m.AGENT_THREADS = AgentThreads(home)
        return m.request_owner_metadata(identifier)

    def blocked(identifier):
        value = owner(identifier)
        assert not value or not value.get('orchestrator_parent_id'), value

    root, _ = make()
    middle, _ = make(root)
    child, _ = make(middle)
    result = owner(child)
    assert result['source'] == 'subagent' and result['parent_id'] == middle
    assert result['orchestrator_parent_id'] == root, 'Desktop origin on child/intermediate must not stop ancestry walk'
    assert result['orchestrator_parent_name'] == 'Owner ' + root[:8]
    assert result['title'] == 'Agent · Fixture', 'Internal parent name cannot replace child title'
    public = m.AGENT_THREADS.snapshot(root)
    assert all(not any(key.startswith('orchestrator_') for key in row) for row in public['agents'])

    sibling, _ = make(root)
    wrong, _ = make(middle, header_parent=sibling)
    blocked(wrong)
    absent, _ = make(str(uuid.uuid4()))
    blocked(absent)
    missing_root, _ = make(missing=True)
    missing_child, _ = make(missing_root)
    blocked(missing_child)
    invalid_root, _ = make(wrong_header=True)
    invalid_child, _ = make(invalid_root)
    blocked(invalid_child)
    cli, _ = make(desktop=False)
    cli_child, _ = make(cli)
    blocked(cli_child)

    cycle_a, cycle_path = make(root)
    cycle_b, _ = make(cycle_a)
    cycle_source = {'subagent': {'thread_spawn': {'parent_thread_id': cycle_b,
                    'agent_nickname': 'Fixture', 'agent_path': '/root/fixture'}}}
    db.execute('UPDATE threads SET source=? WHERE id=?', (json.dumps(cycle_source), cycle_a))
    cycle_path.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': cycle_a,
                         'source': cycle_source, 'originator': 'Codex Desktop'}}) + '\n', encoding='utf-8')
    blocked(cycle_a)

    ancestor = root
    for _ in range(8):
        ancestor, _ = make(ancestor)
    assert owner(ancestor)['orchestrator_parent_id'] == root, 'Eight edges are permitted'
    too_deep, _ = make(ancestor)
    blocked(too_deep)
    db.close()

print('PASS verified agent orchestrator: nested Desktop origins, exact catalog/header edges, sibling mismatch, missing/wrong headers, CLI, cycles, depth8 and unchanged public rows')

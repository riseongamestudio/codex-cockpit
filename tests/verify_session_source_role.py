"""Actual exec role outranks inherited Desktop labels in catalog and input routes."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import uuid
import sqlite3
from contextlib import closing
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('source_role_fixture',ROOT/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

with tempfile.TemporaryDirectory(prefix='cockdex-session-source-') as temporary:
    root=Path(temporary);sessions=root/'sessions';sessions.mkdir()
    entries=[]
    for source,originator in [('exec','Codex Desktop'),('exec','codex_exec'),
                              ('vscode','Codex Desktop'),('cli','Codex Desktop')]:
        identifier='01a26a99-'+str(uuid.uuid4())[9:]
        day=sessions/'2026'/'12'/'12';day.mkdir(parents=True,exist_ok=True)
        path=day/('rollout-'+identifier+'.jsonl')
        header={'type':'session_meta','timestamp':time.time(),'payload':{
            'id':identifier,'source':source,'originator':originator,'cwd':str(root)}}
        path.write_text(json.dumps(header)+'\n',encoding='utf-8')
        with closing(sqlite3.connect(root/'state_5.sqlite')) as catalog:
            catalog.execute('CREATE TABLE IF NOT EXISTS threads (id TEXT, rollout_path TEXT, cwd TEXT, title TEXT)')
            catalog.execute('INSERT INTO threads VALUES (?,?,?,?)',(identifier,str(path),str(root),'Fixture'))
            catalog.commit()
        session=m.Session(path,path.stat());session.read(path.stat())
        expected=source!='exec'
        assert m.is_desktop_session(session) is expected
        assert session.summary(time.time(),set())['desktop'] is expected
        with patch.object(m.MONITOR,'files',{}),patch.object(m,'SESSION_ROOT',sessions):
            resolved=m._resume_rollout_metadata(identifier)
            assert resolved['desktop'] is expected, (source,resolved)
        entries.append((session,expected))
    monitor=m.Monitor();monitor.start=lambda:None
    monitor.files={value.path:value for value,_ in entries}
    monitor.lock_ids=set();monitor.account_stats=lambda now:[]
    with patch.object(m,'SESSION_ROOT',sessions):
        desktop=monitor.state('2d','',False,source='desktop',feeds_none=True)['sessions']
        cli=monitor.state('2d','',False,source='cli',feeds_none=True)['sessions']
    assert {row['id'] for row in desktop}=={value.id for value,expected in entries if expected}
    assert {row['id'] for row in cli}=={value.id for value,expected in entries if not expected}
    assert all(row['desktop'] for row in desktop) and all(not row['desktop'] for row in cli)
    worker=entries[0][0]
    worker.async_questions={'fixture':{'key':'fixture'}}
    monitor.files={worker.path:worker}
    assert monitor.desktop_questions(worker.id)==[], 'Exec worker cannot publish Desktop-only questions'

print('PASS exact source=exec excludes inherited Desktop launch labels from desktop cards, summaries, resume metadata and native question route; legacy Desktop vscode/cli retained')

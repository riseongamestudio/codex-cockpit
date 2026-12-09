"""Resume eligibility: stale lock filenames, actual writers and cache eviction."""
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('monitor_resume_test', ROOT / 'server.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary)
    m.SESSION_ROOT = home / 'sessions'
    m.LOCK_ROOT = home / 'thread-writer-locks'
    m.LOCK_ROOT.mkdir()
    m.MONITOR = type('FakeMonitor', (), {'lock': threading.Lock(), 'files': {}})()
    thread_id = str(uuid.uuid4())
    path = m.SESSION_ROOT / '2026/12/01' / ('rollout-' + thread_id + '.jsonl')
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'type': 'session_meta', 'payload': {
        'id': thread_id, 'originator': 'codex-tui', 'cwd': temporary}}) + '\n', encoding='utf-8')
    db = sqlite3.connect(home / 'state_5.sqlite')
    db.execute('CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT, title TEXT)')
    db.execute('INSERT INTO threads VALUES (?,?,?,?)', (thread_id, str(path), temporary, 'Retained title'))
    db.commit()
    db.close()
    lock_path = m.LOCK_ROOT / (thread_id + '.lock')
    lock_path.write_bytes(b'')
    original = lock_path.stat()
    # An idle file can survive Codex shutdown. Neither the probe nor guard removes it.
    assert m._resume_writer_state(lock_path) == 'idle'
    candidate = m.control_resume_candidate(thread_id)
    assert candidate['eligible'] and candidate['title'] == 'Retained title', candidate
    assert lock_path.exists() and lock_path.stat().st_size == original.st_size
    assert lock_path.stat().st_mtime_ns == original.st_mtime_ns
    assert m.MONITOR.files == {}, 'Selected-ID resolution must not republish/evict the global cache'
    assert not m.control_resume_candidate('../not-an-id')['eligible']
    missing = m.control_resume_candidate(str(uuid.uuid4()))
    assert missing['code'] == 'missing_rollout' and not missing['eligible']

    # A stale UI summary must not overrule the current OS lock state.
    class CachedSession:
        id = thread_id
        originator = 'codex-tui'
        def summary(self, now, locks):
            return {'desktop': False, 'status': 'idle', 'cwd': temporary, 'title': 'Cached CLI'}
    m.MONITOR.files = {path: CachedSession()}
    assert m.control_resume_candidate(thread_id)['eligible']
    m.MONITOR.files = {}

    script = r'''
import ctypes,os,sys,time
from ctypes import wintypes
file=open(sys.argv[1],'r+b')
if os.name=='nt':
 import msvcrt
 class O(ctypes.Structure):
  _fields_=[('Internal',ctypes.c_size_t),('InternalHigh',ctypes.c_size_t),('Offset',wintypes.DWORD),('OffsetHigh',wintypes.DWORD),('hEvent',wintypes.HANDLE)]
 kernel=ctypes.WinDLL('kernel32',use_last_error=True)
 kernel.LockFileEx.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,ctypes.POINTER(O)]
 kernel.LockFileEx.restype=wintypes.BOOL
 overlap=O()
 assert kernel.LockFileEx(msvcrt.get_osfhandle(file.fileno()),3,0,0xffffffff,0xffffffff,ctypes.byref(overlap))
else:
 import fcntl
 fcntl.flock(file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
print('LOCKED',flush=True)
sys.stdin.readline()
'''
    process = subprocess.Popen([sys.executable, '-c', script, str(lock_path)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == 'LOCKED'
        assert m._resume_writer_state(lock_path) == 'active'
        candidate = m.control_resume_candidate(thread_id)
        assert not candidate['eligible'] and candidate['code'] == 'active_writer', candidate
    finally:
        process.communicate('\n', timeout=5)
    assert m._resume_writer_state(lock_path) == 'idle'
    assert m.control_resume_candidate(thread_id)['eligible']
    # A missing file remains absent; access/probe errors fail closed.
    lock_path.unlink()
    assert m._resume_writer_state(lock_path) == 'idle' and not lock_path.exists()
    lock_path.mkdir()
    assert m._resume_writer_state(lock_path) == 'unknown'
    assert m.control_resume_candidate(thread_id)['code'] == 'writer_state_unknown'
    lock_path.rmdir()
    path.write_text(json.dumps({'type': 'session_meta', 'payload': {
        'id': thread_id, 'originator': 'Codex Desktop', 'cwd': temporary}}) + '\n', encoding='utf-8')
    assert m.control_resume_candidate(thread_id)['code'] == 'desktop'
    assert not m.control_resume_candidate(thread_id)['eligible']
    assert m.control_resume_candidate(thread_id, owned=True)['code'] == 'not_owned'
    m.CONTROL.threads[thread_id] = {'id':thread_id,'cwd':temporary,'title':'Owned fixture'}
    assert m.control_resume_candidate(thread_id, owned=True)['eligible'], 'own persisted Desktop-origin chat can resume after release'
    m.MONITOR.files = {path: CachedSession()}
    path.unlink()
    assert m.control_resume_candidate(thread_id, owned=True)['code'] == 'missing_rollout', 'stale overview cache cannot recreate a deleted owned chat'

m.NOTIFIER.close()
print('PASS resume guard: stale file eligible; active OS writer denied; missing/probe error/desktop denied; indexed cache-evicted ID resolved without cache mutation.')

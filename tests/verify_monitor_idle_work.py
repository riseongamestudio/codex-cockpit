"""Prove unchanged background polls do no transcript cloning or JSON parsing."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import time
from unittest.mock import patch
import json

root=Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(root))
spec=importlib.util.spec_from_file_location('idle_monitor',root/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory() as folder:
    base=Path(folder)
    today=time.strftime('%Y/%m/%d');day=base/today;day.mkdir(parents=True)
    for n in range(20):
        tid=f'00000000-0000-0000-0000-{n:012d}'
        lines=[{'type':'session_meta','timestamp':'2026-12-09T00:00:00Z','payload':{'id':tid,'cwd':'D:/Test','originator':'codex-tui'}}]
        lines += [{'type':'event_msg','timestamp':'2026-12-09T00:00:00Z','payload':{'type':'agent_message','message':'Message '+str(i)}} for i in range(300)]
        (day/f'rollout-{tid}.jsonl').write_text(''.join(json.dumps(v)+'\n' for v in lines),encoding='utf-8')
    monitor=m.Monitor();monitor.logs=lambda now:None
    counts={'clone':0,'read':0}
    original_snapshot=m.Session.snapshot;original_read=m.Session.read
    def snapshot(self):counts['clone']+=1;return original_snapshot(self)
    def read(self,*args,**kwargs):counts['read']+=1;return original_read(self,*args,**kwargs)
    with patch.object(m,'SESSION_ROOT',base),patch.object(m,'LOCK_ROOT',base/'locks'),patch.object(m.Session,'snapshot',snapshot),patch.object(m.Session,'read',read):
        for _ in range(50):
            monitor.refresh('today')
            if all(s.caught_up for s in monitor.files.values()):break
        assert len(monitor.files)==20
        assert all(s.caught_up for s in monitor.files.values())
        counts.update(clone=0,read=0)
        started=time.perf_counter()
        for _ in range(10):monitor.refresh('today')
        idle_ms=(time.perf_counter()-started)*1000
        assert counts=={'clone':0,'read':0},counts
        sample=next(iter(monitor.files.values()))
        assert sample.entry_offsets.typecode=='Q'
        assert sample.entries_seen==300
        replay,start,end=sample.history(count=200)
        assert end==300 and start==100 and len(replay.timeline)>=200
    m.NOTIFIER.close()
print(f'PASS 20 sessions x 300 entries, 10 identical refreshes: zero transcript copies, zero reparses; history preserved; {idle_ms:.1f} ms total.')

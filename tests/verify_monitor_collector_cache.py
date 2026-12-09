"""Quota/auth changes must not replay request history; title changes must."""
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('collector_cache_test',ROOT/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
now=time.time();queries=[]
class Connection:
 def execute(self,sql,args):
  queries.append((sql,args))
  if sql==m.LOG_QUERY:return []
  return []
class Source:
 @contextmanager
 def connection(self):yield Connection()
monitor=m.Monitor();monitor.snapshot=Source();monitor.metrics_ready=True
m._EMAILS.update(at=now,map={'a':'Account A'},by_email={'a@example.test':'a'},details={'a':{'title':'Account A','weekly_percentage':10,'auth_checked_at':now}})
monitor.log_cache={'old':{'_ms':int(now*1000),'_order':(0,1,''),'thread_id':'t','timestamp':now}}
monitor.log_max_ms=int(now*1000)
monitor.log_labels=({'a':'Account A'},{'a':'Account A'},{'a@example.test':'a'})
monitor.logs(now)
first=[args[0] for sql,args in queries if sql==m.LOG_QUERY][-1]
m._EMAILS['details']['a'].update(weekly_percentage=9,auth_checked_at=now+4)
monitor.logs(now+4)
second=[args[0] for sql,args in queries if sql==m.LOG_QUERY][-1]
assert second==first,'changing quota/auth must keep incremental SQL boundary'
m._EMAILS['details']['a']['title']='New workspace title'
monitor.logs(now+8)
third=[args[0] for sql,args in queries if sql==m.LOG_QUERY][-1]
assert third<second,'changed display identity refreshes historical labels'
assert monitor.log_updated==now+8,'collector cadence stays 3 seconds'
monitor.stop();m.NOTIFIER.close()
print('PASS quota/auth refresh keeps incremental request cache; display-title change refreshes labels; 3s collection retained.')

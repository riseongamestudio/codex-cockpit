"""Regression: collapsed tools omit bodies; expanding keeps original exact data."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import uuid

ROOT=Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('monitor_lazy_test',ROOT/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory() as temp:
 tid=str(uuid.uuid4());path=Path(temp)/('rollout-'+tid+'.jsonl')
 command=json.dumps({'cmd':'echo '+('payload '*10000)},ensure_ascii=False)
 output='tool output line\n'*10000
 rows=[{'type':'session_meta','payload':{'id':tid,'cwd':temp,'originator':'codex-tui'}},
       {'type':'response_item','payload':{'type':'function_call','name':'exec_command','call_id':'large-call','arguments':command}},
       {'type':'response_item','payload':{'type':'function_call_output','call_id':'large-call','output':output}},
       {'type':'response_item','payload':{'type':'message','role':'assistant','channel':'final','content':[{'type':'output_text','text':'Complete.'}]}}]
 stamp=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
 path.write_text(''.join(json.dumps({'timestamp':stamp,**row})+'\n' for row in rows),encoding='utf-8')
 session=m.Session(path,path.stat());session.read(path.stat())
 monitor=m.Monitor();monitor.start=lambda:None;monitor.files={path:session};monitor.lock_ids=set()
 detail=monitor.detail(tid,'2d',0,100)
 serialized=json.dumps(detail,ensure_ascii=False)
 assert 'payload '*1000 not in serialized and 'tool output line\n'*100 not in serialized
 assert 'Complete.' in serialized
 calls=[c for u in detail['timeline'] if u['kind']=='group' for c in u['calls']]
 assert calls and all(c['lazy'] for c in calls)
 assert all('text' not in e for e in detail['history_entries'] if e['kind'].startswith('tool_'))
 page=monitor.history_page(tid)
 assert all('text' not in e for e in page['entries'] if e['kind'].startswith('tool_'))
 full=monitor.full_call(tid,'large-call')['call']
 assert full['text']==command
 assert full['output']==m.normalize_tool_output(output)
 assert full.get('lazy') is not True
 assert full['done'] is True
 assert monitor.files[path].timeline[0]['text']==command,'stored source is not truncated'
 print(json.dumps({'detail_bytes':len(serialized.encode()),'original_tool_bytes':len(command.encode())+len(output.encode()),'expanded_command_bytes':len(full['text'].encode()),'expanded_output_bytes':len(full['output'].encode())}))
 monitor.stop()
m.NOTIFIER.close()
print('PASS collapsed detail/history tool bodies lazy; exact indexed expansion and user/assistant content retained.')

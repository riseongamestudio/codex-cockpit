"""Partial JSONL EOF waits for a writer without an endless initial loader."""
import importlib.util,json,sys,tempfile,time,uuid
from pathlib import Path
from unittest.mock import patch

app=Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(app))
spec=importlib.util.spec_from_file_location('partial_progress_fixture',app/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def row(value):return (json.dumps(value,ensure_ascii=False)+'\n').encode('utf-8')
with tempfile.TemporaryDirectory(prefix='cockdex-partial-record-') as directory:
    path=Path(directory)/('rollout-'+str(uuid.uuid4())+'.jsonl')
    head=row({'type':'session_meta','payload':{'id':path.stem[-36:],'originator':'Codex Desktop','source':'vscode','cwd':directory}})
    first=row({'type':'response_item','payload':{'type':'message','role':'user','content':[{'text':'existing complete message'}]}})
    tail=row({'type':'response_item','payload':{'type':'message','role':'assistant','content':[{'text':'nội dung mới'}]}})
    cut=tail.index('ộ'.encode('utf-8'))+1
    path.write_bytes(head+first+tail[:cut])
    session=m.Session(path,path.stat());session.read(path.stat())
    assert not session.caught_up and session.waiting_for_record_end
    before=session.offset;assert before==len(head+first)
    summary=session.summary(time.time(),set())
    assert summary['data_ready'] and summary['status']!='loading'
    assert summary['waiting_for_record_end']
    assert session.entries_seen==1
    with patch.object(Path,'open',side_effect=AssertionError('Unchanged partial EOF must not reread bytes')):
        session.read(path.stat())
    assert session.offset==before
    with path.open('ab') as stream:stream.write(tail[cut:])
    session.read(path.stat())
    assert session.caught_up and not session.waiting_for_record_end
    assert session.offset==path.stat().st_size and session.entries_seen==2
    assert [x['text'] for x in session.conversation_tail]==['existing complete message','nội dung mới']
    session.read(path.stat());assert session.entries_seen==2
    # A scan preempted by its deadline must still show initial loading.
    fresh=m.Session(path,path.stat());fresh.read(path.stat(),deadline=time.perf_counter()-1)
    assert not fresh.caught_up and not fresh.waiting_for_record_end
    assert fresh.summary(time.time(),set())['status']=='loading'
    # Truncation resets the partial fingerprint; no previous data can survive.
    path.write_bytes(head)
    session.read(path.stat());assert session.caught_up and session.entries_seen==0
print('PASS partial EOF: ready complete records, no stable reread, split UTF8 append once, initial deadline loading preserved and truncation reset')

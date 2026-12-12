"""Real Handler state merge and pet projection with fake external requests only."""
import copy
from email.message import Message
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(ROOT))
DESKTOP='00000000-0000-0000-0000-000000000081'
REQUEST={'key':'desktop-relay-fixture-key','thread_id':DESKTOP,'transport':'desktop-relay',
         'state':'pending','method':'item/tool/requestUserInput','params':{'questions':[{'id':'exact','question':'Fixture?'}]}}

class External:
    def __init__(self):
        self.requests=[copy.deepcopy(REQUEST)];self.calls=[]
        self.cli=SimpleNamespace(lock=threading.RLock(),pending={},threads={})
    def snapshot(self,**options):
        self.calls.append(options)
        return {'threads':[],'pending':copy.deepcopy(self.requests)}
    def relay_pending(self): return copy.deepcopy(self.requests)

class Core:
    def __init__(self): self.lock=threading.RLock();self.threads={};self.pending={};self.version=7;self.calls=[]
    def snapshot(self,**options):
        self.calls.append(options)
        return {'version':self.version,'threads':list(self.threads.values()),'pending':list(self.pending.values())}

class Session:
    id=DESKTOP
    title='Existing Desktop history'
    def summary(self,now,locks):
        return {'id':DESKTOP,'title':'Existing Desktop history','status':'idle','last_activity':now-20,'entries_seen':4}

with tempfile.TemporaryDirectory(prefix='cockpit-external-state-') as directory:
    folder=Path(directory)
    with patch.dict(os.environ,{'LOCALAPPDATA':str(folder/'local'),'APPDATA':str(folder/'roaming')}):
        spec=importlib.util.spec_from_file_location('external_state_test_server',ROOT/'server.py')
        m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    original_control,original_external=m.CONTROL,m.EXTERNAL
    try:
        raw_owner={'desktop':True,'title':'First message with a long path','cwd':'D:/fixture'}
        with patch.object(m,'_resume_rollout_metadata',return_value=raw_owner), patch.object(m,'desktop_catalog',return_value={DESKTOP:{'name':'Tool Codex'}}):
            assert m.request_owner_metadata(DESKTOP)['title']=='Tool Codex'
            assert raw_owner['title']=='First message with a long path','Notification lookup must not mutate cached rollout metadata'
        with patch.object(m,'_resume_rollout_metadata',return_value={'desktop':False,'title':'CLI fixture'}), patch.object(m,'desktop_catalog') as names:
            assert m.request_owner_metadata(DESKTOP)['title']=='CLI fixture' and not names.called
        from control import ControlAuth
        from pet_notifications import ActivityLedger
        m.CONTROL_AUTH=ControlAuth(folder/'auth',persistent=False)
        token,_csrf=m.CONTROL_AUTH.login(local=True)
        m.CONTROL=Core();m.EXTERNAL=External()
        session=Session()
        m.MONITOR=SimpleNamespace(lock=threading.RLock(),lock_ids=set(),files={'fixture-history':session})
        m.control_resume_candidate=lambda thread:{'eligible':False,'reason':'Existing Desktop'}
        def route(version=-1,authenticated=True,fetch_site=None,alerts=False):
            handler=object.__new__(m.Handler)
            handler.path='/api/control/alerts' if alerts else f'/api/control/state?thread_id={DESKTOP}&summary=0&version={version}'
            handler.headers=Message();handler.headers['Host']='127.0.0.1:19998'
            if authenticated: handler.headers['Cookie']='monitor_control='+token
            if fetch_site: handler.headers['Sec-Fetch-Site']=fetch_site
            handler.client_address=('127.0.0.1',1);handler.server=SimpleNamespace(server_port=19998)
            responses=[];handler.json=lambda *args,**kwargs:responses.append(args)
            handler.do_GET();assert len(responses)==1
            return responses[0]

        assert route(authenticated=False)[0]==401 and not m.EXTERNAL.calls,'Authentication precedes external state access'
        assert route(fetch_site='cross-site')[0]==403 and not m.EXTERNAL.calls
        assert route(authenticated=False,alerts=True)[0]==401
        assert route(fetch_site='cross-site',alerts=True)[0]==403 and not m.EXTERNAL.calls
        pending_approval={**REQUEST,'key':'approval-key','method':'item/commandExecution/requestApproval',
                          'params':{'command':'Private command'}}
        m.EXTERNAL.requests=[REQUEST,pending_approval,{**REQUEST,'key':'resolved','state':'sending'}]
        with patch.object(m,'desktop_catalog',return_value={DESKTOP:{'name':'Desktop fixture'}}):
            assert route(alerts=True)==(200,{'alerts':[
                {'id':REQUEST['key'],'thread_id':DESKTOP,'title':'Desktop fixture','kind':'question'},
                {'id':'approval-key','thread_id':DESKTOP,'title':'Desktop fixture','kind':'approval'}]})
        m.EXTERNAL.requests=[copy.deepcopy(REQUEST)]
        status,first=route();assert status==200
        assert first['threads']==[] and first['pending']==[REQUEST]
        assert m.EXTERNAL.calls[-1]=={'thread_id':DESKTOP,'summary':False}
        assert first['candidate']['eligible'] is False
        assert not m.CONTROL.threads and not m.EXTERNAL.cli.threads,'A Desktop question cannot create synthetic history ownership'
        first_version=first['version'];snapshot_calls=len(m.CONTROL.calls)
        status,same=route(first_version);assert status==200 and same['unchanged'] is True and same['version']==first_version
        assert len(m.CONTROL.calls)==snapshot_calls,'Unchanged composite state skips core snapshot serialization'
        m.EXTERNAL.requests=[]
        status,resolved=route(first_version);assert status==200
        assert not resolved.get('unchanged') and resolved['pending']==[] and resolved['threads']==[]
        assert resolved['version']!=first_version,'A last external request disappearing must invalidate the cached state'
        resolved_version=resolved['version']
        status,same_resolved=route(resolved_version)
        assert status==200 and same_resolved['unchanged'] and same_resolved['version']==resolved_version
        m.EXTERNAL.requests=[{**REQUEST,'key':'replacement-native-request'}]
        status,replaced=route(resolved_version)
        assert status==200 and replaced['version']!=resolved_version and replaced['pending'][0]['key']=='replacement-native-request'
        assert replaced['threads']==[] and not m.CONTROL.threads and not m.EXTERNAL.cli.threads
        m.CONTROL.version+=1
        status,core_changed=route(replaced['version'])
        assert status==200 and core_changed['version']!=replaced['version'],'Core changes also invalidate the combined version'

        class Ledger(ActivityLedger):
            def observe(self,threads,now=None):
                self.seen=copy.deepcopy(threads)
                return super().observe(threads,now)
        ledger=Ledger(folder/'pet-ledger');m.PET_NOTICES=ledger
        activity=m.pet_activity()
        row=next(row for row in ledger.seen if row['id']==DESKTOP)
        assert row['request_marker']=='replacement-native-request','A normal MONITOR Desktop session must carry its relay request marker'
        assert activity['pending'] and activity['pet_state']=='needs_attention'
        marker=next(row['marker'] for row in activity['activity'] if row['id']==DESKTOP)
        assert m.pet_activity()['activity'][0]['marker']==marker,'Unchanged polling must not invent a new activity event'
        assert not m.CONTROL.threads and not m.EXTERNAL.cli.threads and m.MONITOR.files=={'fixture-history':session}
        m.EXTERNAL.requests=[]
        resolved_activity=m.pet_activity()
        assert not resolved_activity['pending'] and resolved_activity['pet_state']=='idle'
        assert next(row for row in ledger.seen if row['id']==DESKTOP)['request_marker'] is None
        assert not resolved_activity['activity'],'Resolved Desktop attention disappears from the pet without a fabricated controller thread'
        retry=folder/'Temp/claude/1234/5678-abcd/scratchpad/codex'
        retry.mkdir(parents=True)
        (retry/'run-job.sh').write_text('until echo "Reply with the single word OK." | codex exec -s read-only -; do sleep 1; done\n')
        probe_id='00000000-0000-0000-0000-000000000082'
        real_id='00000000-0000-0000-0000-000000000083'
        probe={'id':probe_id,'status':'disconnected','title':m.HEALTH_PROBE_PROMPT,'cwd':str(retry)}
        similar={**probe,'id':real_id,'cwd':'D:/Workspace'}
        m.CONTROL.threads={probe_id:probe,real_id:similar}
        assert route()[1]['threads']==[similar], 'A registered retry probe stays hidden without suppressing an unrelated chat title'
        m.CONTROL.pending={'p':{**REQUEST,'thread_id':probe_id}}
        assert [row['id'] for row in route()[1]['threads']]==[probe_id,real_id], 'Keep the route to any pending user request'
    finally:
        original_external.close();original_control.close();m.NOTIFIER.close()

print('PASS external Handler: authenticated pending-only merge/removal/replacement, unchanged composite version, no synthetic ownership, normal Desktop pet attention marker and resolution')

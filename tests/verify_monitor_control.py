import concurrent.futures
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid

ROOT=Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0,str(ROOT))
from control import Controller, ControlAuth, ControlError

def until(check):
    deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        value=check()
        if value: return value
        time.sleep(.02)
    raise AssertionError('Timed out')

class Notifier:
    def __init__(self): self.shown=[]; self.removed=[]; self.error=''
    def show(self,*args): self.shown.append(args)
    def remove(self,key): self.removed.append(key)

def op(controller,**body):
    return controller.perform({'operation_id':str(uuid.uuid4()),**body})

with tempfile.TemporaryDirectory() as temp:
    notifier=Notifier()
    command=[sys.executable,'-u',str(Path(__file__).with_name('fake_monitor_app_server.py'))]
    controller=Controller(temp,ROOT,command=command,notifier=notifier)
    try:
        try: op(controller,action='unsupported',thread_id=str(uuid.uuid4()));raise AssertionError('Unknown action accepted')
        except ControlError: pass
        assert controller.connection is None, 'invalid action must not start a runtime'
        created=op(controller,action='create',cwd=temp,title='Control fixture')
        tid=created['thread_id']
        version_before=controller.version
        controller._event(controller.connection, {'method':'thread/tokenUsage/updated','params':{'threadId':tid,'total':1}})
        assert controller.version==version_before,'unrendered token events do not invalidate UI'
        for _ in range(1100):
            controller._event(controller.connection, {'method':'item/agentMessage/delta','params':{'threadId':tid,'itemId':'stream-test','delta':'x'}})
        assert next(m for m in controller.snapshot()['threads'][0]['messages'] if m['id']=='stream-test')['text']=='x'*1100
        def send(value):
            op(controller,action='send',thread_id=tid,text=value)
            return until(lambda: next(iter(controller.pending.values()),None))
        def respond(request,response):
            return op(controller,action='respond',thread_id=tid,request_key=request['key'],response=response)
        q=send('question')
        original_count=len(notifier.shown)
        controller._event(controller.connection, {'id':q['rpc_id'],'method':q['method'],'params':q['params']})
        assert len(controller.pending)==1 and len(notifier.shown)==original_count, 'dedupe repeated server callback'
        try: respond(q,{'answers':{'choice':{'answers':['A']}}}); raise AssertionError('Missing answer accepted')
        except ControlError as e: assert e.status==400
        respond(q,{'answers':{'choice':{'answers':['B']},'free':{'answers':['Ghi chú tiếng Việt']}}})
        until(lambda:not controller.pending)
        for value,response in [('command',{'decision':'accept'}),('file',{'decision':'decline'}),
                               ('permissions',{'permissions':{'network':{'enabled':True}},'scope':'turn'}),
                               ('form',{'action':'accept','content':{'name':'test','ok':False}}),('url',{'action':'accept'})]:
            q=send(value)
            if value=='permissions':
                try: respond(q,{'permissions':{'fileSystem':{'write':['C:\\outside']}}}); raise AssertionError('Escalation accepted')
                except ControlError: pass
            if value=='file': assert q['item']['changes'][0]['path']=='fixture.txt'
            if value=='file':
                saved_item=q.pop('item')
                try: respond(q,{'decision':'accept'});raise AssertionError('Blind file acceptance permitted')
                except ControlError as e: assert e.status==409
                q['item']=saved_item
            respond(q,response)
            until(lambda:not controller.pending)
            try: respond(q,response); raise AssertionError('Stale request accepted')
            except ControlError as e: assert e.status==409
        q=send('command')
        def race():
            try: return respond(q,{'decision':'decline'})
            except ControlError as e: return e.status
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:race(),range(2)))
        assert sum(isinstance(r,dict) for r in results)==1,results
        until(lambda:not controller.pending)
        q=send('question')
        op(controller,action='interrupt',thread_id=tid)
        until(lambda:not controller.pending)
        assert len(notifier.shown)==len(set(x[0] for x in notifier.shown))
        assert set(x[0] for x in notifier.shown)==set(notifier.removed)
        body={'operation_id':str(uuid.uuid4()),'action':'send','thread_id':tid,'text':'plain'}
        first=controller.perform(body); assert controller.perform(body)==first
        until(lambda:controller.threads[tid]['status']=='idle')
        assert sum(m['role']=='user' and m['text']=='plain' for m in controller.threads[tid]['messages'])==1
        try: controller.perform({**body,'text':'changed'}); raise AssertionError('ID collision accepted')
        except ControlError as e: assert e.status==409
        assert controller.snapshot(version=controller.version)['unchanged']
        assert 'messages' not in controller.snapshot(summary=True)['threads'][0]
        other=str(uuid.uuid4())
        controller.resume_guard=lambda _: {'eligible':False,'reason':'Still owned by another client'}
        try: op(controller,action='attach',thread_id=other);raise AssertionError('Active session taken over')
        except ControlError as e: assert e.status==409
        controller.resume_guard=lambda _: {'eligible':True,'cwd':temp,'title':'Resumed fixture'}
        assert op(controller,action='attach',thread_id=other)['thread_id']==other
        assert controller.threads[other]['status']=='idle'
        before=controller.version
        controller._event(object(), {'id':'old-request','method':'item/commandExecution/requestApproval','params':{'threadId':other}})
        assert controller.version==before and not controller.pending,'old connection cannot publish pending requests'
        controller.close()
        until(lambda:controller.threads[tid]['status']=='disconnected')
        assert not controller.pending
        # Real HTTP handlers with a fixture-owned runtime, no production action.
        spec=importlib.util.spec_from_file_location('monitor_server_test',ROOT/'server.py')
        server_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(server_module)
        server_module.CONTROL=controller
        server_module.CONTROL_AUTH=ControlAuth(Path(temp)/'auth')
        server_module.NOTIFIER=notifier
        http=ThreadingHTTPServer(('127.0.0.1',0),server_module.Handler)
        port=http.server_port
        remote=f'monitor.test.ts.net:{port}'
        server_module.REMOTE_PROXY_HOSTS={remote}
        threading.Thread(target=http.serve_forever,daemon=True).start()
        def call(path,body=None,host=None,origin=True,cookie='',csrf=''):
            host=host or f'127.0.0.1:{port}'
            headers={'Host':host}
            if body is not None: headers['Content-Type']='application/json'
            if origin: headers['Origin']='http://'+host
            if cookie: headers['Cookie']=cookie
            if csrf: headers['X-Monitor-CSRF']=csrf
            req=Request(f'http://127.0.0.1:{port}'+path, data=None if body is None else json.dumps(body).encode(),headers=headers)
            try:
                with urlopen(req,timeout=8) as response:
                    return response.status,json.load(response),response.headers
            except HTTPError as response: return response.code,json.load(response),response.headers
        try:
            assert call('/api/control/state')[0]==401
            assert call('/api/control/login',{},origin=False)[0]==403
            code,data,headers=call('/api/control/login',{})
            assert code==200
            cookie=headers['Set-Cookie'].split(';')[0];csrf=data['csrf']
            assert 'HttpOnly' in headers['Set-Cookie'] and 'SameSite=Strict' in headers['Set-Cookie']
            assert call('/api/control/action',{},cookie=cookie)[0]==401
            assert call('/api/control/pair',{},host=remote,cookie=cookie,csrf=csrf)[0]==403
            _,pair,_=call('/api/control/pair',{},cookie=cookie,csrf=csrf)
            assert call('/api/control/login',{'code':'wrong'},host=remote)[0]==401
            code,data,headers=call('/api/control/login',{'code':pair['code']},host=remote)
            assert code==200
            remote_cookie=headers['Set-Cookie'].split(';')[0]
            assert call('/api/control/state',host=remote,cookie=remote_cookie)[0]==200
            assert call('/api/control/login',{'code':pair['code']},host=remote)[0]==401
            assert call('/api/control/state',host='attacker.example',cookie=cookie)[0]==403
        finally:
            http.shutdown();http.server_close();server_module.MONITOR.stop()
            server_module.NOTIFIER=Notifier()
    finally:
        controller.close()
print('PASS: protocol questions/approvals/forms, scope limits, races, stale requests, disconnect, idempotency, pairing, Origin/CSRF and HTTP auth.')

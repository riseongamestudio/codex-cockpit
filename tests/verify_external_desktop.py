"""Desktop adapter fixtures only; no messages to a real chat or CLI runtime."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import uuid

ROOT=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(ROOT))
from external_desktop import DesktopAdapter,DesktopError,_endpoint

caller,target=str(uuid.uuid4()),str(uuid.uuid4())
pipe=r'\\.\pipe\cockpit-desktop-fixture'
catalog=[{'name':'send_message_to_thread','namespace':'codex_app','inputSchema':{'properties':{
 'threadId':{'type':'string'},'prompt':{'type':'string'},'hostId':{'type':'string','enum':['local']}}}}]
calls=[]
def rpc(endpoint,method,params,**options):
 calls.append((endpoint,method,copy.deepcopy(params),options))
 return {'tools':catalog} if method=='tools/list' else {'success':True,'contentItems':[]}
def rejected(action,code):
 try:action()
 except DesktopError as error:assert error.code==code;return error
 raise AssertionError('Expected rejection '+code)
with tempfile.TemporaryDirectory() as temporary:
 folder=Path(temporary)
 (folder/'codex-host.json').write_text(json.dumps({'schemaVersion':1,'pipePath':pipe,'threadId':caller,'pid':123,'publishedAt':1}))
 adapter=DesktopAdapter(folder,env={},rpc=rpc)
 capabilities=adapter.capabilities(target)
 assert capabilities['can_send'] and not capabilities['can_respond']
 op=str(uuid.uuid4());content='Tin nhắn nguyên văn. Không thêm cảnh báo hay tiền tố.'
 first=adapter.send(target,content,op);second=adapter.send(target,content,op)
 assert first==second and first['accepted']
 sends=[call for call in calls if call[1]=='tools/call'];assert len(sends)==1
 params=sends[0][2]
 assert params['arguments']=={'threadId':target,'hostId':'local','prompt':content}
 assert params['threadId']==caller and params['tool']=='send_message_to_thread'
 assert sends[0][3]['mutating'] is True
 rejected(lambda:adapter.send(target,'different text',op),'operation_conflict')
 rejected(lambda:adapter.respond(target,{'decision':'accept'}),'unsupported')
 assert len([call for call in calls if call[1]=='tools/call'])==1
 # An uncertain native write is never automatically repeated, including same-ID retry.
 attempts=[]
 def uncertain(endpoint,method,params,**options):
  if method=='tools/list':return {'tools':catalog}
  attempts.append(params);raise DesktopError('fixture timeout','delivery_unknown',True)
 unknown=DesktopAdapter(folder,env={},rpc=uncertain);unknown_op=str(uuid.uuid4())
 assert rejected(lambda:unknown.send(target,'unknown',unknown_op),'delivery_unknown').may_have_sent
 rejected(lambda:unknown.send(target,'unknown',unknown_op),'delivery_unknown');assert len(attempts)==1
 for bad_schema in [[],[{'name':'send_message_to_thread','namespace':'codex_app','inputSchema':None}],
                    [{'name':'send_message_to_thread','namespace':'codex_app','inputSchema':{'properties':{'threadId':{'type':'string'},'prompt':{'type':'string'}}}}]]:
  bad=DesktopAdapter(folder,env={},rpc=lambda *a,**kw:{'tools':bad_schema})
  assert not bad.capabilities(target)['can_send']
 foreign=copy.deepcopy(catalog);foreign[0]['inputSchema']['properties']['hostId']['const']='remote'
 assert not DesktopAdapter(folder,env={},rpc=lambda *a,**kw:{'tools':foreign}).capabilities(target)['available']
 # Multiple independently live desktop pipes are deliberately not guessed.
 other_pipe=r'\\.\pipe\cockpit-other-fixture'
 registry={'schemaVersion':1,'pipePath':pipe,'threadId':caller,'hosts':[{'pipePath':other_pipe,'threadId':caller}]}
 (folder/'codex-host.json').write_text(json.dumps(registry))
 assert DesktopAdapter(folder,env={},rpc=rpc).capabilities(target)['code']=='ambiguous_endpoint'
 def denied(endpoint,*args,**kw):raise DesktopError('denied','access_denied')
 assert DesktopAdapter(folder,env={},rpc=denied).capabilities(target)['code']=='access_denied'
 # Corrupt discovery does not create or repair registry/config/auth files.
 (folder/'codex-host.json').write_text('{invalid')
 env={'CODEX_APP_TOOLS_PIPE_PATH':pipe,'CODEX_THREAD_ID':caller}
 assert DesktopAdapter(folder,env=env,rpc=rpc).capabilities(target)['can_send']
 assert (folder/'codex-host.json').read_text()=='{invalid'
 assert _endpoint(r'\\remote-host\pipe\bad') is None
 assert _endpoint(pipe)==pipe and _endpoint(pipe+'\n') is None
print('PASS external Desktop: verified exact-host catalog, raw prompt, metadata-only discovery, no approval emulation, idempotent receipt, uncertain-send lock, ambiguity/access rejection; no live messages.')

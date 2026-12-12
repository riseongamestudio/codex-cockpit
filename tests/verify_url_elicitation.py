"""Generic URL consent protocol and native-open policy; no browser/auth opened."""
import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from desktop_relay import Relay,RelayError,validate_response
from external_urls import validate_external_url
from desktop import NativeFolderPicker
from notification_actions import choices
from control import ControlError

def rejected(action):
    try:action()
    except (ValueError,RelayError,RuntimeError,ControlError):return
    raise AssertionError('Expected URL/identity rejection')

valid=['https://example.com/connect?state=a%2Fb#done','http://192.168.1.112:8765/consent',
       'http://localhost:1234/dev','https://[::1]:443/','HTTPS://Example.COM:443/a?x=%26','https://bücher.example/']
unsafe=['javascript:alert(1)','data:text/html,no','file:///tmp/x','ftp://example.com/a',
        'https://user:pass@example.com/','https://@example.com/','https://example.com:0/',
        'https://example.com:65536/','https://example.com:bad/','https://example.com/a\nb',
        ' https://example.com/','https://example.com/a b','https://example.com\\evil','https:///missing','https://%65xample.com/']
for url in valid:assert validate_external_url(url)==url
for url in unsafe:rejected(lambda:validate_external_url(url))

params={'threadId':'thread-url','serverName':'fixture','mode':'url','url':valid[0],
        'elicitationId':'opaque-elicitation','message':'Open the non-sensitive fixture'}
for action in ('accept','decline','cancel'):
    writes=[];relay=Relay(writes.append)
    relay.observe({'id':7,'method':'mcpServer/elicitation/request','params':params})
    row=relay.snapshot()['pending'][0]
    assert row['turn_id'] is None and row['params']==params and row['supports_url_elicitation'] is True
    assert relay.snapshot()['supports_url_elicitation'] is True
    assert choices({**row,'transport':'desktop-relay'})==[],'URL consent must require full-URL review, not notification Accept'
    body={k:row[k] for k in ('epoch','thread_id','turn_id','request_id','request_instance')}|{'response':{'action':action}}
    for extra in ({'content':None},{'content':{}},{'_meta':{'persist':'always'}},{'url':valid[1]}):
        wrong=copy.deepcopy(body);wrong['response'].update(extra);rejected(lambda:relay.respond(wrong))
    wrong=copy.deepcopy(body);wrong['request_instance']='stale';rejected(lambda:relay.respond(wrong))
    relay.respond(body)
    assert json.loads(writes[-1])=={'jsonrpc':'2.0','id':7,'result':{'action':action}}
    assert relay.snapshot()['pending'][0]['state']=='sending','Consent submission is not external authentication/completion'
    rejected(lambda:relay.respond(body))
    relay.observe({'method':'serverRequest/resolved','params':{'requestId':7}})
    assert relay.snapshot()['pending']==[]

for url in unsafe:
    relay=Relay(lambda raw:None);request={'id':'unsafe','method':'mcpServer/elicitation/request','params':{**params,'url':url}}
    relay.observe(request);assert relay.snapshot()['pending']==[]
    rejected(lambda:validate_response(request,{'action':'accept'}))
for field in ('attestation','verificationId','challenge'):
    relay=Relay(lambda raw:None);relay.observe({'id':8,'method':'mcpServer/elicitation/request','params':{**params,field:'protected'}})
    assert relay.snapshot()['pending']==[]
for malformed in ({'mode':'manual-identity-check'},{'serverName':''},{'elicitationId':None}):
    relay=Relay(lambda raw:None);request={'id':'nongeneric','method':'mcpServer/elicitation/request','params':{**params,**malformed}}
    relay.observe(request);assert relay.snapshot()['pending']==[]
    rejected(lambda:validate_response(request,{'action':'accept'}))
relay=Relay(lambda raw:None);relay.observe({'id':9,'method':'attestation/generate','params':{}});assert relay.snapshot()['pending']==[]

# Extended form capability must actually select the offline schema validator,
# rather than only advertising support for nested/arbitrary native schemas.
for mode in ('openai/form','openaiForm'):
    schema={'type':'object','properties':{'details':{'$ref':'#/$defs/details'}},'required':['details'],
            '$defs':{'details':{'type':'object','properties':{'code':{'type':'string','pattern':'^yes$'}},'required':['code'],'additionalProperties':False}}}
    request={'method':'mcpServer/elicitation/request','params':{'mode':mode,'requestedSchema':schema}}
    assert validate_response(request,{'action':'accept','content':{'details':{'code':'yes'}}})['content']['details']['code']=='yes'
    rejected(lambda:validate_response(request,{'action':'accept','content':{'details':{'code':'no'}}}))
    assert relay.snapshot()['supports_extended_forms'] is True

picker=NativeFolderPicker('http://127.0.0.1:8765/')
picker._window=SimpleNamespace(get_current_url=lambda:'http://127.0.0.1:8765/')
with patch('desktop.os.startfile',create=True) as launch:
    assert picker.open_external_url(valid[0])=={'opened':True}
    launch.assert_called_once_with(valid[0])
    for url in unsafe:rejected(lambda:picker.open_external_url(url))
    assert launch.call_count==1
    picker._window=SimpleNamespace(get_current_url=lambda:'https://external.example/')
    rejected(lambda:picker.open_external_url(valid[0]))
    assert launch.call_count==1
print('PASS generic URL elicitation: exact action-only consent, native request/instance/race lifecycle, no fake completion, unsafe URL/attestation rejection, no notification Accept, trusted-origin external opener (OS mocked)')

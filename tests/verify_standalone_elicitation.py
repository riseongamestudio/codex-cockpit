"""2770 nullable MCP turn context, using exact native IDs and no live Desktop."""
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from desktop_relay import Relay,RelayError

def reject(action):
    try:action()
    except RelayError:return
    raise AssertionError('Expected identity/lifecycle rejection')

writes=[]
relay=Relay(writes.append)
schema={'type':'object','properties':{'answer':{'type':'boolean'}},'required':['answer']}

def observe(request_id,**extra):
    params={'threadId':'thread-standalone','serverName':'fixture-mcp','mode':'form','message':'Fixture only','requestedSchema':schema,**extra}
    relay.observe({'id':request_id,'method':'mcpServer/elicitation/request','params':params})

def item(request_id):
    return next(v for v in relay.snapshot()['pending'] if v['request_id']==request_id)

def body(entry,answer):
    return {k:entry[k] for k in ('epoch','thread_id','turn_id','request_id','request_instance')}|{'response':answer}

for request_id,extra in [('absent',{}),('null',{'turnId':None})]:
    observe(request_id,**extra)
    entry=item(request_id)
    assert entry['turn_id'] is None and entry['params']=={'threadId':'thread-standalone','serverName':'fixture-mcp','mode':'form','message':'Fixture only','requestedSchema':schema,**extra}
    response={'action':'accept','content':{'answer':True}}
    wrong=body(entry,response);wrong['turn_id']='invented-turn'
    reject(lambda:relay.respond(wrong))
    reject(lambda:relay.respond(body(entry,{'action':'accept','content':{'answer':'wrong-type'}})))
    relay.respond(body(entry,response))
    assert json.loads(writes[-1])=={'jsonrpc':'2.0','id':request_id,'result':response}
    reject(lambda:relay.respond(body(entry,response)))
    relay.observe({'method':'serverRequest/resolved','params':{'requestId':request_id}})
    assert not any(v['request_id']==request_id for v in relay.snapshot()['pending'])

observe('lifecycle')
old=copy.deepcopy(item('lifecycle'))
relay.observe({'method':'turn/completed','params':{'threadId':'thread-standalone','turn':{'id':'different-turn'}}})
assert item('lifecycle')['request_instance']==old['request_instance'],'Standalone MCP request incorrectly bound to unrelated turn completion'
relay.observe({'method':'serverRequest/resolved','params':{'requestId':'lifecycle'}})
reject(lambda:relay.respond(body(old,{'action':'cancel'})))
observe('lifecycle')
current=item('lifecycle')
assert current['request_instance']!=old['request_instance']
reject(lambda:relay.respond(body(old,{'action':'cancel'})))
relay.respond(body(current,{'action':'cancel'}))
assert json.loads(writes[-1])['result']=={'action':'cancel'}
relay.observe({'method':'thread/archived','params':{'threadId':'thread-standalone'}})
assert not relay.snapshot()['pending']

for turn in (None,'',False,7,{}):
    relay.observe({'id':'question','method':'item/tool/requestUserInput','params':{'threadId':'thread-standalone','turnId':turn,'questions':[{'id':'q'}]}})
    assert not relay.snapshot()['pending'],'Ordinary questions still require a nonempty turn id'
for turn in ('',False,7,{}):
    observe('invalid',turnId=turn)
    assert not relay.snapshot()['pending'],'Nullable correlation must not allow malformed turn IDs'
print('PASS standalone MCP elicitation: absent/null turn preserved, exact reply IDs/schema/instance, unrelated turn completion, resolution/cancel/archive, malformed turn and ordinary-question rejection')

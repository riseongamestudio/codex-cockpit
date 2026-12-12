"""Native async question protocol fixtures; no installed chat, message or model."""
import copy
import json
from pathlib import Path
import sys
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import ControlError
from desktop_async import reply_envelope, validate_native_question
from desktop_questions import desktop_question, question_replies
from desktop_relay import Relay, RelayError

THREAD, TURN = str(uuid.uuid4()), 'original-turn'
ITEM = {'id': 'call_native_async', 'type': 'AgentMessage', 'questions': [
    {'title': 'Allow the original requested work?', 'options': ['Yes', 'No']}]}
REQUEST = desktop_question(THREAD, TURN, ITEM)
QID = REQUEST['params']['questions'][0]['id']
RESPONSE = {'answers': {QID: {'answers': ['Yes']}}}
ENTRIES = [{'turnId': TURN, 'item': {**ITEM, 'type': 'agentMessage'}}]


def rejects(fn):
    try:
        fn()
    except (ControlError, RelayError):
        return
    raise AssertionError('Expected exact-identity rejection')


envelope = reply_envelope(REQUEST, RESPONSE)
assert question_replies(envelope) == [{'question': ITEM['questions'][0]['title'], 'answer': 'Yes'}]
validate_native_question(REQUEST, ENTRIES)
rejects(lambda: reply_envelope(REQUEST, {'answers': {'wrong-id': {'answers': ['Yes']}}}))
rejects(lambda: reply_envelope(REQUEST, {'answers': {}}))
rejects(lambda: validate_native_question(REQUEST, []))
rejects(lambda: validate_native_question(REQUEST, [{'turnId': 'wrong-turn', 'item': ENTRIES[0]['item']}]))
answered = ENTRIES + [{'turnId': 'later-turn', 'item': {'type': 'userMessage', 'content': [{'type': 'text', 'text': envelope}]}}]
rejects(lambda: validate_native_question(REQUEST, answered))

for state, expected in [('idle', 'turn/start'), ('active', 'turn/steer'), ('notLoaded', 'turn/start')]:
    writes = []
    relay = None
    def write(raw):
        frame = json.loads(raw)
        writes.append(frame)
        method = frame['method']
        if method == 'thread/items/list': result = {'data': copy.deepcopy(ENTRIES)}
        elif method == 'thread/read': result = {'thread': {'id': THREAD, 'status': {'type': state}}}
        elif method == 'thread/resume': result = {'thread': {'id': THREAD, 'status': {'type': 'idle'}}}
        elif method == 'turn/steer': result = {'turnId': TURN}
        elif method == 'turn/start': result = {'turn': {'id': 'next-native-turn'}}
        else: raise AssertionError(method)
        assert relay.observe({'id': frame['id'], 'result': result}) is False, 'Internal RPC result must never enter Desktop IDs'
    relay = Relay(write)
    result = relay.respond_question({'epoch': relay.epoch, 'request': REQUEST, 'response': RESPONSE})
    assert result['submitted'] and result['native_method'] == expected
    mutation = writes[-1]
    assert mutation['method'] == expected
    assert mutation['params']['input'][0]['text'] == envelope
    assert set(mutation['params']) == ({'threadId', 'input', 'expectedTurnId'} if state == 'active' else {'threadId', 'input'})
    if state == 'active': assert mutation['params']['expectedTurnId'] == TURN
    rejects(lambda: relay.respond_question({'epoch': relay.epoch, 'request': REQUEST, 'response': RESPONSE}))
    assert len(writes) == (4 if state == 'notLoaded' else 3), 'Duplicate remote tap never becomes a second user message'
    assert all('prompt' not in frame['params'] for frame in writes), 'No delegated send-message operation'
    # Expired correlation remains a tombstone, without retaining native history.
    for frame in writes:
        assert relay.observe({'id': frame['id'], 'result': {'late': True}}) is False
        assert 'value' not in relay.internal_calls[frame['id']]
    for _ in range(10): relay.call_owner('thread/read', {'threadId': THREAD, 'includeTurns': False})

print('PASS native async: exact question identity, original envelope, idle/start + active/steer, stale/double-answer guards, private RPC correlation')

# Native null options and a still-live question older than the first item page.
free_item = {**ITEM, 'questions': [{'title': 'Free text question', 'options': None}]}
free_request = desktop_question(THREAD, TURN, free_item)
assert free_request and free_request['params']['questions'][0]['options'] == []
validate_native_question(free_request, [{'turnId': TURN, 'item': {**free_item, 'type': 'agentMessage'}}])

writes=[]
relay=None
failed_once=[False]
def native_write(raw):
    frame=json.loads(raw);writes.append(frame);method=frame['method'];params=frame['params']
    if method=='thread/read': result={'thread':{'id':THREAD,'status':{'type':'idle'}}}
    elif method=='thread/items/list':
        result={'data':copy.deepcopy(ENTRIES) if params.get('turnId')==TURN else [],'nextCursor':None}
    elif method=='turn/start':
        if not failed_once[0]:
            failed_once[0]=True
            relay.observe({'id':frame['id'],'error':{'code':-32000,'message':'The native state changed; retry the exact question'}})
            return
        result={'turn':{'id':'confirmed'}}
    else:raise AssertionError(method)
    relay.observe({'id':frame['id'],'result':result})
relay=Relay(native_write)
command={'epoch':relay.epoch,'request':REQUEST,'response':RESPONSE}
rejects(lambda:relay.respond_question(command))
assert not relay.question_answers,'definite native rejection releases reservation'
assert relay.respond_question(command)['submitted']
assert any(frame['method']=='thread/items/list' and frame['params'].get('turnId')==TURN for frame in writes)

# Oversized private reply frames never leak into Desktop's stdout.
import threading
relay.internal_calls['cockdex-native-large']={'event':threading.Event()}
assert relay.suppress_internal_chunk(b'{"id":"cockdex-native-large","result":'+b'x'*1024,False)
assert relay.suppress_internal_chunk(b'x'*1024,False)
assert relay.suppress_internal_chunk(b'end}\n',False)
assert not relay.suppress_internal_chunk(b'{"id":"native-id","result":{}}\n',True)
print('PASS native edge cases: unloaded owner thread resume, nullable options, older question paging, confirmed-error retry, oversized private RPC suppression')

# Ordinary human text/images must be native input, never delegated carrier text.
import base64
image = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\nfixture').decode()
for state in ('idle', 'active', 'notLoaded'):
    writes = []
    def send_wire(raw):
        frame = json.loads(raw); writes.append(frame)
        method, params = frame['method'], frame['params']
        if method == 'thread/read': result = {'thread': {'id': THREAD, 'status': {'type': state}}}
        elif method == 'thread/resume': result = {'thread': {'id': THREAD, 'status': {'type': 'idle'}}}
        elif method == 'thread/turns/list': result = {'data': [{'id': TURN, 'status': 'inProgress'}]}
        elif method == 'turn/start': result = {'turn': {'id': 'human-turn'}}
        elif method == 'turn/steer': result = {'turnId': TURN}
        else: raise AssertionError(method)
        relay.observe({'id': frame['id'], 'result': result})
    relay = Relay(send_wire)
    operation = {'epoch': relay.epoch, 'thread_id': THREAD, 'operation_id': str(uuid.uuid4()),
                 'text': 'Exact human text', 'images': [image]}
    first = relay.send_message(operation)
    params = writes[-1]['params']
    assert params['input'] == [{'type': 'text', 'text': 'Exact human text', 'text_elements': []}, {'type': 'image', 'url': image}]
    assert params['clientUserMessageId'] == operation['operation_id']
    assert 'parentTurnId' not in params and 'turnTrigger' not in params and 'prompt' not in params
    assert writes[-1]['method'] == ('turn/steer' if state == 'active' else 'turn/start')
    before = len(writes)
    assert relay.send_message(operation) == first and len(writes) == before
    rejects(lambda: relay.send_message({**operation, 'text': 'changed'}))
    rejects(lambda: relay.send_message({**operation, 'operation_id': str(uuid.uuid4()), 'images': ['file:///private.png']}))
    assert len(writes) == before, 'Invalid image input must not reach the native owner'
print('PASS native human sends: idle/resume/active, exact image wire, no delegation, replay and validation')

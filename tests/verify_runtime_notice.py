"""Native 0.160 ErrorNotification projection without model calls."""
from pathlib import Path
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import Controller

with tempfile.TemporaryDirectory(prefix='cockpit-runtime-notice-') as folder:
    controller = Controller(folder, ROOT)
    connection = object()
    controller.connection = connection
    tid, turn = str(uuid.uuid4()), str(uuid.uuid4())
    thread = {'id': tid, 'cwd': folder, 'title': 'Fixture', 'status': 'running', 'turn_id': turn, 'messages': []}
    controller.threads[tid] = thread
    def event(method, **params):
        controller._event(connection, {'method': method, 'params': {'threadId': tid, 'turnId': turn, **params}})
    error = {'message': 'Reconnecting 1/2\nSelected model is at capacity. Try a different model.',
             'codexErrorInfo': 'serverOverloaded', 'additionalDetails': 'Native provider detail'}
    event('error', error=error, willRetry=True)
    assert thread['runtime_notice'] == {'kind': 'retry', 'message': error['message'],
        'codex_error_info': 'serverOverloaded', 'details': 'Native provider detail', 'attempt': 1, 'max_attempts': 2}
    assert not thread['messages'], 'Transient retry must not become a permanent error bubble'
    event('item/agentMessage/delta', itemId='answer', delta='Recovered')
    assert 'runtime_notice' not in thread
    event('error', error={'message': 'Capacity unavailable', 'codexErrorInfo': {'responseStreamConnectionFailed': {'httpStatusCode': 503}}}, willRetry=True, attempt=7, maxAttempts=99)
    assert 'attempt' not in thread['runtime_notice'], 'Unsupported event fields must not invent counters'
    event('item/started', item={'id': 'tool', 'type': 'commandExecution', 'command': 'fixture', 'status': 'inProgress'})
    assert 'runtime_notice' not in thread
    event('error', error=error, willRetry=False)
    assert thread['runtime_notice']['kind'] == 'error'
    assert sum(message['role'] == 'error' for message in thread['messages']) == 1
    event('error', error=error, willRetry=False)
    assert sum(message['role'] == 'error' for message in thread['messages']) == 1
    event('turn/started', turn={'id': 'new-turn'})
    assert 'runtime_notice' not in thread
    event('error', error={'message': 'stale'}, willRetry=True)
    assert 'runtime_notice' not in thread, 'Old turn retry cannot replace new activity'
    thread['turn_id'] = turn
    event('error', error={'message': 'Reconnecting 9/2 invalid'}, willRetry=True)
    assert 'attempt' not in thread['runtime_notice']
    event('thread/closed')
    assert 'runtime_notice' not in thread
print('PASS: actual retry/error projection, exact explicit retry counters only, progress clearing, stale-turn guard and no transient error bubbles')

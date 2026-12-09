"""Idle writer handoff: no reader deadlock, active/pending/new-send races, exact resume."""
from pathlib import Path
import sys
import tempfile
import threading
import time
import uuid
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import Controller, ControlError


def until(check):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.005)
    raise AssertionError('release did not complete')


with tempfile.TemporaryDirectory() as temp:
    c = Controller(temp, temp)
    assert c.command[1:3] == ['-c', 'thread_unload_delay_secs=0']
    tid = str(uuid.uuid4())
    c.threads[tid] = {'id': tid, 'title': 'Saved chat', 'cwd': temp, 'status': 'running',
                      'turn_id': 'old', 'messages': [{'id': 'saved', 'role': 'assistant', 'text': 'Retained'}]}
    calls = []
    reader = threading.current_thread()
    class Runtime:
        closed = False
        process = SimpleNamespace(poll=lambda: None)
        reject = False
        def rpc(self, method, params):
            calls.append((method, params))
            if method == 'thread/unsubscribe':
                assert threading.current_thread() is not reader, 'reader cannot wait for its own RPC response'
                if self.reject:
                    raise ControlError('unsubscribe rejected', 409)
                return {'status': 'unsubscribed'}
            if method == 'thread/loaded/list':
                return {'data': []}
            if method == 'thread/resume':
                assert params['threadId'] == tid
                return {'thread': {'id': tid, 'turns': []}}
            if method == 'turn/start':
                return {'turn': {'id': 'new'}}
            raise AssertionError(method)
    r = c.connection = Runtime()
    event = {'method': 'turn/completed', 'params': {'threadId': tid, 'turn': {'id': 'old'}}}
    c._event(r, event)
    until(lambda: tid in c._released)
    assert c.threads[tid]['status'] == 'idle' and c.threads[tid]['messages'][0]['text'] == 'Retained'
    c.perform({'operation_id': str(uuid.uuid4()), 'action': 'send', 'thread_id': tid, 'text': 'Next'})
    assert [x[0] for x in calls][-2:] == ['thread/resume', 'turn/start']
    assert tid not in c._released
    assert not any(method == 'thread/start' for method, _ in calls), 'resuming never recreates a deleted conversation'

    # Queue completion release behind an action, then a new send/activity wins.
    calls.clear()
    with c.actions:
        c.threads[tid].update(status='running', turn_id='old')
        c._event(r, event)
        c._activity_revisions[tid] += 1
        c.threads[tid].update(status='running', turn_id='new')
    time.sleep(.03)
    assert not calls, 'queued old completion cannot unsubscribe a new turn'
    c._event(r, event)
    assert c.threads[tid]['turn_id'] == 'new' and c.threads[tid]['status'] == 'running'

    # Pending requests, running state and retired transports fail closed.
    c._activity_revisions[tid] = 99
    c.threads[tid].update(status='idle', turn_id=None)
    c.pending['question'] = {'thread_id': tid}
    c._release_idle(r, tid, 99)
    assert not calls

    c.pending.clear()
    c.threads[tid].update(status='running', turn_id='new')
    c._release_idle(r, tid, 99)
    assert not calls
    c.threads[tid].update(status='idle', turn_id=None)
    c._release_idle(object(), tid, 99)
    assert not calls

    # Failed unsubscribe does not mark ownership released or lose history.
    r.reject = True
    t = threading.Thread(target=c._release_idle, args=(r, tid, 99))
    t.start();t.join(2)
    assert not t.is_alive() and tid not in c._released
    assert c.threads[tid]['status'] == 'idle' and c.threads[tid]['messages'][0]['text'] == 'Retained'

    # Native deletion must stop the exact-id resume before a model/write request.
    calls.clear();c._released.add(tid)
    c.resume_guard = lambda _: {'eligible': False, 'code': 'missing_rollout', 'reason': 'Deleted'}
    try:
        c.perform({'operation_id': str(uuid.uuid4()), 'action': 'send', 'thread_id': tid, 'text': 'Must not recreate'})
        raise AssertionError('deleted thread resumed')
    except ControlError as error:
        assert error.status == 409
    assert not calls

    # Owned resumption uses the private persistence/writer guard, independently
    # of the public guard that refuses external Desktop-origin conversations.
    c.idle_resume_guard = lambda _: {'eligible': True, 'cwd': temp, 'title': 'Saved chat'}
    c.resume_guard = lambda _: {'eligible': False, 'code': 'desktop', 'reason': 'External Desktop'}
    c.perform({'operation_id': str(uuid.uuid4()), 'action': 'send', 'thread_id': tid, 'text': 'Owned resume'})
    assert any(method == 'thread/resume' for method, _ in calls)

print('PASS controller idle handoff: scoped delay0, asynchronous unsubscribe, guarded races/pending/transport, retained history, same-id resume, deletion guard, truthful failure.')

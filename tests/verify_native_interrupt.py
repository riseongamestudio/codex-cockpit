"""Exact-turn interrupt fixture only; no running Desktop or agent is touched."""
import json
from pathlib import Path
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from desktop_relay import Relay, RelayAdapter, RelayError
from external_control import ExternalControl
from control import ControlError

THREAD, OTHER = str(uuid.uuid4()), str(uuid.uuid4())


def rejected(call, status=409):
    try:
        call()
    except (RelayError, ControlError) as error:
        assert error.status == status, (error.status, str(error))
    else:
        raise AssertionError('Expected rejection')


def fixture(status='active', turn_status='inProgress', race=False, uncertain=False):
    calls, stopped = [], []
    active = ['turn-original']
    relay = None

    def write(raw):
        frame = json.loads(raw)
        calls.append(frame)
        method = frame['method']
        if method == 'thread/read':
            result = {'thread': {'id': THREAD, 'status': {'type': status}}}
        elif method == 'thread/turns/list':
            result = {'data': [{'id': active[0], 'status': turn_status}]}
        elif method == 'turn/interrupt':
            if race:
                active[0] = 'turn-newer'
            assert frame['params'] == {'threadId': THREAD, 'turnId': 'turn-original'}
            if frame['params']['turnId'] == active[0]:
                stopped.append(active[0])
            if uncertain:
                raise RelayError('Synthetic response lost', 504)
            result = {}
        else:
            raise AssertionError('Unexpected native method: ' + method)
        relay.observe({'id': frame['id'], 'result': result})

    relay = Relay(write)
    return relay, calls, active, stopped


relay, calls, active, stopped = fixture()
body = {'epoch': relay.epoch, 'thread_id': THREAD, 'operation_id': str(uuid.uuid4())}
assert relay.snapshot()['native_interrupt'] is True
rejected(lambda: relay.interrupt({**body, 'epoch': 'wrong'}))
assert not calls
result = relay.interrupt(body)
assert result['turn_id'] == 'turn-original' and stopped == ['turn-original']
assert [call['method'] for call in calls] == ['thread/read', 'thread/turns/list', 'turn/interrupt']
assert relay.interrupt(body) == result and len(calls) == 3
rejected(lambda: relay.interrupt({**body, 'thread_id': OTHER}))

for status, turn_status in [('idle', 'inProgress'), ('notLoaded', 'inProgress'), ('active', 'completed')]:
    target, frames, _, _ = fixture(status, turn_status)
    rejected(lambda: target.interrupt({**body, 'epoch': target.epoch}))
    assert not any(frame['method'] in {'thread/resume', 'turn/interrupt'} for frame in frames)

target, frames, active, stopped = fixture(race=True)
target.interrupt({**body, 'epoch': target.epoch})
assert active == ['turn-newer'] and stopped == [], 'A newer turn is never stopped by the original exact-turn request'
target, frames, _, _ = fixture(uncertain=True)
command = {**body, 'epoch': target.epoch}
rejected(lambda: target.interrupt(command), 504)
count = len(frames)
rejected(lambda: target.interrupt(command), 504)
assert len(frames) == count, 'Uncertain operation must not dispatch again'

adapter = RelayAdapter('unused-fixture-registry')
adapter.features = lambda: {'alive': True, 'epoch': 'old', 'human_messages': True}
adapter._call = lambda *args: (_ for _ in ()).throw(AssertionError('Old helper must never receive interrupt'))
rejected(lambda: adapter.interrupt(THREAD, body['operation_id']))
adapter.features = lambda: {'alive': True, 'epoch': 'new', 'native_interrupt': True}
rejected(lambda: adapter.interrupt(THREAD, body['operation_id'], epoch='old'))


class Native:
    supported = False
    epoch = 'fixture-owner'
    writes = []
    def features(self):
        return {'alive': True, 'human_messages': True, 'native_interrupt': self.supported, 'epoch': self.epoch}
    def pending(self):
        return {'alive': True, 'pending': []}
    def interrupt(self, thread_id, operation_id, epoch=None):
        assert epoch == self.epoch
        self.writes.append((thread_id, operation_id))
        return {'accepted': True, 'turn_id': 'fixture-turn'}


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    native = Native()
    gateway = ExternalControl(root, root, 'unused.exe', lambda _: {'desktop': True}, relay=native)
    command = {'thread_id': THREAD, 'operation_id': str(uuid.uuid4()), 'action': 'interrupt', 'transport': 'desktop-native'}
    assert gateway.capabilities(THREAD).get('can_interrupt') is False
    rejected(lambda: gateway.perform(command))
    assert not gateway.operations and not (root / 'operations.json').exists(), 'Unsupported old019 must reject before persistence'
    native.supported = True
    gateway.cache.clear()
    assert gateway.capabilities(THREAD)['can_interrupt'] is True
    result = gateway.perform(command)
    assert gateway.perform(command) == result and len(native.writes) == 1
    gateway.close()

print('PASS native interrupt: exact active turn, no resume, race/new-turn isolation, epoch, dedup/tombstone, old-helper pre-ledger rejection')

"""Native optional review response: exact payloads, no policies/real approvals."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import ControlError, Controller, validate_permission_response
from desktop_relay import Relay, RelayError, validate_response
from external_control import ExternalControl

THREAD = str(uuid.uuid4())
requested = {'network': {'enabled': True}, 'fileSystem': {'entries': [
    {'access': 'read', 'path': {'type': 'path', 'path': 'C:/fixture/read-only.txt'}}], 'globScanMaxDepth': 1}}
params = {'threadId': THREAD, 'turnId': 'fixture-turn', 'permissions': requested}
native = {'method': 'item/permissions/requestApproval', 'params': params}


def reject(callback, status=400):
    try:
        callback()
    except (ControlError, RelayError) as error:
        assert error.status == status, error.status
        return
    raise AssertionError('Invalid response was accepted')


valid = [{'permissions': {}}, {'permissions': copy.deepcopy(requested)}]
for review in (True, False, None):
    for scope in (None, 'turn', 'session'):
        answer = {'permissions': {'network': copy.deepcopy(requested['network'])}, 'strictAutoReview': review}
        if scope is not None:
            answer['scope'] = scope
        valid.append(answer)
for answer in valid:
    before = copy.deepcopy(answer)
    actual = validate_permission_response(params, answer)
    assert actual == before == answer
    assert validate_response(native, answer) == answer
    if 'strictAutoReview' not in answer:
        assert 'strictAutoReview' not in actual
    if 'scope' not in answer:
        assert 'scope' not in actual, 'Native default turn is left to the engine, not injected'
    actual['permissions'].clear()
    assert answer == before, 'Returned response does not alias the answer'

invalid = [None, {}, {'permissions': None}, {'permissions': {}, 'unexpected': True}]
invalid += [{'permissions': {}, 'strictAutoReview': value} for value in (0, 1, 'true', [], {})]
invalid += [{'permissions': {}, 'scope': value} for value in (None, True, 1, 'always', [])]
invalid += [{'permissions': {'network': value}} for value in (True, {'enabled': 1}, {'enabled': False}, {'enabled': True, 'extra': True})]
wrong_depth = copy.deepcopy(requested)
wrong_depth['fileSystem']['globScanMaxDepth'] = True
invalid += [{'permissions': wrong_depth}, {'permissions': {'fileSystem': {'entries': []}}}, {'permissions': {'other': {}}}]
for answer in invalid:
    reject(lambda: validate_permission_response(params, answer))
    reject(lambda: validate_response(native, answer))
validate_permission_response({'permissions': {'network': None}}, {'permissions': {'network': None}, 'strictAutoReview': None})

# Controller forwards exactly the native optional fields and requested profiles.
for index, answer in enumerate(valid):
    sent = []
    connection = SimpleNamespace(closed=False, process=SimpleNamespace(poll=lambda: None), send=sent.append)
    controller = Controller.__new__(Controller)
    controller.lock, controller.version, controller.connection = threading.RLock(), 0, connection
    controller.pending = {'fixture': {'key': 'fixture', 'state': 'pending', 'thread_id': THREAD,
                           'connection': connection, 'method': native['method'], 'rpc_id': index, 'params': params}}
    controller.respond({'request_key': 'fixture', 'thread_id': THREAD, 'response': answer})
    assert sent == [{'jsonrpc': '2.0', 'id': index, 'result': answer}]
    assert controller.pending['fixture']['state'] == 'sending'

# Actual Relay transport writes the exact result, and advertises only the new
# implementation's capability. No frozen/loaded helper is replaced by this test.
writes = []
relay = Relay(writes.append)
for index, answer in enumerate(valid):
    relay.observe({'id': index, 'method': native['method'], 'params': params})
    pending = next(row for row in relay.snapshot()['pending'] if row['request_id'] == index)
    assert pending['supports_strict_auto_review'] is True
    body = {key: pending[key] for key in ('epoch', 'request_id', 'request_instance', 'thread_id', 'turn_id')}
    relay.respond({**body, 'response': answer})
    assert json.loads(writes[-1])['result'] == answer
assert relay.snapshot()['supports_strict_auto_review'] is True


class FixtureRelay:
    def __init__(self):
        self.supported, self.calls = False, []
        self.row = {'epoch': 'fixture-engine', 'request_id': 7, 'request_instance': 'fixture-instance',
                    'thread_id': THREAD, 'turn_id': 'fixture-turn', 'method': native['method'], 'params': params, 'state': 'pending'}

    def pending(self):
        return {'alive': True, 'supports_strict_auto_review': self.supported, 'pending': [copy.deepcopy(self.row)]}

    def features(self):
        return {'alive': True}

    def respond(self, body):
        self.calls.append(copy.deepcopy(body))
        return {'submitted': True}


with tempfile.TemporaryDirectory() as directory:
    fixture = FixtureRelay()
    desktop = SimpleNamespace(capabilities=lambda _: {'transport': 'desktop', 'can_send': True}, send=lambda *args: (_ for _ in ()).throw(AssertionError('No delegated input')))
    cli = SimpleNamespace(capabilities=lambda _: {'transport': 'cli-queue', 'send_text': True}, perform=lambda *args: (_ for _ in ()).throw(AssertionError('No CLI fallback')))
    gateway = ExternalControl(directory, directory, 'unused.exe', lambda _: {'desktop': True}, desktop=desktop, cli=cli, relay=fixture)
    gateway.refresh_relay(force=True)
    pending = gateway.relay_pending()[0]
    assert pending['supports_strict_auto_review'] is False
    command = {'operation_id': str(uuid.uuid4()), 'action': 'respond', 'transport': 'desktop-relay', 'thread_id': THREAD,
               'request_key': pending['key'], 'response': {'permissions': {}, 'strictAutoReview': True}}
    reject(lambda: gateway.perform(command), 409)
    assert not fixture.calls and command['operation_id'] not in gateway.operations
    fixture.supported = True
    gateway.refresh_relay(force=True)
    assert gateway.relay_pending()[0]['supports_strict_auto_review'] is True
    gateway.perform(command)
    assert fixture.calls[0]['response'] == command['response']
    bad = {**command, 'operation_id': str(uuid.uuid4()), 'response': {'permissions': {}, 'strictAutoReview': 1}}
    reject(lambda: gateway.perform(bad))
    assert len(fixture.calls) == 1 and bad['operation_id'] not in gateway.operations

print('PASS native strictAutoReview: optional true/false/null and native-default scope preserved, exact typed profiles, Controller/Relay payloads, capability and old-helper gateway guard')

"""Notification choices route to exact live requests; no native UI or push."""
import copy
from email.message import Message
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
from types import SimpleNamespace
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import ControlError
from notification_actions import choices, public_choices, response
from notification_control import NotificationControl
from notifications import WindowsNotifier

THREAD = str(uuid.uuid4())
REQUEST = {'key': 'exact-question', 'thread_id': THREAD, 'state': 'pending', 'transport': 'desktop-async-relay',
           'method': 'item/tool/requestUserInput', 'params': {'questions': [
               {'id': 'exact-native-id', 'question': 'Choose original answer?', 'options': [{'label': 'A'}, {'label': 'B'}]}]}}
assert [item['id'] for item in public_choices(REQUEST)] == ['option-0', 'option-1', 'reply']
assert all('response' not in item for item in public_choices(REQUEST))
assert response(REQUEST, 'option-1') == {'answers': {'exact-native-id': {'answers': ['B']}}}
assert response(REQUEST, 'reply', 'Typed answer') == {'answers': {'exact-native-id': {'answers': ['Typed answer']}}}
assert not public_choices({**REQUEST, 'transport': 'desktop-question'})
assert not public_choices({**REQUEST, 'params': {'questions': REQUEST['params']['questions'] * 2}})
assert not public_choices({**REQUEST, 'state': 'sending'})
assert not public_choices({**REQUEST, 'params': {'questions': [{**REQUEST['params']['questions'][0], 'isSecret': True}]}})


def rejected(fn, status=None):
    try: fn()
    except ControlError as error:
        if status is not None: assert error.status == status
        return
    raise AssertionError('Expected rejection')


rejected(lambda: response(REQUEST, 'option-9'), 409)
rejected(lambda: response(REQUEST, 'reply', ''))
rejected(lambda: response(REQUEST, 'option-0', 'not an offered answer'))
for supplied in ({}, {'isOther': False}):
    native_question = {**REQUEST['params']['questions'][0], **supplied}
    native_closed = {**REQUEST, 'transport': 'desktop-relay', 'params': {'questions': [native_question]}}
    assert [item['id'] for item in public_choices(native_closed)] == ['option-0', 'option-1', 'skip']
    assert response(native_closed, 'option-1') == {'answers': {'exact-native-id': {'answers': ['B']}}}
    rejected(lambda: response(native_closed, 'reply', 'Not an offered option'), 409)
    native_open = {**native_closed, 'params': {'questions': [{**native_question, 'isOther': True}]}}
    assert [item['id'] for item in public_choices(native_open)] == ['option-0', 'option-1', 'reply']
    assert response(native_open, 'reply', 'Original free-text answer') == {'answers': {'exact-native-id': {'answers': ['Original free-text answer']}}}
    direct_text = {**native_closed, 'params': {'questions': [{**native_question, 'options': None}]}}
    assert public_choices(direct_text)[0]['id'] == 'reply'
for transport in ('desktop-async-relay', 'cockdex-human-input'):
    assert 'reply' in {item['id'] for item in public_choices({**REQUEST, 'transport': transport})}
permissions = {**REQUEST, 'method': 'item/permissions/requestApproval', 'transport': 'desktop-relay',
               'params': {'permissions': {'network': {'enabled': True}, 'fileSystem': None}}}
assert response(permissions, 'session') == {'permissions': {'network': {'enabled': True}}, 'scope': 'session'}
hook = {**permissions, 'transport': 'desktop-permission-hook'}
assert response(hook, 'allow') == {'decision': 'accept'}
rejected(lambda: response(hook, 'session'), 409)
download = {**REQUEST, 'transport': 'desktop-relay', 'method': 'mcpServer/elicitation/request', 'params': {
    'mode': 'form', 'requestedSchema': {'type': 'object', 'properties': {}},
    '_meta': {'codex_approval_kind': 'mcp_tool_call', 'persist': ['session', 'always']}}}
assert response(download, 'always') == {'action': 'accept', 'content': {}, '_meta': {'persist': 'always'}}
assert [item['id'] for item in choices({**download, 'supports_persistence': False})] == ['allow', 'deny']
command_cancel = {**REQUEST, 'transport': 'desktop-relay', 'method': 'item/commandExecution/requestApproval',
                  'params': {'availableDecisions': ['cancel']}}
assert public_choices(command_cancel) == [{'id': 'cancel', 'label': 'Hủy lượt'}]
assert response(command_cancel, 'cancel') == {'decision': 'cancel'}
rejected(lambda: response(command_cancel, 'allow'), 409)
assert not public_choices({**command_cancel, 'params': {'availableDecisions': []}})


class Core:
    def __init__(self): self.lock = threading.RLock();self.pending = {};self.calls = []
    def perform(self, body):
        self.calls.append(body);self.pending.pop(body['request_key'], None);return {'submitted': True}


class External:
    def __init__(self): self.cli = Core();self.pending = [copy.deepcopy(REQUEST)];self.calls = []
    def relay_pending(self): return copy.deepcopy(self.pending)
    def perform(self, body):
        self.calls.append(body)
        # Receipt deliberately does not resolve the original native request.
        self.pending[0]['state'] = 'sending'
        return {'submitted': True}


core, external = Core(), External()
hook_source = SimpleNamespace(pending=lambda: [])
notifier = WindowsNotifier.__new__(WindowsNotifier)
notifier.action_lock, notifier.actions = threading.Lock(), {}
notifier.seen, notifier.jobs, notifier.push = set(), queue.Queue(), None
notifier.preferences = lambda: {'questions': True, 'completions': True}
gateway = NotificationControl(core, external, hook_source, hook_source, notifier)
command = {'thread_id': THREAD, 'request_key': REQUEST['key'], 'choice': 'option-1', 'operation_id': str(uuid.uuid4())}
rejected(lambda: gateway.respond(command), 403)
rejected(lambda: gateway.respond({**command, 'thread_id': str(uuid.uuid4())}, paired=True), 409)
receipt = gateway.respond(command, paired=True)
assert receipt['accepted'] and receipt['pending'] and receipt['state'] == 'sending'
assert external.calls[0]['response'] == {'answers': {'exact-native-id': {'answers': ['B']}}}
assert external.calls[0]['transport'] == 'desktop-async-relay' and not core.calls
rejected(lambda: gateway.respond(command, paired=True), 409)
assert len(external.calls) == 1, 'Double tap while sending never creates another native response'
external.pending.clear();assert gateway.status(THREAD, REQUEST['key']) == {'pending': False, 'state': 'resolved'}

# Windows protocol actions require an unguessable token emitted for that toast.
external.pending = [copy.deepcopy(REQUEST)]
notifier.show(REQUEST['key'], THREAD, 'Fixture', REQUEST)
toast = notifier.jobs.get_nowait()
assert len(toast['actions']) == 3
from urllib.parse import urlsplit, parse_qs
token = parse_qs(urlsplit(toast['actions'][0]['url']).query)['token'][0]
rejected(lambda: gateway.respond({'token': token}, paired=True), 403)
rejected(lambda: gateway.respond({'token': 'x' * 43}, local=True), 409)
assert gateway.respond({'token': token}, local=True)['accepted']
notifier.remove(REQUEST['key']);rejected(lambda: notifier.notification_action(token), 409)

# Handler integration proves auth/CSRF precede any response and status is private.
with tempfile.TemporaryDirectory() as profile, patch.dict(os.environ, {'LOCALAPPDATA': profile}):
    spec = importlib.util.spec_from_file_location('notification_handler_fixture', ROOT / 'app/server.py')
    server = importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    server.NOTIFICATION_CONTROL = gateway
    ticket = server.CONTROL_AUTH.request_pair('a' * 64, 'Fixture phone')
    server.CONTROL_AUTH.approve_pair(ticket['request_id'], 'approve')
    cookie, csrf = server.CONTROL_AUTH.claim_pair(ticket['request_id'], 'a' * 64)
    server.REMOTE_PROXY_HOSTS.add('fixture.example')

    def http(method, body=None, *, authenticated=True, proof=True, path=None):
        handler = object.__new__(server.Handler)
        handler.path = path or '/api/control/notification/respond'
        handler.headers = Message();handler.headers['Host'] = 'fixture.example';handler.headers['Origin'] = 'https://fixture.example'
        handler.headers['X-Forwarded-Proto'] = 'https';handler.headers['Content-Type'] = 'application/json'
        if authenticated: handler.headers['Cookie'] = 'monitor_control=' + cookie
        if proof: handler.headers['X-Monitor-CSRF'] = csrf
        handler.client_address = ('127.0.0.1', 1);handler.server = SimpleNamespace(server_port=8765)
        raw = json.dumps(body or {}).encode();handler.rfile = io.BytesIO(raw);handler.headers['Content-Length'] = str(len(raw))
        handler.connection = SimpleNamespace(settimeout=lambda _: None)
        result = [];handler.json = lambda status, value, **kw: result.append((status, value))
        getattr(handler, 'do_' + method)();return result[0]

    status_path = '/api/control/notification/status?thread_id=' + THREAD + '&request_key=exact-question'
    assert http('GET', path=status_path, authenticated=False)[0] == 401
    assert http('POST', command, proof=False)[0] == 401
    external.pending = [copy.deepcopy(REQUEST)]
    assert http('GET', path=status_path) == (200, {'pending': True, 'state': 'pending'})
    status, result = http('POST', {**command, 'operation_id': str(uuid.uuid4())})
    assert status == 200 and result['accepted'] and result['pending']
    external.pending.clear();assert http('GET', path=status_path) == (200, {'pending': False, 'state': 'resolved'})
    assert http('GET', path=status_path + '&thread_id=' + THREAD)[0] == 400

print('PASS notification actions: exact choices, freeform reply, scope fidelity, private status, CSRF/pairing, uncertain receipt, no double submission, unforgeable Windows action tokens')

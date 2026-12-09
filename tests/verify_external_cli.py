"""Isolated native CLI adapter fixtures. Never contact an installed Codex daemon."""
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
import external_cli as cli
from control import ControlError

THREAD = str(uuid.uuid4())
OTHER = str(uuid.uuid4())


class FakeProcess:
    def poll(self):
        return None


class FakeConnection:
    def __init__(self, executable, callback, cwd):
        self.callback = callback
        self.closed = False
        self.process = FakeProcess()
        self.calls = []
        self.sent = []
        self.loaded = True
        self.wrong_id = False
        self.swap_owner = None

    def rpc(self, method, params):
        self.calls.append((method, params))
        if method == 'initialize':
            return {'userAgent': 'codex/0.160.0'}
        if method == 'thread/read':
            return {'thread': {'id': params['threadId'], 'name': 'Existing CLI', 'cwd': str(ROOT),
                               'status': {'type': 'idle' if self.loaded else 'notLoaded'}}}
        if method == 'thread/resume':
            assert set(params) == {'threadId', 'excludeTurns'}, 'Never change live thread configuration'
            assert self.loaded, 'Never cold-resume an initially unloaded thread'
            self.callback(self, self.request())  # Actual protocol replays before the RPC response.
            if self.swap_owner:
                self.swap_owner()
            return {'thread': {'id': OTHER if self.wrong_id else params['threadId'], 'turns': []}}
        if method == 'turn/start':
            return {'turn': {'id': 'turn-one'}}
        raise AssertionError(method)

    def send(self, message):
        self.sent.append(message)

    def request(self, request_id=7, thread_id=THREAD):
        return {'jsonrpc': '2.0', 'id': request_id, 'method': 'item/tool/requestUserInput',
                'params': {'threadId': thread_id, 'turnId': 'turn-one', 'itemId': 'question',
                           'questions': [{'id': 'choice', 'question': 'Direction?'}]}}

    def close(self):
        self.closed = True
        self.callback(self, {'method': '_disconnected', 'params': {}})


def operation(action, **values):
    return {'operation_id': str(uuid.uuid4()), 'action': action, **values}


def denied(call):
    try:
        call()
    except ControlError:
        return
    raise AssertionError('Expected refusal')


with tempfile.TemporaryDirectory() as temporary:
    instances = []
    queued = []
    def factory(*args):
        instance = FakeConnection(*args)
        instances.append(instance)
        return instance
    def queue_sender(executable, thread_id, message):
        queued.append((thread_id, message))
        return {'accepted': True, 'transport': 'cli-queue', 'questions': False, 'approvals': False}
    controller = cli.ExternalCliController(Path(temporary) / 'first', ROOT, sys.executable,
                                           transport_factory=factory, queue_sender=queue_sender)
    assert not instances and not controller.snapshot()['connected'], 'Construction/snapshot cannot connect/join'
    capabilities = controller.capabilities(THREAD)
    connection = instances[0]
    assert capabilities['questions'] and not any(method == 'thread/resume' for method, _ in connection.calls)
    attach = operation('attach', thread_id=THREAD)
    controller.perform(attach)
    assert len(controller.pending) == 1, 'Pending replay before response must be retained'
    key = next(iter(controller.pending))
    connection.callback(connection, connection.request())
    assert len(controller.pending) == 1 and next(iter(controller.pending)) == key, 'Duplicate replay keeps one opaque key'
    initial_writes = len(connection.sent)
    connection.callback(connection, connection.request(8, OTHER))
    assert len(connection.sent) == initial_writes, 'Do not deny another shared client request'
    denied(lambda: controller.perform(operation('respond', thread_id=OTHER, request_key=key,
                         response={'answers': {'choice': {'answers': ['A']}}})))
    response = operation('respond', thread_id=THREAD, request_key=key,
                         response={'answers': {'choice': {'answers': ['A']}}})
    controller.perform(response)
    assert connection.sent[-1] == {'jsonrpc': '2.0', 'id': 7,
                                  'result': {'answers': {'choice': {'answers': ['A']}}}}
    count = len(connection.sent)
    controller.perform(response)
    assert len(connection.sent) == count, 'Operation replay must not write a second answer'
    denied(lambda: controller.perform({**response, 'operation_id': str(uuid.uuid4())}))
    connection.callback(connection, {'method': 'serverRequest/resolved',
                                    'params': {'threadId': THREAD, 'requestId': 7}})
    assert not controller.pending
    send = operation('send', thread_id=THREAD, text='Exact intended text')
    controller.perform(send)
    assert connection.calls[-1][0] == 'turn/start' and connection.calls[-1][1]['input'][0]['text'] == send['text']
    before = len(connection.calls)
    controller.perform(send)
    assert len(connection.calls) == before, 'Duplicate send operation is not resent'
    controller.perform(operation('queue', thread_id=THREAD, text='Explicit standalone text'))
    assert queued == [(THREAD, 'Explicit standalone text')]

    file_request = {'id': 'file-request', 'method': 'item/fileChange/requestApproval',
                    'params': {'threadId': THREAD, 'turnId': 'turn-one', 'itemId': 'change-one'}}
    connection.callback(connection, file_request)
    file_key = next(key for key, request in controller.pending.items() if request['rpc_id'] == 'file-request')
    denied(lambda: controller.perform(operation('respond', thread_id=THREAD, request_key=file_key,
                                                response={'decision': 'accept'})))
    controller._hydrate(controller.threads[THREAD], {'turns': [{'items': [{'id': 'change-one', 'type': 'fileChange',
                         'changes': [{'path': 'fixture.txt', 'kind': {'type': 'update'}, 'diff': '+fixture'}]}]}]})
    controller.perform(operation('respond', thread_id=THREAD, request_key=file_key, response={'decision': 'accept'}))
    assert connection.sent[-1] == {'jsonrpc': '2.0', 'id': 'file-request', 'result': {'decision': 'accept'}}
    connection.callback(connection, {'method': 'serverRequest/resolved',
                                    'params': {'threadId': THREAD, 'requestId': 'file-request'}})

    # Connection replacement invalidates old request keys; no rebind by same request ID.
    connection.callback(connection, connection.request(19))
    stale_key = next(iter(controller.pending))
    connection.close()
    denied(lambda: controller.perform(operation('respond', thread_id=THREAD, request_key=stale_key,
                         response={'answers': {'choice': {'answers': ['A']}}})))
    controller.perform(operation('attach', thread_id=THREAD))
    replacement = instances[-1]
    count = len(controller.pending)
    connection.callback(connection, connection.request(19))
    assert len(controller.pending) == count, 'Old transport event cannot recreate pending prompts'
    controller.close()

    # Initially unloaded and malformed/owner-changed resume responses all fail closed.
    for mode in ('unloaded', 'wrong-id', 'owner-changed'):
        holder = {}
        def configure(executable, callback, cwd):
            conn = FakeConnection(executable, callback, cwd)
            if mode == 'unloaded':
                conn.loaded = False
            if mode == 'wrong-id':
                conn.wrong_id = True
            if mode == 'owner-changed':
                conn.swap_owner = lambda: setattr(holder['controller'], 'connection', FakeConnection(executable, callback, cwd))
            holder['connection'] = conn
            return conn
        current = cli.ExternalCliController(Path(temporary) / mode, ROOT, sys.executable, transport_factory=configure)
        holder['controller'] = current
        denied(lambda: current.perform(operation('attach', thread_id=THREAD)))
        if mode == 'unloaded':
            assert not any(method == 'thread/resume' for method, _ in holder['connection'].calls)
        assert not current.pending and THREAD not in current._joined
        current.close()

    # Queue invocation is argv-only, UUID-only, never --resume, and UTF-16 bounded.
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, 'Queued message q-one for thread ' + THREAD + '.\n', '')
    result = cli.queue_text(sys.executable, THREAD, 'quotes " $() ; literal', runner=run)
    assert result['queue_id'] == 'q-one' and not result['approvals']
    assert calls[0][0] == [sys.executable, 'queue', '--thread', THREAD, '--message', 'quotes " $() ; literal']
    assert 'shell' not in calls[0][1] and '--resume' not in calls[0][0]
    denied(lambda: cli.queue_text(sys.executable, 'not-a-uuid', 'hello', runner=run))
    denied(lambda: cli.queue_text(sys.executable, THREAD, '\U0001f600' * 8001, runner=run))
    denied(lambda: cli.queue_text(sys.executable, THREAD, 'nul\0text', runner=run))
    assert len(calls) == 1

print('PASS external CLI: loaded-only initial join; pending replay/native typed reply; duplicates/stale owner guards; explicit queue argv/limits; no real Codex sends or daemon starts.')

# Exercise actual pipe I/O, WebSocket upgrade, masking, fragmentation and ping,
# using a tiny local fixture process rather than Codex or a user conversation.
WIRE_FIXTURE = r'''
import sys,json,struct,hashlib,base64
inp=sys.stdin.buffer;out=sys.stdout.buffer
def exact(n):
 data=bytearray()
 while len(data)<n:
  part=inp.read(n-len(data))
  if not part:raise EOFError()
  data.extend(part)
 return bytes(data)
header=bytearray()
while not header.endswith(b'\r\n\r\n'):header.extend(exact(1))
key=next(line.split(b':',1)[1].strip() for line in header.split(b'\r\n') if line.lower().startswith(b'sec-websocket-key:'))
accept=base64.b64encode(hashlib.sha1(key+b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
out.write(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '+accept+b'\r\n\r\n');out.flush()
def send(opcode,payload,final=True):
 length=len(payload);header=bytes([(128 if final else 0)|opcode,length]) if length<126 else bytes([(128 if final else 0)|opcode,126])+struct.pack('>H',length)
 out.write(header+payload);out.flush()
while True:
 try:first,second=exact(2)
 except EOFError:break
 size=second&127
 if size==126:size=struct.unpack('>H',exact(2))[0]
 elif size==127:size=struct.unpack('>Q',exact(8))[0]
 assert second&128,'Client frames must be masked'
 mask=exact(4);payload=bytes(value^mask[i%4] for i,value in enumerate(exact(size)))
 opcode=first&15
 if opcode==8:break
 if opcode==10:continue
 value=json.loads(payload)
 if 'id' not in value:continue
 if value['method']=='fragmented':
  send(9,b'ping')
  # A server request reusing the in-flight ID is not an RPC response.
  send(1,json.dumps({'id':value['id'],'method':'fixture/request','params':{}}).encode())
  answer=json.dumps({'id':value['id'],'result':{'text':'Unicode \u0111\u00fang'}}).encode()
  send(1,answer[:11],False);send(0,answer[11:])
 else:send(1,json.dumps({'id':value['id'],'result':{'accepted':True}}).encode())
'''
with tempfile.TemporaryDirectory() as temporary:
    fixture = Path(temporary) / 'fake_proxy.py'
    fixture.write_text(WIRE_FIXTURE, encoding='utf-8')
    actual_popen = subprocess.Popen
    started = []
    def start_fixture(command, **kwargs):
        assert command == [sys.executable, 'app-server', 'proxy']
        started.append(command)
        return actual_popen([sys.executable, '-u', str(fixture)], **kwargs)
    events = []
    with patch.object(cli.subprocess, 'Popen', start_fixture):
        proxy = cli.DaemonProxy(sys.executable, lambda connection, event: events.append(event), ROOT)
        try:
            result = proxy.rpc('fragmented', {})
            assert result == {'text': 'Unicode đúng'}, result
            assert any(event.get('method') == 'fixture/request' for event in events)
            assert proxy.rpc('ordinary', {}) == {'accepted': True}
        finally:
            proxy.close()
        assert proxy.process.poll() is not None and not proxy.reader.is_alive()
    assert len(started) == 1
print('PASS real proxy wire fixture: RFC6455 upgrade/masking/fragmentation/ping, request-ID collision separation and child cleanup.')

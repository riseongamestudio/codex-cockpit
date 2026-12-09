"""Explicit control of an existing CLI's shared daemon; standalone text queue.

No daemon is started, no initial unloaded thread is resumed, and no writes occur
at import/construction. The 0.160 protocol has no atomic loaded-only join: after
an explicit Connect/Send, thread/read must report loaded before thread/resume.
Codex's own writer lock remains authoritative during the small close/join race.
Standalone embedded CLIs support queued text only, not native approval replies.
"""
import base64
import copy
import hashlib
import hmac
import json
import os
from pathlib import Path
import queue
import re
import secrets
import struct
import subprocess
import threading
import time

from control import Controller, ControlError, identifier, text

MAX_MESSAGE = 8 * 1024 * 1024
GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def _frame(opcode, payload):
    if len(payload) > MAX_MESSAGE:
        raise ControlError('Thông điệp Codex quá lớn')
    size = len(payload)
    header = bytes([0x80 | opcode, 0x80 | size]) if size < 126 else (
        bytes([0x80 | opcode, 0xfe]) + struct.pack('>H', size) if size < 65536 else
        bytes([0x80 | opcode, 0xff]) + struct.pack('>Q', size))
    mask = secrets.token_bytes(4)
    return header + mask + bytes(value ^ mask[index % 4] for index, value in enumerate(payload))


class DaemonProxy:
    """Controller-compatible JSON-RPC connection over codex app-server proxy."""
    def __init__(self, executable, callback, cwd):
        binary = Path(executable)
        if not binary.is_absolute() or not binary.is_file():
            raise ControlError('Không tìm thấy Codex CLI', 503)
        self.callback = callback
        self.closed = False
        self.sequence = 0
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.waiters = {}
        self.ready = threading.Event()
        self.error = ''
        try:
            self.process = subprocess.Popen([str(binary), 'app-server', 'proxy'], cwd=str(cwd),
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                            creationflags=0x08000000 if os.name == 'nt' else 0)
        except OSError:
            raise ControlError('Không mở được proxy tới daemon Codex đang chạy', 503)
        key = base64.b64encode(secrets.token_bytes(16))
        self.accept = base64.b64encode(hashlib.sha1(key + GUID).digest()).decode('ascii')
        self.process.stdin.write(b'GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                                 b'Sec-WebSocket-Key: ' + key + b'\r\nSec-WebSocket-Version: 13\r\n\r\n')
        self.process.stdin.flush()
        self.reader = threading.Thread(target=self._read, name='cockpit-shared-cli', daemon=True)
        self.reader.start()
        if not self.ready.wait(8) or self.closed:
            self.close()
            raise ControlError('Chưa kết nối được daemon Codex đang chạy; phiên CLI độc lập chỉ nhận tin qua hàng đợi.', 503)

    def _exact(self, size):
        parts = bytearray()
        while len(parts) < size:
            chunk = self.process.stdout.read(size - len(parts))
            if not chunk:
                raise EOFError()
            parts.extend(chunk)
        return bytes(parts)

    def _wire(self, opcode, payload):
        with self.write_lock:
            if self.closed or self.process.poll() is not None:
                raise ControlError('Kết nối CLI đã đóng', 503)
            self.process.stdin.write(_frame(opcode, payload))
            self.process.stdin.flush()

    def send(self, message):
        try:
            self._wire(1, json.dumps(message, ensure_ascii=False, allow_nan=False).encode('utf-8'))
        except (OSError, ValueError):
            raise ControlError('Chưa xác định thao tác đã gửi chưa; không gửi lại tự động.', 503)

    def rpc(self, method, params, timeout=20):
        with self.lock:
            self.sequence += 1
            key = 'cockpit-cli-' + str(self.sequence)
            waiter = self.waiters[key] = queue.Queue(1)
        try:
            self.send({'jsonrpc': '2.0', 'id': key, 'method': method, 'params': params})
            try:
                reply = waiter.get(timeout=timeout)
            except queue.Empty:
                raise ControlError('Codex chưa xác nhận; không gửi lại thao tác này.', 504)
            if 'error' in reply:
                raise ControlError(str(reply['error'].get('message', 'Codex từ chối'))[:1000], 409)
            result = reply.get('result')
            if not isinstance(result, dict):
                raise ControlError('Phản hồi daemon Codex không hợp lệ', 503)
            return result
        finally:
            with self.lock:
                self.waiters.pop(key, None)

    def _read(self):
        try:
            upgrade = bytearray()
            while not upgrade.endswith(b'\r\n\r\n'):
                upgrade.extend(self._exact(1))
                if len(upgrade) > 16384:
                    raise ValueError('Oversized handshake')
            lines = upgrade.decode('ascii').split('\r\n')
            headers = {}
            for line in lines[1:]:
                if ':' in line:
                    name, value = line.split(':', 1)
                    headers[name.casefold()] = value.strip()
            if (not lines[0].startswith('HTTP/1.1 101 ') or headers.get('upgrade', '').casefold() != 'websocket'
                    or 'upgrade' not in headers.get('connection', '').casefold()
                    or not hmac.compare_digest(headers.get('sec-websocket-accept', ''), self.accept)):
                raise ValueError('Invalid WebSocket handshake')
            self.ready.set()
            fragments = bytearray()
            fragmented = False
            while not self.closed:
                first, second = self._exact(2)
                final, opcode = bool(first & 0x80), first & 15
                if first & 0x70 or second & 0x80:
                    raise ValueError('Unsupported WebSocket frame')
                size = second & 127
                if size == 126:
                    size = struct.unpack('>H', self._exact(2))[0]
                elif size == 127:
                    size = struct.unpack('>Q', self._exact(8))[0]
                if size > MAX_MESSAGE or (opcode >= 8 and (not final or size > 125)):
                    raise ValueError('Oversized WebSocket frame')
                payload = self._exact(size)
                if opcode == 8:
                    break
                if opcode == 9:
                    self._wire(10, payload)
                    continue
                if opcode == 10:
                    continue
                if opcode == 1 and not fragmented:
                    fragments = bytearray(payload)
                    fragmented = not final
                elif opcode == 0 and fragmented:
                    fragments.extend(payload)
                    fragmented = not final
                else:
                    raise ValueError('Invalid WebSocket continuation')
                if len(fragments) > MAX_MESSAGE:
                    raise ValueError('Oversized WebSocket message')
                if not final:
                    continue
                message = json.loads(fragments.decode('utf-8'))
                if not isinstance(message, dict):
                    raise ValueError('Invalid JSON-RPC envelope')
                if 'method' in message:
                    self.callback(self, message)
                else:
                    if ('result' in message) == ('error' in message):
                        raise ValueError('Invalid JSON-RPC reply')
                    with self.lock:
                        waiter = self.waiters.get(message.get('id'))
                    if waiter:
                        waiter.put_nowait(message)
        except (OSError, ValueError, EOFError, UnicodeError, queue.Full):
            self.error = 'Kết nối daemon CLI đã đóng hoặc không tương thích.'
        finally:
            self.closed = True
            self.ready.set()
            with self.lock:
                for waiter in self.waiters.values():
                    try:
                        waiter.put_nowait({'error': {'message': 'Kết nối daemon CLI đã đóng'}})
                    except queue.Full:
                        pass
            self.callback(self, {'method': '_disconnected', 'params': {}})

    def close(self):
        if self.process.poll() is None:
            try:
                if not self.closed:
                    self._wire(8, b'')
                self.process.stdin.close()
                self.process.wait(timeout=1)
            except (OSError, ValueError, ControlError, subprocess.TimeoutExpired):
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
        self.closed = True
        if self.reader is not threading.current_thread():
            self.reader.join(1)


def queue_text(executable, thread_id, message, *, runner=subprocess.run):
    """Explicit queue route only. A failure never falls through to another writer."""
    thread_id = identifier(thread_id)
    value = text(message, 16000)
    try:
        units = len(value.encode('utf-16-le')) // 2
    except UnicodeError:
        raise ControlError('Nội dung Unicode không hợp lệ')
    if units > 16000:
        raise ControlError('Tin nhắn vượt quá 16.000 đơn vị UTF-16')
    binary = Path(executable)
    if not binary.is_absolute() or not binary.is_file():
        raise ControlError('Không tìm thấy Codex CLI', 503)
    command = [str(binary), 'queue', '--thread', thread_id, '--message', value]
    if os.name == 'nt' and len(subprocess.list2cmdline(command)) > 32760:
        raise ControlError('Lệnh hàng đợi vượt giới hạn Windows')
    try:
        result = runner(command, capture_output=True, text=True, timeout=20,
                        creationflags=0x08000000 if os.name == 'nt' else 0)
    except OSError:
        raise ControlError('Không mở được công cụ hàng đợi Codex', 503)
    except subprocess.TimeoutExpired:
        raise ControlError('Chưa xác định tin đã vào hàng đợi chưa; không gửi lại.', 504)
    if result.returncode != 0:
        raise ControlError('Codex chưa xác nhận tin vào hàng đợi; kiểm tra phiên trước khi gửi lại.', 503)
    match = re.search(r'Queued message (\S+) for thread (\S+?)\.?\s*$', result.stdout[-65536:], re.M)
    if not match or match.group(2).lower() != thread_id:
        raise ControlError('Biên nhận hàng đợi không xác định; không gửi lại.', 503)
    return {'accepted': True, 'transport': 'cli-queue', 'queue_id': match.group(1),
            'thread_id': thread_id, 'questions': False, 'approvals': False}


class ExternalCliController(Controller):
    """Controller projection/approval validation reused, isolated saved metadata.

    root should supply a separate folder such as control/external-cli. Call
    perform(attach/send/respond/interrupt) only on explicit user actions.
    perform(queue) is an explicitly selected text-only standalone CLI route.
    Snapshot and construction never subscribe or resume saved threads.
    """
    def __init__(self, folder, root, executable, notifier=None, *, transport_factory=DaemonProxy,
                 queue_sender=queue_text):
        self.executable = str(Path(executable).resolve())
        self.transport_factory = transport_factory
        self.queue_sender = queue_sender
        super().__init__(folder, root, command=[self.executable, 'app-server', 'proxy'], notifier=notifier)
        self.connect_lock = threading.Lock()
        self._joined = set()
        self._joining = set()

    def _connect(self):
        with self.connect_lock:
            return self._connect_serialized()

    def _connect_serialized(self):
        if self.connection and not self.connection.closed and self.connection.process.poll() is None:
            return self.connection
        if self.connection:
            self.connection.close()
        self._joined.clear()
        connection = self.transport_factory(self.executable, self._event, self.root)
        self.connection = connection
        try:
            connection.rpc('initialize', {'clientInfo': {'name': 'codex_cockpit_external_cli',
                           'title': 'Codex Cockpit', 'version': '0.1.1'}, 'capabilities': {'experimentalApi': True}})
            connection.send({'jsonrpc': '2.0', 'method': 'initialized', 'params': {}})
        except Exception:
            connection.close()
            raise
        return connection

    @staticmethod
    def _loaded(connection, thread_id):
        result = connection.rpc('thread/read', {'threadId': thread_id, 'includeTurns': False})
        thread = result.get('thread', {})
        if thread.get('id') != thread_id:
            raise ControlError('Codex trả về sai phiên CLI', 409)
        if thread.get('status', {}).get('type') not in {'active', 'idle'}:
            raise ControlError('Phiên chưa được daemon này nạp. CLI độc lập chỉ hỗ trợ gửi tin qua hàng đợi.', 409)
        return thread

    def capabilities(self, thread_id=None):
        # Probe metadata only: never call thread/resume from discovery/polling.
        if thread_id is None:
            return {'transport': 'shared-cli-daemon', 'explicit_connect_required': True,
                    'standalone': {'send_text': True, 'questions': False, 'approvals': False}}
        thread_id = identifier(thread_id)
        try:
            self._loaded(self._connect(), thread_id)
            return {'transport': 'shared-cli-daemon', 'loaded': True, 'send_text': True,
                    'questions': True, 'approvals': True, 'explicit_connect_required': True}
        except ControlError as failure:
            return {'transport': 'cli-queue', 'loaded': False, 'send_text': True,
                    'questions': False, 'approvals': False, 'reason': str(failure)}

    def _join_loaded(self, thread_id):
        connection = self._connect()
        thread = self._loaded(connection, thread_id)
        if thread_id in self._joined:
            return connection
        # Register before resume: pending requests may replay before its RPC reply.
        with self.lock:
            prior = self.threads.get(thread_id)
            self.threads[thread_id] = {'id': thread_id, 'cwd': thread.get('cwd', ''),
                'title': thread.get('name') or thread.get('preview') or 'CLI ' + thread_id[:8],
                'status': 'connecting', 'turn_id': None, 'messages': []}
            self._joining.add(thread_id)
        try:
            result = connection.rpc('thread/resume', {'threadId': thread_id, 'excludeTurns': False})
            resumed = result.get('thread', {})
            if resumed.get('id') != thread_id or connection is not self.connection or connection.closed:
                raise ControlError('Kết nối hoặc phiên CLI đã đổi trong khi kết nối', 409)
            with self.lock:
                self._hydrate(self.threads[thread_id], resumed)
                latest = next((turn for turn in reversed(resumed.get('turns', []))
                               if turn.get('status') == 'inProgress'), None)
                self.threads[thread_id].update(status='running' if latest else 'idle',
                                               turn_id=latest.get('id') if latest else None)
                self._joined.add(thread_id)
                self._save()
                self.version += 1
            return connection
        except Exception:
            with self.lock:
                if prior:
                    self.threads[thread_id] = prior
                else:
                    self.threads.pop(thread_id, None)
                for key, request in list(self.pending.items()):
                    if request['thread_id'] == thread_id:
                        self._resolve(key)
            raise
        finally:
            self._joining.discard(thread_id)

    def _event(self, connection, event):
        if 'id' in event and 'method' in event:
            thread_id = (event.get('params') or {}).get('threadId')
            # Another shared client may own a request we cannot render. Never
            # reject or acknowledge it merely because this adapter saw its ID.
            if (event.get('method') not in self.REQUESTS
                    or thread_id not in self._joined | self._joining):
                return
        if event.get('method') == '_disconnected' and connection is self.connection:
            self._joined.clear()
        super()._event(connection, event)

    def _hydrate(self, thread, data):
        super()._hydrate(thread, data)
        # Replayed file approvals may precede the resume response. Keep the real
        # change details from that response so approval never relies on a blind
        # textual accept or loses its reviewable diff during reconnect.
        for turn in data.get('turns', [])[-20:]:
            for item in turn.get('items', [])[-100:]:
                if item.get('type') not in {'fileChange', 'commandExecution', 'mcpToolCall'}:
                    continue
                key = item.get('id')
                if not isinstance(key, str) or not key:
                    continue
                self._message(thread, key, 'tool', item.get('command') or item.get('tool') or 'Thay đổi tệp')
                message = next(message for message in thread['messages'] if message['id'] == key)
                message['item'] = copy.deepcopy(item)
                for request in self.pending.values():
                    if request['thread_id'] == thread['id'] and request['params'].get('itemId') == key:
                        request['item'] = copy.deepcopy(item)

    def _perform(self, body):
        action = body.get('action')
        if action == 'queue':
            return self.queue_sender(self.executable, identifier(body.get('thread_id')), body.get('text'))
        if action == 'create':
            raise ControlError('Kết nối này chỉ dùng chat CLI hiện có', 409)
        if action == 'respond':
            return self.respond(body)  # exact originating connection/request + native typed result
        if action not in {'attach', 'send', 'interrupt'}:
            raise ControlError('Thao tác CLI không được hỗ trợ')
        thread_id = identifier(body.get('thread_id'))
        self._join_loaded(thread_id)
        if action == 'attach':
            return {'thread_id': thread_id, 'transport': 'shared-cli-daemon', 'joined_existing': True}
        return super()._perform(body)

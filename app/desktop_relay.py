"""Staged, opt-in stdio relay. Never attaches to or reconfigures a running Desktop.

The console entry must inherit Desktop's stdio. A reviewed activation plan is
required; the shipped plan is disabled until Windows runtime parity is verified.
"""
from collections import OrderedDict
import copy
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import uuid

from control import ControlError, text, validate_form

MAX_FRAME = 8 * 1024 * 1024
METHODS = {'item/commandExecution/requestApproval', 'item/fileChange/requestApproval',
           'item/permissions/requestApproval', 'item/tool/requestUserInput',
           'mcpServer/elicitation/request'}
GATES = ('engine_identity', 'sandbox_service', 'cua', 'mcp_parent_binding', 'desktop_metadata')


class RelayError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def _key(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise RelayError('Invalid native request id', 400)
    if isinstance(value, str) and (not value or len(value) > 256):
        raise RelayError('Invalid native request id', 400)
    return (type(value).__name__, value)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _form_schema(value, depth=0):
    """Native typed MCP schemas encode absent optional constraints as null."""
    if depth > 16:
        raise RelayError('Form schema exceeds the supported depth', 400)
    if isinstance(value, list):
        return [_form_schema(entry, depth + 1) for entry in value]
    if isinstance(value, dict):
        optional = {'required', 'minLength', 'maxLength', 'minimum', 'maximum', 'minItems', 'maxItems'}
        return {key: _form_schema(entry, depth + 1) for key, entry in value.items()
                if entry is not None or key not in optional}
    return value


def validate_response(request, answer):
    """Allow a small typed protocol subset, without broadening native grants."""
    if not isinstance(answer, dict):
        raise RelayError('A typed response is required', 400)
    method, params = request['method'], request['params']
    if method in {'item/commandExecution/requestApproval', 'item/fileChange/requestApproval'}:
        if set(answer) != {'decision'} or answer['decision'] not in {'accept', 'decline', 'cancel'}:
            raise RelayError('Unsupported approval decision', 400)
        offered = params.get('availableDecisions')
        if offered is not None and answer['decision'] not in offered:
            raise RelayError('Decision was not offered', 400)
        if method == 'item/fileChange/requestApproval' and answer['decision'] == 'accept' and not request.get('item', {}).get('changes'):
            raise RelayError('File changes are unavailable for review')
    elif method == 'item/tool/requestUserInput':
        questions, answers = params.get('questions'), answer.get('answers')
        if (set(answer) != {'answers'} or not isinstance(questions, list) or not questions
                or not isinstance(answers, dict) or set(answers) != {q['id'] for q in questions}):
            raise RelayError('Answer every exact question id', 400)
        for value in answers.values():
            if not isinstance(value, dict) or set(value) != {'answers'} or not isinstance(value['answers'], list) or not 1 <= len(value['answers']) <= 16:
                raise RelayError('Invalid question answer', 400)
            for entry in value['answers']:
                text(entry, 16000)
    elif method == 'item/permissions/requestApproval':
        if set(answer) != {'permissions', 'scope'} or answer.get('scope') not in {'turn', 'session'}:
            raise RelayError('Invalid permission scope', 400)
        requested, granted = params.get('permissions'), answer.get('permissions')
        if not isinstance(requested, dict) or not isinstance(granted, dict) or set(granted) - {'network', 'fileSystem'}:
            raise RelayError('Unsupported permissions', 400)
        if any(key not in requested or value != requested[key] for key, value in granted.items()):
            raise RelayError('Cannot expand requested permissions', 400)
    elif method == 'mcpServer/elicitation/request':
        action = answer.get('action')
        if action not in {'accept', 'decline', 'cancel'}:
            raise RelayError('Invalid elicitation action', 400)
        if action == 'accept':
            # URL/attestation flows stay in Desktop; never claim remote identity.
            if params.get('mode') == 'url' or set(answer) != {'action', 'content'}:
                raise RelayError('This elicitation requires Desktop', 400)
            try:
                validate_form(_form_schema(params.get('requestedSchema')), answer.get('content'))
            except (TypeError, KeyError, ValueError, RecursionError):
                raise RelayError('Form schema requires Desktop', 400) from None
        elif set(answer) != {'action'}:
            raise RelayError('Unexpected elicitation response fields', 400)
    else:
        raise RelayError('Request requires Desktop')
    return copy.deepcopy(answer)


class Relay:
    """One child's transport; mirrored requests live only in bounded RAM."""
    def __init__(self, write_child, epoch=None):
        self.write_child = write_child
        self.epoch = epoch or str(uuid.uuid4())
        self.lock = threading.RLock()
        self.pending = {}
        self.items = OrderedDict()
        self.external_answers = set()
        self.resolved_answers = set()
        self.alive = True

    def observe(self, value):
        if not isinstance(value, dict):
            return
        method, params = value.get('method'), value.get('params', {})
        if not isinstance(params, dict):
            return
        with self.lock:
            if 'id' in value and isinstance(method, str):
                try:
                    native_key = _key(value['id'])
                    if native_key in self.resolved_answers:
                        # JSON-RPC ids may be reused after resolution. A newly
                        # observed native request begins a new lifecycle.
                        self.external_answers.discard(native_key)
                        self.resolved_answers.discard(native_key)
                except RelayError:
                    pass
            if method in {'item/started', 'item/completed'}:
                item = params.get('item', {})
                if isinstance(item, dict) and item.get('type') == 'fileChange' and len(_json(item)) <= 256 * 1024:
                    key = (params.get('threadId'), params.get('turnId'), item.get('id'))
                    self.items[key] = copy.deepcopy(item)
                    for request in self.pending.values():
                        if (request['thread_id'], request['turn_id'], request['params'].get('itemId')) == key:
                            request['item'] = self.items[key]
                    while len(self.items) > 16 or sum(len(_json(v)) for v in self.items.values()) > 1024 * 1024:
                        self.items.popitem(last=False)
            elif method in METHODS and 'id' in value:
                try:
                    key = _key(value['id'])
                except RelayError:
                    return
                thread_id, turn_id = params.get('threadId'), params.get('turnId')
                previous = self.pending.get(key)
                if previous:
                    if previous['method'] != method or previous['params'] != params:
                        # Conflicting reuse while unresolved is not safe to
                        # expose externally. Native protocol still passes.
                        self.pending.pop(key, None)
                    return
                if (not isinstance(thread_id, str) or not isinstance(turn_id, str)
                        or not thread_id or not turn_id or len(self.pending) >= 256
                        or len(_json(value)) > 256 * 1024 or key in self.external_answers
                        or sum(len(_json(v)) for v in self.pending.values()) > 768 * 1024):
                    return
                # Unknown/identity-based requests remain Desktop-only.
                if params.get('mode') == 'url' or any(k in params for k in ('attestation', 'verificationId', 'challenge')):
                    return
                self.pending[key] = {'epoch': self.epoch, 'request_id': value['id'],
                    'request_instance': str(uuid.uuid4()),
                    'thread_id': thread_id, 'turn_id': turn_id, 'method': method,
                    'params': copy.deepcopy(params), 'state': 'pending',
                    'item': self.items.get((thread_id, turn_id, params.get('itemId')), {})}
            elif method == 'serverRequest/resolved':
                try:
                    key = _key(params.get('requestId'))
                    self.pending.pop(key, None)
                    if key in self.external_answers:
                        self.resolved_answers.add(key)
                except RelayError:
                    pass
            elif method in {'turn/completed', 'thread/closed', 'thread/archived'}:
                thread_id = params.get('threadId')
                turn = params.get('turn', {})
                turn_id = params.get('turnId') or (turn.get('id') if isinstance(turn, dict) else None)
                for key, request in self.pending.items():
                    if (request['thread_id'] == thread_id and (turn_id is None or request['turn_id'] == turn_id)
                            and key in self.external_answers):
                        self.resolved_answers.add(key)
                self.pending = {k: v for k, v in self.pending.items() if not
                    (v['thread_id'] == thread_id and (turn_id is None or v['turn_id'] == turn_id))}
                self.items = OrderedDict((k, v) for k, v in self.items.items() if k[0] != thread_id)

    def desktop_message(self, raw):
        """Reserve native responses under the state lock; never block IO on it."""
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            value = None
        with self.lock:
            if isinstance(value, dict) and 'id' in value and 'method' not in value:
                try:
                    key = _key(value['id'])
                except RelayError:
                    key = None
                if key in self.external_answers:
                    return False
                self.pending.pop(key, None)
        self.write_child(raw)
        return True

    def snapshot(self, thread_id=None):
        with self.lock:
            return {'epoch': self.epoch, 'alive': self.alive,
                    'pending': [copy.deepcopy(v) for v in self.pending.values()
                                if thread_id is None or v['thread_id'] == thread_id]}

    def respond(self, body):
        if not isinstance(body, dict):
            raise RelayError('Invalid response', 400)
        with self.lock:
            key = _key(body.get('request_id'))
            request = self.pending.get(key)
            if not self.alive or not request or request['state'] != 'pending':
                raise RelayError('Request resolved or unavailable')
            if any(body.get(field) != request[field] for field in ('epoch', 'thread_id', 'turn_id', 'request_instance')):
                raise RelayError('Wrong engine, thread or turn')
            if len(self.external_answers) >= 4096:
                raise RelayError('Relay response limit reached; use Desktop')
            try:
                answer = validate_response(request, body.get('response'))
            except ControlError as error:
                raise RelayError(str(error), error.status) from None
            # Record before writing. Uncertain writes must never be retried.
            self.external_answers.add(key)
            request['state'] = 'sending'
            payload = _json({'jsonrpc': '2.0', 'id': request['request_id'], 'result': answer}) + b'\n'
        # The core may emit output before reading the remaining stdin bytes.
        # Output observation must stay runnable while a full pipe blocks here.
        try:
            self.write_child(payload)
        except (OSError, ValueError):
            with self.lock:
                request['state'] = 'uncertain'
            raise RelayError('Delivery uncertain; inspect Desktop before continuing', 504) from None
        return {'submitted': True, 'request_id': request['request_id'], 'epoch': self.epoch,
                'request_instance': request['request_instance']}


def write_all(stream, raw):
    """Raw pipe writes may be short; preserve every original protocol byte."""
    remaining = memoryview(raw)
    while remaining:
        written = stream.write(remaining)
        if not isinstance(written, int) or written <= 0 or written > len(remaining):
            raise OSError('Native protocol write made no progress')
        remaining = remaining[written:]
    stream.flush()


def pump(source, consume, frame_lock=None):
    """Forward oversized lines too; only the bounded copies are parsed."""
    partial = bytearray()
    overflow = False
    locked = False
    try:
        while True:
            chunk = source.read1(65536) if hasattr(source, 'read1') else source.read(65536)
            if not chunk:
                if partial:
                    consume(bytes(partial), not overflow)
                return
            for fragment in chunk.splitlines(keepends=True):
                if frame_lock is not None and not locked:
                    frame_lock.acquire()
                    locked = True
                partial.extend(fragment)
                end = fragment.endswith(b'\n')
                if len(partial) > MAX_FRAME:
                    consume(bytes(partial), False)
                    partial.clear()
                    overflow = True
                elif end:
                    consume(bytes(partial), not overflow)
                    partial.clear()
                if end:
                    overflow = False
                    if locked:
                        frame_lock.release()
                        locked = False
    finally:
        if locked:
            frame_lock.release()


class RelayHTTP(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 8
    def __init__(self, relay, token):
        self.relay, self.token = relay, token
        super().__init__(('127.0.0.1', 0), RelayHandler)
        self.origin = 'http://127.0.0.1:' + str(self.server_address[1])
        self.slots = threading.BoundedSemaphore(8)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(3)
        return connection, address

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class RelayHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'
    def log_message(self, *args):
        pass

    def _reply(self, status, value):
        data = _json(value)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _authorize(self):
        origin = self.server.origin
        if (self.headers.get('Host') != origin.removeprefix('http://')
                or self.headers.get('Origin') not in (None, origin)
                or self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none')
                or not secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token)):
            raise RelayError('Unauthorized relay request', 403)
        if self.command == 'POST' and self.headers.get('X-Relay-CSRF') != self.server.token:
            raise RelayError('Missing relay CSRF proof', 403)

    def do_GET(self):
        try:
            self._authorize()
            if self.path == '/v1/status':
                snapshot = self.server.relay.snapshot()
                value = {'epoch': snapshot['epoch'], 'alive': snapshot['alive'],
                         'thread_ids': list({v['thread_id'] for v in snapshot['pending']}),
                         'transport': 'desktop-relay'}
            elif self.path == '/v1/pending':
                value = self.server.relay.snapshot()
            else:
                raise RelayError('Unknown endpoint', 404)
            self._reply(200, value)
        except RelayError as error:
            self._reply(error.status, {'error': str(error)})

    def do_POST(self):
        try:
            self._authorize()
            if self.path != '/v1/respond':
                raise RelayError('Unknown endpoint', 404)
            if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type') != 'application/json':
                raise RelayError('JSON with explicit length required', 400)
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 256 * 1024:
                raise RelayError('Response too large', 413)
            value = json.loads(self.rfile.read(length))
            self._reply(200, self.server.relay.respond(value))
        except RelayError as error:
            self._reply(error.status, {'error': str(error)})
        except (ValueError, UnicodeError, RecursionError):
            self._reply(400, {'error': 'Invalid JSON or length'})


class RelayAdapter:
    """Backend-only gateway; its own metadata/key must never reach the browser."""
    def __init__(self, registry=None):
        self.registry = Path(registry or Path(os.environ.get('LOCALAPPDATA', Path.home())) /
                             'CodexCockpit' / 'desktop-relay' / 'active.json')

    def _call(self, path, body=None):
        from urllib.parse import urlsplit
        try:
            if self.registry.is_symlink() or self.registry.stat().st_size > 8192:
                raise RelayError('Invalid relay registry')
            saved = json.loads(self.registry.read_text(encoding='utf-8'))
            url, token = urlsplit(saved['url']), saved['token']
            if (saved.get('schemaVersion') != 1 or url.scheme != 'http' or url.hostname != '127.0.0.1'
                    or not url.port or url.path or url.query or url.fragment or url.username
                    or not isinstance(token, str) or len(token) != 64):
                raise RelayError('Invalid relay registry')
            connection = http.client.HTTPConnection('127.0.0.1', url.port, timeout=3)
            headers = {'Authorization': 'Bearer ' + token, 'X-Relay-CSRF': token,
                       'Content-Type': 'application/json'}
            try:
                connection.request('POST' if body is not None else 'GET', path,
                                   _json(body) if body is not None else None, headers)
                response = connection.getresponse()
                data = response.read(2 * 1024 * 1024 + 1)
                if len(data) > 2 * 1024 * 1024:
                    raise RelayError('Relay response too large')
                value = json.loads(data)
                if response.status != 200:
                    raise RelayError(value.get('error', 'Relay request failed'), response.status)
                if value.get('epoch') != saved['epoch']:
                    raise RelayError('Relay engine has changed')
                return value
            finally:
                connection.close()
        except RelayError:
            raise
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            raise RelayError('Desktop relay is not active') from None

    def capabilities(self, thread_id):
        try:
            value = self._call('/v1/status')
            return {'thread_id': thread_id, 'can_respond': bool(value.get('alive')) and thread_id in value.get('thread_ids', []),
                    'transport': 'desktop-relay', 'epoch': value['epoch']}
        except RelayError as error:
            return {'thread_id': thread_id, 'can_respond': False, 'transport': 'desktop-relay', 'reason': str(error)}

    def pending(self, thread_id=None):
        value = self._call('/v1/pending')
        if thread_id is not None:
            value['pending'] = [v for v in value['pending'] if v['thread_id'] == thread_id]
        return value

    def respond(self, body):
        return self._call('/v1/respond', body)


def load_plan(path):
    """Review gates cannot be bypassed by environment-variable activation."""
    path = Path(path)
    if path.is_symlink() or path.stat().st_size > 16384:
        raise RelayError('Invalid activation plan')
    plan = json.loads(path.read_text(encoding='utf-8'))
    if (plan.get('schemaVersion') != 1 or plan.get('enabled') is not True
            or plan.get('reviewed') is not True
            or any(plan.get('gates', {}).get(gate) is not True for gate in GATES)):
        raise RelayError('Desktop relay activation has not passed runtime review')
    engine = Path(plan['engine'])
    if (not engine.is_absolute() or not engine.is_file()
            or (getattr(sys, 'frozen', False) and engine.resolve() == Path(sys.executable).resolve())):
        raise RelayError('Invalid original engine')
    with engine.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    if not secrets.compare_digest(digest, plan.get('engineSha256', '')):
        raise RelayError('Original engine changed; review again')
    return plan


def package_engine_for_process(pid):
    """Resolve an OS-assigned Codex package; never infer identity from env text."""
    if os.name != 'nt':
        return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetPackageFullName.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
    kernel.GetPackagePathByFullName.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.UINT(0)
        if kernel.GetPackageFullName(handle, ctypes.byref(size), None) != 122 or not 1 < size.value < 32768:
            return None
        name = ctypes.create_unicode_buffer(size.value)
        if kernel.GetPackageFullName(handle, ctypes.byref(size), name) != 0:
            return None
        if not name.value.startswith('OpenAI.Codex_') or not name.value.endswith('__2p2nqsd0c76g0'):
            return None
        size = wintypes.UINT(0)
        if kernel.GetPackagePathByFullName(name.value, ctypes.byref(size), None) != 122 or not 1 < size.value < 32768:
            return None
        root = ctypes.create_unicode_buffer(size.value)
        if kernel.GetPackagePathByFullName(name.value, ctypes.byref(size), root) != 0:
            return None
        engine = Path(root.value) / 'app' / 'resources' / 'codex.exe'
        return engine if engine.is_file() else None
    finally:
        kernel.CloseHandle(handle)


def resolve_parent_engine():
    """Handle a frozen bootloader ancestor without changing any process identity."""
    if os.name != 'nt':
        return None
    import ctypes
    from ctypes import wintypes
    class Entry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                    ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        return None
    parents = {}
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    pid = os.getpid()
    for _ in range(6):
        pid = parents.get(pid)
        if not pid:
            return None
        engine = package_engine_for_process(pid)
        if engine:
            return engine
    return None


def run_relay(command, registry, stdin=None, stdout=None, env=None, mirror=True):
    """Launch exactly one provided engine; caller has already checked the plan."""
    # A blocked BufferedReader daemon can abort Python finalization if the core
    # exits before Desktop closes stdin. Raw IO has no such buffered-reader lock.
    stdin = stdin or getattr(sys.stdin.buffer, 'raw', sys.stdin.buffer)
    stdout = stdout or sys.stdout.buffer
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=None, env=env, bufsize=0,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    write_lock = threading.RLock()

    def write(raw):
        with write_lock:
            write_all(child.stdin, raw)

    relay = Relay(write)
    token = secrets.token_hex(32)
    server = None
    serving = None
    registered = False
    registry = Path(registry) if registry else None
    # Sidecar failures degrade the SAME child's native transport, never start a
    # replacement engine and never prevent Desktop's original process launch.
    try:
        if not mirror:
            raise OSError('Native passthrough selected')
        server = RelayHTTP(relay, token)
        registry.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(registry, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        registered = True
        with os.fdopen(fd, 'wb') as output:
            output.write(_json({'schemaVersion': 1, 'epoch': relay.epoch, 'pid': os.getpid(),
                                'enginePid': child.pid, 'url': server.origin, 'token': token}))
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()
    except OSError:
        mirror = False
        if server:
            server.server_close()
        server = None
        if registered:
            registry.unlink(missing_ok=True)
            registered = False

    def inbound():
        try:
            def consume(raw, parse):
                if parse and mirror:
                    relay.desktop_message(raw)
                else:
                    write(raw)
            # One native line can be streamed in bounded fragments. Keep its
            # independent writer lock until newline so remote replies cannot
            # splice into a large image/request frame. Never hold relay.lock.
            pump(stdin, consume, frame_lock=write_lock)
        except (OSError, ValueError):
            pass
        finally:
            try:
                child.stdin.close()
            except OSError:
                pass

    threading.Thread(target=inbound, daemon=True).start()
    try:
        def outgoing(raw, parse):
            if parse and mirror:
                try:
                    relay.observe(json.loads(raw))
                except (ValueError, UnicodeError, TypeError, KeyError, RecursionError):
                    pass
            write_all(stdout, raw)
        pump(child.stdout, outgoing)
        return child.wait(timeout=5)
    finally:
        with relay.lock:
            relay.alive = False
            relay.pending.clear()
            relay.items.clear()
        if server:
            server.shutdown()
            server.server_close()
            serving.join(timeout=4)
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
        child.stdout.close()
        if registered:
            registry.unlink(missing_ok=True)


def main(arguments=None):
    original = list(sys.argv[1:] if arguments is None else arguments)
    folder = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'CodexCockpit' / 'desktop-relay'
    plan_path = folder / 'review.json'
    explicit_plan = original[:1] == ['--plan']
    if original[:1] == ['--plan']:
        if len(original) < 2:
            return 2
        plan_path = Path(original[1])
        original = original[2:]
    if original[:1] == ['--']:
        original = original[1:]
    try:
        # Source fixtures may explicitly review a Python fake engine; production
        # frozen helpers always resolve their launching Desktop's OS package.
        current = resolve_parent_engine() if getattr(sys, 'frozen', False) or not explicit_plan else None
        try:
            plan = load_plan(plan_path)
            engine = Path(plan['engine'])
            mirror = current is None or current.resolve() == engine.resolve()
            if not mirror:
                engine = current
        except (RelayError, OSError, ValueError, KeyError):
            if current is None:
                raise RelayError('No reviewed engine or OS-assigned Desktop package is available') from None
            engine, mirror, plan = current, False, {}
        if 'app-server' not in original:
            # Desktop may probe the selected CLI version before starting it.
            return subprocess.call([str(engine), *original],
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        if original.count('app-server') != 1 or any(v == '--listen' or v.startswith('--listen=') for v in original):
            raise RelayError('Only the original stdio app-server invocation is supported')
        if sys.stdin is None or sys.stdout is None:
            raise RelayError('Console packaging with inherited stdio is required')
        # This ordinary config flag restores the service feature Desktop omits
        # for custom CLIs. Explicit original config decisions always take priority.
        if (os.name == 'nt' and engine.name.lower() == 'codex.exe'
                and plan.get('preserveWindowsSandboxService', True) is True
                and not any('features.windows_sandbox_service' in value for value in original)):
            original = ['-c', 'features.windows_sandbox_service=true', *original]
        return run_relay([str(engine), *original], plan.get('registry', folder / 'active.json'), mirror=mirror)
    except (RelayError, OSError, ValueError, KeyError) as error:
        if sys.stderr:
            print('Desktop relay: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

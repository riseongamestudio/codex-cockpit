"""Route a Codex PermissionRequest to a human using the Cockdex UI."""
from dataclasses import dataclass, field
import errno
import json
from pathlib import Path
import secrets
import threading
import time

from control import ControlError, identifier


TRANSPORT = 'desktop-permission-hook'
SECRET_FILE = 'desktop-permission-hook.key'
WAIT_SECONDS = 75
MAX_REQUESTS = 12


def read_key(folder):
    path = Path(folder) / SECRET_FILE
    try:
        with path.open('rb') as source:
            token = source.read(65)
        if len(token) == 64 and all(char in b'0123456789abcdef' for char in token):
            return token.decode('ascii')
    except OSError:
        pass
    return ''


def create_key(folder):
    """Enable the hook explicitly. A backend restart never rotates its key."""
    path = Path(folder) / SECRET_FILE
    key = secrets.token_hex(32)
    try:
        with path.open('xb') as target:
            target.write(key.encode('ascii'))
    except OSError as error:
        if error.errno != errno.EEXIST:
            raise
    return read_key(folder)


@dataclass
class WaitingPermission:
    row: dict
    deadline: float
    ready: threading.Event = field(default_factory=threading.Event)
    decision: str = ''


class PermissionHook:
    def __init__(self, folder, metadata, notifier=None):
        self.folder = Path(folder)
        self.metadata = metadata
        self.notifier = notifier
        self.waiting = {}
        self.lock = threading.Lock()
        self.closed = False

    def authorized(self, supplied):
        key = read_key(self.folder)
        return bool(key and len(supplied) == len(key) and supplied.isascii() and secrets.compare_digest(supplied, key))

    def pending(self):
        now = time.monotonic()
        with self.lock:
            return [item.row for item in self.waiting.values() if item.deadline > now and not item.decision]

    def wait(self, event, *, connected, timeout=WAIT_SECONDS):
        if event.get('hook_event_name') != 'PermissionRequest':
            raise ControlError('Loại yêu cầu Codex không hợp lệ.')
        thread_id, turn_id = identifier(event.get('session_id')), identifier(event.get('turn_id'))
        owner = self.metadata(thread_id)
        if not owner or not owner.get('desktop'):
            return 'defer'
        tool = event.get('tool_name')
        inputs = event.get('tool_input')
        cwd = event.get('cwd')
        mcp = isinstance(tool, str) and tool.startswith('mcp__') and len(tool) <= 512 and '\0' not in tool
        if (tool not in ('Bash', 'apply_patch', 'request_permissions') and not mcp
                or not isinstance(inputs, dict) or not inputs and not mcp):
            return 'defer'
        if not isinstance(cwd, str) or len(cwd) > 4096 or '\0' in cwd:
            return 'defer'
        preview = json.dumps(inputs, ensure_ascii=False, indent=2)
        if len(preview) > 32000:
            return 'defer'
        command = inputs.get('command')
        plain_command = (not mcp and isinstance(command, str) and command.strip()
                         and inputs.keys() <= {'command', 'description'})
        description = inputs.get('description')
        reason = description if plain_command and isinstance(description, str) and description else tool
        key = TRANSPORT + '-' + secrets.token_hex(24)
        row = {'key': key, 'thread_id': thread_id, 'turn_id': turn_id, 'state': 'pending',
               'transport': TRANSPORT, 'method': 'item/commandExecution/requestApproval',
               'params': {'reason': reason, 'command': command if plain_command else preview, 'cwd': cwd}}
        if tool == 'request_permissions':
            permissions = inputs.get('permissions')
            reason = inputs.get('reason')
            if (not isinstance(permissions, dict) or not permissions
                    or reason is not None and not isinstance(reason, str)):
                return 'defer'
            row['method'] = 'item/permissions/requestApproval'
            row['params'] = {'reason': reason, 'permissions': json.loads(preview)['permissions'], 'scope': 'turn'}
        request = WaitingPermission(row, time.monotonic() + timeout)
        with self.lock:
            if self.closed or len(self.waiting) >= MAX_REQUESTS:
                return 'defer'
            self.waiting[key] = request
        try:
            if self.notifier:
                self.notifier.show(key, thread_id, owner.get('title') or 'Codex Desktop', row)
            while connected():
                remaining = request.deadline - time.monotonic()
                if remaining <= 0 or request.ready.wait(min(0.5, remaining)):
                    break
            return request.decision if request.decision and connected() else 'defer'
        finally:
            with self.lock:
                self.waiting.pop(key, None)
            if self.notifier:
                self.notifier.remove(key)

    def respond(self, thread_id, key, response):
        if (not isinstance(key, str) or not key.startswith(TRANSPORT + '-')
                or not isinstance(response, dict) or set(response) != {'decision'}):
            raise ControlError('Quyết định duyệt không hợp lệ.')
        decision = response['decision']
        if decision not in ('accept', 'decline', 'defer'):
            raise ControlError('Chỉ áp dụng quyết định cho yêu cầu hiện tại.')
        with self.lock:
            item = self.waiting.get(key)
            if (not item or item.row['thread_id'] != thread_id or item.decision
                    or item.deadline <= time.monotonic() or self.closed):
                raise ControlError('Yêu cầu đã được xử lý hoặc hết hạn.', 409)
            item.decision = decision
            item.ready.set()
        return {'submitted': True}

    def close(self):
        with self.lock:
            self.closed = True
            for item in self.waiting.values():
                item.ready.set()

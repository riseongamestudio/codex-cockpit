"""Capabilities and explicit commands for chats owned by another Codex client."""
import hashlib
import copy
import json
from pathlib import Path
import threading
import time

from control import ControlError, identifier
from external_desktop import DesktopAdapter, DesktopError
from external_cli import ExternalCliController
from desktop_relay import RelayAdapter, RelayError


class ExternalControl:
    def __init__(self, folder, root, executable, metadata, notifier=None, desktop=None, cli=None, relay=None):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.metadata = metadata
        self.desktop = desktop or DesktopAdapter()
        self.cli = cli or ExternalCliController(self.folder / 'cli', root, executable, notifier)
        self.relay = relay or RelayAdapter()
        self.notifier = notifier
        self.relay_requests = {}
        self.relay_refresh_lock = threading.Lock()
        self.relay_checked = 0
        self.stopping = threading.Event()
        self.worker = None
        # Writes/receipts serialize independently of cheap state projections.
        # Network calls may hold actions, never the snapshot/cache lock.
        self.actions = threading.Lock()
        self.lock = threading.RLock()
        self.operations = {}
        self.cache = {}
        try:
            file = self.folder / 'operations.json'
            if file.stat().st_size < 4 * 1024 * 1024:
                data = json.loads(file.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    self.operations = data
        except (OSError, ValueError):
            pass

    def capabilities(self, thread_id):
        thread_id = identifier(thread_id)
        item = self.metadata(thread_id)
        if not item:
            return {'thread_id': thread_id, 'can_send': False, 'reason': 'Không tìm thấy hội thoại trên máy này'}
        now = time.monotonic()
        with self.lock:
            cached = self.cache.get(thread_id)
        if cached and now - cached[0] < 15:
            return dict(cached[1])
        if item.get('desktop'):
            value = self.desktop.capabilities(thread_id)
            value['transport'] = 'desktop'
            self.refresh_relay()
            with self.lock:
                value['can_respond'] = any(r['thread_id'] == thread_id and r['state'] == 'pending'
                                           for r in self.relay_requests.values())
        else:
            result = self.cli.capabilities(thread_id)
            shared = result.get('loaded') is True
            value = {**result, 'thread_id': thread_id, 'can_send': result.get('send_text', False),
                     'can_respond': bool(shared), 'can_interrupt': bool(shared),
                     'reason': 'Kết nối phiên CLI đang mở để nhận câu hỏi và duyệt yêu cầu.' if shared else
                     'Tin được xếp hàng, có thể chờ phiên tương thích nạp lại. Không chèn vào lượt exec đang chạy; chưa hỗ trợ trả lời hoặc duyệt qua hàng đợi.'}
        with self.lock:
            if item.get('desktop'):
                value['can_respond'] = any(r['thread_id'] == thread_id and r['state'] == 'pending'
                                           for r in self.relay_requests.values())
            self.cache[thread_id] = (now, value)
        return dict(value)

    def snapshot(self, thread_id=None, summary=False):
        self.refresh_relay()
        value = self.cli.snapshot(thread_id=thread_id, summary=summary)
        for thread in value['threads']:
            thread['external'] = True
        value['pending'].extend(self.relay_pending())
        return value

    def relay_pending(self):
        with self.lock:
            return [{k: copy.deepcopy(v) for k, v in row.items() if k not in {'request_id', 'epoch', 'request_instance'}}
                    for row in self.relay_requests.values()]

    def refresh_relay(self, force=False):
        if not force and time.monotonic() - self.relay_checked < 1:
            return
        if not self.relay_refresh_lock.acquire(blocking=False):
            return
        try:
            self.relay_checked = time.monotonic()
            try:
                result = self.relay.pending()
                rows = result.get('pending', []) if result.get('alive') else []
            except RelayError:
                rows = []
            requests = {}
            for row in rows:
                identity = [row['epoch'], row['request_instance'], type(row['request_id']).__name__, row['request_id'],
                            row['thread_id'], row['turn_id']]
                key = 'desktop-relay-' + hashlib.sha256(json.dumps(identity).encode()).hexdigest()
                requests[key] = {**row, 'key': key, 'transport': 'desktop-relay'}
            with self.lock:
                old = self.relay_requests
                self.relay_requests = requests
                if old != requests:
                    self.cache.clear()
            if self.notifier:
                for key in old.keys() - requests.keys():
                    self.notifier.remove(key)
                for key in requests.keys() - old.keys():
                    row = requests[key]
                    if row['state'] == 'pending':
                        metadata = self.metadata(row['thread_id']) or {}
                        self.notifier.show(key, row['thread_id'], metadata.get('title') or 'Codex Desktop')
        finally:
            self.relay_refresh_lock.release()

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        def watch():
            while not self.stopping.is_set():
                self.refresh_relay()
                self.stopping.wait(1.5)
        self.worker = threading.Thread(target=watch, daemon=True, name='cockpit-desktop-requests')
        self.worker.start()

    def _save(self):
        self.operations = {key: value for key, value in self.operations.items()
                           if isinstance(value, dict) and value.get('at', 0) > time.time() - 7 * 86400}
        path = self.folder / 'operations.json'
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.operations, separators=(',', ':')), encoding='utf-8')
        temporary.replace(path)

    def perform(self, body):
        operation = identifier(body.get('operation_id'))
        thread_id = identifier(body.get('thread_id'))
        action = body.get('action')
        if action not in {'send', 'connect', 'respond', 'interrupt'}:
            raise ControlError('Thao tác phiên ngoài không hợp lệ')
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.actions:
            prior = self.operations.get(operation)
            if prior:
                if prior.get('digest') != digest:
                    raise ControlError('Mã thao tác đã được dùng cho nội dung khác', 409)
                if prior.get('state') == 'complete':
                    return prior['result']
                raise ControlError('Thao tác chưa xác định kết quả; kiểm tra hội thoại trước khi gửi lại', 409)
            transport = body.get('transport')
            relay_response = transport == 'desktop-relay' and action == 'respond'
            capabilities = {} if relay_response else self.capabilities(thread_id)
            if relay_response:
                self.refresh_relay(force=True)
                with self.lock:
                    native = copy.deepcopy(self.relay_requests.get(body.get('request_key')))
                if (not native or native['thread_id'] != thread_id or native['state'] != 'pending'
                        or not (self.metadata(thread_id) or {}).get('desktop')):
                    raise ControlError('Yêu cầu Desktop đã đóng hoặc kết nối đã đổi.', 409)
            elif transport != capabilities.get('transport'):
                raise ControlError('Kết nối phiên đã đổi. Tải lại trước khi gửi.', 409)
            if not relay_response and not capabilities.get('can_send'):
                raise ControlError(capabilities.get('reason') or 'Chưa có kết nối điều khiển', 409)
            if transport == 'desktop' and action != 'send':
                raise ControlError('Desktop chưa cung cấp kết nối trả lời hoặc duyệt yêu cầu.', 409)
            if transport == 'cli-queue' and action != 'send':
                raise ControlError('Hàng đợi CLI chỉ hỗ trợ tin nhắn thường, không phải câu trả lời hoặc Accept.', 409)
            self.operations[operation] = {'at': time.time(), 'digest': digest, 'state': 'sending'}
            self._save()
            try:
                if relay_response:
                    result = self.relay.respond({k: native[k] for k in ('epoch', 'request_instance', 'request_id', 'thread_id', 'turn_id')}
                                                | {'response': body.get('response')})
                    self.refresh_relay(force=True)
                elif transport == 'desktop':
                    result = self.desktop.send(thread_id, body.get('text'), operation)
                else:
                    mapped = 'queue' if transport == 'cli-queue' else 'attach' if action == 'connect' else action
                    result = self.cli.perform({**body, 'action': mapped})
            except RelayError as error:
                self.operations[operation].update(state='unknown' if error.status == 504 else 'failed')
                self._save()
                raise ControlError(str(error), error.status) from None
            except DesktopError as error:
                self.operations[operation].update(state='unknown' if error.may_have_sent else 'failed')
                self._save()
                raise ControlError(str(error), 504 if error.may_have_sent else 409) from None
            except Exception:
                self.operations[operation]['state'] = 'unknown'
                self._save()
                raise
            self.operations[operation].update(state='complete', result=result)
            self._save()
            return result

    def close(self):
        self.stopping.set()
        if self.worker:
            self.worker.join(timeout=4)
        self.cli.close()

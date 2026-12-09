"""Capabilities and explicit commands for chats owned by another Codex client."""
import hashlib
import json
from pathlib import Path
import threading
import time

from control import ControlError, identifier
from external_desktop import DesktopAdapter, DesktopError
from external_cli import ExternalCliController


class ExternalControl:
    def __init__(self, folder, root, executable, metadata, notifier=None, desktop=None, cli=None):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.metadata = metadata
        self.desktop = desktop or DesktopAdapter()
        self.cli = cli or ExternalCliController(self.folder / 'cli', root, executable, notifier)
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
        cached = self.cache.get(thread_id)
        if cached and now - cached[0] < 15:
            return dict(cached[1])
        if item.get('desktop'):
            value = self.desktop.capabilities(thread_id)
            value['transport'] = 'desktop'
        else:
            result = self.cli.capabilities(thread_id)
            shared = result.get('loaded') is True
            value = {**result, 'thread_id': thread_id, 'can_send': result.get('send_text', False),
                     'can_respond': bool(shared), 'can_interrupt': bool(shared),
                     'reason': 'Kết nối phiên CLI đang mở để nhận câu hỏi và duyệt yêu cầu.' if shared else
                     'Gửi vào hàng đợi của phiên CLI. Phiên độc lập chưa hỗ trợ trả lời câu hỏi hoặc duyệt từ xa.'}
        self.cache[thread_id] = (now, value)
        return dict(value)

    def snapshot(self, thread_id=None, summary=False):
        value = self.cli.snapshot(thread_id=thread_id, summary=summary)
        for thread in value['threads']:
            thread['external'] = True
        return value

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
        with self.lock:
            prior = self.operations.get(operation)
            if prior:
                if prior.get('digest') != digest:
                    raise ControlError('Mã thao tác đã được dùng cho nội dung khác', 409)
                if prior.get('state') == 'complete':
                    return prior['result']
                raise ControlError('Thao tác chưa xác định kết quả; kiểm tra hội thoại trước khi gửi lại', 409)
            capabilities = self.capabilities(thread_id)
            transport = body.get('transport')
            if transport != capabilities.get('transport'):
                raise ControlError('Kết nối phiên đã đổi. Tải lại trước khi gửi.', 409)
            if not capabilities.get('can_send'):
                raise ControlError(capabilities.get('reason') or 'Chưa có kết nối điều khiển', 409)
            if transport == 'desktop' and action != 'send':
                raise ControlError('Desktop chưa cung cấp kết nối trả lời hoặc duyệt yêu cầu.', 409)
            if transport == 'cli-queue' and action != 'send':
                raise ControlError('Hàng đợi CLI chỉ hỗ trợ tin nhắn thường, không phải câu trả lời hoặc Accept.', 409)
            self.operations[operation] = {'at': time.time(), 'digest': digest, 'state': 'sending'}
            self._save()
            try:
                if transport == 'desktop':
                    result = self.desktop.send(thread_id, body.get('text'), operation)
                else:
                    mapped = 'queue' if transport == 'cli-queue' else 'attach' if action == 'connect' else action
                    result = self.cli.perform({**body, 'action': mapped})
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
        self.cli.close()

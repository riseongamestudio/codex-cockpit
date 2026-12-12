"""Contextual notification previews without a native toast, push or live request."""
import queue
import threading
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from request_notice import preview
from notifications import WindowsNotifier

first = {'method': 'item/tool/requestUserInput', 'params': {'questions': [{'question': 'Cho phép bật Public Distribution cho Slack Planka?'}]}}
second = {'method': 'item/tool/requestUserInput', 'params': {'questions': [{'question': 'Bạn muốn xuất bản game nào trước?'}]}}
one, two = preview('Blanka', first), preview('Publisher', second)
assert one['title'] == 'Blanka · Cần trả lời'
assert one['body'] == 'Cho phép bật Public Distribution cho Slack Planka?'
assert two['body'] != one['body'] and two['title'] == 'Publisher · Cần trả lời'
assert preview('Blanka', second)['body'] != one['body'], 'Questions from one chat must remain distinguishable'
request = {'method': 'item/permissions/requestApproval', 'params': {
    'reason': 'Build và cài bản sửa', 'permissions': {'network': None, 'fileSystem': {'entries': [
        {'access': 'read', 'path': {'type': 'path', 'path': r'C:\Users\Owner\Python311'}},
        {'access': 'write', 'path': {'type': 'path', 'path': r'C:\Programs\Cockdex'}}]}}}}
notice = preview('Tool Codex', request)
assert notice['title'] == 'Tool Codex · Xin cấp quyền'
assert notice['body'] == 'Build và cài bản sửa\nĐọc: Python311\nGhi: Cockdex'
assert 'null' not in notice['body'] and 'Truy cập mạng' not in notice['body']
request = {'method': 'mcpServer/elicitation/request', 'params': {'message': 'Allow download from https://docs.google.com?',
    '_meta': {'file_transfer': 'download', 'origin': 'https://docs.google.com'}}}
notice = preview('Publisher', request)
assert notice['title'] == 'Publisher · Duyệt tải tệp'
assert 'docs.google.com' in notice['body'] and notice['body'].count('docs.google.com') == 1
request = {'method': 'item/fileChange/requestApproval', 'item': {'changes': [{'path': 'D:/Game/Foo.cs', 'diff': 'never-send-this-diff'}]}}
assert preview('Game', request)['body'] == 'Tệp: Foo.cs'
request = {'method': 'item/commandExecution/requestApproval', 'params': {
    'command': 'curl -H "Authorization: Bearer sensitive-bearer" https://example.com?access_token=private-value',
    'reason': 'Chạy kiểm tra API'}}
notice = preview('Tool Codex', request)
assert 'sensitive-bearer' not in notice['body'] and 'private-value' not in notice['body']
assert 'Chạy kiểm tra API' in notice['body']
assert 'response-secret' not in preview('Chat', {**first, 'response': {'answer': 'response-secret'}})['body']
long = preview('x' * 400, {'method': 'item/tool/requestUserInput', 'params': {'questions': [{'question': '🙂' * 3000}]}})
assert len(long['title']) <= 160 and len(long['body']) <= 600
assert '\u202e' not in preview('\u202eHidden\nChat', first)['title']
assert preview('', {})['title'] == 'Codex · Cần xử lý'

class Push:
    def __init__(self): self.sent = [];self.removed = []
    def show(self, *args): self.sent.append(args)
    def remove(self, key): self.removed.append(key)

# Inspect the queued Windows payload without starting its worker or PowerShell.
notifier = WindowsNotifier.__new__(WindowsNotifier)
notifier.seen, notifier.jobs, notifier.push = set(), queue.Queue(), Push()
notifier.preferences = lambda: {'questions': True, 'completions': True}
notifier.action_lock, notifier.actions = threading.Lock(), {}
notifier.show('exact-key', 'exact-thread', 'Blanka', first)
toast = notifier.jobs.get_nowait()
assert toast['title'] == one['title'] and toast['body'] == one['body']
assert 'thread=exact-thread' in toast['url'] and 'request=exact-key' in toast['url']
assert notifier.push.sent == [('exact-key', 'exact-thread', one)]
notifier.show('exact-key', 'exact-thread', 'Blanka', first)
assert notifier.jobs.empty() and len(notifier.push.sent) == 1
notifier.remove('exact-key');assert notifier.push.removed == ['exact-key']
print('PASS notification context: distinct chat/question, native permission/path/tool previews, bounded/redacted text, exact deep link, dedupe and matching Windows/FCM copy')

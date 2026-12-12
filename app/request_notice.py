"""Bounded, human-readable request previews shared by Windows and Android."""
import re
from urllib.parse import urlsplit

TITLE_LIMIT = 160
BODY_LIMIT = 600


def plain(value, limit=BODY_LIMIT):
    if not isinstance(value, str):
        return ''
    value = re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', ' ', value)
    # Request context may contain CLI arguments or URLs. Never send credentials
    # or a freeform response to the notification provider/lock screen preview.
    value = re.sub(r'(?i)\bBearer\s+[^\s,;"\']+', 'Bearer [ẩn]', value)
    value = re.sub(r'(?i)((?:access[_-]?token|refresh[_-]?token|api[_-]?key|password|passwd|secret|authorization|client_secret)\s*[=:]\s*["\']?)[^\s,;"\'&]+', r'\1[ẩn]', value)
    value = re.sub(r'\b(?:sk-[A-Za-z0-9_-]{12,}|eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b', '[ẩn]', value)
    value = re.sub(r'\s+', ' ', value).strip()
    return value if len(value) <= limit else value[:limit - 1].rstrip() + '…'


def path_label(value):
    if isinstance(value, str):
        # Preserve folder/file names and case; full paths remain in the card.
        return plain(value.replace('\\', '/').rstrip('/').rsplit('/', 1)[-1], 100)
    if isinstance(value, dict):
        if value.get('type') == 'path':
            return path_label(value.get('path'))
        if value.get('type') == 'glob_pattern':
            return plain(value.get('pattern'), 100)
        if value.get('type') == 'special':
            special = value.get('value') or {}
            return {'root': 'toàn bộ hệ thống tệp', 'project_roots': 'thư mục dự án',
                    'tmpdir': 'thư mục tạm', 'minimal': 'phạm vi tối thiểu'}.get(special.get('kind'), 'phạm vi đặc biệt')
    return ''


def preview(chat_title, request=None):
    request = request if isinstance(request, dict) else {}
    params = request.get('params') or {}
    method = request.get('method', '')
    meta = params.get('_meta') or {}
    heading, lines = 'Cần xử lý', []
    if method == 'item/tool/requestUserInput':
        heading = 'Cần trả lời'
        questions = params.get('questions') or []
        for question in questions[:3]:
            if not isinstance(question, dict):
                continue
            line = plain(question.get('question') or question.get('header'), 400)
            if line:
                lines.append(line)
        if len(questions) > 3:
            lines.append('Và ' + str(len(questions) - 3) + ' câu hỏi khác')
    elif method == 'mcpServer/elicitation/request':
        heading = {'download': 'Duyệt tải tệp', 'upload': 'Duyệt gửi tệp'}.get(meta.get('file_transfer'),
                    'Duyệt công cụ' if meta.get('codex_approval_kind') == 'mcp_tool_call' else 'Cần thông tin')
        message = plain(params.get('message'))
        if message:
            lines.append(message)
        elif meta.get('tool_title') or meta.get('tool_name'):
            lines.append(plain(meta.get('tool_title') or meta.get('tool_name')))
        origin = meta.get('origin')
        if isinstance(origin, str):
            try:
                host = urlsplit(origin).hostname
                if host and not any(host in line for line in lines):
                    lines.append('Nguồn: ' + host)
            except ValueError:
                pass
    elif method == 'item/permissions/requestApproval':
        heading = 'Xin cấp quyền'
        reason = plain(params.get('reason'), 350)
        if reason:
            lines.append(reason)
        for category, value in (params.get('permissions') or {}).items():
            if not isinstance(value, dict):
                continue
            if category == 'network' and value.get('enabled') is True:
                lines.append('Truy cập mạng')
            elif category in ('fileSystem', 'file_system'):
                entries = value.get('entries') or []
                for access, label in [('read', 'Đọc'), ('write', 'Ghi'), ('deny', 'Chặn')]:
                    paths = list(value.get(access) or []) + [entry.get('path') for entry in entries
                        if isinstance(entry, dict) and entry.get('access') == access]
                    names = list(dict.fromkeys(filter(None, (path_label(path) for path in paths))))
                    if names:
                        lines.append(label + ': ' + ', '.join(names[:4]) + (' (+' + str(len(names) - 4) + ')' if len(names) > 4 else ''))
    elif method == 'item/fileChange/requestApproval':
        heading = 'Duyệt sửa tệp'
        if params.get('reason'):
            lines.append(plain(params['reason'], 350))
        changes = request.get('item', {}).get('changes') or []
        names = [path_label(entry.get('path')) for entry in changes[:4] if isinstance(entry, dict)]
        if any(names):
            lines.append('Tệp: ' + ', '.join(filter(None, names)))
        elif params.get('grantRoot'):
            lines.append('Phạm vi: ' + path_label(params['grantRoot']))
    else:
        heading = 'Duyệt chạy lệnh' if method == 'item/commandExecution/requestApproval' else heading
        reason = plain(params.get('reason'), 350)
        if reason and reason not in ('Bash', 'apply_patch') and not reason.startswith('mcp__'):
            lines.append(reason)
        command = plain(params.get('command'), 350)
        if command and not command.startswith(('{', '[')) and command not in lines:
            lines.append(command)
        if not lines and reason:
            lines.append(reason)
    chat = plain(chat_title, 100) or 'Codex'
    title = plain(chat + ' · ' + heading, TITLE_LIMIT)
    body = '\n'.join(lines)[:BODY_LIMIT].rstrip() or 'Mở chat để xem yêu cầu đang chờ.'
    from notification_actions import public_choices
    return {'title': title, 'body': body, 'actions': public_choices(request)}

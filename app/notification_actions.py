"""Explicit quick choices derived from the exact live native request."""
import copy
from control import ControlError, text
from request_notice import plain


def choices(request):
    method, params, transport = request.get('method'), request.get('params') or {}, request.get('transport')
    if request.get('state', 'pending') != 'pending' or transport == 'desktop-question':
        return []
    result = []
    def add(key, label, response=None, reply=False):
        row = {'id': key, 'label': plain(label, 60)}
        if response is not None:
            row['response'] = response
        if reply:
            row['reply'] = True
        result.append(row)
    if method == 'item/tool/requestUserInput':
        questions = params.get('questions') or []
        if len(questions) != 1 or questions[0].get('isSecret'):
            return []
        question = questions[0]
        for index, option in enumerate((question.get('options') or [])[:3]):
            label = option.get('label') if isinstance(option, dict) else option
            if isinstance(label, str) and label:
                add('option-' + str(index), label, {'answers': {question['id']: {'answers': [label]}}})
        allow_reply = (not question.get('options') or question.get('isOther') is True
                       or transport in {'desktop-async-relay', 'cockdex-human-input'})
        if len(result) < 3 and allow_reply:
            add('reply', 'Trả lời', reply=True)
        if len(result) < 3:
            add('skip', 'Bỏ qua', {'answers': {}})
    elif method == 'item/permissions/requestApproval':
        if transport == 'desktop-permission-hook':
            add('allow', 'Cho phép', {'decision': 'accept'})
            add('deny', 'Từ chối', {'decision': 'decline'})
        else:
            permissions = {k: v for k, v in (params.get('permissions') or {}).items() if v is not None}
            if permissions:
                add('allow', 'Cho phép một lần', {'permissions': permissions, 'scope': 'turn'})
                add('session', 'Trong phiên', {'permissions': permissions, 'scope': 'session'})
            add('deny', 'Từ chối', {'permissions': {}, 'scope': 'turn'})
    elif method == 'mcpServer/elicitation/request':
        schema = params.get('requestedSchema') or {}
        meta = params.get('_meta') or {}
        if params.get('mode') == 'url' or schema.get('type') != 'object' or schema.get('properties'):
            return []
        add('allow', 'Cho phép một lần', {'action': 'accept', 'content': {}})
        offered = meta.get('persist')
        offered = offered if isinstance(offered, list) else [offered]
        if meta.get('codex_approval_kind') == 'mcp_tool_call' and request.get('supports_persistence') is not False:
            scope = 'always' if 'always' in offered else 'session' if 'session' in offered else None
            if scope:
                add(scope, 'Luôn cho phép' if scope == 'always' else 'Trong phiên', {'action': 'accept', 'content': {}, '_meta': {'persist': scope}})
        add('deny', 'Từ chối', {'action': 'decline'})
    elif method in ('item/commandExecution/requestApproval', 'item/fileChange/requestApproval'):
        offered = params.get('availableDecisions')
        allow = lambda choice: not isinstance(offered, list) or choice in offered
        reviewable = method != 'item/fileChange/requestApproval' or bool(request.get('item', {}).get('changes'))
        if reviewable and allow('accept'):
            add('allow', 'Cho phép một lần', {'decision': 'accept'})
        if reviewable and transport != 'desktop-permission-hook' and request.get('supports_extended_approvals') is not False and allow('acceptForSession'):
            add('session', 'Trong phiên', {'decision': 'acceptForSession'})
        if allow('decline'):
            add('deny', 'Từ chối', {'decision': 'decline'})
        if isinstance(offered, list) and 'cancel' in offered and len(result) < 3:
            add('cancel', 'Hủy lượt', {'decision': 'cancel'})
    return result[:3]


def public_choices(request):
    return [{key: value for key, value in item.items() if key != 'response'} for item in choices(request)]


def response(request, choice, answer=None):
    offered = next((item for item in choices(request) if item['id'] == choice), None)
    if offered is None:
        raise ControlError('Lựa chọn không thuộc yêu cầu đang chờ', 409)
    if offered.get('reply'):
        question = request['params']['questions'][0]
        return {'answers': {question['id']: {'answers': [text(answer, 16000)]}}}
    if answer is not None:
        raise ControlError('Lựa chọn này không nhận câu trả lời nhập thêm')
    return copy.deepcopy(offered['response'])

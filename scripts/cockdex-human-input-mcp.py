"""MCP stdio server: return a human's Cockdex answer as a tool result."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

SCHEMA = {'type': 'object', 'properties': {
    'thread_id': {'type': 'string', 'description': 'The exact current Codex Desktop chat UUID.'},
    'questions': {'type': 'array', 'minItems': 1, 'maxItems': 8, 'items': {
        'type': 'object', 'properties': {'title': {'type': 'string', 'maxLength': 1500},
        'options': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 12}},
        'required': ['title'], 'additionalProperties': False}}},
    'required': ['thread_id', 'questions'], 'additionalProperties': False}
TOOL = {'name': 'ask_user', 'description':
        'Ask the human a question through Cockdex on their paired phone or PC, and wait for their actual answer. '
        'Use this for questions when working with Cockdex remote control, instead of request_user_input_async. '
        'Returns answers directly as this tool result; never sends a chat message or grants permissions. '
        'Requires the exact current chat UUID. Do not invent a chat ID or use this as an approval mechanism.',
        'inputSchema': SCHEMA}
write_lock = threading.Lock()
calls = {}


def emit(message):
    with write_lock:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + '\n')
        sys.stdout.flush()


def endpoint(body):
    folder = Path(os.environ['LOCALAPPDATA']) / 'Cockdex'
    legacy = folder.with_name('CodexPoolMonitor')
    # Read-only compatibility; the backend owns the atomic state migration.
    if not folder.exists() and legacy.exists():
        folder = legacy
    key = (folder / 'desktop-permission-hook.key').read_text('ascii')
    if len(key) != 64 or any(char not in '0123456789abcdef' for char in key):
        raise ValueError('Cockdex local integration is not configured.')
    port = int(os.environ.get('COCKDEX_PORT', '8765'))
    if not 1 <= port <= 65535:
        raise ValueError('Invalid Cockdex port.')
    origin = f'http://127.0.0.1:{port}'
    request = urllib.request.Request(origin + '/api/control/human-input',
        json.dumps(body, ensure_ascii=False).encode('utf-8'),
        {'Content-Type': 'application/json', 'Origin': origin, 'X-Cockdex-Hook': key})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=5) as response:
        return json.load(response)


def run_call(call_id, arguments, canceled):
    request = None
    try:
        if not isinstance(arguments, dict) or set(arguments) != {'thread_id', 'questions'}:
            raise ValueError('Expected thread_id and questions.')
        request = {**arguments, 'operation_id': str(uuid.uuid4())}
        created = endpoint({**request, 'action': 'create'})
        request['request_key'] = created['request_key']
        request.pop('questions', None)
        deadline = time.monotonic() + 890
        while not canceled.wait(.5):
            result = endpoint({**request, 'action': 'poll'})
            if not result['pending']:
                emit({'jsonrpc': '2.0', 'id': call_id, 'result': {'content': [
                    {'type': 'text', 'text': json.dumps(result['response'], ensure_ascii=False)}]}})
                return
            if time.monotonic() >= deadline:
                raise TimeoutError('The human has not answered this question before it expired.')
    except Exception as error:
        # Provider responses and integration credentials are never printed.
        reason = str(error) if isinstance(error, (ValueError, TimeoutError)) else 'Cockdex could not complete this question. No answer was submitted.'
        emit({'jsonrpc': '2.0', 'id': call_id, 'result': {
            'isError': True, 'content': [{'type': 'text', 'text': reason}]}})
    finally:
        if request and request.get('request_key'):
            try:
                endpoint({**request, 'action': 'cancel'})
            except Exception:
                pass
        calls.pop(call_id, None)


def main():
    # Windows console codepages are unrelated to the UTF-8 MCP wire format.
    sys.stdin.reconfigure(encoding='utf-8', errors='strict')
    sys.stdout.reconfigure(encoding='utf-8', errors='strict')
    for line in sys.stdin:
        message = None
        try:
            if len(line) > 128 * 1024:
                continue
            message = json.loads(line)
            method, call_id = message.get('method'), message.get('id')
            if method == 'notifications/cancelled':
                event = calls.get(message.get('params', {}).get('requestId'))
                if event:
                    event.set()
                continue
            if call_id is None:
                continue
            if method == 'initialize':
                result = {'protocolVersion': message.get('params', {}).get('protocolVersion', '2024-11-05'),
                          'capabilities': {'tools': {}}, 'serverInfo': {'name': 'cockdex', 'version': '0.1.10'},
                          'instructions': 'For human questions in Cockdex remote workflows, use ask_user with the exact current chat UUID. '
                          'The paired human answer is returned as a tool result. Desktop request_user_input_async questions cannot '
                          'be answered through the Desktop app-tools API. Never treat ask_user as a permission approval.'}
            elif method == 'tools/list':
                result = {'tools': [TOOL]}
            elif method == 'ping':
                result = {}
            elif method == 'tools/call' and message.get('params', {}).get('name') == 'ask_user':
                if call_id in calls or len(calls) >= 8:
                    raise ValueError('Too many outstanding questions.')
                event = threading.Event()
                calls[call_id] = event
                threading.Thread(target=run_call, args=(call_id, message['params'].get('arguments'), event), daemon=True).start()
                continue
            else:
                emit({'jsonrpc': '2.0', 'id': call_id, 'error': {'code': -32601, 'message': 'Method not found'}})
                continue
            emit({'jsonrpc': '2.0', 'id': call_id, 'result': result})
        except (ValueError, TypeError, KeyError):
            emit({'jsonrpc': '2.0', 'id': message.get('id') if isinstance(message, dict) else None,
                  'error': {'code': -32602, 'message': 'Invalid request'}})
    for event in list(calls.values()):
        event.set()


if __name__ == '__main__':
    main()

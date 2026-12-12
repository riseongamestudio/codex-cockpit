"""Exercise a real MCP process and authenticated paired HTTP response end to end."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from uuid import uuid4

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'app'))
with tempfile.TemporaryDirectory() as profile:
    os.environ['LOCALAPPDATA'] = profile
    import server
    from human_input import HumanInput, TRANSPORT
    from permission_hook import create_key
    thread_id = str(uuid4())
    owner = lambda value: {'desktop': True, 'title': 'Question fixture'} if value == thread_id else None
    server.HUMAN_INPUT = HumanInput(owner)
    server.EXTERNAL.human_input = server.HUMAN_INPUT
    create_key(server.CONTROL_FOLDER)
    ticket = server.CONTROL_AUTH.request_pair('a' * 64, 'Fixture phone')
    server.CONTROL_AUTH.approve_pair(ticket['request_id'], 'approve')
    token, csrf = server.CONTROL_AUTH.claim_pair(ticket['request_id'], 'a' * 64)
    server.REMOTE_PROXY_HOSTS.add('cockdex-test.example')
    with server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        env = os.environ | {'COCKDEX_PORT': str(http.server_port), 'PYTHONIOENCODING': 'utf-8'}
        process = subprocess.Popen([sys.executable, str(root / 'scripts/cockdex-human-input-mcp.py')],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8', env=env)
        def write(value):
            process.stdin.write(json.dumps(value, ensure_ascii=False) + '\n')
            process.stdin.flush()
        try:
            write({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
            assert json.loads(process.stdout.readline())['result']['tools'][0]['name'] == 'ask_user'
            write({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'ask_user',
                'arguments': {'thread_id': thread_id, 'questions': [{'title': 'Chọn màu trên điện thoại', 'options': ['Blue', 'Green']}]}}})
            deadline = time.monotonic() + 8
            while not server.HUMAN_INPUT.pending() and time.monotonic() < deadline:
                time.sleep(.02)
            pending, = server.HUMAN_INPUT.pending()
            assert pending['params']['questions'][0]['question'] == 'Chọn màu trên điện thoại'
            assert pending['transport'] == TRANSPORT
            response = {'answers': {'0': {'answers': ['Green']}}}
            body = {'action': 'respond', 'thread_id': thread_id, 'transport': TRANSPORT,
                    'request_key': pending['key'], 'operation_id': str(uuid4()), 'response': response}
            request = urllib.request.Request(f'http://127.0.0.1:{http.server_port}/api/control/external/action',
                json.dumps(body).encode(), {'Content-Type': 'application/json', 'Host': 'cockdex-test.example',
                'Origin': 'https://cockdex-test.example', 'X-Forwarded-Proto': 'https',
                'Cookie': f'monitor_control={token}', 'X-Monitor-CSRF': csrf})
            with urllib.request.urlopen(request, timeout=4) as reply:
                assert json.load(reply)['submitted']
            actual = json.loads(process.stdout.readline())
            assert actual['id'] == 2 and not actual['result'].get('isError')
            assert json.loads(actual['result']['content'][0]['text']) == response
            assert server.HUMAN_INPUT.pending() == []
            try:
                server.HUMAN_INPUT.respond(thread_id, pending['key'], response)
            except server.ControlError as error:
                assert error.status == 409
            else:
                raise AssertionError('A resolved question accepted another answer')
        finally:
            process.stdin.close()
            process.wait(timeout=5)
            assert process.returncode == 0, process.stderr.read()
            http.shutdown()
print('PASS actual MCP tool process: paired HTTP answer -> exact tool result, no chat-message substitution, resolved and duplicate guard')

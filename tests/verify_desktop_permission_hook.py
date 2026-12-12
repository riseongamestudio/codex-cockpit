"""Exercise the Windows hook process and Cockdex HTTP approval flow in isolation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from uuid import uuid4


root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'app'))
with tempfile.TemporaryDirectory() as profile:
    os.environ['LOCALAPPDATA'] = profile
    import server
    from permission_hook import PermissionHook, TRANSPORT, create_key

    thread_id = str(uuid4())
    other_thread_id = str(uuid4())
    turn_id = str(uuid4())
    owner = lambda value: {'desktop': True, 'title': 'Permission fixture'} if value == thread_id else None
    server.PERMISSION_HOOK = PermissionHook(server.CONTROL_FOLDER, owner)
    server.EXTERNAL.permission_hook = server.PERMISSION_HOOK
    key = create_key(server.CONTROL_FOLDER)
    assert key and key == create_key(server.CONTROL_FOLDER)

    with server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as http:
        service = threading.Thread(target=http.serve_forever, daemon=True)
        service.start()
        base = f'http://127.0.0.1:{http.server_port}'
        remote = 'https://cockdex-test.example'
        server.REMOTE_PROXY_HOSTS.add('cockdex-test.example')
        local_token, local_csrf = server.CONTROL_AUTH.login(local=True)
        nonce = uuid4().hex + uuid4().hex
        ticket = server.CONTROL_AUTH.request_pair(nonce, 'Fixture phone')
        server.CONTROL_AUTH.approve_pair(ticket['request_id'], 'approve')
        token, csrf = server.CONTROL_AUTH.claim_pair(ticket['request_id'], nonce)
        headers = {'Host': 'cockdex-test.example', 'Origin': remote, 'X-Forwarded-Proto': 'https',
                   'Cookie': f'monitor_control={token}', 'X-Monitor-CSRF': csrf}

        def call(route, body=None, extra=None):
            request = urllib.request.Request(base + '/api/control/' + route,
                data=None if body is None else json.dumps(body).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'Origin': base, **(extra or {})})
            try:
                with urllib.request.urlopen(request, timeout=4) as reply:
                    return reply.status, json.load(reply)
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)

        event = {'session_id': thread_id, 'turn_id': turn_id, 'hook_event_name': 'PermissionRequest',
                 'cwd': profile, 'tool_name': 'Bash',
                 'tool_input': {'command': 'Write-Output "kiểm thử"', 'description': 'Fixture approval'}}
        active = None
        try:
            assert call('desktop-permission-hook', event)[0] == 403
            assert call('desktop-permission-hook', event, headers | {'X-Cockdex-Hook': key})[0] == 403
            assert call('desktop-permission-hook', event | {'session_id': other_thread_id},
                        {'X-Cockdex-Hook': key}) == (200, {'decision': 'defer'})

            def launch():
                process = subprocess.Popen(
                    ['powershell.exe', '-NoProfile', '-NonInteractive', '-File',
                     str(root / 'scripts/desktop-permission-hook.ps1'), '-Port', str(http.server_port)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                process.stdin.write(json.dumps(event, ensure_ascii=False).encode('utf-8'))
                process.stdin.close()
                return process

            def find_pending(process, exclude=None):
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and process.poll() is None:
                    status, state = call('state?summary=1', extra=headers)
                    assert status == 200
                    for row in state['pending']:
                        if row['transport'] == TRANSPORT and row['key'] != exclude:
                            return row
                    time.sleep(.1)
                details = {'process_exit': process.poll()}
                if process.poll() is not None:
                    stderr = process.stderr.read().decode('utf-8', 'replace').lower()
                    # Classify failures without echoing hook input or secrets.
                    details['execution_policy'] = any(value in stderr for value in
                        ('execution policies', 'execution policy', 'running scripts is disabled', 'unauthorizedaccess'))
                    details['access_denied'] = any(value in stderr for value in ('access is denied', 'permission denied'))
                    details['input_encoding'] = 'inputencoding' in stderr or 'handle is invalid' in stderr
                    details['stderr_bytes'] = len(stderr)
                raise AssertionError('Hook did not become visible to the paired client: ' + json.dumps(details))

            def respond(row, decision, **override):
                body = {'operation_id': str(uuid4()), 'thread_id': thread_id, 'action': 'respond',
                        'request_key': row['key'], 'transport': TRANSPORT, 'response': {'decision': decision}}
                return call('external/action', body | override, headers)

            for choice, result in [('accept', 'allow'), ('decline', 'deny'), ('defer', None)]:
                active = launch()
                row = find_pending(active)
                assert row['params']['command'] == event['tool_input']['command']
                local_decision = {'operation_id': str(uuid4()), 'thread_id': thread_id, 'action': 'respond',
                                  'request_key': row['key'], 'transport': TRANSPORT, 'response': {'decision': 'accept'}}
                assert call('external/action', local_decision, {'Cookie': f'monitor_control={local_token}',
                           'X-Monitor-CSRF': local_csrf})[0] == 403
                assert call('external/action', local_decision, headers | {'Cookie': f'monitor_control={local_token}',
                           'X-Monitor-CSRF': local_csrf})[0] == 403
                assert respond(row, 'cancel')[0] == 400
                assert respond(row, choice, thread_id=other_thread_id)[0] == 409
                assert respond(row, choice) == (200, {'submitted': True})
                active.wait(timeout=5)
                output = active.stdout.read().strip()
                assert active.returncode == 0
                if result:
                    decision = json.loads(output)['hookSpecificOutput']['decision']
                    assert decision['behavior'] == result
                else:
                    assert not output
                active.stdout.close()
                active.stderr.close()
                assert respond(row, choice)[0] == 409

            active = launch()
            canceled = find_pending(active)
            active.terminate()
            active.wait(timeout=4)
            active.stdout.close()
            active.stderr.close()
            deadline = time.monotonic() + 4
            while server.PERMISSION_HOOK.pending() and time.monotonic() < deadline:
                time.sleep(.05)
            assert respond(canceled, 'accept')[0] == 409
            assert server.PERMISSION_HOOK.wait(event, connected=lambda: True, timeout=.02) == 'defer'

            for arguments in [{}, {'command': 'example', 'description': 'Tool argument', 'scope': 'selected'}]:
                event = event | {'tool_name': 'mcp__fixture__update', 'tool_input': arguments}
                active = launch()
                row = find_pending(active)
                assert row['params']['reason'] == event['tool_name']
                assert json.loads(row['params']['command']) == arguments
                assert respond(row, 'accept') == (200, {'submitted': True})
                active.wait(timeout=5)
                assert active.returncode == 0
                assert json.loads(active.stdout.read())['hookSpecificOutput']['decision']['behavior'] == 'allow'
                active.stdout.close()
                active.stderr.close()
            assert server.PERMISSION_HOOK.wait(event | {'tool_name': 'unsupported'}, connected=lambda: True) == 'defer'

            requested = {'network': {'enabled': True}, 'file_system': {'entries': [
                {'access': 'write', 'path': {'type': 'path', 'path': str(Path(profile) / 'fixture.txt')}}]}}
            event = event | {'tool_name': 'request_permissions',
                             'tool_input': {'reason': 'Fixture permissions', 'permissions': requested}}
            for choice, behavior in [('accept', 'allow'), ('decline', 'deny'), ('defer', None)]:
                active = launch()
                row = find_pending(active)
                assert row['method'] == 'item/permissions/requestApproval'
                assert row['params'] == {'reason': 'Fixture permissions', 'permissions': requested, 'scope': 'turn'}
                assert respond(row, choice) == (200, {'submitted': True})
                active.wait(timeout=5)
                output = active.stdout.read().strip()
                assert active.returncode == 0
                if behavior:
                    assert json.loads(output)['hookSpecificOutput']['decision']['behavior'] == behavior
                else:
                    assert not output
                active.stdout.close()
                active.stderr.close()
            for inputs in [{'permissions': {}}, {'permissions': []}, {'permissions': requested, 'reason': 123}]:
                assert server.PERMISSION_HOOK.wait(event | {'tool_input': inputs}, connected=lambda: True) == 'defer'
        finally:
            if active is not None and active.poll() is None:
                active.terminate()
                active.wait(timeout=4)
            server.PERMISSION_HOOK.close()
            http.shutdown()
            service.join(timeout=4)
            server.NOTIFIER.close()
print('PASS: paired UI state to native hook result, command fidelity, exact request, timeout and cancellation')

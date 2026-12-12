"""Windows defaults and actual HTTP preference routing; no OS toasts or FCM."""
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import queue
import secrets
import sys
import tempfile
import threading
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
from control import ControlAuth
from notification_preferences import NotificationPreferences
from notifications import WindowsNotifier

with tempfile.TemporaryDirectory(prefix='cockdex-alert-prefs-') as folder:
    folder = Path(folder)
    prefs = NotificationPreferences(folder)
    assert prefs.snapshot() == {'questions': False, 'completions': False}
    for invalid in ({}, {'questions': 1}, {'unknown': True}):
        try:
            prefs.update(invalid)
            raise AssertionError('Invalid preferences accepted')
        except ValueError:
            pass
    prefs.update({'questions': True})
    assert NotificationPreferences(folder).snapshot() == {'questions': True, 'completions': False}
    copy = prefs.snapshot(); copy['questions'] = False
    assert prefs.snapshot()['questions']
    notices = []
    notifier = WindowsNotifier.__new__(WindowsNotifier)
    notifier.seen, notifier.actions = set(), {}
    notifier.jobs, notifier.action_lock = queue.Queue(), threading.Lock()
    notifier.preferences = prefs.snapshot
    notifier.push = SimpleNamespace(show=lambda *args: notices.append(args), remove=lambda *_: None)
    notifier.show_completed('complete-off', 'thread', 'Done')
    assert notifier.jobs.empty() and len(notices) == 1, 'Desktop off must preserve independent phone delivery'
    notifier.show('question-on', 'thread', 'Choose')
    assert notifier.jobs.get_nowait()['category'] == 'questions'
    prefs.update({'questions': False, 'completions': True})
    notifier.show('question-off', 'thread', 'Choose')
    assert notifier.jobs.empty()
    notifier.show_completed('complete-on', 'thread', 'Done')
    assert notifier.jobs.get_nowait()['category'] == 'completions'
    assert len(notices) == 4

    spec = importlib.util.spec_from_file_location('notification_pref_http_test', ROOT / 'server.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    module.CONTROL_AUTH = ControlAuth(folder / 'auth')
    module.NOTIFICATION_PREFERENCES = NotificationPreferences(folder / 'desktop')
    server = ThreadingHTTPServer(('127.0.0.1', 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    local_host = '127.0.0.1:' + str(server.server_port)
    remote_host = 'paired.test.ts.net:' + str(server.server_port)
    module.REMOTE_PROXY_HOSTS = {remote_host}
    def call(body=None, host=local_host, cookie='', csrf='', route='notification-preferences'):
        headers = {'Host': host, 'Origin': 'http://' + host, 'Content-Type': 'application/json'}
        if cookie: headers['Cookie'] = cookie
        if csrf: headers['X-Monitor-CSRF'] = csrf
        request = Request('http://' + local_host + '/api/control/' + route,
                          None if body is None else json.dumps(body).encode(), headers)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response), response.headers
        except HTTPError as response:
            return response.code, json.load(response), response.headers
    try:
        assert call()[0] == 401
        _, login, headers = call({}, route='login')
        cookie = headers['Set-Cookie'].split(';')[0]
        assert call(cookie=cookie)[1] == {'questions': False, 'completions': False}
        assert call({'questions': True}, cookie=cookie)[0] == 401
        assert call({'questions': True}, cookie=cookie, csrf=login['csrf'])[1] == {'questions': True, 'completions': False}
        nonce = secrets.token_hex(32)
        ticket = module.CONTROL_AUTH.request_pair(nonce, 'Preference fixture')
        module.CONTROL_AUTH.approve_pair(ticket['request_id'], 'approve')
        token, csrf = module.CONTROL_AUTH.claim_pair(ticket['request_id'], nonce)
        remote_cookie = 'monitor_control=' + token
        assert call(host=remote_host, cookie=remote_cookie)[1] == {'questions': True, 'completions': True}
        assert call({'completions': False}, host=remote_host, cookie=remote_cookie, csrf=csrf)[1] == {'questions': True, 'completions': False}
        assert call(cookie=cookie)[1] == {'questions': True, 'completions': False}
        assert call({'questions': False}, host=remote_host, cookie=remote_cookie, csrf=csrf)[1] == {'questions': False, 'completions': False}
        assert call(cookie=cookie)[1]['questions'] is True, 'Phone settings must not change desktop'
        assert call({'questions': 'false'}, host=remote_host, cookie=remote_cookie, csrf=csrf)[0] == 400
        assert call(host=remote_host, cookie=remote_cookie, route='alerts')[1] == {'alerts': []}
        restored = ControlAuth(folder / 'auth')
        assert restored.get_notification_preferences(token) == {'questions': False, 'completions': False}
    finally:
        server.shutdown(); server.server_close()

print('PASS desktop defaults, independent phone delivery, persisted settings, HTTP authentication/CSRF/device isolation and polling opt-out')

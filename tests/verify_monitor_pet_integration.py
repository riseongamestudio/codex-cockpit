"""Native pet integration without starting a GUI, child, backend or real chat."""
from email.message import Message
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
from pet import PetManager, PetPreferences
from control import ControlAuth

class Process:
    def __init__(self):
        self.returncode = None
        self.terminated = False
    def poll(self):
        return self.returncode
    def terminate(self):
        self.terminated, self.returncode = True, 0
    def wait(self, timeout=None):
        return self.returncode
    def kill(self):
        self.terminate()

with tempfile.TemporaryDirectory() as temporary:
    temp = Path(temporary)
    app = temp / 'app'
    pack = app / 'pets' / 'fixture'
    pack.mkdir(parents=True)
    image = Image.new('RGBA', (64, 64), (255, 0, 0, 128))
    image.save(pack / 'fixture.png')
    image.close()
    (pack / 'manifest.json').write_text(json.dumps({'version': 1, 'characters': [
        {'id': 'fixture-a', 'name': 'Fixture A', 'states': {'idle': 'fixture.png'}},
        {'id': 'fixture-b', 'name': 'Fixture B', 'states': {'idle': 'fixture.png'}}]}))
    settings = temp / 'userdata'
    launches = []
    def spawn(command, **kwargs):
        process = Process()
        launches.append((command, kwargs, process))
        return process
    private = {'pet_state': 'thinking', 'messages': ['this must never leave the backend'], 'token': 'private'}
    manager = PetManager(app, settings, lambda: private, popen=spawn)
    manager.show = lambda: None
    assert manager.snapshot()['available'] and not manager.snapshot()['enabled']
    manager.attach(12345)
    assert not launches, 'install/default first start cannot open pet'
    configured = manager.update({'enabled': True, 'character': 'fixture-b', 'reduced_motion': 'on'})
    assert configured['running'] and configured['enabled'] and configured['character'] == 'fixture-b'
    assert len(launches) == 1
    command, options, process = launches[0]
    assert command[-1] == '--pet' and '--backend' not in command
    assert command[-2] == str(app / 'pet.py')
    secret = options['env']['CODEX_COCKPIT_PET_KEY']
    assert secret not in json.dumps(configured) and secret not in (settings / 'pet-settings.json').read_text()
    activity = manager.activity(secret)
    assert activity == {'pet_state': 'thinking', 'pet_config': manager.config(), 'activity': []}
    assert 'private' not in json.dumps(activity) and 'messages' not in activity
    assert manager.activity('wrong') is None and manager.activity('é') is None
    manager.update({'character': 'fixture-a', 'show': True, 'reduced_motion': 'off', 'logical_size': 192})
    assert manager.config()['logical_size'] == 192
    assert len(launches) == 1, 'configuration changes keep the existing pet process'
    for invalid in [{'enabled': 'yes'}, {'character': []}, {'reduced_motion': {}}, {'unknown': True}, {'show': False}, {'logical_size': 500}, {'logical_size': True}]:
        try:
            manager.update(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid pet config was accepted')
    manager.stop()
    assert process.terminated and manager.config()['enabled'] and not manager.snapshot()['running']
    assert manager.activity(secret) is None
    manager.attach(12345)
    assert len(launches) == 2 and manager.snapshot()['running']
    manager.update({'enabled': False})
    assert launches[-1][2].terminated and not manager.config()['enabled']
    manager.attach(12345)
    assert len(launches) == 2
    # Existing drag settings survive API writes, and API choices survive a drag save.
    child_preferences = PetPreferences(settings)
    manager.update({'character': 'fixture-b'})
    child_preferences.save(x=100, y=200, topmost=False)
    assert manager.config()['character'] == 'fixture-b'
    assert PetPreferences(settings).data['x'] == 100
    # Same executable --pet path when frozen; no source command or WebView switch.
    previous_frozen = getattr(sys, 'frozen', None)
    sys.frozen = True
    try:
        manager.update({'enabled': True})
        assert launches[-1][0] == [sys.executable, '--pet']
    finally:
        if previous_frozen is None:
            del sys.frozen
        else:
            sys.frozen = previous_frozen
        manager.stop()
    # Exercise authenticated routes and scoped child-only activity via real handler methods.
    spec = importlib.util.spec_from_file_location('pet_integration_server', ROOT / 'server.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.PET = manager
    m.CONTROL_AUTH = ControlAuth(temp / 'auth', persistent=False)
    token, csrf = m.CONTROL_AUTH.login(local=True)
    cookie = 'monitor_control=' + token
    m.REMOTE_PROXY_HOSTS = {'pet.test.ts.net:19997'}
    def call(path, body=None, auth=False, csrf_value='', host='127.0.0.1:19997', key='', origin=None):
        handler = object.__new__(m.Handler)
        handler.path = path
        handler.headers = Message()
        handler.headers['Host'] = host
        if auth:
            handler.headers['Cookie'] = cookie
        if csrf_value:
            handler.headers['X-Monitor-CSRF'] = csrf_value
        if key:
            handler.headers['X-Cockpit-Pet'] = key
        if body is not None:
            raw = json.dumps(body).encode()
            handler.headers['Content-Type'] = 'application/json'
            handler.headers['Content-Length'] = str(len(raw))
            handler.headers['Origin'] = origin or 'http://' + host
            handler.rfile = io.BytesIO(raw)
            handler.connection = SimpleNamespace(settimeout=lambda _: None)
        handler.client_address = ('127.0.0.1', 1)
        handler.server = SimpleNamespace(server_port=19997, shutdown=lambda: None)
        responses = []
        handler.json = lambda *args, **kwargs: responses.append(args)
        (handler.do_GET if body is None else handler.do_POST)()
        return responses[0]
    assert call('/api/control/pet')[0] == 401
    assert call('/api/control/pet', {'enabled': True}, auth=True)[0] == 401
    assert call('/api/control/pet', {'enabled': True}, auth=True, csrf_value=csrf, origin='http://evil.example')[0] == 403
    assert call('/api/control/pet', {'enabled': True}, auth=True, csrf_value=csrf)[0] == 200
    assert call('/api/control/pet', auth=True)[1]['running']
    child_key = manager.secret
    assert call('/api/control/pet/activity', key=child_key)[0] == 200
    assert call('/api/control/pet/activity', auth=True)[0] == 401, 'regular control cookie cannot replace scoped pet key'
    assert call('/api/control/pet/activity', key=child_key, host='pet.test.ts.net:19997')[0] == 403
    commands = []
    m.PET_ACTIONS = SimpleNamespace(perform=lambda body: commands.append(body) or {'accepted': True})
    assert call('/api/control/pet/action', {'action': 'quick_chat', 'text': 'hello'}, auth=True, csrf_value=csrf)[0] == 401
    assert call('/api/control/pet/action', {'action': 'open_thread', 'thread_id': 'fixture'}, key=child_key)[0] == 200
    assert len(commands) == 1
    assert call('/api/control/pet/action', {'action': 'open_thread'}, key=child_key, host='pet.test.ts.net:19997')[0] == 401
    assert call('/api/control/pet/action', {'action': 'open_thread'}, key=child_key, origin='http://evil.example')[0] == 403
    startup = []
    m.desktop_preferences = lambda: SimpleNamespace(snapshot=lambda: {'enabled': False, 'supported': True},
        update=lambda value, show_window=None: startup.append(value) or {'enabled': value})
    assert call('/api/control/desktop')[0] == 403
    assert call('/api/control/desktop', auth=True)[0] == 200
    assert call('/api/control/desktop', {'startup': True}, auth=True)[0] == 401
    assert call('/api/control/desktop', {'startup': 1}, auth=True, csrf_value=csrf)[0] == 400
    assert call('/api/control/desktop', {'startup': True}, auth=True, csrf_value=csrf, host='pet.test.ts.net:19997')[0] == 403
    assert not startup
    assert call('/api/control/desktop', {'startup': True}, auth=True, csrf_value=csrf)[1]['enabled']
    assert startup == [True]
    assert call('/api/control/desktop/shutdown', {}, auth=True, csrf_value=csrf, host='pet.test.ts.net:19997')[0] == 403
    with m.CONTROL.lock:
        m.CONTROL.threads['fixture'] = {'status': 'running'}
    assert call('/api/control/desktop/shutdown', {}, auth=True, csrf_value=csrf)[0] == 409
    shutdown=call('/api/control/desktop/shutdown', {'force': True}, auth=True, csrf_value=csrf)
    assert shutdown == (200, {'accepted': True, 'pid': os.getpid()})
    with m.CONTROL.lock:
        m.CONTROL.threads.clear()
    reads = []
    m.pet_activity = lambda: {}
    m.PET_NOTICES = SimpleNamespace(read=lambda thread_id, **kwargs: reads.append((thread_id, kwargs)) or True)
    valid_id = '00000000-0000-0000-0000-000000000001'
    assert call('/api/control/pet/read', {'thread_id': valid_id, 'revision': 'answer-one'}, auth=True)[0] == 401
    assert call('/api/control/pet/read', {'thread_id': '../bad', 'revision': 'answer-one'}, auth=True, csrf_value=csrf)[0] == 400
    assert call('/api/control/pet/read', {'thread_id': valid_id, 'revision': 'answer-one'}, auth=True, csrf_value=csrf)[1]['read']
    assert reads == [(valid_id, {'revision': 'answer-one'})]
    assert call('/api/control/pet/runtime-stop', {}, auth=True, csrf_value=csrf, host='pet.test.ts.net:19997')[0] == 403
    assert call('/api/control/pet/runtime-stop', {}, auth=True, csrf_value=csrf)[0] == 200
    assert not manager.snapshot()['running'] and manager.snapshot()['enabled']
    m.NOTIFIER.close()
    manager.stop()
print('PASS pet integration: disabled by default, separate same-exe process, singleton lifecycle, persisted settings, scoped private state, auth/CSRF routes, runtime shutdown.')

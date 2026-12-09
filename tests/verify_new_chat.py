"""New-chat defaults and the narrow native folder chooser; no model/process calls."""
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import Controller, ControlError

with tempfile.TemporaryDirectory(prefix='cockpit-new-chat-') as folder:
    folder = Path(folder)
    controller = Controller(folder / 'control', folder)
    calls = []
    class Runtime:
        def rpc(self, method, params):
            calls.append((method, params))
            if method == 'thread/start':
                return {'thread': {'id': str(uuid.uuid4())}}
            return {}
    controller._connect = lambda: Runtime()
    assert not calls and not (folder / 'control' / 'QuickChats').exists()
    operation = str(uuid.uuid4())
    body = {'operation_id': operation, 'action': 'create', 'text': 'Làm giao diện sạch hơn\nChi tiết'}
    result = controller.perform(body)
    assert controller.perform(body) == result and len(calls) == 1
    thread = controller.threads[result['thread_id']]
    assert thread['title'] == 'Làm giao diện sạch hơn'
    assert Path(thread['cwd']) == (folder / 'control' / 'QuickChats').resolve()
    assert thread['messages'] == [] and thread['status'] == 'idle'
    assert calls[0][0] == 'thread/start', 'Creation does not start a model turn'
    default = controller.perform({'operation_id': str(uuid.uuid4()), 'action': 'create'})
    assert controller.threads[default['thread_id']]['title'] == 'Chat mới'
    controller.perform({'operation_id': str(uuid.uuid4()), 'action': 'send',
                        'thread_id': default['thread_id'], 'text': 'Đây là tin nhắn đầu tiên'})
    assert controller.threads[default['thread_id']]['title'] == 'Đây là tin nhắn đầu tiên'
    assert calls[-1][0] == 'turn/start'
    explicit = controller.perform({'operation_id': str(uuid.uuid4()), 'action': 'create',
                                    'cwd': str(folder), 'title': 'Existing compatible API'})
    assert controller.threads[explicit['thread_id']]['title'] == 'Existing compatible API'
    before = len(calls)
    try:
        controller.perform({'operation_id': str(uuid.uuid4()), 'action': 'create', 'cwd': 'relative/path'})
        raise AssertionError('Relative folder accepted')
    except ControlError:
        pass
    assert len(calls) == before

    loader = importlib.machinery.SourceFileLoader('cockpit_folder_picker_fixture', str(ROOT / 'app' / 'launcher.pyw'))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    launcher = importlib.util.module_from_spec(spec)
    loader.exec_module(launcher)
    class Window:
        url = launcher.URL
        selected = None
        calls = 0
        def get_current_url(self):
            return self.url
        def create_file_dialog(self, kind, **options):
            assert kind == 20 and options == {'allow_multiple': False}
            self.calls += 1
            return self.selected
    picker = launcher.NativeFolderPicker()
    window = Window()
    picker._window = window
    with patch.dict(sys.modules, {'webview': SimpleNamespace(FileDialog=SimpleNamespace(FOLDER=20))}):
        assert picker.pick_folder() is None and window.calls == 1
        window.selected = (str(folder),)
        assert picker.pick_folder() == {'cwd': str(folder.resolve())}
        window.url = 'https://attacker.example/'
        try:
            picker.pick_folder()
            raise AssertionError('Foreign page opened native chooser')
        except RuntimeError:
            pass
        assert window.calls == 2
    assert [name for name in dir(picker) if not name.startswith('_')] == ['pick_folder']
print('PASS: optional safe workspace, first-message title, no model on create, idempotency, native folder cancel/origin and narrow API')

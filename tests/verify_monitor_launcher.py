"""Launcher/tray contract via fake public window API, no native app/backend."""
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]/'app'

class Event:
    def __init__(self):
        self.handlers = []
    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self
    def fire(self):
        return [handler() for handler in self.handlers]

class Window:
    width, height = 1280, 820
    def __init__(self):
        self.events = SimpleNamespace(closing=Event())
        self.calls = []
        self.destroyed = False
    def hide(self):
        self.calls.append('hide')
    def show(self):
        self.calls.append('show')
    def restore(self):
        self.calls.append('restore')
    def destroy(self):
        self.calls.append('destroy')
        if False not in self.events.closing.fire():
            self.destroyed = True

def run_case(ready=True, background=False, scenario=None):
    loader = SourceFileLoader('launcher_contract', str(ROOT / 'launcher.pyw'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    window, options, requests = Window(), {}, []
    class Tray:
        def __init__(self, icon, show, pet, exit):
            self.available = ready
            self.show_callback, self.pet_callback, self.exit_callback = show, pet, exit
        def start(self):
            return ready
    def create(*args, **kwargs):
        options.update(kwargs)
        return window
    webview = SimpleNamespace(create_window=create, settings={}, start=lambda **kw: scenario(module, window, requests))
    module.desktop_request = lambda route, body: requests.append((route, body)) or {'accepted': True}
    with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, {'webview': webview, 'desktop': SimpleNamespace(NativeTray=Tray)}), patch.object(sys, 'argv', ['launcher.pyw'] + (['--background'] if background else [])), patch.object(module.ctypes.windll.shell32, 'SetCurrentProcessExplicitAppUserModelID', lambda *args: None):
        module.APP_DATA, module.BOUNDS = Path(temp), Path(temp) / 'window.json'
        module.open_window()
    return module, window, options, requests

def closing(module, window, requests):
    identity = id(window)
    assert False in window.events.closing.fire()
    assert window.calls == ['hide'] and not requests and not window.destroyed
    module.DESKTOP_TRAY.show_callback()
    assert window.calls[-2:] == ['restore', 'show'] and id(window) == identity
    module.DESKTOP_TRAY.pet_callback()
    assert requests[-1] == ('pet', {'enabled': True, 'show': True})
    requests.clear()
    original_destroy = window.destroy
    def observed_destroy():
        assert module.EXIT_REQUESTED and requests == [('desktop/shutdown', {'force': False})]
        original_destroy()
    window.destroy = observed_destroy
    module.DESKTOP_TRAY.exit_callback()
    assert window.destroyed and module.EXIT_REQUESTED
    module.DESKTOP_TRAY.exit_callback()
    assert len(requests) == 1, 'explicit exit is idempotent'

_, _, options, _ = run_case(scenario=closing)
assert not options['hidden']
_, _, options, _ = run_case(background=True, scenario=lambda m,w,r: None)
assert options['hidden']
def no_tray(module, window, requests):
    assert False not in window.events.closing.fire()
    assert 'hide' not in window.calls
    window.destroy()
    assert window.destroyed
_, _, options, _ = run_case(ready=False, background=True, scenario=no_tray)
assert not options['hidden'], 'background launch cannot disappear when tray unavailable'

def confirm(module, window, requests):
    def request(route, body):
        requests.append((route, body))
        if not body.get('force'):
            raise HTTPError('http://fixture', 409, 'busy', {}, None)
        return {}
    module.desktop_request = request
    with patch.object(module.ctypes.windll.user32, 'MessageBoxW', lambda *args: 7):
        module.DESKTOP_TRAY.exit_callback()
    assert not module.EXIT_REQUESTED and not window.destroyed
    with patch.object(module.ctypes.windll.user32, 'MessageBoxW', lambda *args: 6):
        module.DESKTOP_TRAY.exit_callback()
    assert requests[-1] == ('desktop/shutdown', {'force': True})
    assert module.EXIT_REQUESTED and window.destroyed
run_case(scenario=confirm)
print('PASS launcher tray: close hides/keeps same app, show restores, explicit exit orders backend then destroy, busy confirm, unavailable tray permits close, background requires ready tray.')

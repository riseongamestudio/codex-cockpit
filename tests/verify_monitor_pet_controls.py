"""Native controls behavior with mocked Win32 only: no real window or user input."""
import ctypes
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from pet import NativePet

pack = Path(__file__).resolve().parents[1] / 'app' / 'pets'
from pet import PetLibrary
with tempfile.TemporaryDirectory() as folder:
    instance = NativePet(PetLibrary(pack), folder)
    instance.hwnd, instance.panel = 1, 2
    instance._position_panel = lambda: None
    instance.controls = {'pencil': 3, 'bell': 4, 'collapse': 5, 'edit': 6, 'send': 7, 'status': 8, 'tray': 9}
    calls, labels, posted = [], [], []
    def send(hwnd, message, wparam, lparam):
        calls.append((hwnd, message, wparam, lparam))
        if message == 0x180:
            labels.append(ctypes.wstring_at(lparam))
        return 0
    instance.api = SimpleNamespace(user=SimpleNamespace(
        SendMessageW=send, SetWindowTextW=lambda *args: calls.append(('text', args)),
        PostMessageW=lambda *args: posted.append(args), EnableWindow=lambda *args: None,
        InvalidateRect=lambda *args: calls.append(('invalidate', args)),
        GetKeyState=lambda _: 0, CallWindowProcW=lambda *args: 42))
    payload = {'activity': [
        {'id': 'running', 'title': 'Work', 'status': 'running'},
        {'id': 'ready', 'title': 'Ready', 'status': 'ready'},
        {'id': 'blocked', 'title': 'Failure', 'status': 'blocked'},
        {'id': 'needs', 'title': 'Input', 'status': 'needs_attention'}]}
    instance._tray(payload)
    assert [row['id'] for row in instance.tray_rows] == ['needs', 'blocked', 'ready', 'running']
    assert instance.tray_rows[0]['title'] == 'Input'
    previous = len(calls)
    instance._tray(payload)
    assert len(calls) == previous, 'unchanged status does not rewrite native list controls'
    instance.panel_mode = ''
    assert instance._panel_dimensions() == (132, 36)
    assert instance._panel_hit(24 | (18 << 16)) == 'pencil'
    assert instance._panel_hit(66 | (18 << 16)) == 'bell'
    instance.panel_mode = 'tray'
    assert instance._panel_hit(30 | (60 << 16)) == ('row', 0)
    instance.panel_mode = ''
    submitted = []
    instance._command = lambda action: submitted.append(action)
    instance._panel_proc(2, 0x111, 107 | (1 << 16), 0)
    assert submitted == [{'action': 'open_thread', 'thread_id': 'needs'}]
    layouts = []
    instance._panel_layout = lambda mode: layouts.append(mode)
    instance._panel_proc(2, 0x111, 101, 0)
    instance._panel_proc(2, 0x111, 102, 0)
    instance._panel_proc(2, 0x111, 103, 0)
    assert layouts == ['chat', 'tray', '']
    instance.edit_previous = 123
    assert instance._edit_proc(6, 0x100, 13, 0) == 0
    assert posted[-1] == (2, 0x111, 105, 0), 'Enter sends through native parent command'
    instance.api.user.GetKeyState = lambda _: 0x8000
    assert instance._edit_proc(6, 0x100, 13, 0) == 42, 'Shift+Enter remains a newline'
    instance.api.user.GetKeyState = lambda _: 0
    instance._edit_proc(6, 0x10D, 0, 0)
    assert instance._edit_proc(6, 0x100, 13, 0) == 42, 'IME confirmation must not submit a chat'
    instance._edit_proc(6, 0x10E, 0, 0)
    # Off-thread commands coalesce duplicate clicks and keep an operation id on uncertain retry.
    instance._command = NativePet._command.__get__(instance)
    # Panel geometry is covered separately; this fixture exercises worker submission.
    instance._position_panel = lambda: None
    gate = threading.Event()
    actions = []
    def command(action):
        actions.append((action, threading.get_ident()))
        gate.wait(2)
        raise TimeoutError('fixture uncertain')
    instance.command_supplier = command
    caller = threading.get_ident()
    instance._command({'action': 'quick_chat', 'text': 'explicit fixture gesture'})
    instance._command({'action': 'quick_chat', 'text': 'explicit fixture gesture'})
    gate.set()
    deadline = time.monotonic() + 2
    while instance.command_result is None and time.monotonic() < deadline:
        time.sleep(.005)
    assert len(actions) == 1 and actions[0][1] != caller
    operation = actions[0][0]['operation_id']
    instance.command_busy = False
    instance.command_result = None
    instance._command({'action': 'quick_chat', 'text': 'explicit fixture gesture'})
    deadline = time.monotonic() + 2
    while instance.command_result is None and time.monotonic() < deadline:
        time.sleep(.005)
    assert len(actions) == 2 and actions[1][0]['operation_id'] == operation
    instance.closed = True
print('PASS native pet controls: activity priority, stable rows, exact chat selection, pencil/bell/collapse, Enter/Shift/IME, off-thread guarded actions and retry idempotency.')

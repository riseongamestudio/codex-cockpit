"""Independent native toolbar remains usable while speech occupies the panel."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
from pet import NativePet, PetLibrary

with tempfile.TemporaryDirectory(prefix='pet-toolbar-fixture-') as folder:
    pet = NativePet(PetLibrary(ROOT / 'pets'), folder)
    pet.hwnd, pet.panel, pet.speech_toolbar, pet.visible = 1, 2, 3, True
    pet.controls = {'edit': 4}
    pet.bubble = {'id': 'exact-question', 'title': 'Fixture question', 'status': 'needs_attention'}
    shown, timers, invalidated, focused = [], [], [], []
    pet._position_panel = lambda: None
    pet.api = SimpleNamespace(user=SimpleNamespace(
        ShowWindow=lambda *args: shown.append(args), InvalidateRect=lambda *args: invalidated.append(args),
        KillTimer=lambda *args: timers.append(('kill', args)), SetTimer=lambda *args: timers.append(('set', args)),
        SetForegroundWindow=lambda *args: focused.append(args), SetFocus=lambda *args: None,
        SetCapture=lambda *args: None, ReleaseCapture=lambda: None, TrackMouseEvent=lambda *args: None,
        DefWindowProcW=lambda *args: 0))
    pet._panel_layout('bubble')
    assert (2, 4) in shown and (3, 4) in shown, 'Speech and its independent toolbar are both visible'
    point = 24 | (18 << 16)
    assert pet._panel_hit(point) == 'bubble' and pet._panel_hit(point, '') == 'pencil'
    pet._toolbar_proc(3, 0x200, 0, point)
    assert pet.panel_mode == 'bubble' and pet.toolbar_hover == 'pencil'
    assert timers[-1][0] == 'kill', 'Hover pauses speech expiry without replacing it'
    assert not focused and pet.panel_hover is None
    pet._toolbar_proc(3, 0x2A3, 0, 0)
    assert timers[-1][0] == 'set' and pet.panel_mode == 'bubble'
    pet._toolbar_proc(3, 0x201, 0, point)
    pet._toolbar_proc(3, 0x202, 0, point)
    assert pet.panel_mode == 'chat' and shown[-1] == (3, 0), 'Pencil opens existing chat panel and hides duplicate toolbar'
    pet._panel_layout('bubble')
    bell = 66 | (18 << 16)
    pet._toolbar_proc(3, 0x201, 0, bell)
    pet._toolbar_proc(3, 0x202, 0, bell)
    assert pet.panel_mode == 'tray'
    pet._panel_layout('bubble')
    pet._activate_panel('dismiss')
    assert pet.panel_mode == '' and shown[-2:] == [(2, 4), (3, 0)], 'Dismiss leaves ordinary toolbar in place'
    assert pet._toolbar_proc(3, 0x21, 0, 0) == 3 and not pet.last_error
print('PASS: speech plus independent toolbar, paused expiry on hover, pencil/bell hit routing, no focus steal and dismiss retains toolbar')

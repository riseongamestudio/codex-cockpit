"""Manager reopen races and bounded activity transport, no real pet or IPC."""
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import pet

def until(check):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.01)
    raise AssertionError('Fixture did not finish')

class Process:
    def __init__(self, pid):
        self.pid, self.returncode = pid, None
    def poll(self):
        return self.returncode
    def terminate(self):
        self.returncode = 0
    def wait(self, timeout=None):
        return self.returncode
    kill = terminate

with tempfile.TemporaryDirectory(prefix='cockpit-pet-reopen-') as temporary:
    launches, shown, windows = [], [], set()
    def spawn(*args, **kwargs):
        child = Process(100 + len(launches))
        launches.append(child)
        return child
    manager = pet.PetManager(ROOT / 'app', temporary, popen=spawn)
    manager.preferences.save(enabled=True)
    manager.port = 12345
    manager.process = old = Process(99)
    def show_owned(process):
        if process.pid in windows:
            shown.append(process.pid)
            return True
        return False
    manager._show_owned_window = show_owned
    started = time.perf_counter()
    manager.show()
    worker = manager._show_worker
    for _ in range(12):
        manager.show()
        assert manager._show_worker is worker
    assert time.perf_counter() - started < .5 and not launches, 'Show never waits for retiring child on the caller'
    old.returncode = 0
    until(lambda: len(launches) == 1)
    assert manager.process is launches[0], 'Restart happens only after prior process exits'
    windows.add(manager.process.pid)
    until(lambda: manager._show_worker is None)
    assert shown == [100] and not manager._show_pending
    manager.process.returncode = 0
    time.sleep(.1)
    assert len(launches) == 1, 'Exit alone must not trigger an unwanted restart'
    # Stopping cancels an outstanding show intent, without changing preference.
    manager.process = Process(102)
    manager.show()
    until(lambda: manager._show_worker is not None)
    manager.stop()
    until(lambda: manager._show_worker is None)
    assert len(launches) == 1 and manager.config()['enabled']
    # Window lookup skips unrelated pets/fixtures and activates only owned PID.
    activated = []
    class User:
        def FindWindowExW(self, parent, previous, cls, title):
            return {None: 10, 10: 20, 20: None}[previous]
        def GetWindowThreadProcessId(self, window, result):
            result._obj.value = {10: 999, 20: 102}[window]
            return 1
        def ShowWindow(self, window, mode):
            activated.append(window)
    with patch.object(pet, 'Win32', return_value=SimpleNamespace(user=User())):
        assert pet.PetManager._show_owned_window(manager, Process(102))
        assert activated == [20]
        activated.clear()
        assert not pet.PetManager._show_owned_window(manager, Process(777))
        assert not activated
    # All legitimate ASCII markers + Unicode titles fit; pathological permitted
    # Unicode fields are trimmed before exceeding the shared escaped-JSON cap.
    manager.secret = 'fixture-only'
    manager.activity_provider = lambda: {'messages': ['private'], 'token': 'private', 'activity': [
        {'id': str(index), 'title': 'ế' * 120, 'marker': 'x' * 256, 'status': 'running'} for index in range(64)]}
    payload = manager.activity('fixture-only')
    raw = json.dumps(payload).encode()
    assert 8192 < len(raw) <= pet.MAX_ACTIVITY_BYTES and len(payload['activity']) == 64
    assert pet._read_activity(io.BytesIO(raw)) == payload
    assert b'private' not in raw and b'token' not in raw
    manager.activity_provider = lambda: {'activity': [
        {'id': 'ế' * 128, 'title': 'ế' * 120, 'marker': 'ế' * 256, 'status': 'running'} for _ in range(64)]}
    raw = json.dumps(manager.activity('fixture-only')).encode()
    assert len(raw) <= pet.MAX_ACTIVITY_BYTES
    try:
        pet._read_activity(io.BytesIO(b'x' * (pet.MAX_ACTIVITY_BYTES + 1)))
        raise AssertionError('Oversized state was accepted')
    except ValueError:
        pass
print('PASS: coalesced nonblocking owned-process reopen, no unsolicited restart, stop cancellation, PID-scoped native show and bounded128KiB activity')

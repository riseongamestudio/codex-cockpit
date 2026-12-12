"""Fake registry only: preserve startup opt-out and avoid duplicate renamed entries."""
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from desktop import StartupPreference, RUN_NAME, LEGACY_RUN_NAME


class Registry:
    HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_SZ = 1, 1, 2, 1
    def __init__(self, values): self.values = dict(values)
    def OpenKey(self, *_): return self
    def CreateKeyEx(self, *_): return self
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def QueryValueEx(self, _, name):
        if name not in self.values: raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ
    def SetValueEx(self, _, name, _reserved, _kind, value): self.values[name] = value
    def DeleteValue(self, _, name):
        if name not in self.values: raise FileNotFoundError(name)
        del self.values[name]


command = [sys.executable, '--background']
encoded = subprocess.list2cmdline(command)
for initial, expected in [({}, {}), ({LEGACY_RUN_NAME: encoded}, {RUN_NAME: encoded}),
                          ({LEGACY_RUN_NAME: encoded, RUN_NAME: 'existing canonical command'}, {RUN_NAME: 'existing canonical command'}),
                          ({LEGACY_RUN_NAME: 'unrecognized application'}, {LEGACY_RUN_NAME: 'unrecognized application'})]:
    registry = Registry(initial)
    with tempfile.TemporaryDirectory(prefix='cockdex-startup-') as folder, patch.dict(sys.modules, {'winreg': registry}), patch.object(sys, 'frozen', True, create=True):
        preference = StartupPreference(folder, command)
        assert registry.values == expected, (initial, registry.values, expected)
        assert preference.snapshot()['enabled'] == (expected.get(RUN_NAME) == encoded)
        if RUN_NAME in expected:
            preference.update(False)
            assert RUN_NAME not in registry.values and LEGACY_RUN_NAME not in registry.values
print('PASS Cockdex startup branding: opted-out remains off, legacy entry renamed once, no duplicate or overwrite of an existing canonical command')

with tempfile.TemporaryDirectory(prefix='cockdex-startup-modes-') as folder, patch.dict(sys.modules, {'winreg': Registry({})}), patch.object(sys, 'frozen', True, create=True):
    preference = StartupPreference(folder, command)
    default = preference.ensure_default()
    assert default['enabled'] and not default['show_window']
    assert preference.update(True, True)['show_window']
    assert sys.modules['winreg'].values[RUN_NAME] == subprocess.list2cmdline(command[:-1])
    assert StartupPreference(folder, command).snapshot()['enabled']
    assert preference.update(True, False)['enabled']
    assert sys.modules['winreg'].values[RUN_NAME] == encoded
    preference.update(False)
    assert not StartupPreference(folder, command).ensure_default()['enabled'], 'Keep an explicit opt-out'
print('PASS startup defaults: new profiles start in tray, window mode survives restart, explicit off remains off')

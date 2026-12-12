"""Preserve an existing reviewed Desktop integration during a branding upgrade."""
import json
import os
from pathlib import Path
import tempfile
from app_paths import app_data, integration_data


def migrate_desktop_integration(executable, base=None):
    executable = Path(executable).resolve()
    helper = executable.parent / 'desktop-relay' / 'CodexDesktopRelay.exe'
    if not helper.is_file():
        return False
    root = Path(base) if base is not None else Path(os.environ['LOCALAPPDATA'])
    old_folder = root / 'CodexCockpit' / 'desktop-relay'
    folder = integration_data() / 'desktop-relay' if base is None else integration_data(root) / 'desktop-relay'
    old_plan, new_plan = old_folder / 'review.json', folder / 'review.json'
    if not old_plan.is_file():
        old_plan = app_data(root) / 'desktop-relay' / 'review.json'
    if old_plan.is_file() and not new_plan.exists():
        # Validate the existing owner/engine review; changing paths grants no
        # new capability and never turns a disabled integration on.
        from desktop_relay import load_plan, RelayError
        try:
            plan = load_plan(old_plan)
        except (RelayError, OSError, ValueError, KeyError):
            return False
        plan['registry'] = str(folder / 'active.json')
        plan['proposedCommand'] = [str(helper), '--plan', str(new_plan), '--',
                                  '-c', 'features.code_mode_host=true', 'app-server', '--analytics-default-enabled']
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=folder, suffix='.tmp', delete=False) as out:
            json.dump(plan, out, indent=2)
            temporary = Path(out.name)
        temporary.replace(new_plan)
    if not new_plan.is_file():
        return False
    changed = False
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                current, kind = winreg.QueryValueEx(key, 'CODEX_CLI_PATH')
                if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and current == str(old_folder / 'CodexDesktopRelay.exe'):
                    winreg.SetValueEx(key, 'CODEX_CLI_PATH', 0, winreg.REG_SZ, str(helper))
                    changed = True
        except FileNotFoundError:
            pass
        except OSError:
            # The app remains usable if Windows denies an optional environment
            # migration; an existing CLI setting is never forcibly replaced.
            return True
        if changed:
            import ctypes
            result = ctypes.c_size_t()
            ctypes.windll.user32.SendMessageTimeoutW(0xffff, 0x1a, 0, 'Environment', 2, 2000, ctypes.byref(result))
    return new_plan.is_file()

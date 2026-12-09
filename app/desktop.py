"""Optional Windows tray and explicit per-user startup preference.

Importing this module changes no registry value and creates no window/thread.
The launcher decides whether a successfully installed tray may intercept close.
"""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'CodexCockpit'


class StartupPreference:
    def __init__(self, settings_folder, launch_command=None, *, _registry_key=RUN_KEY):
        self.path = Path(settings_folder) / 'desktop-settings.json'
        self.registry_key = _registry_key
        self.lock = threading.RLock()
        self.error = ''
        if launch_command is None:
            executable = Path(sys.executable).resolve()
            launch_command = ([str(executable), '--background'] if getattr(sys, 'frozen', False)
                              else [str(executable.with_name('pythonw.exe')),
                                    str(Path(__file__).resolve().parent / 'launcher.pyw'), '--background'])
        self.command = self._validate_command(launch_command)

    @staticmethod
    def _validate_command(command):
        if (not isinstance(command, (list, tuple)) or len(command) not in (2, 3)
                or any(not isinstance(part, str) or not part or any(c in part for c in '\0\r\n') for part in command)
                or command[-1] != '--background'):
            raise ValueError('Startup requires the app background launch command')
        executable = Path(command[0])
        if not executable.is_absolute() or not executable.is_file() or executable.suffix.lower() != '.exe':
            raise ValueError('Startup executable must be an existing absolute EXE path')
        if len(command) == 2:
            if executable.resolve() != Path(sys.executable).resolve() or not getattr(sys, 'frozen', False):
                raise ValueError('Frozen startup must launch this executable')
        else:
            launcher = Path(command[1])
            if (executable.name.lower() != 'pythonw.exe' or not launcher.is_absolute()
                    or launcher.name.lower() != 'launcher.pyw' or not launcher.is_file()):
                raise ValueError('Source startup requires pythonw and launcher.pyw')
        return subprocess.list2cmdline(list(command))

    def _requested(self):
        try:
            if self.path.stat().st_size <= 8192:
                data = json.loads(self.path.read_text(encoding='utf-8'))
                return isinstance(data, dict) and data.get('startup_enabled') is True
        except (OSError, ValueError, TypeError):
            pass
        return False

    def snapshot(self):
        with self.lock:
            actual = None
            error = self.error
            supported = os.name == 'nt'
            if supported:
                import winreg
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_READ) as key:
                        value, kind = winreg.QueryValueEx(key, RUN_NAME)
                        actual = value if kind == winreg.REG_SZ and isinstance(value, str) else None
                except FileNotFoundError:
                    pass
                except OSError as failure:
                    error = str(failure)
            matches = actual is not None and actual == self.command
            return {'enabled': matches, 'requested': self._requested(), 'registered': actual is not None,
                    'command_matches': matches, 'supported': supported, 'error': error}

    def update(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError('Startup enabled must be a boolean')
        if os.name != 'nt':
            raise OSError('Windows startup is unavailable')
        import winreg
        with self.lock:
            self.error = ''
            try:
                if enabled:
                    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_SET_VALUE) as key:
                        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, self.command)
                else:
                    try:
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_SET_VALUE) as key:
                            winreg.DeleteValue(key, RUN_NAME)
                    except FileNotFoundError:
                        pass
                self._save(enabled)
            except OSError as failure:
                self.error = str(failure)
                raise
            return self.snapshot()

    def _save(self, enabled):
        data = {}
        try:
            if self.path.stat().st_size <= 8192:
                current = json.loads(self.path.read_text(encoding='utf-8'))
                if isinstance(current, dict):
                    data.update(current)
        except (OSError, ValueError, TypeError):
            pass
        data.update(version=1, startup_enabled=enabled)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             suffix='.tmp', delete=False) as output:
                temporary = output.name
                json.dump(data, output, ensure_ascii=False, separators=(',', ':'))
            os.replace(temporary, self.path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)


class _GUID(ctypes.Structure):
    _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD), ('Data3', wintypes.WORD),
                ('Data4', wintypes.BYTE * 8)]


class _NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND), ('uID', wintypes.UINT),
                ('uFlags', wintypes.UINT), ('uCallbackMessage', wintypes.UINT), ('hIcon', wintypes.HANDLE),
                ('szTip', wintypes.WCHAR * 128), ('dwState', wintypes.DWORD), ('dwStateMask', wintypes.DWORD),
                ('szInfo', wintypes.WCHAR * 256), ('uVersion', wintypes.UINT),
                ('szInfoTitle', wintypes.WCHAR * 64), ('dwInfoFlags', wintypes.DWORD),
                ('guidItem', _GUID), ('hBalloonIcon', wintypes.HANDLE)]


_LRESULT = ctypes.c_ssize_t
_WNDPROC = getattr(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE)(
    _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASS(ctypes.Structure):
    _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', _WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE), ('hIcon', wintypes.HANDLE),
                ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR)]


class _MSG(ctypes.Structure):
    _fields_ = [('hwnd', wintypes.HWND), ('message', wintypes.UINT), ('wParam', wintypes.WPARAM),
                ('lParam', wintypes.LPARAM), ('time', wintypes.DWORD), ('pt', wintypes.POINT),
                ('lPrivate', wintypes.DWORD)]


class NativeTray:
    CALLBACK = 0x8000 + 77

    def __init__(self, icon_path, on_show, on_pet, on_exit, on_error=None):
        self.icon_path = Path(icon_path).resolve()
        self.callbacks = {1001: on_show, 1002: on_pet, 1003: on_exit}
        self.on_error = on_error
        self.available = False
        self.error = ''
        self.hwnd = None
        self.thread = None
        self.ready = threading.Event()
        self.stopping = threading.Event()

    def start(self):
        if os.name != 'nt':
            self.error = 'Windows system tray is unavailable'
            return False
        if self.thread and self.thread.is_alive():
            return self.available
        self.ready.clear()
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name='CockpitNativeTray', daemon=True)
        self.thread.start()
        if not self.ready.wait(3):
            self.error = 'System tray did not become ready'
            self.close()
            return False
        return self.available

    def close(self):
        self.stopping.set()
        if self.hwnd:
            self.user.PostMessageW(self.hwnd, 0x0010, 0, 0)
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)

    def _apis(self):
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.shell = ctypes.WinDLL('shell32', use_last_error=True)
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        signatures = [
            (self.kernel, 'GetModuleHandleW', [wintypes.LPCWSTR], wintypes.HMODULE),
            (self.user, 'RegisterClassW', [ctypes.POINTER(_WNDCLASS)], wintypes.WORD),
            (self.user, 'UnregisterClassW', [wintypes.LPCWSTR, wintypes.HINSTANCE], wintypes.BOOL),
            (self.user, 'CreateWindowExW', [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                wintypes.HINSTANCE, wintypes.LPVOID], wintypes.HWND),
            (self.user, 'DefWindowProcW', [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], _LRESULT),
            (self.user, 'DestroyWindow', [wintypes.HWND], wintypes.BOOL),
            (self.user, 'PostMessageW', [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
            (self.user, 'PostQuitMessage', [ctypes.c_int], None),
            (self.user, 'GetMessageW', [ctypes.POINTER(_MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT], ctypes.c_int),
            (self.user, 'TranslateMessage', [ctypes.POINTER(_MSG)], wintypes.BOOL),
            (self.user, 'DispatchMessageW', [ctypes.POINTER(_MSG)], _LRESULT),
            (self.user, 'RegisterWindowMessageW', [wintypes.LPCWSTR], wintypes.UINT),
            (self.user, 'LoadImageW', [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT], wintypes.HANDLE),
            (self.user, 'DestroyIcon', [wintypes.HANDLE], wintypes.BOOL),
            (self.shell, 'Shell_NotifyIconW', [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATA)], wintypes.BOOL),
            (self.user, 'CreatePopupMenu', [], wintypes.HMENU),
            (self.user, 'AppendMenuW', [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR], wintypes.BOOL),
            (self.user, 'DestroyMenu', [wintypes.HMENU], wintypes.BOOL),
            (self.user, 'GetCursorPos', [ctypes.POINTER(wintypes.POINT)], wintypes.BOOL),
            (self.user, 'SetForegroundWindow', [wintypes.HWND], wintypes.BOOL),
            (self.user, 'TrackPopupMenu', [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, wintypes.HWND, wintypes.LPVOID], wintypes.UINT),
        ]
        for library, name, arguments, result in signatures:
            function = getattr(library, name)
            function.argtypes, function.restype = arguments, result

    def _install_icon(self):
        self.icon_data.uFlags = 1 | 2 | 4  # callback, icon, tooltip
        if not self.shell.Shell_NotifyIconW(0, ctypes.byref(self.icon_data)):
            # Explorer may broadcast more than once while retaining the icon.
            if not self.shell.Shell_NotifyIconW(1, ctypes.byref(self.icon_data)):
                return False
        self.icon_data.uVersion = 4
        self.shell.Shell_NotifyIconW(4, ctypes.byref(self.icon_data))
        return True

    def _invoke(self, command):
        callback = self.callbacks.get(command)
        if callback:
            try:
                callback()
            except Exception as failure:
                self.error = str(failure)
                if self.on_error:
                    try:
                        self.on_error(self.error)
                    except Exception:
                        pass

    def _menu(self):
        menu = self.user.CreatePopupMenu()
        if not menu:
            return
        try:
            for command, label in [(1001, 'Mở Codex Cockpit'), (1002, 'Hiện pet'), (0, ''), (1003, 'Thoát')]:
                self.user.AppendMenuW(menu, 0x800 if not command else 0, command, label)
            point = wintypes.POINT()
            self.user.GetCursorPos(ctypes.byref(point))
            self.user.SetForegroundWindow(self.hwnd)
            command = self.user.TrackPopupMenu(menu, 0x100 | 0x80 | 2, point.x, point.y, 0, self.hwnd, None)
            self.user.PostMessageW(self.hwnd, 0, 0, 0)
            if command:
                self._invoke(command)
        finally:
            self.user.DestroyMenu(menu)

    def _dispatch(self, hwnd, message, wparam, lparam):
        if message == self.taskbar_created:
            self.available = self._install_icon()
            if not self.available:
                self.error = 'Could not restore the system tray icon'
                if self.on_error:
                    try:
                        self.on_error(self.error)
                    except Exception:
                        pass
                self._invoke(1001)  # A hidden app must become reachable after tray loss.
            return 0
        if message == self.CALLBACK:
            event = lparam & 0xffff
            if event in (0x400, 0x401, 0x203):
                self._invoke(1001)
            elif event in (0x7b, 0x205):
                self._menu()
            return 0
        if message == 0x10:
            self.user.DestroyWindow(hwnd)
            return 0
        if message == 2:
            self.available = False
            self.shell.Shell_NotifyIconW(2, ctypes.byref(self.icon_data))
            self.user.PostQuitMessage(0)
            return 0
        return self.user.DefWindowProcW(hwnd, message, wparam, lparam)

    def _run(self):
        icon = None
        registered = False
        try:
            self._apis()
            self.taskbar_created = self.user.RegisterWindowMessageW('TaskbarCreated')
            self.instance = self.kernel.GetModuleHandleW(None)
            self.class_name = 'CodexCockpitTray_%d_%x' % (os.getpid(), id(self))
            self.procedure = _WNDPROC(self._dispatch)
            window_class = _WNDCLASS(lpfnWndProc=self.procedure, hInstance=self.instance,
                                     lpszClassName=self.class_name)
            if not self.user.RegisterClassW(ctypes.byref(window_class)):
                raise ctypes.WinError(ctypes.get_last_error())
            registered = True
            icon = self.user.LoadImageW(None, str(self.icon_path), 1, 0, 0, 0x10 | 0x40)
            if not icon:
                raise OSError('Could not load the tray icon')
            self.icon_data = _NOTIFYICONDATA(cbSize=ctypes.sizeof(_NOTIFYICONDATA), uID=1,
                                             uCallbackMessage=self.CALLBACK, hIcon=icon, szTip='Codex Cockpit')
            self.hwnd = self.user.CreateWindowExW(0, self.class_name, 'Codex Cockpit', 0,
                                                  0, 0, 0, 0, None, None, self.instance, None)
            if not self.hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
            self.icon_data.hWnd = self.hwnd
            if self.stopping.is_set():
                return
            if not self._install_icon():
                raise OSError('Could not create the system tray icon')
            self.available = True
            self.ready.set()
            message = _MSG()
            while True:
                result = self.user.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result <= 0:
                    break
                self.user.TranslateMessage(ctypes.byref(message))
                self.user.DispatchMessageW(ctypes.byref(message))
        except Exception as failure:
            self.error = str(failure)
            if self.available:
                if self.on_error:
                    try:
                        self.on_error(self.error)
                    except Exception:
                        pass
                self._invoke(1001)
        finally:
            self.available = False
            if self.hwnd:
                self.shell.Shell_NotifyIconW(2, ctypes.byref(self.icon_data))
                self.user.DestroyWindow(self.hwnd)
                self.hwnd = None
            if icon:
                self.user.DestroyIcon(icon)
            if registered:
                self.user.UnregisterClassW(self.class_name, self.instance)
            self.ready.set()

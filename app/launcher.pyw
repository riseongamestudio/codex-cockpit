"""Codex Cockpit: native Windows window hosting WebView2, never a browser tab."""
import ctypes
import base64
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode
import socket
import secrets
import platform
import subprocess
import sys
import threading
import time
import urllib.request

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
URL = "http://127.0.0.1:8765/"
APP_DATA = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "CodexPoolMonitor"
BOUNDS = APP_DATA / "window.json"


def listening():
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", 8765)) == 0


def healthy():
    try:
        with urllib.request.urlopen(URL, timeout=2) as response:
            return response.status == 200 and b"<title>Codex Cockpit</title>" in response.read(1024)
    except (OSError, ValueError):
        return False


def start_server():
    if listening():
        if not healthy():
            raise RuntimeError("Cổng 8765 đang được một ứng dụng khác sử dụng.")
        return
    runner = Path(sys.executable)
    if runner.name.lower() == "python.exe":
        runner = runner.with_name("pythonw.exe")
    command = ([str(runner), "--backend", "--port", "8765"] if getattr(sys, 'frozen', False)
               else [str(runner), "-I", str(HERE / "server.py"), "--port", "8765"])
    subprocess.Popen(
        command,
        cwd=str(HERE), creationflags=0x00000008 | 0x00000200 | 0x08000000,
        close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if healthy():
            return
        time.sleep(0.15)
    raise RuntimeError("Cockpit chưa khởi động được. Hãy mở lại ứng dụng.")


def launch_url():
    if len(sys.argv) > 1:
        uri = urlsplit(sys.argv[1])
        if uri.scheme == 'codexpoolmonitor' and uri.netloc == 'settings':
            query = parse_qs(uri.query, max_num_fields=1)
            return URL + '#settings=pet' if query.get('section') == ['pet'] else URL
        if uri.scheme == 'codexpoolmonitor' and uri.netloc == 'request':
            query = parse_qs(uri.query, max_num_fields=3)
            thread = query.get('thread', [''])[0]
            import uuid
            try:
                uuid.UUID(thread)
            except ValueError:
                return URL
            if query.get('view', [''])[0] == 'session':
                return URL + '#' + urlencode({'s': thread})
            return URL + '#' + urlencode({'control': thread, 'request': query.get('request', [''])[0][:100]})
    return URL


def register_protocol():
    import winreg
    runner = Path(sys.executable)
    if not getattr(sys, 'frozen', False) and runner.name.lower() == 'python.exe':
        runner = runner.with_name('pythonw.exe')
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\Classes\codexpoolmonitor') as key:
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, 'URL:Codex Cockpit')
        winreg.SetValueEx(key, 'URL Protocol', 0, winreg.REG_SZ, '')
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\Classes\codexpoolmonitor\shell\open\command') as key:
        command = ('"' + str(runner) + '" "%1"' if getattr(sys, 'frozen', False)
                   else '"' + str(runner) + '" "' + str(HERE / 'launcher.pyw') + '" "%1"')
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, command)


def desktop_pet(resume=False):
    """Tie pet visibility to the desktop lifecycle without changing its setting."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    origin = URL.rstrip('/')
    def call(route, body=None, cookie='', csrf=''):
        headers = {'Origin': origin}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        if cookie:
            headers['Cookie'] = cookie
        if csrf:
            headers['X-Monitor-CSRF'] = csrf
        request = urllib.request.Request(origin + '/api/control/' + route,
                                         data=None if body is None else json.dumps(body).encode(), headers=headers)
        with opener.open(request, timeout=2) as response:
            return json.load(response), response.headers
    try:
        auth, headers = call('login', {})
        cookie = headers['Set-Cookie'].split(';')[0]
        if resume:
            state, _ = call('pet', cookie=cookie)
            if state['enabled']:
                call('pet', {'show': True}, cookie, auth['csrf'])
        else:
            call('pet/runtime-stop', {}, cookie, auth['csrf'])
    except (OSError, ValueError, KeyError, TypeError):
        logging.warning('Could not update desktop pet lifecycle')


def desktop_request(route, body):
    """Private loopback command used by explicit native tray actions."""
    from http.cookiejar import CookieJar
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar()))
    origin = URL.rstrip('/')
    def call(path, value, csrf=''):
        headers = {'Origin': origin, 'Content-Type': 'application/json'}
        if csrf:
            headers['X-Monitor-CSRF'] = csrf
        request = urllib.request.Request(origin + '/api/control/' + path, json.dumps(value).encode(), headers)
        with opener.open(request, timeout=4) as response:
            return json.load(response)
    auth = call('login', {})
    return call(route, body, auth['csrf'])


class NativeFolderPicker:
    """One explicit native chooser; no paths or commands accepted from JS."""
    def __init__(self):
        self._window = None
        self._picking = threading.Lock()

    def pick_folder(self):
        window = self._window
        if window is None:
            raise RuntimeError('Cửa sổ chưa sẵn sàng.')
        current = urlsplit(window.get_current_url() or '')
        expected = urlsplit(URL)
        if (current.scheme, current.netloc, current.path) != (expected.scheme, expected.netloc, expected.path):
            raise RuntimeError('Chỉ chọn thư mục từ ứng dụng trên máy tính.')
        if not self._picking.acquire(blocking=False):
            return None
        try:
            import webview
            chosen = window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=False)
            if not chosen:
                return None
            folder = Path(chosen[0]).resolve(strict=True)
            if not folder.is_dir():
                raise RuntimeError('Thư mục không tồn tại.')
            return {'cwd': str(folder)}
        finally:
            self._picking.release()


def open_window():
    global DESKTOP_TRAY, EXIT_REQUESTED
    # Dependencies are local to this app; do not alter the user's Python environment.
    sys.path.insert(0, str(HERE / "runtime"))
    import webview

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CodexPoolMonitor.Desktop")
    options = dict(width=1280, height=820, min_size=(760, 540))
    try:
        saved = json.loads(BOUNDS.read_text(encoding="utf-8"))
        options["width"] = max(760, min(2560, int(saved["width"])))
        options["height"] = max(540, min(1600, int(saved["height"])))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    window = None
    def show_window():
        if window:
            window.restore()
            window.show()
    def show_pet():
        desktop_request('pet', {'enabled': True, 'show': True})
    def exit_app():
        global EXIT_REQUESTED
        if EXIT_REQUESTED:
            return
        try:
            try:
                desktop_request('desktop/shutdown', {'force': False})
            except urllib.error.HTTPError as error:
                if error.code != 409:
                    raise
                choice = ctypes.windll.user32.MessageBoxW(None,
                    'Có tác vụ hoặc câu hỏi đang chờ. Thoát sẽ dừng các tác vụ do Cockpit quản lý.\n\nBạn muốn thoát?',
                    'Codex Cockpit', 0x24)
                if choice != 6:
                    return
                desktop_request('desktop/shutdown', {'force': True})
            EXIT_REQUESTED = True
            if window:
                window.destroy()
        except Exception:
            logging.exception('Could not exit Cockpit')
            ctypes.windll.user32.MessageBoxW(None, 'Chưa thoát được ứng dụng. Hãy thử lại từ menu tray.', 'Codex Cockpit', 0x10)
    try:
        from desktop import NativeTray
        DESKTOP_TRAY = NativeTray(HERE / 'monitor.ico', show_window, show_pet, exit_app)
        tray_ready = DESKTOP_TRAY.start()
    except Exception:
        logging.exception('Could not start system tray')
        tray_ready = False
    folder_picker = NativeFolderPicker()
    window = webview.create_window(
        "Codex Cockpit", launch_url(), **options,
        # Native zoom avoids pywebview's blocking wheel/touch interception.
        background_color="#202020", text_select=True, zoomable=True,
        hidden='--background' in sys.argv[1:] and tray_ready,
        js_api=folder_picker,
    )
    folder_picker._window = window
    if WINDOW_GATE:
        WINDOW_GATE.window = window

    def save_bounds():
        try:
            BOUNDS.write_text(json.dumps({"width": window.width, "height": window.height}), encoding="utf-8")
        except (OSError, TypeError):
            logging.exception("Could not save window size")

    window.events.closing += save_bounds
    def close_to_tray():
        if not EXIT_REQUESTED and DESKTOP_TRAY and DESKTOP_TRAY.available:
            window.hide()
            return False
    window.events.closing += close_to_tray
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    webview.start(
        gui="edgechromium", debug=False, private_mode=False,
        user_agent="CodexCockpit/0.1.5 CodexCockpitDevice/" + base64.urlsafe_b64encode(platform.node().encode("utf-8")).decode("ascii").rstrip("="),
        storage_path=str(APP_DATA / "WebView2"), icon=str(HERE / "monitor.ico"),
    )


class WindowGate:
    """One native renderer per user; later launches activate the existing window."""
    def __init__(self):
        from multiprocessing.connection import Client, Listener
        self.window = None
        self.handle = None
        self.listener = None
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        self.kernel.CreateMutexW.restype = ctypes.c_void_p
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        ctypes.set_last_error(0)
        self.handle = self.kernel.CreateMutexW(None, False, 'Local\\CodexPoolMonitor.NativeWindow')
        if not self.handle:
            raise OSError('Không tạo được khoá cửa sổ Cockpit')
        existed = ctypes.get_last_error() == 183
        key_file = APP_DATA / 'window-ipc.key'
        pipe = r'\\.\pipe\CodexPoolMonitor.NativeWindow'
        if existed:
            self.primary = False
            for _ in range(30):
                try:
                    key = key_file.read_bytes()
                    with Client(pipe, family='AF_PIPE', authkey=key) as client:
                        client.send(launch_url())
                    return
                except (OSError, EOFError):
                    time.sleep(.1)
            logging.warning('Existing Monitor window did not answer activation')
            return
        self.primary = True
        # Exclusive native-instance mutex makes replacing this per-launch key safe.
        key = secrets.token_bytes(32)
        key_file.write_bytes(key)
        self.listener = Listener(pipe, family='AF_PIPE', authkey=key)
        def receive():
            while self.listener:
                try:
                    with self.listener.accept() as client:
                        if not client.poll(2):
                            continue
                        url = client.recv()
                    if not isinstance(url, str) or len(url) > 1000 or not url.startswith(URL):
                        continue
                    for _ in range(100):
                        if self.window:
                            break
                        time.sleep(.05)
                    if self.window:
                        fragment = urlsplit(url).fragment
                        if fragment:
                            self.window.evaluate_js('location.hash = ' + json.dumps(fragment))
                        self.window.restore()
                        self.window.show()
                except Exception:
                    if not self.listener:
                        return
                    logging.exception('Could not activate Monitor window')
        threading.Thread(target=receive, daemon=True, name='monitor-window-ipc').start()

    def close(self):
        if self.listener:
            listener = self.listener
            self.listener = None
            listener.close()
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


WINDOW_GATE = None
DESKTOP_TRAY = None
EXIT_REQUESTED = False


def main():
    global WINDOW_GATE
    if sys.argv[1:] == ['--pet']:
        from pet import child_main
        return child_main()
    APP_DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.WARNING,
        handlers=[RotatingFileHandler(APP_DATA / "launcher.log", maxBytes=100_000, backupCount=1, encoding="utf-8")],
    )
    try:
        WINDOW_GATE = WindowGate()
        if not WINDOW_GATE.primary:
            return 0
        register_protocol()
        try:
            from notifications import install_shortcut, register_shortcut_app_id
            runner = Path(sys.executable)
            if runner.name.lower() == 'python.exe':
                runner = runner.with_name('pythonw.exe')
            arguments = '' if getattr(sys, 'frozen', False) else '"' + str(HERE / 'launcher.pyw') + '"'
            install_shortcut(HERE, runner, arguments)
            register_shortcut_app_id()
        except OSError:
            logging.exception('Could not register Monitor notification identity')
        start_server()
        desktop_pet(resume=True)
        open_window()
        return 0
    except Exception as error:
        logging.exception("Desktop startup failed")
        ctypes.windll.user32.MessageBoxW(
            None, "Không mở được Codex Cockpit.\n\n" + str(error), "Codex Cockpit", 0x10,
        )
        return 1
    finally:
        if DESKTOP_TRAY:
            DESKTOP_TRAY.close()
        if WINDOW_GATE and WINDOW_GATE.primary:
            desktop_pet(resume=False)
        if WINDOW_GATE:
            WINDOW_GATE.close()


if __name__ == "__main__":
    raise SystemExit(main())

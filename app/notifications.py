"""Windows Action Center notifications, independent of WebView lifetime."""
import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
from urllib.parse import urlencode


def install_shortcut(root, executable, arguments=''):
    """Install the portable app's own shortcut without launching a shell."""
    if os.name != 'nt':
        return
    import ctypes
    import uuid
    class Guid(ctypes.Structure):
        _fields_ = [('data', ctypes.c_ubyte * 16)]
    guid = lambda value: Guid.from_buffer_copy(uuid.UUID(value).bytes_le)
    ole = ctypes.OleDLL('ole32')
    initialized = ole.CoInitializeEx(None, 2) in (0, 1)
    pointer = ctypes.c_void_p()
    persisted = ctypes.c_void_p()
    target = Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/Codex Cockpit.lnk'
    target.parent.mkdir(parents=True, exist_ok=True)
    clsid, iid = guid('00021401-0000-0000-c000-000000000046'), guid('000214f9-0000-0000-c000-000000000046')
    try:
        result = ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(pointer))
        if result < 0:
            raise OSError('Could not create Codex Cockpit shortcut')
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        for slot, value in [(20, str(executable)), (11, arguments), (9, str(root)), (7, 'Codex Cockpit')]:
            result = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_wchar_p)(table[slot])(pointer, value)
            if result < 0:
                raise OSError('Could not configure Codex Cockpit shortcut')
        ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int)(table[17])(pointer, str(Path(root) / 'monitor.ico'), 0)
        persist_iid = guid('0000010b-0000-0000-c000-000000000046')
        result = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p))(table[0])(pointer, ctypes.byref(persist_iid), ctypes.byref(persisted))
        if result < 0:
            raise OSError('Could not save Codex Cockpit shortcut')
        persist_table = ctypes.cast(persisted, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        result = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int)(persist_table[6])(persisted, str(target), 1)
        if result < 0:
            raise OSError('Could not save Codex Cockpit shortcut')
    finally:
        if persisted:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(persist_table[2])(persisted)
        if pointer:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(pointer)
        if initialized:
            ole.CoUninitialize()


def register_shortcut_app_id():
    """Set the AUMID on the existing Start Menu shortcut via IPropertyStore."""
    if os.name != 'nt':
        return
    import ctypes
    import uuid
    shortcut = Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/Codex Cockpit.lnk'
    if not shortcut.exists():
        raise OSError('Missing Monitor Start Menu shortcut')
    class Guid(ctypes.Structure):
        _fields_ = [('data', ctypes.c_ubyte * 16)]
    class PropertyKey(ctypes.Structure):
        _fields_ = [('fmtid', Guid), ('pid', ctypes.c_ulong)]
    class VariantData(ctypes.Union):
        _fields_ = [('pointer', ctypes.c_void_p), ('padding', ctypes.c_ulonglong * 2)]
    class Variant(ctypes.Structure):
        _fields_ = [('vt', ctypes.c_ushort), ('reserved', ctypes.c_ushort * 3), ('data', VariantData)]
    guid = lambda value: Guid.from_buffer_copy(uuid.UUID(value).bytes_le)
    ole = ctypes.OleDLL('ole32')
    initialized = ole.CoInitializeEx(None, 2) in (0, 1)
    pointer = ctypes.c_void_p()
    shell = ctypes.OleDLL('shell32')
    get_store = shell.SHGetPropertyStoreFromParsingName
    get_store.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p)]
    get_store.restype = ctypes.c_long
    iid = guid('886d8eeb-8cf2-4446-8d02-cdba1dbdcf99')
    try:
        get_store(str(shortcut), None, 2, ctypes.byref(iid), ctypes.byref(pointer))
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PropertyKey), ctypes.POINTER(Variant))(table[6])
        commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(table[7])
        key = PropertyKey(guid('9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3'), 5)
        buffer = ctypes.create_unicode_buffer('CodexPoolMonitor.Desktop')
        value = Variant()
        value.vt, value.data.pointer = 31, ctypes.cast(buffer, ctypes.c_void_p).value
        for result in (set_value(pointer, ctypes.byref(key), ctypes.byref(value)), commit(pointer)):
            if result < 0:
                raise OSError('Could not register toast shortcut')
    finally:
        if pointer:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(pointer)
        if initialized:
            ole.CoUninitialize()


class WindowsNotifier:
    def __init__(self, root):
        self.root = Path(root)
        self.jobs = queue.Queue()
        self.seen = set()
        self.error = ''
        self.worker = threading.Thread(target=self._run, daemon=True, name='monitor-notifications')
        self.worker.start()

    def show(self, key, thread_id, title):
        if key in self.seen:
            return
        self.seen.add(key)
        url = 'codexpoolmonitor://request?' + urlencode({'thread': thread_id, 'request': key})
        self.jobs.put({'action': 'show', 'tag': hashlib.sha256(key.encode()).hexdigest()[:16],
                       'title': 'Codex Cockpit cần bạn trả lời', 'body': title[:160], 'url': url})

    def remove(self, key):
        self.jobs.put({'action': 'remove', 'tag': hashlib.sha256(key.encode()).hexdigest()[:16]})

    def _run(self):
        while True:
            payload = self.jobs.get()
            if payload is None:
                return
            if os.name != 'nt':
                continue
            try:
                encoded = base64.b64encode(json.dumps(payload).encode('utf-8')).decode('ascii')
                result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                                         '-File', str(self.root / 'toast.ps1'), '-Payload', encoded],
                                        capture_output=True, timeout=15, creationflags=0x08000000)
                if result.returncode:
                    self.error = 'Windows chưa cho phép thông báo của Monitor.'
                else:
                    self.error = ''
            except (OSError, subprocess.TimeoutExpired):
                self.error = 'Không gửi được thông báo Windows.'

    def close(self):
        self.jobs.put(None)

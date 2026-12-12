"""Graceful updater shutdown protocol, with no live process or named-pipe use."""
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1] / 'app'
loader = SourceFileLoader('desktop_quit_fixture', str(ROOT / 'launcher.pyw'))
module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(module)


def quit_case(reply=None, *, mutex=True, error=2, connected=True, old=False,
              listening=False, owner_wait=0, connect_block=None):
    events = []
    kernel = MagicMock()
    kernel.OpenMutexW.return_value = 11 if mutex else 0
    kernel.OpenProcess.return_value = 12
    kernel.WaitForSingleObject.side_effect = lambda *args: events.append('owner exit wait') or owner_wait
    kernel.CloseHandle.side_effect = lambda handle: events.append(('close', handle))
    client = MagicMock()
    client.__enter__.return_value = client
    client.poll.return_value = connected
    client.recv.side_effect = EOFError() if old else None
    client.recv.return_value = reply
    client.send.side_effect = lambda payload: events.append(('command', payload))

    def connect(*args, **kwargs):
        events.append(('authenticated', kwargs['authkey']))
        if connect_block:
            connect_block.wait(1)
        return client

    with tempfile.TemporaryDirectory(prefix='cockdex-quit-') as directory:
        folder = Path(directory)
        (folder / 'window-ipc.key').write_bytes(b'isolated-fixture-auth-key')
        with patch.object(module, 'APP_DATA', folder), \
             patch.object(module.ctypes, 'WinDLL', return_value=kernel), \
             patch.object(module.ctypes, 'get_last_error', return_value=error), \
             patch('multiprocessing.connection.Client', side_effect=connect), \
             patch.object(module, 'listening', side_effect=lambda: events.append('backend port check') or listening):
            result = module.quit_existing(timeout=.08)
        if connect_block:
            connect_block.set()
    return result, events


code, events = quit_case(mutex=False)
assert code == 0 and events == ['backend port check'], 'Absent app must not create an IPC key/mutex/backend'
assert quit_case(mutex=False, listening=True)[0] == 3, 'Orphan backend is not confirmed stopped'
assert quit_case(mutex=False, error=5)[0] == 3, 'Access denied is not absence'
assert quit_case(old=True)[0] == 4, 'Old launcher must fail explicitly without fallback/show'
assert quit_case(reply={'status': 'busy'})[0] == 2
assert quit_case(reply={'status': 'unsupported'})[0] == 4
assert quit_case(reply={'status': 'error'})[0] == 3
assert quit_case(reply={'status': 'accepted', 'pid': True})[0] == 3
assert quit_case(reply={'status': 'accepted', 'pid': 999})[0] == 3, 'Missing backend identity cannot prove complete shutdown'
assert quit_case(reply={'status': 'accepted', 'pid': 999, 'backend_pid': True})[0] == 3
assert quit_case(reply={'status': 'accepted', 'pid': 999, 'backend_absent': True}, owner_wait=258)[0] == 3
assert quit_case(reply={'status': 'accepted', 'pid': 999, 'backend_absent': True}, listening=True)[0] == 3
code, events = quit_case(reply={'status': 'accepted', 'pid': 999, 'backend_pid': 998})
assert code == 0
assert ('authenticated', b'isolated-fixture-auth-key') in events
assert ('command', {'command': 'quit', 'version': 1}) in events
assert events.index('owner exit wait') < events.index('backend port check'), 'Ack alone is not shutdown confirmation'
assert events.count('owner exit wait') == 2, 'Must await both owner and backend, not just closed port'
assert quit_case(connect_block=threading.Event())[0] == 3, 'Blocked authentication must remain bounded'

# CLI dispatch precedes all migration, protocol/registry, backend and UI work.
with patch.object(sys, 'argv', ['Cockdex.exe', '--quit']), \
     patch.object(module, 'quit_existing', return_value=2) as command, \
     patch.object(module, 'migrate_app_data', side_effect=AssertionError('migration')), \
     patch.object(module, 'notification_tap', side_effect=AssertionError('notification')), \
     patch.object(module, 'start_server', side_effect=AssertionError('backend')), \
     patch.object(module, 'WindowGate', side_effect=AssertionError('activation')):
    assert module.main() == 2
    command.assert_called_once_with()

entry_spec=importlib.util.spec_from_file_location('quit_entry_fixture',ROOT/'main.py')
entry=importlib.util.module_from_spec(entry_spec)
entry_spec.loader.exec_module(entry)
with patch.object(sys,'argv',['Cockdex.exe','--quit']), \
     patch.object(sys,'frozen',True,create=True), \
     patch.object(entry.multiprocessing,'freeze_support'), \
     patch.object(entry,'webview2_installed',side_effect=AssertionError('Quit must not require WebView2')), \
     patch.dict(sys.modules,{'desktop_launcher':SimpleNamespace(main=lambda:2)}):
    assert entry.main()==2, 'Frozen entry must preserve quit exit code without rendering prerequisite'

print('PASS graceful quit: authenticated protocol; absent/old/busy/error; bounded connection and owner exit; backend confirmation; no activation/migration/startup side effects')

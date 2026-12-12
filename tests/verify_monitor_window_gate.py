"""Native instance arbitration without creating a window or a WebView process."""
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
import threading
import tempfile
import uuid

root=Path(__file__).resolve().parents[1]/'app'
loader=SourceFileLoader('monitor_launcher_test',str(root/'launcher.pyw'))
spec=importlib.util.spec_from_loader(loader.name,loader)
m=importlib.util.module_from_spec(spec)
# Native mutex/pipe behavior stays real, but tests never address a running user app.
source=loader.get_source(loader.name)
assert source.count('Cockdex.NativeWindow') == 2, 'Both canonical IPC names must be isolated from the live app'
source=source.replace('Cockdex.NativeWindow','CockdexTest.'+uuid.uuid4().hex)
exec(compile(source,str(root/'launcher.pyw'),'exec'),m.__dict__)
temporary=tempfile.TemporaryDirectory(prefix='cockdex-window-gate-')
m.APP_DATA=Path(temporary.name)
m.APP_DATA.mkdir(parents=True,exist_ok=True)
opened=threading.Event()
targets=[]
def activate(url):
    targets.append(url)
    opened.set()
first=m.WindowGate(activate)
try:
    assert first.primary
    sys.argv=['launcher.pyw','cockdex://request?thread=00000000-0000-0000-0000-000000000001&request=test']
    second=m.WindowGate(lambda _: None)
    try:
        assert not second.primary
        assert opened.wait(3)
        assert 'control=' in targets[0] and '&request=test' in targets[0]
    finally:second.close()
finally:
    first.close()
    temporary.cleanup()
print('PASS second app launch activates the original window and routes request; no second renderer.')

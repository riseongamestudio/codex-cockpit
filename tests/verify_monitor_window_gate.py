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
source=loader.get_source(loader.name).replace('CodexPoolMonitor.NativeWindow','CodexCockpitTest.'+uuid.uuid4().hex)
exec(compile(source,str(root/'launcher.pyw'),'exec'),m.__dict__)
temporary=tempfile.TemporaryDirectory(prefix='cockpit-window-gate-')
m.APP_DATA=Path(temporary.name)
m.APP_DATA.mkdir(parents=True,exist_ok=True)
class Window:
    def __init__(self):self.event=threading.Event();self.scripts=[]
    def evaluate_js(self,source):self.scripts.append(source)
    def restore(self):pass
    def show(self):self.event.set()
first=m.WindowGate()
try:
    assert first.primary
    first.window=Window()
    sys.argv=['launcher.pyw','codexpoolmonitor://request?thread=00000000-0000-0000-0000-000000000001&request=test']
    second=m.WindowGate()
    try:
        assert not second.primary
        assert first.window.event.wait(3)
        assert 'control' in first.window.scripts[0] or 'thread' in first.window.scripts[0]
    finally:second.close()
finally:
    first.close()
    temporary.cleanup()
print('PASS second app launch activates the original window and routes request; no second renderer.')

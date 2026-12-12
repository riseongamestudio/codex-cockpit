# Standalone opt-in worker CLI. No tray, service, scheduled task or Desktop bootstrap.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH)
app = root / 'app'
datas = [(str(app / name), '.') for name in
         ('relay-protocol-contract.json', 'worker-relay-protocol-contract.json')]
datas += collect_data_files('jsonschema_specifications')
for distribution in ('jsonschema', 'jsonschema-specifications', 'referencing', 'rpds-py', 'attrs'):
    datas += copy_metadata(distribution)

a = Analysis([str(root / 'scripts' / 'cockdex-worker.py')], pathex=[str(app)],
             binaries=[], datas=datas,
             hiddenimports=['worker_events', 'worker_gateway', 'worker_relay', 'desktop_relay',
                            'control', 'form_schema', 'external_urls', 'engine_compatibility',
                            'jsonschema', 'jsonschema_specifications', 'referencing', 'rpds'],
             excludes=['tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'webview'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='CockdexWorker',
          debug=False, strip=False, upx=False, console=True,
          icon=str(app / 'monitor.ico'))

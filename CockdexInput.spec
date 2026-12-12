# Console transport is required for MCP stdio; the parent launches it hidden.
from pathlib import Path

root = Path(SPECPATH)
a = Analysis([str(root / 'scripts' / 'cockdex-human-input-mcp.py')], pathex=[], binaries=[], datas=[],
             hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='CockdexInput', debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=True,
          icon=str(root / 'app' / 'monitor.ico'))

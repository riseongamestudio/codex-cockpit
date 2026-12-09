# Build on Windows x64 with Python 3.11. Only explicit application assets ship.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
app = root / "app"
generated = root / "build" / "generated"
generated.mkdir(parents=True, exist_ok=True)
# runpy source is also compiled as a module so Analysis follows every launcher import.
(generated / "desktop_launcher.py").write_bytes((app / "launcher.pyw").read_bytes())
assets = ["launcher.pyw", "index.html", "control.js", "control.css", "chat-shell.js",
          "chat-shell.css", "view-options.js", "view-options.css", "accounts.js", "accounts.css", "chat-filters.js", "chat-filters.css", "monitor.svg", "monitor.ico", "monitor.png", "toast.ps1"]
missing = [name for name in assets if not (app / name).is_file()]
if missing:
    raise SystemExit("Missing application assets: " + ", ".join(missing))
datas = [(str(app / name), ".") for name in assets]
if (app / "pets").is_dir():
    datas += [(str(app / "pets"), "pets")]
binaries = []
hiddenimports = ["server", "preview", "quota_usage", "control", "notifications", "discovery", "network", "updates",
                 "pet", "pet_actions", "pet_motion", "pet_notifications", "desktop",
                 "external_control", "external_cli", "external_desktop", "desktop_relay"]
for package in ("webview", "pythonnet", "clr_loader", "zeroconf", "ifaddr", "PIL"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden
datas += [(str(root / "build" / "third-party"), "licenses")]
a = Analysis([str(app / "main.py")], pathex=[str(app), str(generated)], binaries=binaries,
             datas=datas, hiddenimports=hiddenimports,
             excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "gi", "wx"],
             module_collection_mode={"zeroconf": "py", "ifaddr": "py"},
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="CodexCockpit",
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False,
          icon=str(app / "monitor.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="CodexCockpit")

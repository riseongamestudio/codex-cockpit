"""Run the frozen backend against an empty temporary user profile, then stop it."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("executable", type=Path)
args = parser.parse_args()
exe = args.executable.resolve(strict=True)
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
with tempfile.TemporaryDirectory(prefix="codex-cockpit-smoke-") as profile:
    env = os.environ.copy()
    for key in ("USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "CODEX_HOME"):
        env[key] = str(Path(profile) / key.lower())
        Path(env[key]).mkdir()
    env["HOMEDRIVE"], env["HOMEPATH"] = os.path.splitdrive(env["USERPROFILE"])
    process = subprocess.Popen([str(exe), "--backend", "--host", "127.0.0.1", "--no-discovery", "--port", str(port)],
                               cwd=profile, env=env, creationflags=0x08000000)
    try:
        deadline = time.monotonic() + 30
        base = f"http://127.0.0.1:{port}"
        while True:
            if process.poll() is not None:
                raise RuntimeError(f"Frozen backend exited early: {process.returncode}")
            try:
                with urllib.request.urlopen(base + "/", timeout=1) as response:
                    html = response.read().decode("utf-8")
                assert "Codex Cockpit" in html, "Unexpected application HTML"
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Frozen backend did not become ready")
                time.sleep(.2)
        for asset in ("/chat-shell.js", "/control.js", "/monitor.svg", "/monitor.ico"):
            with urllib.request.urlopen(base + asset, timeout=5) as response:
                assert response.status == 200 and response.read(), f"Missing asset {asset}"
        with urllib.request.urlopen(base + "/api/state", timeout=10) as response:
            state = json.load(response)
        assert isinstance(state, dict), "State API must return an object"
        print(json.dumps({"result": "PASS", "port": port, "pid": process.pid,
                          "checks": ["frozen-backend", "empty-profile", "HTML", "static-assets", "state-API"]}))
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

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
from http.cookiejar import CookieJar
from concurrent.futures import ThreadPoolExecutor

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
        for asset in ("/chat-shell.js", "/chat-shell.css", "/control.js", "/control.css",
                      "/view-options.js", "/view-options.css", "/accounts.js", "/accounts.css", "/chat-filters.js", "/chat-filters.css", "/monitor.svg", "/monitor.ico"):
            with urllib.request.urlopen(base + asset, timeout=5) as response:
                assert response.status == 200 and response.read(), f"Missing asset {asset}"
        with urllib.request.urlopen(base + "/api/state", timeout=10) as response:
            state = json.load(response)
        assert isinstance(state, dict), "State API must return an object"
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        login = urllib.request.Request(base + "/api/control/login", b"{}",
                                       {"Content-Type": "application/json", "Origin": base})
        with opener.open(login, timeout=5) as response:
            assert json.load(response).get("csrf"), "Local fixture authentication failed"
        with opener.open(base + "/api/control/external/capabilities?thread_id=00000000-0000-0000-0000-000000000099", timeout=5) as response:
            external = json.load(response)
        assert external.get("can_send") is False, "An unknown external fixture must not gain send authority"
        with opener.open(base + "/api/control/pet", timeout=5) as response:
            pets = json.load(response)
        characters = pets.get("characters", [])
        assert len(characters) == 37, "Portable pet catalog is incomplete"
        def preview(character):
            url = character["thumbnail_url"]
            assert url.startswith("/api/control/pet/preview?id="), "Unexpected preview route"
            with opener.open(base + url, timeout=10) as response:
                assert response.status == 200 and response.read().startswith(b"\x89PNG\r\n\x1a\n"), "Preview failed"
        with ThreadPoolExecutor(max_workers=3) as previews:
            list(previews.map(preview, characters))
        print(json.dumps({"result": "PASS", "port": port, "pid": process.pid,
                          "checks": ["frozen-backend", "empty-profile", "HTML", "static-assets", "state-API", "external-authenticated-capabilities-guard", "37-authenticated-pet-previews"]}))
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

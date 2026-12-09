"""Run source regressions in separate, empty application-data directories."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
tests = sorted((root / "tests").glob("verify_*.py"))

def run(test):
    with tempfile.TemporaryDirectory(prefix="cockpit-regression-") as folder:
        env = os.environ.copy()
        for key in ("USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "CODEX_HOME"):
            env[key] = str(Path(folder) / key.lower())
            Path(env[key]).mkdir()
        env["HOMEDRIVE"], env["HOMEPATH"] = os.path.splitdrive(env["USERPROFILE"])
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            result = subprocess.run([sys.executable, str(test)], cwd=root, env=env,
                                    capture_output=True, text=True, encoding="utf-8", timeout=90)
            return test.name, result.returncode, result.stdout + result.stderr
        except subprocess.TimeoutExpired:
            return test.name, 1, "Test exceeded its 90-second deadline."

with ThreadPoolExecutor(max_workers=3) as pool:
    results = list(pool.map(run, tests))
for name, code, output in results:
    print(("PASS " if code == 0 else "FAIL ") + name)
    if code:
        print(output.rstrip())
failed = sum(code != 0 for _, code, _ in results)
print(f"Source regressions: {len(results) - failed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)

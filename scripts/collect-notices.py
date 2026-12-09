"""Collect installed distribution notices into the portable artifact."""
from importlib import metadata
from pathlib import Path
import shutil
import sys

root = Path(__file__).resolve().parents[1]
target = root / "build" / "third-party"
target.mkdir(parents=True, exist_ok=True)
lines = ["Codex Cockpit - bundled third-party components", "",
         "This file records the build environment; build tools may not be present at runtime.",
         "Original license and notice files follow in this directory.", ""]
for dist in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
    name = dist.metadata["Name"]
    lines.append(f"{name} {dist.version}")
    lines.append("  License: " + (dist.metadata.get("License-Expression") or dist.metadata.get("License") or "See component notices").splitlines()[0])
    for entry in dist.files or []:
        if any(marker in entry.name.lower() for marker in ("license", "copying", "notice")):
            source = Path(dist.locate_file(entry))
            if source.is_file():
                output = target / name / str(entry).replace("..", "_")
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, output)
    lines.append("")
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.is_file():
    shutil.copyfile(python_license, target / "Python-LICENSE.txt")
for notice in (root / "licenses").glob("*"):
    if notice.is_file():
        shutil.copyfile(notice, target / notice.name)
lines += [f"Python {sys.version.split()[0]} - Python Software Foundation License", "",
          "Microsoft.Web.WebView2 SDK 1.0.3856.49 (Core/WinForms/Loader supplied by pywebview)",
          "  License and notices: WebView2-LICENSE.txt and WebView2-NOTICE.txt", "",
          "Microsoft WebView2 and .NET Framework are system prerequisites, not bundled runtimes.",
          "OpenAI Codex CLI and user credentials are not included.", ""]
(target / "THIRD_PARTY_NOTICES.txt").write_text("\n".join(lines), encoding="utf-8")
print(f"Collected notices: {target}")

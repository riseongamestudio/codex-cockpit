"""Hash the public worker CLI and its explicit source/dependency contract only."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import sys

SOURCES = ('CockdexWorker.spec', 'scripts/cockdex-worker.py', 'app/worker_events.py',
           'app/worker_gateway.py', 'app/worker_relay.py', 'app/desktop_relay.py', 'app/control.py',
           'app/app_paths.py', 'app/engine_compatibility.py', 'app/form_schema.py', 'app/external_urls.py',
           'app/relay-protocol-contract.json', 'app/worker-relay-protocol-contract.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    executable = args.executable.resolve(strict=True)
    if executable.name != 'CockdexWorker.exe' or args.output.resolve() == executable:
        raise ValueError('Expected CockdexWorker.exe and a separate JSON manifest')
    def entry(path, label):
        return {'path': label, 'size': path.stat().st_size,
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    value = {'schema_version': 1, 'name': 'CockdexWorker', 'worker_events_protocol': 1,
             'activation': 'explicit opt-in serve only', 'autostart': False,
             'desktop_bootstrap': False, 'grants_desktop_caller_identity': False,
             'python': sys.version.split()[0], 'platform': platform.platform(),
             'artifact': entry(executable, executable.name),
             'source_files': [entry(root / name, name) for name in SOURCES],
             'runtime_dependencies': {name: importlib.metadata.version(name) for name in
                 ('attrs', 'jsonschema', 'jsonschema-specifications', 'referencing', 'rpds-py')},
             'runtime_evidence': {
                 'active_main_delivery': 'Measured with Windows0.1.22; see worker-runbook.md. Not a per-build certification.',
                 'idle_wake': 'Measured after Main final with Windows0.1.22; see worker-runbook.md. Not a per-build certification.',
                 'gateway_lifecycle': 'Windows0.1.23 frozen status/shutdown tested separately from native event delivery; verify exact artifact hash.'}}
    args.output.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'manifest': str(args.output), 'artifact_sha256': value['artifact']['sha256']}))


if __name__ == '__main__':
    main()

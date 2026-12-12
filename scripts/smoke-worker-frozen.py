"""Exercise standalone CLI locally; never serve/register/send or launch a model."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import uuid


def bundle_inventory(executable):
    # Build-time reader only: verify opt-in paths and schema data survive the
    # freeze without opening a listener or touching a real owner registry.
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(executable))
    names = {name.replace('\\', '/'): name for name in archive.toc}
    pyz = archive.open_embedded_archive(next(value for name, value in names.items() if name.endswith('.pyz')))
    required = ('worker_gateway', 'worker_events', 'worker_relay', 'desktop_relay', 'control',
                'engine_compatibility', 'form_schema', 'jsonschema', 'jsonschema_specifications', 'referencing', 'rpds')
    modules = {name: name in pyz.toc for name in required}
    contracts = {name: name in names for name in ('relay-protocol-contract.json', 'worker-relay-protocol-contract.json')}
    schema_data = any(name.startswith('jsonschema_specifications/schemas/') for name in names)
    if not all(modules.values()) or not all(contracts.values()) or not schema_data:
        raise RuntimeError('Standalone worker is missing a runtime module or protocol/schema data')
    return {'runtime_modules': modules, 'protocol_files': contracts, 'jsonschema_data': schema_data}


def smoke_worker(executable):
    executable = Path(executable).resolve(strict=True)
    inventory = bundle_inventory(executable)
    calls = []
    def run(*arguments, expected=0):
        # No shell, descriptor, live state, credentials or model invocation.
        result = subprocess.run([str(executable), *map(str, arguments)], cwd=temporary,
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        calls.append({'command': arguments[0] if arguments else '', 'exit_code': result.returncode})
        if result.returncode != expected:
            raise RuntimeError('Frozen worker smoke failed for ' + str(arguments[0]))
        return result.stdout
    with tempfile.TemporaryDirectory(prefix='cockdex-frozen-worker-smoke-') as directory:
        temporary = Path(directory)
        help_text = run('--help')
        assert all(name in help_text for name in ('serve', 'capture', 'register', 'prepare', 'send', 'receipt', 'reconcile', 'revoke'))
        text = temporary / 'result.txt';text.write_text('Offline frozen fixture only.\n', encoding='utf-8')
        prepared = []
        for kind in ('completed', 'blocked', 'failed'):
            event = temporary / (kind + '.event.json')
            receipt = json.loads(run('prepare', '--kind', kind, '--text-file', text, '--event-file', event))
            saved = json.loads(event.read_text(encoding='utf-8'))
            assert saved == {'event_id': receipt['event_id'], 'kind': kind, 'text': text.read_text()}
            prepared.append(saved['event_id'])
            original = event.read_bytes()
            failed = json.loads(run('prepare', '--kind', kind, '--text-file', text, '--event-file', event, expected=2))
            assert failed['error'] == 'output_already_exists' and event.read_bytes() == original
        assert len(set(prepared)) == 3
        home = temporary / 'codex-home';sessions = home / 'sessions';sessions.mkdir(parents=True)
        for label in ('codex_exec', 'Codex Desktop'):
            worker = str(uuid.uuid4());source = temporary / (worker + '.stdout.jsonl')
            source.write_text(json.dumps({'type': 'thread.started', 'thread_id': worker}) + '\n', encoding='utf-8')
            rollout = sessions / ('rollout-' + worker + '.jsonl')
            rollout.write_text(json.dumps({'type': 'session_meta', 'payload': {
                'id': worker, 'source': 'exec', 'originator': label, 'cli_version': 'offline-fixture'}}) + '\n', encoding='utf-8')
            started = temporary / (worker + '.started.json');evidence = temporary / (worker + '.evidence.json')
            arguments = ('--codex-home', home, 'capture', '--exec-jsonl', source,
                         '--thread-started-file', started, '--evidence-file', evidence)
            captured = json.loads(run(*arguments));assert captured['worker_thread_id'] == worker
            assert captured['executor_launch_metadata']['originator'] == label
            assert json.loads(run(*arguments)) == captured
            assert json.loads(evidence.read_text()) == captured
            before = rollout.read_bytes()
            assert json.loads(started.read_text()) == {'type': 'thread.started', 'thread_id': worker}
            assert before == rollout.read_bytes()
    return {'status': 'PASS', 'executable': str(executable),
            'sha256': hashlib.sha256(executable.read_bytes()).hexdigest(),
            'scope': 'Frozen help, three outcome preparations, immutable UUID files, both exec launch-label captures and idempotent evidence; offline fixtures only.',
            'live_gateway_started': False, 'worker_registered': False, 'native_event_sent': False,
            'model_started': False, 'bundle_inventory': inventory, 'commands': calls}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    report = smoke_worker(args.executable)
    if args.report:
        args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True))


if __name__ == '__main__':
    main()

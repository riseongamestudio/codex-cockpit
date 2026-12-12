"""Explicit isolated engine smoke. No model, turn, command, auth copy or Desktop attach."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--engine', type=Path)
parser.add_argument('--report', type=Path)
parser.add_argument('--runtime-metadata', action='store_true')
parser.add_argument('--sandbox-service-flag', action='store_true')
parser.add_argument('--codex-home', type=Path, help='Explicit read-only host metadata probe; no config or setup writes')
parser.add_argument('--relay-exe', type=Path, help='Exercise the frozen optional helper instead of Python transport')
parser.add_argument('--explicit-stdio', action='store_true', help='Check auxiliary CLI passthrough without relay ownership')
parser.add_argument('--auto-upgrade-probe', action='store_true', help='Use a missing previous engine and require automatic verified upgrade')
args = parser.parse_args()
if args.engine is None:
    print('SKIP: isolated real-engine smoke requires explicit --engine')
    raise SystemExit(0)
engine = args.engine.resolve(strict=True)

with tempfile.TemporaryDirectory(prefix='cockpit-relay-engine-smoke-') as folder:
    folder = Path(folder)
    environment = os.environ.copy()
    if args.codex_home:
        environment['CODEX_HOME'] = str(args.codex_home.resolve(strict=True))
    else:
        environment['CODEX_HOME'] = str(folder / 'isolated-codex-home')
        Path(environment['CODEX_HOME']).mkdir()
    environment['PYTHONIOENCODING'] = 'utf-8'
    # Match the public custom-CLI branch's removal, never manufacture private flags.
    environment.pop('CODEX_WINDOWS_REGISTERED_CORE', None)
    environment.pop('CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY', None)
    bootstrap = ('import sys;sys.path.insert(0,sys.argv[1]);'
                 'from desktop_relay import run_relay;'
                 'raise SystemExit(run_relay([sys.argv[2],*sys.argv[4:],"app-server"],sys.argv[3]))')
    # Direct test entry intentionally does not declare Desktop activation gates passed.
    extra = ['-c', 'features.windows_sandbox_service=true'] if args.sandbox_service_flag else []
    command = [sys.executable, '-c', bootstrap, str(ROOT / 'app'), str(engine),
               str(folder / 'fixture-active.json'), *extra]
    if args.relay_exe:
        with engine.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        plan = {'schemaVersion': 1, 'enabled': True, 'reviewed': True, 'engine': str(engine),
                'engineSha256': digest, 'registry': str(folder / 'fixture-active.json'),
                'preserveWindowsSandboxService': args.sandbox_service_flag,
                'gates': {key: True for key in ('engine_identity', 'sandbox_service', 'cua', 'mcp_parent_binding', 'desktop_metadata')}}
        if args.auto_upgrade_probe:
            assert not args.explicit_stdio, 'The auxiliary browser path must not activate Relay'
            plan.update(engine=str(folder / 'removed-previous-package' / 'codex.exe'),
                        engineSha256='0' * 64, autoUpdateBundledEngine=True)
        (folder / 'smoke-plan.json').write_text(json.dumps(plan), encoding='utf-8')
        relay_command = [str(args.relay_exe.resolve(strict=True)), '--plan', str(folder / 'smoke-plan.json'), '--']
        for probe in (['--version'], ['debug', '--help'], ['--cockdex-invalid-probe-option']):
            options = {
                'env': environment,
                'stdin': subprocess.DEVNULL,
                'capture_output': True,
                'timeout': 10,
                'creationflags': subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            }
            direct = subprocess.run([str(engine), *probe], **options)
            relayed = subprocess.run([*relay_command, *probe], **options)
            assert (relayed.returncode, relayed.stdout, relayed.stderr) == (
                direct.returncode, direct.stdout, direct.stderr
            ), f'Frozen relay changed CLI output or exit code for {probe}: direct={direct.returncode}, relay={relayed.returncode}, error={relayed.stderr.decode(errors="replace")[:500]}'
        assert not (folder / 'fixture-active.json').exists(), 'CLI probes started a relay sidecar'
        command = [*relay_command, *extra, 'app-server', *(['--listen', 'stdio://'] if args.explicit_stdio else [])]
    process = subprocess.Popen(command, env=environment, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    messages = queue.Queue()
    errors = bytearray()
    def read_errors():
        while True:
            chunk = process.stderr.read1(4096)
            if not chunk:
                return
            if len(errors) < 16384:
                errors.extend(chunk[:16384-len(errors)])
    error_reader = threading.Thread(target=read_errors, daemon=True)
    error_reader.start()
    def read():
        for line in process.stdout:
            try:
                messages.put(json.loads(line))
            except ValueError:
                messages.put({'invalid': True})
    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    def send(value):
        process.stdin.write(json.dumps(value).encode() + b'\n')
        process.stdin.flush()

    def reply(request_id, permit_error=False):
        for _ in range(100):
            try:
                value = messages.get(timeout=15)
            except queue.Empty:
                raise AssertionError('Engine initialize timeout; exit=' + str(process.poll()) +
                                     '; stderr=' + errors.decode(errors='replace')[:2000]) from None
            if value.get('id') == request_id:
                if permit_error:
                    return value
                assert 'error' not in value, 'Engine metadata RPC rejected'
                return value['result']
        raise AssertionError('Metadata RPC did not complete')

    try:
        send({'id': 1, 'method': 'initialize', 'params': {
            'clientInfo': {'name': 'cockpit-isolated-relay-smoke', 'version': '0.1.1'},
            'capabilities': {'experimentalApi': args.runtime_metadata}}})
        initialized = reply(1)
        assert isinstance(initialized, dict) and initialized.get('userAgent')
        if args.relay_exe and not args.explicit_stdio:
            assert (folder / 'fixture-active.json').exists(), 'Frozen relay did not activate its isolated sidecar'
        if args.explicit_stdio:
            assert not (folder / 'fixture-active.json').exists(), 'Auxiliary CLI must not own the approval relay'
        send({'method': 'initialized'})
        send({'id': 2, 'method': 'thread/loaded/list', 'params': {}})
        loaded = reply(2)
        assert loaded.get('data') == [], 'Isolated engine unexpectedly has loaded threads'
        runtime = {}
        if args.runtime_metadata:
            send({'id': 3, 'method': 'experimentalFeature/list', 'params': {'limit': 1000}})
            features = reply(3)
            runtime['windowsSandboxServiceEnabled'] = next((v['enabled'] for v in features['data'] if v['name'] == 'windows_sandbox_service'), None)
            send({'id': 4, 'method': 'windowsSandbox/readiness'})
            runtime['sandboxReadiness'] = reply(4, permit_error=True)
        process.stdin.close()
        process.wait(timeout=10)
        assert process.returncode == 0
        reader.join(timeout=3)
        assert not reader.is_alive()
        assert not (folder / 'fixture-active.json').exists()
        with engine.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        report = {'status': 'PASS', 'engine': str(engine), 'engineSha256': digest,
                  'initialize': True, 'loadedThreads': 0, 'modelCalls': 0, 'commands': 0,
                  'nativeDesktopAttached': False, 'activationGatesPassed': False,
                  'processClosed': True, 'registryRemoved': True, 'runtimeMetadata': runtime,
                  'registeredCoreEnv': False, 'sandboxServiceFlagAdded': args.sandbox_service_flag}
        report['hostMetadataProbe'] = bool(args.codex_home)
        report['frozenRelay'] = bool(args.relay_exe)
        report['auxiliaryStdio'] = args.explicit_stdio
        if args.auto_upgrade_probe:
            upgraded = json.loads((folder / 'smoke-plan.json').read_text())
            assert Path(upgraded['engine']).resolve() == engine
            assert upgraded['engineSha256'] == digest
            assert upgraded['validation']['automaticBundledUpgrade']['schemaCompatible'] is True
            assert upgraded['gates'] == plan['gates']
            report['automaticUpgradeFromRemovedPackage'] = True
        if args.relay_exe:
            with args.relay_exe.open('rb') as source:
                report['relaySha256'] = hashlib.file_digest(source, 'sha256').hexdigest()
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('PASS: actual bundled engine initialize + thread/loaded/list through relay; all closed')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        process.stderr.close()

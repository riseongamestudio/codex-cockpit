"""Genuine exec role stays distinct from inherited Desktop launch metadata."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import secrets
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from worker_gateway import GatewayError, WorkerGateway, verify_executor_evidence, private_json, read_json_file
from worker_events import WorkerEvents

def uid():return str(uuid.uuid4())
def reject(call, code):
    try:call()
    except GatewayError as error:assert error.code == code, (error.code, code)
    else:raise AssertionError('Expected scoped executor evidence rejection')

with tempfile.TemporaryDirectory(prefix='cockdex-exec-launch-origin-') as temporary:
    home = Path(temporary);sessions = home / 'sessions';sessions.mkdir()
    worker, main = uid(), uid();started = home / 'started.json'
    private_json(started, {'type': 'thread.started', 'thread_id': worker})
    rollout = sessions / ('rollout-' + worker + '.jsonl')
    def header(source='exec', originator='Codex Desktop', identifier=worker):
        return {'type': 'session_meta', 'payload': {'id': identifier, 'source': source, 'originator': originator, 'cli_version': '0.177.1'}}
    def write(row):rollout.write_text(json.dumps(row) + '\n', encoding='utf-8')
    for label in ('codex_exec', 'Codex Desktop'):
        write(header(originator=label))
        assert verify_executor_evidence(home, started, rollout) == worker
        value = verify_executor_evidence(home, started, rollout, with_metadata=True)
        assert value == {'worker_thread_id': worker, 'executor_launch_metadata': {
            'source': 'exec', 'originator': label, 'cli_version': '0.177.1'}}
    for row in [header(source='desktop'), header(source='vscode'), header(source={'subagent': {}}),
                header(originator='unverified'), header(originator='Codex Desktop forged'),
                header(originator=['Codex Desktop']), header(originator=None),
                header(identifier=main)]:
        write(row);reject(lambda: verify_executor_evidence(home, started, rollout), 'worker_executor_identity_mismatch')
    write(header())
    original = rollout.read_bytes()

    class Native:
        def __init__(self):self.targets = []
        def target(self, target):
            self.targets.append(target);return {'ready': True, 'main_thread_id': target, 'status': 'active'}
    native = Native()
    with WorkerEvents(home / 'events.sqlite') as store:
        gateway = WorkerGateway(store, native, home, home / 'active.json')
        body = {'thread_started_file': str(started), 'worker_rollout_file': str(rollout),
                'main_thread_id': main, 'name': 'Supervisor actual exec',
                'registration_id': uid(), 'credential': secrets.token_urlsafe(32)}
        receipt = gateway.register(body)
        assert receipt['worker_thread_id'] == worker and receipt['main_thread_id'] == main
        assert receipt['executor_launch_metadata']['originator'] == 'Codex Desktop'
        assert native.targets == [main], 'Executor launch label never selects or impersonates a Main'
        assert gateway.register(body) == receipt, 'Registration retry retains immutable identity and launch metadata'

    spec = importlib.util.spec_from_file_location('executor_launch_metadata_cli', ROOT / 'scripts/cockdex-worker.py')
    cli = importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    stdout = home / 'actual-saved.stdout.jsonl';stdout.write_text(json.dumps({'type': 'thread.started', 'thread_id': worker}) + '\n')
    extracted = home / 'extracted.started.json';evidence = home / 'evidence.json'
    args = ['--codex-home', str(home), 'capture', '--exec-jsonl', str(stdout),
            '--thread-started-file', str(extracted), '--evidence-file', str(evidence)]
    with contextlib.redirect_stdout(io.StringIO()) as output:
        assert cli.main(args) == 0 and cli.main(args) == 0
    assert read_json_file(evidence)['executor_launch_metadata']['originator'] == 'Codex Desktop'
    assert read_json_file(evidence)['worker_thread_id'] == worker
    assert rollout.read_bytes() == original, 'Never edit originator/source metadata to make evidence pass'
    evidence.unlink();write(header(source='desktop'))
    with contextlib.redirect_stdout(io.StringIO()) as output:
        assert cli.main(args) == 2
    assert json.loads(output.getvalue())['error'] == 'worker_executor_identity_mismatch', 'A single invalid source must not be reported as non-unique'
    assert not evidence.exists()

print('PASS exec launch metadata: exact exec role with known inherited labels, actual label preserved, nonexec/unknown/mismatched IDs rejected, scoped supervisor registration idempotent, truthful capture errors and unchanged native source')

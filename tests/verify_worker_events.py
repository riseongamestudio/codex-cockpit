"""Durable worker-event ownership, exact payloads and no replay of uncertain writes."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import secrets
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from worker_events import WorkerEvents, WorkerEventError, envelope_hash, tool_output_params, validate_envelope, MAX_TEXT_BYTES


def uid():
    return str(uuid.uuid4())


def fails(code, function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except WorkerEventError as error:
        assert error.code == code, (error.code, code)
        return
    raise AssertionError('Expected ' + code)


CAP = {'alive': True, 'worker_events': True, 'worker_events_protocol': 1,
       'worker_tool_output': True, 'epoch': 'test-native-owner'}

with tempfile.TemporaryDirectory() as temporary:
    path = Path(temporary) / 'events.sqlite'
    main, worker = uid(), uid()
    store = WorkerEvents(path, clock=lambda: 123.5)
    fails('store_busy', WorkerEvents, path)
    registration = store.register_worker(worker, main, 'Fixture worker')
    rid, credential = registration['registration_id'], registration['credential']
    assert len(credential) >= 32 and registration['worker_thread_id'] == worker
    fails('already_registered', store.register_worker, worker, uid())
    fails('invalid_registration', store.register_worker, main, main)
    stable_worker, stable_id, stable_secret = uid(), uid(), secrets.token_urlsafe(32)
    provisioned = store.register_worker(stable_worker, main, registration_id=stable_id, credential=stable_secret)
    assert store.register_worker(stable_worker, main, registration_id=stable_id, credential=stable_secret) == provisioned
    fails('already_registered', store.register_worker, stable_worker, uid(), registration_id=stable_id, credential=stable_secret)
    fails('invalid_registration', store.register_worker, uid(), main, registration_id=uid())
    event = uid()
    first = store.enqueue(rid, credential, event, 'completed', 'Đã chạy kiểm tra.\nKết quả thật.')
    assert first['state'] == 'queued' and first['main_thread_id'] == main
    assert first['worker_thread_id'] == worker and credential not in json.dumps(first)
    fails('invalid_transition', store.reconciliation_request, event)
    fails('not_found', store.reconciliation_request, uid())
    assert store.enqueue(rid, credential, event, 'completed', 'Đã chạy kiểm tra.\nKết quả thật.') == first
    fails('event_conflict', store.enqueue, rid, credential, event, 'failed', 'Other')
    fails('event_conflict', store.enqueue, rid, credential, event, 'completed', 'Changed')
    fails('unauthorized', store.enqueue, rid, credential + 'wrong', uid(), 'completed', 'No')
    other = store.register_worker(uid(), main)
    fails('event_conflict', store.enqueue, other['registration_id'], other['credential'], event, 'completed', 'Same UUID')
    fails('not_found', store.receipt, other['registration_id'], other['credential'], event)
    for text in ('', '  ', 'bad\x00text', '\ud800'):
        fails('invalid_payload', store.enqueue, rid, credential, uid(), 'completed', text)
    fails('payload_too_large', store.enqueue, rid, credential, uid(), 'completed', 'x' * (MAX_TEXT_BYTES + 1))
    fails('invalid_kind', store.enqueue, rid, credential, uid(), 'unknown', 'No')
    assert len(store.queued()) == 1
    for cap in ({}, {**CAP, 'alive': False}, {**CAP, 'worker_tool_output': False},
                {**CAP, 'worker_events_protocol': 2}, {**CAP, 'worker_events_protocol': True}):
        fails('capability_missing', store.claim_event, event, cap)
        assert store.receipt(rid, credential, event)['state'] == 'queued'
    claim = store.claim_event(event, CAP)
    assert claim['claimed'] and claim['event']['state'] == 'submitted'
    request = claim['request']
    reconciliation = store.reconciliation_request(event)
    assert reconciliation['event']['state'] == 'submitted'
    assert reconciliation['request'] == {key: value for key, value in request.items() if key != 'epoch'}
    assert credential not in json.dumps(reconciliation)
    reconciliation['request']['envelope']['main_thread_id'] = uid()
    assert store.reconciliation_request(event)['request']['main_thread_id'] == main, 'Returned snapshots cannot mutate stored target'
    assert set(request) == {'epoch', 'event_id', 'worker_thread_id', 'main_thread_id', 'payload_hash', 'envelope'}
    assert request['payload_hash'] == envelope_hash(request['envelope'])
    assert validate_envelope(request['envelope']) == request['envelope']
    for invalid in ({**request['envelope'], 'extra': 'no'}, {**request['envelope'], 'schema_version': True},
                    {**request['envelope'], 'created_at': float('nan')}, {**request['envelope'], 'created_at': True},
                    {**request['envelope'], 'created_at': 10 ** 1000},
                    {**request['envelope'], 'main_thread_id': worker}):
        fails('invalid_payload', validate_envelope, invalid)
    assert set(request['envelope']) == {'schema_version', 'event_id', 'registration_id', 'worker_thread_id', 'main_thread_id', 'kind', 'text', 'created_at'}
    native = tool_output_params(request['envelope'])
    assert set(native) == {'threadId', 'input', 'toolOutput'} and native['input'] == []
    assert native['threadId'] == main
    assert native['toolOutput']['namespace'] == 'cockdex' and native['toolOutput']['name'] == 'worker_event'
    assert json.loads(native['toolOutput']['output']) == request['envelope']
    assert not store.claim_event(event, CAP)['claimed']
    fails('invalid_transition', store.settle, event, 'wrong-owner', 'accepted')
    accepted = store.settle(event, CAP['epoch'], 'accepted', {'turn_id': 'actual-turn', 'private_data': credential})
    assert accepted['native_receipt'] == {'turn_id': 'actual-turn'}
    assert store.reconciliation_request(event) == {'event': accepted}, 'Accepted events need no native query'
    assert not store.claim_event(event, CAP)['claimed']
    assert store.enqueue(rid, credential, event, 'completed', 'Đã chạy kiểm tra.\nKết quả thật.')['state'] == 'accepted'
    assert credential not in path.read_bytes().decode('latin1')
    assert credential not in path.with_name(path.name + '-wal').read_bytes().decode('latin1')

    # Concurrent callers obtain exactly one durable dispatch claim.
    race = uid()
    store.enqueue(rid, credential, race, 'blocked', 'Need a real prerequisite')
    with ThreadPoolExecutor(max_workers=8) as executor:
        claims = list(executor.map(lambda _: store.claim_event(race, CAP), range(16)))
    assert sum(row['claimed'] for row in claims) == 1
    store.settle(race, CAP['epoch'], 'error', error_code='native_rejected')
    fails('invalid_transition', store.reconciliation_request, race)
    assert not store.claim_event(race, CAP)['claimed'], 'Definite rejection is not silently retried'

    uncertain, never_attempted = uid(), uid()
    store.enqueue(rid, credential, uncertain, 'completed', 'May already be delivered')
    original = store.claim_event(uncertain, CAP)['request']
    store.enqueue(rid, credential, never_attempted, 'failed', 'Not submitted yet')
    store.close()
    store = WorkerEvents(path, clock=lambda: 456.5)
    assert store.receipt(rid, credential, uncertain)['state'] == 'uncertain'
    assert store.receipt(rid, credential, uncertain)['error_code'] == 'restart_recovery'
    assert store.reconciliation_request(uncertain)['request']['envelope'] == original['envelope']
    assert not store.claim_event(uncertain, CAP)['claimed'], 'Restart cannot replay an attempted write'
    assert store.enqueue(rid, credential, uncertain, 'completed', 'May already be delivered')['state'] == 'uncertain'
    assert store.receipt(rid, credential, never_attempted)['state'] == 'queued'
    native_item = {'type': 'functionCallOutput', 'name': 'worker_event', 'namespace': 'cockdex',
                   'output': json.dumps(original['envelope'])}
    forged = {**native_item, 'output': json.dumps({**original['envelope'], 'main_thread_id': uid()})}
    fails('invalid_evidence', store.reconcile_accepted, uncertain, forged)
    fails('invalid_evidence', store.reconcile_accepted, uncertain, {**native_item, 'type': 'userMessage'})
    reconciled = store.reconcile_accepted(uncertain, native_item)
    assert reconciled['state'] == 'accepted'
    assert store.reconcile_accepted(uncertain, native_item) == reconciled, 'Concurrent exact history evidence is idempotent'
    fails('invalid_evidence', store.reconcile_accepted, uncertain, forged)
    assert not store.claim_event(uncertain, CAP)['claimed']
    attempt = store.claim_event(never_attempted, CAP)
    assert attempt['claimed']
    store.settle(never_attempted, CAP['epoch'], 'uncertain', error_code='delivery_unknown')
    assert not store.claim_event(never_attempted, CAP)['claimed']

    revoked = uid()
    store.enqueue(other['registration_id'], other['credential'], revoked, 'question', 'A genuine worker question')
    store.revoke_worker(other['registration_id'])
    fails('unauthorized', store.claim_event, revoked, CAP)
    fails('unauthorized', store.enqueue, other['registration_id'], other['credential'], uid(), 'completed', 'No')
    assert revoked not in {row['event_id'] for row in store.queued()}
    store.close()
    connection = sqlite3.connect(path)
    try:
        assert connection.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
        connection.execute('PRAGMA user_version=99')
    finally:
        connection.close()
    fails('store_version', WorkerEvents, path)

print('PASS worker events: explicit immutable worker/Main registration, credential hashes, WAL, exact dedup, size/Unicode guards, native tool-output-only body, capability/version gate, concurrent single claim, no replay after loss/restart, exact history reconciliation and revocation')

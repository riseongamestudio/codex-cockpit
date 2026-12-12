"""Durable, explicitly registered worker events; no transport or identity discovery.

Registration and dispatch methods belong to the privileged local supervisor.
Workers may only enqueue/read their own events using their opaque credential.
"""
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import uuid

PROTOCOL_VERSION = 1
MAX_TEXT_BYTES = 128 * 1024
MAX_ENVELOPE_BYTES = MAX_TEXT_BYTES + 4096
MAX_EVENTS = 100000
MAX_WORKERS = 4096
KINDS = {'progress', 'question', 'completed', 'blocked', 'failed'}
ERROR_CODES = {'native_rejected', 'transport_error', 'delivery_unknown', 'owner_changed', 'restart_recovery'}
ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)


class WorkerEventError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise WorkerEventError('invalid_id', 'A canonical UUID is required')
    return str(uuid.UUID(value))


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _bounded_text(value, maximum, *, empty=False):
    if not isinstance(value, str) or (not empty and not value.strip()) or '\x00' in value:
        raise WorkerEventError('invalid_payload', 'Invalid worker event text')
    try:
        if len(value.encode('utf-8')) > maximum:
            raise WorkerEventError('payload_too_large', 'Worker event exceeds its size limit')
    except UnicodeEncodeError:
        raise WorkerEventError('invalid_payload', 'Worker event must contain valid Unicode') from None
    return value


def envelope_hash(envelope):
    return hashlib.sha256(_canonical(envelope).encode('utf-8')).hexdigest()


def validate_envelope(envelope):
    """Pure shared protocol validator; does not open the store or infer authority."""
    fields = {'schema_version', 'event_id', 'registration_id', 'worker_thread_id', 'main_thread_id',
              'kind', 'text', 'created_at'}
    if (not isinstance(envelope, dict) or set(envelope) != fields
            or type(envelope.get('schema_version')) is not int or envelope['schema_version'] != PROTOCOL_VERSION):
        raise WorkerEventError('invalid_payload', 'Invalid worker event envelope protocol')
    for key in ('event_id', 'registration_id', 'worker_thread_id', 'main_thread_id'):
        if _identifier(envelope[key]) != envelope[key]:
            raise WorkerEventError('invalid_payload', 'Worker event UUIDs must use canonical spelling')
    if envelope['worker_thread_id'] == envelope['main_thread_id']:
        raise WorkerEventError('invalid_payload', 'Worker and Main must be distinct conversations')
    if not isinstance(envelope['kind'], str) or envelope['kind'] not in KINDS:
        raise WorkerEventError('invalid_kind', 'Unknown worker event kind')
    _bounded_text(envelope['text'], MAX_TEXT_BYTES)
    stamp = envelope['created_at']
    try:
        valid_stamp = not isinstance(stamp, bool) and isinstance(stamp, (int, float)) and math.isfinite(stamp) and stamp >= 0
    except OverflowError:
        valid_stamp = False
    if not valid_stamp:
        raise WorkerEventError('invalid_payload', 'Invalid worker event timestamp')
    if len(_canonical(envelope).encode('utf-8')) > MAX_ENVELOPE_BYTES:
        raise WorkerEventError('payload_too_large', 'Worker event envelope exceeds its size limit')
    return envelope


def tool_output_params(envelope):
    """Preserve AI output as tool output, never human input or a forged app tool."""
    validate_envelope(envelope)
    return {'threadId': envelope['main_thread_id'], 'input': [],
            'toolOutput': {'name': 'worker_event', 'namespace': 'cockdex', 'output': _canonical(envelope)}}


class WorkerEvents:
    def __init__(self, path, *, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.lock = threading.RLock()
        self.connection = None
        self.owner_lock = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise WorkerEventError('unsafe_store', 'Worker event store cannot be a symlink')
        lock_path = self.path.with_name(self.path.name + '.owner.lock')
        if lock_path.is_symlink():
            raise WorkerEventError('unsafe_store', 'Worker event owner lock cannot be a symlink')
        try:
            self.owner_lock = lock_path.open('a+b')
            self.owner_lock.seek(0)
            if os.name == 'nt':
                import msvcrt
                if not lock_path.stat().st_size:
                    self.owner_lock.write(b'0'); self.owner_lock.flush(); self.owner_lock.seek(0)
                msvcrt.locking(self.owner_lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.owner_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            if self.owner_lock:
                self.owner_lock.close(); self.owner_lock = None
            raise WorkerEventError('store_busy', 'Another worker event supervisor owns this store') from None
        try:
            self.connection = sqlite3.connect(self.path, timeout=5, check_same_thread=False, isolation_level=None)
            self.connection.row_factory = sqlite3.Row
            self.connection.execute('PRAGMA journal_mode=WAL')
            self.connection.execute('PRAGMA synchronous=FULL')
            self.connection.execute('PRAGMA foreign_keys=ON')
            if self.connection.execute('PRAGMA user_version').fetchone()[0] not in (0, PROTOCOL_VERSION):
                raise WorkerEventError('store_version', 'Worker event store version is not supported')
            self.connection.executescript('''
                CREATE TABLE IF NOT EXISTS worker_registrations(
                    id TEXT PRIMARY KEY, worker_thread_id TEXT NOT NULL UNIQUE,
                    main_thread_id TEXT NOT NULL, name TEXT NOT NULL,
                    credential_hash TEXT NOT NULL, created_at REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS worker_events(
                    id TEXT PRIMARY KEY, registration_id TEXT NOT NULL REFERENCES worker_registrations(id),
                    envelope TEXT NOT NULL, payload_hash TEXT NOT NULL, content_hash TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('queued','submitted','accepted','error','uncertain')),
                    owner_epoch TEXT, receipt TEXT, error_code TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS worker_event_state ON worker_events(state,created_at,id);
                PRAGMA user_version=1;
            ''')
            with self._transaction():
                # The exclusive lifecycle lock proves there is no live old
                # dispatcher whose in-flight write could be silently replayed.
                self.connection.execute("UPDATE worker_events SET state='uncertain',error_code='restart_recovery',updated_at=? WHERE state='submitted'", (self.clock(),))
        except Exception:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        with self.lock:
            if self.connection:
                self.connection.close(); self.connection = None
            if self.owner_lock:
                self.owner_lock.close(); self.owner_lock = None

    @contextmanager
    def _transaction(self):
        with self.lock:
            if self.connection is None:
                raise WorkerEventError('store_closed', 'Worker event store is closed')
            self.connection.execute('BEGIN IMMEDIATE')
            try:
                yield
                self.connection.execute('COMMIT')
            except BaseException:
                self.connection.execute('ROLLBACK')
                raise

    def register_worker(self, worker_thread_id, main_thread_id, name='', *, registration_id=None, credential=None):
        """Privileged only: caller verifies actual executor identity and Main ownership."""
        worker_thread_id, main_thread_id = _identifier(worker_thread_id), _identifier(main_thread_id)
        if worker_thread_id == main_thread_id:
            raise WorkerEventError('invalid_registration', 'Worker and Main must be distinct conversations')
        name = _bounded_text(name, 400, empty=True)
        if (registration_id is None) != (credential is None):
            raise WorkerEventError('invalid_registration', 'Stable registration ID and credential must be supplied together')
        registration_id = _identifier(registration_id) if registration_id is not None else str(uuid.uuid4())
        credential = credential if credential is not None else secrets.token_urlsafe(32)
        if not isinstance(credential, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', credential):
            raise WorkerEventError('invalid_registration', 'Registration requires an opaque credential')
        credential_hash = hashlib.sha256(credential.encode()).hexdigest()
        result = {'registration_id': registration_id, 'worker_thread_id': worker_thread_id,
                  'main_thread_id': main_thread_id, 'credential': credential}
        with self._transaction():
            old = self.connection.execute('SELECT * FROM worker_registrations WHERE worker_thread_id=? OR id=?',
                                          (worker_thread_id, registration_id)).fetchall()
            if old:
                if (len(old) == 1 and old[0]['id'] == registration_id and old[0]['worker_thread_id'] == worker_thread_id
                        and old[0]['main_thread_id'] == main_thread_id and old[0]['name'] == name and not old[0]['revoked']
                        and secrets.compare_digest(old[0]['credential_hash'], credential_hash)):
                    return result
                raise WorkerEventError('already_registered', 'Worker already has an immutable registration')
            if self.connection.execute('SELECT COUNT(*) FROM worker_registrations').fetchone()[0] >= MAX_WORKERS:
                raise WorkerEventError('store_full', 'Worker registration limit reached')
            self.connection.execute('INSERT INTO worker_registrations VALUES(?,?,?,?,?,?,0)',
                (registration_id, worker_thread_id, main_thread_id, name,
                 credential_hash, self.clock()))
        return result

    def _authenticate(self, registration_id, credential):
        registration_id = _identifier(registration_id)
        if not isinstance(credential, str) or not 32 <= len(credential) <= 128:
            raise WorkerEventError('unauthorized', 'Worker credential is invalid')
        row = self.connection.execute('SELECT * FROM worker_registrations WHERE id=?', (registration_id,)).fetchone()
        digest = hashlib.sha256(credential.encode('utf-8', errors='replace')).hexdigest()
        if not row or not secrets.compare_digest(row['credential_hash'], digest) or row['revoked']:
            raise WorkerEventError('unauthorized', 'Worker credential is invalid or revoked')
        return row

    @staticmethod
    def _receipt(row):
        envelope = json.loads(row['envelope'])
        result = {key: envelope[key] for key in ('event_id', 'registration_id', 'worker_thread_id', 'main_thread_id', 'kind', 'created_at')}
        result.update(state=row['state'], payload_hash=row['payload_hash'], updated_at=row['updated_at'])
        if row['owner_epoch']:
            result['owner_epoch'] = row['owner_epoch']
        if row['receipt']:
            result['native_receipt'] = json.loads(row['receipt'])
        if row['error_code']:
            result['error_code'] = row['error_code']
        return result

    def enqueue(self, registration_id, credential, event_id, kind, text):
        event_id = _identifier(event_id)
        if not isinstance(kind, str) or kind not in KINDS:
            raise WorkerEventError('invalid_kind', 'Unknown worker event kind')
        text = _bounded_text(text, MAX_TEXT_BYTES)
        content_hash = envelope_hash({'kind': kind, 'text': text})
        with self._transaction():
            registration = self._authenticate(registration_id, credential)
            old = self.connection.execute('SELECT * FROM worker_events WHERE id=?', (event_id,)).fetchone()
            if old:
                if old['registration_id'] != registration['id'] or old['content_hash'] != content_hash:
                    raise WorkerEventError('event_conflict', 'Event UUID already names different immutable content')
                return self._receipt(old)
            if self.connection.execute('SELECT COUNT(*) FROM worker_events').fetchone()[0] >= MAX_EVENTS:
                raise WorkerEventError('store_full', 'Worker event limit reached')
            now = self.clock()
            envelope = {'schema_version': PROTOCOL_VERSION, 'event_id': event_id,
                        'registration_id': registration['id'], 'worker_thread_id': registration['worker_thread_id'],
                        'main_thread_id': registration['main_thread_id'], 'kind': kind, 'text': text, 'created_at': now}
            validate_envelope(envelope)
            encoded = _canonical(envelope)
            if len(encoded.encode('utf-8')) > MAX_ENVELOPE_BYTES:
                raise WorkerEventError('payload_too_large', 'Worker event envelope exceeds its size limit')
            self.connection.execute('INSERT INTO worker_events VALUES(?,?,?,?,?,\'queued\',NULL,NULL,NULL,?,?)',
                (event_id, registration['id'], encoded, envelope_hash(envelope), content_hash, now, now))
            return self._receipt(self.connection.execute('SELECT * FROM worker_events WHERE id=?', (event_id,)).fetchone())

    def receipt(self, registration_id, credential, event_id):
        with self._transaction():
            registration = self._authenticate(registration_id, credential)
            row = self.connection.execute('SELECT * FROM worker_events WHERE id=? AND registration_id=?',
                                          (_identifier(event_id), registration['id'])).fetchone()
            if not row:
                raise WorkerEventError('not_found', 'Worker event was not found')
            return self._receipt(row)

    def revoke_worker(self, registration_id):
        with self._transaction():
            changed = self.connection.execute('UPDATE worker_registrations SET revoked=1 WHERE id=?', (_identifier(registration_id),)).rowcount
            if not changed:
                raise WorkerEventError('not_found', 'Worker registration was not found')

    def queued(self, limit=100):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise WorkerEventError('invalid_limit', 'Invalid event list limit')
        with self._transaction():
            rows = self.connection.execute("SELECT e.* FROM worker_events e JOIN worker_registrations w ON w.id=e.registration_id WHERE e.state='queued' AND w.revoked=0 ORDER BY e.created_at,e.id LIMIT ?", (limit,)).fetchall()
            return [self._receipt(row) for row in rows]

    def claim_event(self, event_id, capabilities):
        """Privileged adapter: commit submitted before it writes to the native owner."""
        if (not isinstance(capabilities, dict) or capabilities.get('alive') is not True
                or capabilities.get('worker_events') is not True or capabilities.get('worker_tool_output') is not True
                or type(capabilities.get('worker_events_protocol')) is not int
                or capabilities.get('worker_events_protocol') != PROTOCOL_VERSION):
            raise WorkerEventError('capability_missing', 'Native worker tool-output delivery is not available')
        epoch = _bounded_text(capabilities.get('epoch'), 200)
        with self._transaction():
            row = self.connection.execute('SELECT e.*,w.revoked FROM worker_events e JOIN worker_registrations w ON w.id=e.registration_id WHERE e.id=?', (_identifier(event_id),)).fetchone()
            if not row:
                raise WorkerEventError('not_found', 'Worker event was not found')
            if row['revoked']:
                raise WorkerEventError('unauthorized', 'Worker registration is revoked')
            if row['state'] != 'queued':
                return {'claimed': False, 'event': self._receipt(row)}
            self.connection.execute("UPDATE worker_events SET state='submitted',owner_epoch=?,updated_at=? WHERE id=?", (epoch, self.clock(), row['id']))
            updated = self.connection.execute('SELECT * FROM worker_events WHERE id=?', (row['id'],)).fetchone()
            envelope = json.loads(row['envelope'])
            request = {'epoch': epoch, 'event_id': row['id'], 'worker_thread_id': envelope['worker_thread_id'],
                       'main_thread_id': envelope['main_thread_id'], 'payload_hash': row['payload_hash'], 'envelope': envelope}
            return {'claimed': True, 'event': self._receipt(updated), 'request': request}

    def settle(self, event_id, owner_epoch, outcome, receipt=None, error_code=None):
        """Only definite native rejection is error; ambiguous write failures are uncertain."""
        if not isinstance(outcome, str) or outcome not in {'accepted', 'error', 'uncertain'}:
            raise WorkerEventError('invalid_outcome', 'Invalid worker event outcome')
        if error_code is not None and (not isinstance(error_code, str) or error_code not in ERROR_CODES):
            raise WorkerEventError('invalid_outcome', 'Invalid worker event error code')
        saved = None
        if receipt is not None:
            if not isinstance(receipt, dict):
                raise WorkerEventError('invalid_receipt', 'Invalid native event receipt')
            saved = {key: _bounded_text(receipt[key], 200) for key in ('turn_id', 'item_id') if receipt.get(key) is not None}
        with self._transaction():
            row = self.connection.execute('SELECT * FROM worker_events WHERE id=?', (_identifier(event_id),)).fetchone()
            if not row:
                raise WorkerEventError('not_found', 'Worker event was not found')
            if row['state'] != 'submitted' or row['owner_epoch'] != owner_epoch:
                raise WorkerEventError('invalid_transition', 'Worker event is not submitted to this native owner')
            self.connection.execute('UPDATE worker_events SET state=?,receipt=?,error_code=?,updated_at=? WHERE id=?',
                (outcome, _canonical(saved) if saved else None, error_code, self.clock(), row['id']))
            return self._receipt(self.connection.execute('SELECT * FROM worker_events WHERE id=?', (row['id'],)).fetchone())

    def reconciliation_request(self, event_id):
        """Privileged only: derive history-query identity from the immutable store.

        The adapter adds the current verified native epoch. A worker never gets
        this operation or supplies its own envelope, target or history evidence.
        """
        with self._transaction():
            row = self.connection.execute('SELECT * FROM worker_events WHERE id=?', (_identifier(event_id),)).fetchone()
            if not row:
                raise WorkerEventError('not_found', 'Worker event was not found')
            if row['state'] not in {'submitted', 'uncertain', 'accepted'}:
                raise WorkerEventError('invalid_transition', 'Worker event has no native attempt to reconcile')
            result = {'event': self._receipt(row)}
            if row['state'] != 'accepted':
                envelope = json.loads(row['envelope'])
                result['request'] = {'event_id': row['id'], 'worker_thread_id': envelope['worker_thread_id'],
                                     'main_thread_id': envelope['main_thread_id'], 'payload_hash': row['payload_hash'],
                                     'envelope': envelope}
            return result

    def reconcile_accepted(self, event_id, native_item):
        """Privileged caller supplies an actual item read from the exact Main's history."""
        if (not isinstance(native_item, dict) or native_item.get('type') != 'functionCallOutput'
                or native_item.get('name') != 'worker_event' or native_item.get('namespace') != 'cockdex'
                or not isinstance(native_item.get('output'), str)):
            raise WorkerEventError('invalid_evidence', 'Native history is not the expected worker tool output')
        try:
            if len(native_item['output'].encode('utf-8')) > MAX_ENVELOPE_BYTES:
                raise ValueError('bounded history only')
            evidence = json.loads(native_item['output'])
            encoded = _canonical(evidence)
        except (ValueError, TypeError, RecursionError, UnicodeEncodeError):
            raise WorkerEventError('invalid_evidence', 'Native worker output is malformed') from None
        with self._transaction():
            row = self.connection.execute('SELECT * FROM worker_events WHERE id=?', (_identifier(event_id),)).fetchone()
            if not row or row['state'] not in {'submitted', 'uncertain', 'accepted'}:
                raise WorkerEventError('invalid_transition', 'Worker event has no uncertain native attempt')
            if not isinstance(evidence, dict) or encoded != row['envelope']:
                raise WorkerEventError('invalid_evidence', 'Native worker output does not match the immutable event')
            if row['state'] == 'accepted':
                return self._receipt(row)
            self.connection.execute("UPDATE worker_events SET state='accepted',error_code=NULL,updated_at=? WHERE id=?", (self.clock(), row['id']))
            return self._receipt(self.connection.execute('SELECT * FROM worker_events WHERE id=?', (row['id'],)).fetchone())

"""Disposable stores and registries only; no live Desktop, pairing or model calls."""
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import ControlAuth, ControlError
from desktop_relay import publish_registry, process_alive, RelayAdapter, GATES
from notifications import WindowsNotifier
from notification_control import NotificationControl


def rejects(fn, error):
    try: fn()
    except error: return
    raise AssertionError('Expected rejection')


with tempfile.TemporaryDirectory(prefix='cockdex-registry-') as temp:
    path = Path(temp) / 'active.json'
    old = {'schemaVersion': 1, 'pid': 12345, 'epoch': 'old'}
    current = {'schemaVersion': 1, 'pid': os.getpid(), 'epoch': 'new'}
    assert process_alive(os.getpid()), 'Probing our Windows PID must never terminate it'
    path.write_text(json.dumps(old))
    with patch('desktop_relay.process_alive', return_value=True):
        rejects(lambda: publish_registry(path, current), OSError)
    assert json.loads(path.read_text()) == old
    with patch('desktop_relay.process_alive', return_value=False):
        publish_registry(path, current)
    assert json.loads(path.read_text()) == current
    path.write_text('{malformed')
    rejects(lambda: publish_registry(path, current), OSError)
    assert path.read_text() == '{malformed'
    path.unlink()
    barrier = threading.Barrier(2)
    def race(number):
        barrier.wait()
        try:
            publish_registry(path, {**current, 'epoch': str(number)})
            return True
        except OSError: return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(race, (1, 2))) == [False, True]
    assert json.loads(path.read_text())['epoch'] in ('1', '2')

with tempfile.TemporaryDirectory(prefix='cockdex-review-readiness-') as temp:
    path = Path(temp) / 'review.json'
    adapter = RelayAdapter(Path(temp) / 'active.json')
    assert adapter.readiness() is None
    adapter.configured_plan = path
    assert adapter.readiness() is None
    path.write_text(json.dumps({'schemaVersion': 1, 'enabled': True, 'reviewed': True,
                               'engine': str(Path(temp) / 'removed-codex.exe'),
                               'gates': {key: True for key in GATES}}))
    assert adapter.readiness()['code'] == 'desktop_engine_review_required'
    path.write_text(json.dumps({'schemaVersion': 1, 'enabled': True, 'reviewed': True,
                               'engine': sys.executable,
                               'engineSha256': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
                               'gates': {key: True for key in GATES}}))
    assert adapter.readiness()['code'] == 'desktop_reload_required'
    assert not any(word in json.dumps(adapter.readiness()) for word in ('token', 'epoch', 'registry'))

with tempfile.TemporaryDirectory(prefix='cockdex-stable-auth-') as temp:
    root = Path(temp)
    first, second = root / 'normal-view', root / 'packaged-view'
    stable = root / 'shared' / 'control-auth-sessions.json'
    legacy = ControlAuth(first)
    ticket = legacy.request_pair('a' * 64, 'Fixture phone')
    legacy.approve_pair(ticket['request_id'], 'approve')
    token, csrf = legacy.claim_pair(ticket['request_id'], 'a' * 64)
    migrated = ControlAuth(first, session_file=stable)
    assert migrated.is_paired(token) and migrated.check(token, csrf) == csrf
    assert token not in stable.read_text()
    # Another AppData view has its own unrelated identity; it must not overwrite
    # or merge into an already-established canonical authentication store.
    unrelated = ControlAuth(second)
    foreign, _ = unrelated.login(local=True)
    restored = ControlAuth(second, session_file=stable)
    assert restored.check(token, csrf) == csrf and restored.check(foreign) is None
    new_token, new_csrf = restored.login(local=True)
    assert ControlAuth(first, session_file=stable).check(new_token, new_csrf) == new_csrf
    key = hashlib.sha256(token.encode()).hexdigest()
    assert restored.sessions[key]['expires'] > time.time() + 364 * 86400
    restored.revoke(token)
    assert ControlAuth(second, session_file=stable).check(token) is None
    assert not list(stable.parent.glob('.control-auth-*.tmp'))

with tempfile.TemporaryDirectory(prefix='cockdex-pair-toast-') as temp:
    auth = ControlAuth(temp)
    notifier = WindowsNotifier.__new__(WindowsNotifier)
    notifier.action_lock, notifier.actions = threading.Lock(), {}
    notifier.seen, notifier.jobs, notifier.push = set(), queue.Queue(), None
    gateway = NotificationControl(None, None, None, None, notifier, auth)
    ticket = auth.request_pair('b' * 64, 'Fixture phone')
    notifier.show_pair(ticket)
    toast = notifier.jobs.get_nowait()
    assert [row['label'] for row in toast['actions']] == ['Chấp thuận', 'Từ chối']
    tokens = [parse_qs(urlsplit(row['url']).query)['token'][0] for row in toast['actions']]
    rejects(lambda: gateway.respond({'token': tokens[0]}, paired=True), ControlError)
    assert gateway.respond({'token': tokens[0]}, local=True)['state'] == 'approved'
    assert auth.claim_pair(ticket['request_id'], 'b' * 64)[0]
    for token in tokens:
        rejects(lambda token=token: gateway.respond({'token': token}, local=True), ControlError)
    ticket = auth.request_pair('c' * 64, 'Other phone')
    notifier.show_pair(ticket)
    toast = notifier.jobs.get_nowait()
    if toast['action'] == 'remove': toast = notifier.jobs.get_nowait()
    token = parse_qs(urlsplit(toast['actions'][1]['url']).query)['token'][0]
    assert gateway.respond({'token': token}, local=True)['state'] == 'rejected'
    ticket = auth.request_pair('d' * 64, 'Expired phone')
    notifier.show_pair(ticket)
    token = next(key for key, row in notifier.actions.items() if row.get('pair_request_id') == ticket['request_id'])
    notifier.actions[token]['expires'] = time.time() - 1
    rejects(lambda: gateway.respond({'token': token}, local=True), ControlError)

print('PASS restart regressions: dead/live/racing registry, canonical paired auth across AppData views, private pair toast decisions/replay/expiry')

"""Device-scoped notification choices persist and govern actual queued delivery."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import ControlAuth, ControlError
from push_alerts import PushAlerts


def rejected(callback, status):
    try:
        callback()
    except ControlError as error:
        assert error.status == status
    else:
        raise AssertionError('Expected rejection')


def paired(auth):
    return auth.login(auth.pairing()['code'])[0]


with tempfile.TemporaryDirectory() as temporary:
    folder = Path(temporary)
    canonical = folder / 'canonical' / 'control-auth-sessions.json'
    auth = ControlAuth(folder / 'legacy-root', session_file=canonical)
    first, second = paired(auth), paired(auth)
    local, _ = auth.login(local=True)
    defaults = {'questions': True, 'completions': True}
    assert auth.get_notification_preferences(first) == defaults
    rejected(lambda: auth.get_notification_preferences(None), 401)
    rejected(lambda: auth.get_notification_preferences('invalid'), 401)
    rejected(lambda: auth.get_notification_preferences(local), 403)
    rejected(lambda: auth.set_notification_preferences(local, {'questions': False}), 403)
    for invalid in (None, [], {}, {'unknown': True}, {'questions': 0}, {'questions': 'false'}, {'completions': None}):
        rejected(lambda: auth.set_notification_preferences(first, invalid), 400)
    assert auth.get_notification_preferences(first) == defaults
    assert auth.set_notification_preferences(first, {'questions': False}) == {'questions': False, 'completions': True}
    assert auth.set_notification_preferences(second, {'completions': False}) == {'questions': True, 'completions': False}
    returned = auth.get_notification_preferences(first)
    returned['completions'] = False
    assert auth.get_notification_preferences(first)['completions'] is True, 'Callers cannot mutate stored preferences'
    auth.set_push_token(first, 'first-synthetic-push-token')
    auth.set_push_token(second, 'second-synthetic-push-token')
    assert set(auth.push_tokens()) == {'first-synthetic-push-token', 'second-synthetic-push-token'}
    assert auth.push_tokens('questions') == ('second-synthetic-push-token',)
    assert auth.push_tokens('completions') == ('first-synthetic-push-token',)
    rejected(lambda: auth.push_tokens('invalid'), 400)
    restored = ControlAuth(folder / 'different-data-root', session_file=canonical)
    assert restored.get_notification_preferences(first) == {'questions': False, 'completions': True}
    assert restored.get_notification_preferences(second) == {'questions': True, 'completions': False}
    assert restored.push_tokens('questions') == auth.push_tokens('questions'), 'Canonical auth, not origin or data-root, owns device choice'
    persisted_before = canonical.read_bytes()
    with patch('control.os.replace', side_effect=PermissionError('Synthetic atomic save failure')):
        rejected(lambda: restored.set_notification_preferences(first, {'completions': False}), 500)
    assert restored.persistence_error
    assert restored.get_notification_preferences(first) == {'questions': False, 'completions': True}
    assert restored.push_tokens('completions') == ('first-synthetic-push-token',), 'Failed writes cannot change actual delivery selection'
    assert canonical.read_bytes() == persisted_before
    assert not list(canonical.parent.glob('.control-auth-*.tmp'))
    restored.set_push_token(first, None)
    restored.set_push_token(first, 'first-synthetic-push-token')
    assert restored.get_notification_preferences(first)['questions'] is False, 'FCM re-registration does not reset device choices'

    # Old paired sessions get defaults; partial/malformed persisted preferences
    # merge known booleans without discarding the existing authenticated device.
    saved = json.loads(canonical.read_text())
    first_key, second_key = (hashlib.sha256(value.encode()).hexdigest() for value in (first, second))
    saved['sessions'][first_key].pop('notification_preferences')
    saved['sessions'][second_key]['notification_preferences'] = {'questions': False, 'completions': 'false', 'unknown': True}
    canonical.write_text(json.dumps(saved))
    migrated = ControlAuth(folder / 'another-root', session_file=canonical)
    assert migrated.get_notification_preferences(first) == defaults
    assert migrated.get_notification_preferences(second) == {'questions': False, 'completions': True}
    assert json.loads(canonical.read_text())['sessions'][second_key]['notification_preferences'] == {'questions': False, 'completions': True}

    with patch.dict('os.environ', {'COCKDEX_FCM_CREDENTIALS': ''}):
        push = PushAlerts(folder / 'empty-credentials', migrated.push_tokens, lambda: 'synthetic-server')
    assert not push.available
    push.credentials = object()  # No worker or network; _deliver is exercised directly.
    sent = []
    push._send = lambda token, payload: sent.append((token, dict(payload))) or True
    migrated.set_notification_preferences(first, {'questions': False, 'completions': True})
    migrated.set_notification_preferences(second, {'questions': True, 'completions': False})
    push.show('question', 'thread')
    push._deliver(*push.jobs.get_nowait())
    assert [token for token, _ in sent] == ['second-synthetic-push-token']
    sent.clear()
    push.show('completion', 'thread', {'type': 'task_completed'})
    push._deliver(*push.jobs.get_nowait())
    assert [token for token, _ in sent] == ['first-synthetic-push-token']
    assert sent[0][1]['type'] == 'task_completed'

    # A job queued before the toggle obeys preferences at delivery, not enqueue.
    sent.clear()
    push.show('queued-before-toggle', 'thread')
    migrated.set_notification_preferences(first, {'questions': True})
    migrated.set_notification_preferences(second, {'questions': False})
    push._deliver(*push.jobs.get_nowait())
    assert [token for token, _ in sent] == ['first-synthetic-push-token']

    # An opt-out during the first device's slow send suppresses the next one.
    migrated.set_notification_preferences(second, {'questions': True})
    sent.clear()
    def in_flight(token, payload):
        sent.append((token, dict(payload)))
        for bearer in (first, second):
            migrated.set_notification_preferences(bearer, {'questions': False, 'completions': False})
        return True
    push._send = in_flight
    push.show('changed-in-flight', 'thread')
    push._deliver(*push.jobs.get_nowait())
    assert len(sent) == 1
    assert not migrated.push_tokens('questions') and not migrated.push_tokens('completions')

    # Cancellation still clears stale notifications on every authenticated phone
    # even after all visible notification categories have been disabled.
    sent.clear()
    push._send = lambda token, payload: sent.append((token, dict(payload))) or True
    push._deliver_resolved('question', 'thread')
    assert {token for token, _ in sent} == {'first-synthetic-push-token', 'second-synthetic-push-token'}
    assert all(payload['type'] == 'request_resolved' for _, payload in sent)
    migrated.revoke(first)
    sent.clear()
    push._deliver_resolved('question', 'thread')
    assert [token for token, _ in sent] == ['second-synthetic-push-token']
    rejected(lambda: migrated.get_notification_preferences(first), 401)
    rejected(lambda: migrated.set_notification_preferences(first, {'questions': True}), 401)
    migrated.sessions[second_key]['expires'] = time.time() - 1
    assert not migrated.push_tokens()
    rejected(lambda: migrated.get_notification_preferences(second), 401)
    push.close()

print('PASS notification preferences: strict paired-device settings, canonical persistence/migration, independent categories, queued/in-flight filtering, unfiltered resolution and revoke')

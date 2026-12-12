"""Read-only native timer projection is exact-thread scoped and authenticated."""
from datetime import datetime, timezone
from email.message import Message
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import ControlAuth
from thread_timers import ThreadTimers, _schedule

def uid():return str(uuid.uuid4())
def instant(value):return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
now = instant('2026-12-12T10:00:00Z')
created = instant('2026-12-10T08:00:00Z') * 1000
daily = 'DTSTART:20261210T080000Z\nRRULE:FREQ=DAILY;BYHOUR=9;BYMINUTE=0;BYSECOND=0'
label, due, source = _schedule(daily, created, now)
assert label == 'Hằng ngày · 09:00' and due == instant('2026-12-13T09:00:00Z') and source == 'calculated'
assert _schedule(daily + ';COUNT=1', created, now)[1] is None
assert _schedule('DTSTART:20261212T080000Z\nRRULE:FREQ=HOURLY;INTERVAL=2', created, now)[1] == instant('2026-12-12T12:00:00Z')
assert _schedule('DTSTART:20261210T080000Z\nRRULE:FREQ=WEEKLY;BYDAY=MO,FR;BYHOUR=9;BYMINUTE=0;BYSECOND=0', created, now)[1] == instant('2026-12-14T09:00:00Z')
assert _schedule(daily + ';UNTIL=20261211T235959Z', created, now)[1] is None
for rule in ['FREQ=DAILY;FREQ=HOURLY', 'FREQ=MONTHLY;BYSETPOS=1', 'FREQ=DAILY;INTERVAL=0',
             'FREQ=WEEKLY;BYDAY=XX', 'FREQ=DAILY;BYHOUR=999', 'FREQ=DAILY;COUNT=0',
             'DTSTART;OTHER=bad:20261212T080000\nRRULE:FREQ=DAILY', 'FREQ=HOURLY;BYMINUTE=0',
             'FREQ=DAILY;COUNT=1;UNTIL=20261211T235959Z', 'not-a-rule']:
    text, value, provenance = _schedule(rule, created, now)
    assert value is None and provenance == 'unavailable' and 'FREQ=' not in text

with tempfile.TemporaryDirectory(prefix='cockdex-timer-view-') as temporary:
    home = Path(temporary);selected, other = uid(), uid()
    def config(thread=selected, **changes):
        key = changes.pop('id', uid());path = home / 'automations' / key / 'automation.toml';path.parent.mkdir(parents=True)
        data = {'version': 1, 'id': key, 'kind': 'heartbeat', 'name': 'Actual reminder',
            'prompt': 'PRIVATE PROMPT MUST NOT LEAVE STORE', 'status': 'ACTIVE', 'rrule': daily,
            'target_thread_id': thread, 'created_at': int(created), 'updated_at': int(created), **changes}
        path.write_text('\n'.join(key + ' = ' + json.dumps(value, ensure_ascii=False) for key, value in data.items()), encoding='utf-8')
        return path
    active = config();paused = config(status='PAUSED', name='Paused reminder');config(thread=other, name='Unrelated private reminder')
    wrong = config(id='bad-id');(home / 'automations' / uid()).mkdir()
    malformed = home / 'automations' / uid() / 'automation.toml';malformed.parent.mkdir();malformed.write_text('bad = [')
    store = ThreadTimers(home)
    before = {path: path.read_bytes() for path in home.glob('automations/*/automation.toml')}
    payload = store.snapshot(selected, now)
    assert payload['read_only'] and payload['incomplete'] and len(payload['timers']) == 2
    byname = {row['name']: row for row in payload['timers']}
    assert byname['Actual reminder']['status'] == 'ACTIVE' and byname['Actual reminder']['next_due_at'] == due
    assert byname['Paused reminder']['next_due_at'] is None
    serialized = json.dumps(payload)
    assert all(secret not in serialized for secret in ('PRIVATE PROMPT', 'Unrelated private', 'FREQ=', 'DTSTART', 'rrule', 'target_thread_id'))
    assert store.snapshot(other, now)['timers'][0]['name'] == 'Unrelated private reminder'
    assert store.snapshot(uid(), now)['timers'] == []
    assert before == {path: path.read_bytes() for path in before}, 'Read-only metadata access never writes native configs'
    with patch.dict(os.environ, {'CODEX_HOME': str(home)}):assert ThreadTimers().home == home

    with patch.dict(os.environ, {'LOCALAPPDATA': str(home / 'profile')}):
        spec = importlib.util.spec_from_file_location('timer_endpoint_server', ROOT / 'app/server.py')
        m = importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    m.THREAD_TIMERS = store;m.CONTROL_AUTH = ControlAuth(home / 'auth', persistent=False)
    token, _ = m.CONTROL_AUTH.login(local=True)
    m.request_owner_metadata = lambda key: {'desktop': True} if key == selected else None
    handler = object.__new__(m.Handler);handler.headers = Message()
    handler.control_context = lambda: (True, token)
    result = [];handler.json = lambda status, data, **_: result.append((status, data))
    def get(query):
        result.clear();handler.path = '/api/control/thread-timers' + query;handler.do_GET();return result[-1]
    assert get('?thread_id=' + selected)[0] == 200
    for query in ['', '?thread_id=nope', '?thread_id=' + selected + '&thread_id=' + selected, '?thread_id=' + selected + '&extra=1']:
        assert get(query)[0] == 400
    assert get('?thread_id=' + other)[0] == 404
    handler.control_context = lambda: (False, 'not-authenticated')
    assert get('?thread_id=' + selected)[0] == 401
    m.MONITOR.stop();m.NOTIFIER.close()

print('PASS thread timers: native target binding, safe read-only metadata, honest bounded schedule dates, malformed isolation, auth and exact query validation')

from pathlib import Path
import json
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from pet_notifications import ActivityLedger

with tempfile.TemporaryDirectory() as folder:
    ledger = ActivityLedger(folder)
    running = [{'id': 'one', 'title': 'Model', 'status': 'running', 'revision': 'turn-one'}]
    rows = ledger.observe(running, now=1000)
    assert len(rows) == 1 and not rows[0]['unread'], 'Running work is activity, not unread notifications'
    completed = [{**running[0], 'status': 'idle', 'revision': 'answer-one'}]
    row = ledger.observe(completed, now=1001)[0]
    assert row['status'] == 'ready' and row['unread']
    assert not ledger.read('one', revision='stale')
    assert ledger.read('one', revision='answer-one')
    assert not ledger.observe(completed, now=1002)[0]['unread']
    restored = ActivityLedger(folder)
    assert not restored.observe(completed, now=1003)[0]['unread'], 'Read notifications stay read after restart'
    restored.observe([{**running[0], 'revision': 'turn-two'}], now=1004)
    latest = [{**completed[0], 'revision': 'answer-two'}]
    row2 = restored.observe(latest, now=1005)[0]
    assert row2['unread'] and row2['marker'] != row['marker']
    assert not restored.read('one', marker=row['marker']), 'An old view cannot dismiss a new completion'
    waiting = [{**latest[0], 'request_marker': 'question-one'}]
    waiting_row = restored.observe(waiting, now=1006)[0]
    assert waiting_row['status'] == 'needs_attention' and waiting_row['unread']
    assert restored.read('one', revision='question-one')
    assert not restored.observe(waiting, now=1007)[0]['unread']
    assert restored.observe([{**waiting[0], 'request_marker': 'question-two'}], now=1008)[0]['unread']
    saved = Path(folder, 'pet-notifications.json').read_text()
    assert 'messages' not in saved and 'token' not in saved
    assert len(json.loads(saved)['rows']) == 1
print('PASS pet notifications: running excluded, exact revision acknowledgement, stale read rejected, new completion/question becomes unread, read state survives restart')

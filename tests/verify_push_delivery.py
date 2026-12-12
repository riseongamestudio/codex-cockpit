"""Verify cancellation, expiry and timing without contacting FCM or using credentials."""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from push_alerts import PushAlerts

with tempfile.TemporaryDirectory() as folder:
    push = PushAlerts(folder, lambda kind=None: ['synthetic-device-token'], lambda: 'synthetic-server')
    # No credentials exist and no worker/network operation is started.
    push.credentials = object()
    sent = []
    push._send = lambda token, payload: sent.append((token, payload)) or True
    push.show('already-resolved', 'thread')
    item = push.jobs.get_nowait()
    push.remove('already-resolved')
    push._deliver(*item)
    assert not sent and push.diagnostics()['recent'][-1]['result'] == 'canceled'
    push.show('expired', 'thread')
    key, thread, queued_at, marker, notice = push.jobs.get_nowait()
    push._deliver(key, thread, queued_at - 61, marker, notice)
    assert not sent and push.diagnostics()['recent'][-1]['result'] == 'expired'
    push.show('live', 'thread', {'title': 'Publisher · Cần trả lời', 'body': 'Cho phép tải tài liệu từ docs.google.com?'})
    push._deliver(*push.jobs.get_nowait())
    assert len(sent) == 1
    token, payload = sent[0]
    assert payload['request_id'] == 'live' and payload['server_id'] == 'synthetic-server'
    assert payload['title'] == 'Publisher · Cần trả lời'
    assert payload['body'] == 'Cho phép tải tài liệu từ docs.google.com?'
    assert abs(int(payload['sent_at_ms']) - time.time() * 1000) < 1000
    assert 0 < int(payload['expires_at_ms']) - int(payload['sent_at_ms']) <= 60000
    timings = push.diagnostics()['recent'][-1]
    assert timings['result'] == 'accepted' and timings['provider_ms'] >= 0
    assert 'token' not in str(push.diagnostics())
    assert 'docs.google.com' not in str(push.diagnostics()), 'Delivery diagnostics never retain request content'
    push.remove('live')
    assert push.resolved.popitem(last=False) == ('live', 'thread')
    push._deliver_resolved('live', 'thread')
    assert sent[-1][1]['type'] == 'request_resolved'
    assert sent[-1][1]['request_id'] == 'live' and sent[-1][1]['thread_id'] == 'thread'
    assert sent[-1][1]['expires_at_ms'] == '0', 'Earlier clients ignore cancellation instead of rendering it'
    assert 'title' not in sent[-1][1] and 'body' not in sent[-1][1], 'A clear message carries no request content'
    push.remove('live')
    assert not push.resolved, 'A duplicate resolution does not resend'
    push.show('task-complete-fixture', 'thread', {'type':'task_completed','title':'Fish Sort · Đã xong','body':'Build completed.'})
    push._deliver(*push.jobs.get_nowait())
    assert sent[-1][1]['type'] == 'task_completed' and 'actions' not in sent[-1][1]

    # Resolve during an uncertain in-flight send. That original may have reached
    # FCM, so its cancellation must still reach devices after the send returns.
    def in_flight(token, payload):
        sent.append((token, payload))
        push.remove('in-flight')
        return False
    push._send = in_flight
    push.show('in-flight', 'original-thread')
    push._deliver(*push.jobs.get_nowait())
    assert push.resolved.popitem(last=False) == ('in-flight', 'original-thread')
    push._send = lambda token, payload: sent.append((token, payload)) or True
    for i in range(100):
        push.show('closed-' + str(i), 'thread')
        item = push.jobs.get_nowait()
        push.remove(item[0])
        push._deliver(*item)
    assert len(push.diagnostics()['recent']) == 64
    push.close()
print('PASS push: queued cancellation, delivered/uncertain request resolution, exact identities, legacy-safe clears, bounded credential-free diagnostics')

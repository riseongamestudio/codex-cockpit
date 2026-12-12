"""Complete batches exceed old counts, retain ownership and fail before oversized IO."""
import base64
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import threading
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from attachments import Attachments
from control import AppServer, Controller, ControlError, _input_images, MAX_INPUT_IMAGE_BYTES, MAX_NATIVE_FRAME_BYTES
from desktop_relay import Relay
import desktop_relay as relay_module

def uid():return str(uuid.uuid4())
def rejected(call, status=None):
    try:call()
    except ControlError as error:
        assert status is None or error.status == status
        return
    raise AssertionError('Expected complete batch rejection')

# A real PNG payload; all supplied items must survive without a four-item slice.
PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j6S8AAAAASUVORK5CYII='
images = [PNG] * 17
assert _input_images(images) == images
rejected(lambda: _input_images(images + ['file:///private/secret.png']), 400)
rejected(lambda: _input_images([PNG] + ['data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'x' * MAX_INPUT_IMAGE_BYTES).decode()]), 413)

with tempfile.TemporaryDirectory(prefix='cockdex-full-attachment-batch-') as temporary:
    root = Path(temporary);thread, other = uid(), uid()
    store = Attachments(root / 'uploads', lambda value: {'title': 'fixture'} if value in {thread, other} else None)
    uploaded = [store.upload({'thread_id': thread, 'name': 'file-' + str(index) + '.bin',
                 'data': base64.b64encode(bytes([index, 0, 255])).decode()}) for index in range(23)]
    body = {'action': 'send', 'thread_id': thread, 'text': 'Read all files', 'attachments': [row['id'] for row in uploaded]}
    prepared = store.prepare(body)
    assert prepared['attachments'] == body['attachments']
    for row in uploaded:
        actual = store.folder / row['id'] / 'payload' / row['name']
        assert str(actual.absolute()) in prepared['text'] and actual.is_file()
    assert prepared['text'].count('## file-') == 23 and prepared['text'].endswith('Read all files')
    alien = store.upload({'thread_id': other, 'name': 'alien.txt', 'data': 'eA=='})
    rejected(lambda: store.prepare({**body, 'attachments': [*body['attachments'], alien['id']]}), 409)

    class Connection:
        calls = []
        def rpc(self, method, params):
            self.calls.append((method, copy.deepcopy(params)));return {'turn': {'id': uid()}}
    connection = Connection()
    controller = Controller(root / 'controller', root, command=['never-started'])
    controller._connect = lambda: connection
    controller.connection = connection
    controller.threads[thread] = {'id': thread, 'title': 'Batch fixture', 'status': 'idle', 'turn_id': None,
                                  'messages': [], 'cwd': str(root)}
    sent = controller.perform({**prepared, 'operation_id': uid(), 'images': images})
    assert sent['accepted']
    method, params = connection.calls[-1]
    assert method == 'turn/start' and [item['url'] for item in params['input'] if item['type'] == 'image'] == images
    assert params['input'][0]['text'] == prepared['text']
    item = {'type': 'userMessage', 'id': 'native-all-images',
            'content': [{'type': 'image', 'url': value} for value in images]}
    controller._event(connection, {'method': 'item/completed', 'params': {'threadId': thread, 'item': item}})
    projected = next(row for row in controller.threads[thread]['messages'] if row['id'] == item['id'])
    assert projected['images'] == images and projected['image_count'] == len(images)
    hydrated = {'messages': []};controller._hydrate(hydrated, {'turns': [{'items': [item]}]})
    assert hydrated['messages'][0]['images'] == images and hydrated['messages'][0]['image_count'] == 17

    # Real native message builder must carry every input to its exact owner and
    # deduplicate the operation. The fake consumes wire frames, not model calls.
    frames = []
    def write(raw):
        frame = json.loads(raw);frames.append(frame)
        result = {'thread': {'id': thread, 'status': {'type': 'idle'}}} if frame['method'] == 'thread/read' else {'turn': {'id': 'fixture-turn'}}
        relay.observe({'id': frame['id'], 'result': result})
    relay = Relay(write)
    payload = {'epoch': relay.epoch, 'thread_id': thread, 'operation_id': uid(), 'text': prepared['text'], 'images': images}
    receipt = relay.send_message(payload)
    assert receipt['accepted'] and frames[-1]['params']['input'][0]['text'] == prepared['text']
    assert [part['url'] for part in frames[-1]['params']['input'] if part['type'] == 'image'] == images
    assert relay.send_message(payload) == receipt and len(frames) == 2

    # Both native idle/steer frames are rejected as complete batches before the
    # user-write boundary. Exact UTF-8 size is significant, not image count.
    for status in ('idle', 'active'):
        frames = []
        def bounded_write(raw):
            frame = json.loads(raw);frames.append(frame)
            if frame['method'] == 'thread/read':
                result = {'thread': {'id': thread, 'status': {'type': status}}}
            elif frame['method'] == 'thread/turns/list':
                result = {'data': [{'id': 'active-fixture-turn', 'status': 'inProgress'}]}
            else:
                result = {'turn': {'id': 'accepted-fixture-turn'}}
            bounded.observe({'id': frame['id'], 'result': result})
        bounded = Relay(bounded_write)
        pending = {'epoch': bounded.epoch, 'thread_id': thread, 'operation_id': uid(), 'text': 'Đủ mọi ảnh', 'images': images}
        params = {'threadId': thread, 'input': [{'type': 'text', 'text': pending['text'], 'text_elements': []},
                  *[{'type': 'image', 'url': image} for image in images]], 'clientUserMessageId': pending['operation_id']}
        method = 'turn/start'
        if status == 'active':params['expectedTurnId'] = 'active-fixture-turn';method = 'turn/steer'
        expected = {'jsonrpc': '2.0', 'id': 'cockdex-native-' + '0' * 36, 'method': method, 'params': params}
        exact_size = len(relay_module._json(expected)) + 1
        with patch.object(relay_module, 'MAX_FRAME', exact_size - 1):
            try:bounded.send_message(pending)
            except relay_module.RelayError as error:assert error.status == 413
            else:raise AssertionError('Native frame exceeded exact byte bound')
        assert all(frame['method'] not in {'turn/start', 'turn/steer'} for frame in frames)
        assert not bounded.message_operations, 'Known pre-dispatch byte rejection releases the operation slot'
        with patch.object(relay_module, 'MAX_FRAME', exact_size):
            assert bounded.send_message(pending)['accepted']
        written = [frame for frame in frames if frame['method'] in {'turn/start', 'turn/steer'}]
        assert len(written) == 1 and written[0]['params'] == params
        assert len(relay_module._json(written[0])) + 1 == exact_size

# Exact serialized wire bytes are checked before a byte reaches the stream;
# removing count caps must not turn an oversized batch into a partial write.
app = object.__new__(AppServer);app.write_lock = threading.Lock()
output = io.BytesIO();app.process = SimpleNamespace(poll=lambda: None, stdin=output)
rejected(lambda: app.send({'method': 'fixture', 'params': {'images': ['x' * MAX_NATIVE_FRAME_BYTES]}}), 413)
assert output.getvalue() == b''
app.send({'method': 'fixture', 'params': {'images': images}})
assert json.loads(output.getvalue())['params']['images'] == images

print('PASS complete attachment batches: 17 images +23 real scoped uploads, exact managed/native input, event/resume fidelity, all-or-nothing validation and oversized frame rejection before IO')

"""Upload bytes/path containment/thread binding. No production data or network."""
import base64
from pathlib import Path
import sys
import tempfile
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from attachments import Attachments
from control import ControlError

thread, other = str(uuid.uuid4()), str(uuid.uuid4())
def rejects(call):
    try: call()
    except ControlError: return
    raise AssertionError('Expected upload rejection')

with tempfile.TemporaryDirectory() as directory:
    store = Attachments(Path(directory) / 'uploads', lambda value: {'title': 'fixture'} if value == thread else None)
    payload = b'Any binary file\x00\xff'
    saved = store.upload({'thread_id': thread, 'name': '../Mixed Case.TXT', 'data': base64.b64encode(payload).decode()})
    assert saved['name'] == '_Mixed Case.TXT'
    path = store.folder / saved['id'] / 'payload' / saved['name']
    assert path.read_bytes() == payload and path.resolve().is_relative_to(store.folder.resolve())
    body = {'action': 'send', 'thread_id': thread, 'text': 'Read this file', 'attachments': [saved['id']]}
    prepared = store.prepare(body)
    assert str(path) in prepared['text'] and prepared['text'].endswith('## My request:\nRead this file')
    assert store.prepare(body) == prepared, 'Preparation must be deterministic for operation replay'
    rejects(lambda: store.prepare({**body, 'thread_id': other}))
    rejects(lambda: store.prepare({**body, 'attachments': ['../../outside']}))
    rejects(lambda: store.prepare({**body, 'attachments': [{}]}))
    rejects(lambda: store.upload({'thread_id': other, 'name': 'secret', 'data': ''}))
    rejects(lambda: store.upload({'thread_id': thread, 'name': 'a', 'data': 'not base64'}))
    for name in ('metadata.json', 'CON.txt'):
        result = store.upload({'thread_id': thread, 'name': name, 'data': ''})
        assert (store.folder / result['id'] / 'metadata.json').is_file()
        assert (store.folder / result['id'] / 'payload' / result['name']).is_file()
print('PASS attachment bytes, filename containment, metadata collision, device names and thread binding')

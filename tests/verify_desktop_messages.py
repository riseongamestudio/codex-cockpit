"""Only actual Desktop incoming surfaces become collaborator messages."""
import copy
import hashlib
import html
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from desktop_messages import extract_incoming, MAX_ENVELOPE_CHARS

THREAD = '01a25509-6b9b-7850-8910-8dcc1d9d7d33'
MESSAGE = 'fco_01a2586d-adb3-7f92-ad5e-f8c70246a068'
body = 'Tin gửi & nội dung <quoted>\nĐây là dòng thứ hai.'
envelope = '<codex_delegation>\n<source_thread_id>' + THREAD + '</source_thread_id>\n<input>' + html.escape(body) + '</input>\n</codex_delegation>'
payload = {'type': 'function_call_output', 'name': 'send_message_to_thread', 'namespace': 'codex_app', 'id': MESSAGE, 'output': envelope}
original = {'type': 'response_item', 'timestamp': '2026-12-12T00:00:00Z', 'payload': payload}
mirror_payload = {**payload, 'type': 'FunctionCallOutput'}
mirror = {'type': 'event_msg', 'timestamp': '2026-12-12T00:00:00Z', 'payload': {'type': 'item_completed', 'item': mirror_payload}}
expected = {'text': body, 'source_thread_id': THREAD, 'message_id': MESSAGE,
            'native_text_sha256': hashlib.sha256(body.encode('utf-8')).hexdigest()}
assert extract_incoming(original) == extract_incoming(mirror) == expected
before = copy.deepcopy(original);extract_incoming(original);assert original == before
assert 'author' not in expected and 'role' not in expected, 'Transport must not invent Claude/human identity'

for candidate in (
    {**original, 'type': 'event_msg'},
    {**original, 'payload': {**payload, 'namespace': 'other'}},
    {**original, 'payload': {**payload, 'name': 'read_thread'}},
    {**original, 'payload': {**payload, 'type': 'message'}},
    {**original, 'payload': {**payload, 'type': 'custom_tool_call_output'}},
    {'type': 'event_msg', 'payload': {'type': 'item_started', 'item': mirror_payload}},
    {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {**mirror_payload, 'type': 'McpToolCall', 'result': {'content': [{'type': 'text', 'text': envelope}]}}}},
    {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': envelope}]}},
    {'type': 'response_item', 'payload': {**payload, 'output': {'text': envelope}}},
    {'type': 'response_item', 'payload': {**payload, 'output': [{'type': 'text', 'text': envelope}]}},
    {'type': 'response_item', 'payload': {**payload, 'output': None, 'result': {'content': [{'type': 'text', 'text': envelope}]}}},
):
    assert extract_incoming(candidate) is None, candidate
for output in ('Quoted tool context:\n'+envelope, envelope+'\nOther tool output', envelope.replace(THREAD, '../not-uuid'), envelope.replace('<input>', '<input>   ').replace(html.escape(body), ''), '<!DOCTYPE foo>'+envelope, 'x' * (MAX_ENVELOPE_CHARS + 1)):
    assert extract_incoming({**original, 'payload': {**payload, 'output': output}}) is None

# Identical text in two original messages must remain independently identifiable;
# mirror deduplication belongs to ingestion using the actual stable host itemID.
second = {**original, 'payload': {**payload, 'id': MESSAGE+'-another'}}
assert extract_incoming(second)['text'] == body
assert extract_incoming(second)['message_id'] != extract_incoming(original)['message_id']
without_id = extract_incoming({**original, 'payload': {key:value for key,value in payload.items() if key!='id'}})
assert without_id['message_id'] is None and without_id['text'] == body
malformed_id = extract_incoming({**original, 'payload': {**payload, 'id': '<unsafe-id>'}})
assert malformed_id['message_id'] is None

print('PASS incoming Desktop messages: exact native output/mirror identity, full-envelope provenance, safe text unescape, transport-only attribution, repeated-message IDs and rejection of nested/quoted/read-thread context')

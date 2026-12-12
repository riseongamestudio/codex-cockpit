"""Lazy visible-message reads use one indexed source line and preserve preview bounds."""
from array import array
from http.server import ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler
from unittest.mock import patch
import uuid


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))


with tempfile.TemporaryDirectory(prefix='cockdex-full-message-') as temporary, patch.dict(os.environ, {'LOCALAPPDATA': temporary}):
    spec = importlib.util.spec_from_file_location('full_message_test', ROOT / 'app/server.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    folder = Path(temporary)
    thread_id = str(uuid.uuid4())
    path = folder / ('rollout-' + thread_id + '.jsonl')
    ts = '2026-12-12T10:00:00Z'
    def row(kind, payload):
        return {'type': kind, 'timestamp': ts, 'payload': payload}
    def message(role, text, **extra):
        return row('response_item', {'type': 'message', 'role': role, 'content': [{'type': 'input_text' if role == 'user' else 'output_text', 'text': text}], **extra})
    long_user = '\n'.join(f'QA line {index:03}: ' + 'long message content ' * 4 for index in range(95)) + '\nFINAL USER LINE 095 <script>alert(1)</script>'
    long_assistant = ('Visible answer paragraph\n' * 230) + '\nFINAL ASSISTANT END :codex-annotation{index="1" id="abc-123"}\nBearer abcdefghijklmnopqrstuvwxyz\n<oai-mem-citation><citation_entries>Private citations</citation_entries><rollout_ids>secret-id</rollout_ids></oai-mem-citation>'
    question = '<send_user_message_question_reply>' + json.dumps([{'questionItemId': 'q', 'question': 'Question context ' * 350, 'answer': 'Visible chosen answer'}]) + '</send_user_message_question_reply>'
    rows = [message('user', long_user, id='user-1'), message('assistant', long_assistant, channel='final'),
            row('response_item', {'type': 'reasoning', 'summary': [{'text': 'Not a visible chat message'}]}),
            row('response_item', {'type': 'function_call_output', 'call_id': 'private-tool', 'output': 'Private tool output'}),
            message('assistant', 'PRIVATE ANALYSIS MUST NOT LEAK', channel='analysis'),
            message('user', '<codex_internal_context>Hidden</codex_internal_context>\nActual user text'),
            message('user', question)]
    path.write_text(''.join(json.dumps(value) + '\n' for value in rows), encoding='utf-8')
    session = m.Session(path, path.stat()); session.read(path.stat())
    monitor = m.Monitor.__new__(m.Monitor)
    monitor.lock, monitor.lock_ids, monitor.files = threading.RLock(), set(), {path: session}
    previews = list(session.timeline)
    assert previews[0]['text_more'] and len(previews[0]['text']) == m.MAX_TEXT + 1
    assert previews[1]['text_more'] and len(previews[1]['text']) <= m.MAX_TEXT + 1
    assert all(len(entry['text']) <= m.MAX_TEXT + 1 for entry in session.user_messages)
    assert not any(entry.get('text_more') for entry in previews if entry['kind'] not in {'user', 'assistant'})
    first = monitor.chat_message(thread_id, 1, session.history_version)['message']
    assert first['text'] == long_user and first['text'].endswith('FINAL USER LINE 095 <script>alert(1)</script>')
    answer = monitor.chat_message(thread_id, 2, session.history_version)['message']
    assert 'FINAL ASSISTANT END' in answer['text']
    assert 'codex-annotation' not in answer['text'] and 'Private citations' not in answer['text']
    assert 'abcdefghijklmnopqrstuvwxyz' not in answer['text'] and '[đã ẩn]' in answer['text']
    assert monitor.chat_message(thread_id, 3, session.history_version) is None
    assert monitor.chat_message(thread_id, 4, session.history_version) is None
    assert monitor.chat_message(thread_id, 5, session.history_version)['message']['text'] == 'Actual user text'
    reply = monitor.chat_message(thread_id, 6, session.history_version)['message']
    assert 'send_user_message_question_reply' not in reply['text']
    assert reply['question_replies'][0]['question'] == 'Question context ' * 350
    assert reply['question_replies'][0]['answer'] == 'Visible chosen answer'
    history = monitor.history_page(thread_id)
    assert history['entries'][0]['history_version'] == session.history_version
    assert history['entries'][0]['text_more'] and 'history_version' not in history['entries'][4]
    assert monitor.rendered_units(session, include_live=False)[0]['text_more']
    assert monitor.conversation_preview(session)[-1]['text_more']
    try:
        monitor.chat_message(thread_id, 1, 'stale')
    except m.ControlError as error:
        assert error.status == 409
    else:
        raise AssertionError('Stale sequence generation accepted')
    assert monitor.chat_message(thread_id, 0, session.history_version) is None
    assert monitor.chat_message(thread_id, 999, session.history_version) is None

    # Even an invalid internal pointer must not turn private analysis into a message.
    offsets = []
    with path.open('rb') as source:
        while True:
            position = source.tell(); line = source.readline()
            if not line: break
            offsets.append(position)
    old_offsets = session.entry_offsets
    session.entry_offsets = array('Q', [offsets[4], *old_offsets[1:]])
    assert monitor.chat_message(thread_id, 1, session.history_version) is None
    session.entry_offsets = old_offsets

    cache = m.SessionCache(folder / 'cache'); cache.save(session, path.stat())
    restored = cache.load(path, path.stat())
    assert restored and restored.timeline[0]['text_more']
    token, _ = m.CONTROL_AUTH.login(local=True)
    http = ThreadingHTTPServer(('127.0.0.1', 0), m.Handler)
    serving = threading.Thread(target=http.serve_forever, daemon=True); serving.start()
    base = 'http://127.0.0.1:' + str(http.server_port)
    client = build_opener(ProxyHandler({}))
    query = {'thread_id': thread_id, 'entry': '1', 'history_version': session.history_version}
    def get(params, authenticated=True, extra_headers=None):
        headers = {'Cookie': 'monitor_control=' + token} if authenticated else {}
        headers.update(extra_headers or {})
        try:
            with client.open(Request(base + '/api/control/chat-message?' + urlencode(params), headers=headers)) as response:
                return response.status, json.load(response)
        except HTTPError as response:
            return response.code, json.load(response)
    try:
        with patch.object(m, 'MONITOR', monitor):
            assert get(query, False)[0] == 401
            assert get(query)[1]['message']['text'] == long_user
            assert get({**query, 'history_version': 'stale'})[0] == 409
            assert get({**query, 'entry': '-1'})[0] == 404
            assert get({**query, 'entry': '0'})[0] == 404
            assert get({**query, 'entry': '3'})[0] == 404
            assert get({**query, 'extra': 'ignored'})[0] == 404
            assert get(query, extra_headers={'Sec-Fetch-Site': 'cross-site'})[0] == 403
    finally:
        http.shutdown(); http.server_close(); serving.join(timeout=3)

    # Same inode/length with rewritten contents is stale, not a new readable sequence.
    before = path.stat()
    os.utime(path, (before.st_atime, before.st_mtime + 5))
    try:
        monitor.chat_message(thread_id, 1, session.history_version)
    except m.ControlError as error:
        assert error.status == 409
    else:
        raise AssertionError('Source rewrite was accepted')
    os.utime(path, (before.st_atime, before.st_mtime))
    path.rename(folder / 'original.jsonl')
    path.write_text('x' * (m.MAX_LINE + 1) + '\n', encoding='utf-8')
    session.identity = (path.stat().st_dev, path.stat().st_ino)
    session.offset, session.mtime = 0, path.stat().st_mtime
    assert monitor.chat_message(thread_id, 1, session.history_version) is None
    m.MONITOR.stop_event.set()

print('PASS full visible messages: bounded previews/receipts, exact long tails, sanitized replies, indexed-only analysis/tool rejection, auth, stale source/version and oversized line rejection')

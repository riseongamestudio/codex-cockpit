"""The question and reply records used by the Codex Desktop composer."""
import hashlib
import json
import re

TRANSPORT = 'desktop-question'
METHOD = 'item/tool/requestUserInput'
REPLY_START = '<send_user_message_question_reply>'
REPLY_END = '</send_user_message_question_reply>'


def desktop_question(thread_id, turn_id, item):
    if not isinstance(item, dict) or item.get('type') != 'AgentMessage' or not isinstance(turn_id, str):
        return None
    item_id = item.get('id')
    questions = item.get('questions')
    if (not isinstance(item_id, str) or not re.fullmatch(r'call_[A-Za-z0-9_-]{1,155}', item_id)
            or not isinstance(questions, list) or not 1 <= len(questions) <= 8):
        return None
    values = []
    for index, question in enumerate(questions):
        if not isinstance(question, dict):
            return None
        title, options = question.get('title'), question.get('options', [])
        if options is None:
            options = []
        if (not isinstance(title, str) or not title.strip() or len(title) > 1500
                or not isinstance(options, list) or len(options) > 12
                or any(not isinstance(option, str) or not option.strip() or len(option) > 500
                       for option in options)):
            return None
        values.append({
            'id': json.dumps(['request_user_input_async', item_id, index], separators=(',', ':')),
            'question': title,
            'options': [{'label': option} for option in dict.fromkeys(options)],
        })
    identity = json.dumps([thread_id, turn_id, values], ensure_ascii=False, separators=(',', ':'))
    key = TRANSPORT + '-' + hashlib.sha256(identity.encode()).hexdigest()
    return {'key': key, 'thread_id': thread_id, 'turn_id': turn_id, 'state': 'pending',
            'transport': TRANSPORT, 'method': METHOD, 'params': {'questions': values}}


def question_replies(text, include_identity=False):
    stripped = text.strip()
    if not (stripped.startswith(REPLY_START) and stripped.endswith(REPLY_END)):
        return None
    try:
        replies = json.loads(stripped[len(REPLY_START):-len(REPLY_END)])
    except (ValueError, RecursionError):
        return None
    replies = [replies] if isinstance(replies, dict) else replies
    if (not isinstance(replies, list) or not replies or
            any(not isinstance(reply, dict) or not all(isinstance(reply.get(field), str)
                for field in ('questionItemId', 'question', 'answer')) for reply in replies)):
        return None
    return [{**({'questionItemId': reply['questionItemId']} if include_identity else {}),
             'question': reply['question'], 'answer': reply['answer']} for reply in replies]


def visible_question_reply(text):
    replies = question_replies(text)
    return '\n\n'.join(reply['question'] + '\n' + reply['answer'] for reply in replies) if replies else text

"""Exact native async-question envelopes, never delegated chat messages."""
import json
from control import ControlError, identifier, text
from desktop_questions import REPLY_START, REPLY_END, question_replies


def native_question(item, turn_id):
    from desktop_questions import desktop_question
    if not isinstance(item, dict) or item.get('type') not in ('agentMessage', 'AgentMessage'):
        return None
    return desktop_question('validation', turn_id, {**item, 'type': 'AgentMessage'})


def reply_envelope(request, response):
    """Use the same stable identity and original question as Desktop's composer."""
    identifier(request.get('thread_id'))
    questions = request.get('params', {}).get('questions')
    answers = response.get('answers') if isinstance(response, dict) else None
    if (not isinstance(response, dict) or set(response) != {'answers'}
            or not isinstance(questions, list) or not questions
            or not isinstance(answers, dict) or not answers
            or set(answers) - {q['id'] for q in questions}):
        raise ControlError('Chọn hoặc nhập câu trả lời cho câu hỏi gốc')
    replies = []
    for question in questions:
        if question['id'] not in answers:
            continue
        value = answers[question['id']]
        if not isinstance(value, dict) or set(value) != {'answers'} or not isinstance(value['answers'], list) or len(value['answers']) != 1:
            raise ControlError('Câu trả lời không hợp lệ')
        answer = text(value['answers'][0], 16000)
        replies.append({'questionItemId': question['id'], 'question': question['question'], 'answer': answer})
    return REPLY_START + '\n' + json.dumps(replies, ensure_ascii=False, separators=(',', ':')) + '\n' + REPLY_END


def validate_native_question(request, entries, answer_ids=None):
    """Require the exact question in the owner's current native item page."""
    expected = request.get('params', {}).get('questions')
    found, answered = False, set()
    for entry in entries:
        item = entry.get('item', entry)
        turn_id = entry.get('turnId', request.get('turn_id'))
        candidate = native_question(item, turn_id)
        if (candidate and turn_id == request.get('turn_id')
                and all(q in candidate['params']['questions'] for q in expected or [])):
            found = True
        if item.get('type') in ('userMessage', 'steeringUserMessage'):
            if item.get('type') == 'steeringUserMessage' and item.get('status') != 'accepted' and not item.get('steerAcknowledged'):
                continue
            parts = item.get('content', item.get('input', []))
            value = '\n'.join(part.get('text', '') for part in parts if part.get('type') in ('text', 'input_text'))
            answered.update(reply['questionItemId'] for reply in question_replies(value, include_identity=True) or [])
    selected = set(answer_ids) if answer_ids is not None else {q['id'] for q in expected or []}
    if not found or selected & answered:
        raise ControlError('Câu hỏi đã được trả lời hoặc không còn trong phiên gốc', 409)

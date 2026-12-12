"""Human answers returned to a waiting Cockdex MCP tool, never as chat messages."""
import copy
import secrets
import threading
import time

from control import ControlError, identifier

TRANSPORT = 'cockdex-human-input'


class HumanInput:
    def __init__(self, metadata, notifier=None):
        self.metadata, self.notifier = metadata, notifier
        self.lock = threading.Lock()
        self.requests = {}
        self.closed = False

    def _prune(self):
        now = time.monotonic()
        expired = [key for key, item in self.requests.items() if item['deadline'] <= now]
        for key in expired:
            self.requests.pop(key)
            if self.notifier:
                self.notifier.remove(key)

    def create(self, body):
        thread_id = identifier(body.get('thread_id'))
        operation = identifier(body.get('operation_id'))
        owner = self.metadata(thread_id)
        if not owner or not owner.get('desktop'):
            raise ControlError('Không tìm thấy chat Codex Desktop đang yêu cầu câu trả lời.', 409)
        questions = body.get('questions')
        if not isinstance(questions, list) or not 1 <= len(questions) <= 8:
            raise ControlError('Danh sách câu hỏi không hợp lệ.')
        values = []
        for index, question in enumerate(questions):
            if not isinstance(question, dict) or set(question) - {'title', 'options'}:
                raise ControlError('Câu hỏi không hợp lệ.')
            title, options = question.get('title'), question.get('options', [])
            if (not isinstance(title, str) or not title.strip() or len(title) > 1500
                    or not isinstance(options, list) or len(options) > 12
                    or any(not isinstance(value, str) or not value.strip() or len(value) > 500 for value in options)):
                raise ControlError('Nội dung câu hỏi không hợp lệ.')
            values.append({'id': str(index), 'question': title,
                           'options': [{'label': value} for value in dict.fromkeys(options)]})
        key = TRANSPORT + '-' + secrets.token_hex(24)
        row = {'key': key, 'thread_id': thread_id, 'state': 'pending', 'transport': TRANSPORT,
               'method': 'item/tool/requestUserInput', 'params': {'questions': values}}
        with self.lock:
            self._prune()
            if self.closed or len(self.requests) >= 32:
                raise ControlError('Chưa thể tạo câu hỏi mới.', 503)
            if any(item['operation'] == operation for item in self.requests.values()):
                raise ControlError('Yêu cầu này đã được tiếp nhận; không tạo lại.', 409)
            self.requests[key] = {'row': row, 'operation': operation, 'deadline': time.monotonic() + 900,
                                  'answer': None}
        if self.notifier:
            self.notifier.show(key, thread_id, owner.get('title') or 'Codex Desktop', row)
        return {'request_key': key}

    def pending(self):
        with self.lock:
            self._prune()
            return [copy.deepcopy(item['row']) for item in self.requests.values() if item['answer'] is None]

    def poll(self, body):
        thread_id, operation = identifier(body.get('thread_id')), identifier(body.get('operation_id'))
        with self.lock:
            self._prune()
            item = self.requests.get(body.get('request_key'))
            if not item or item['row']['thread_id'] != thread_id or item['operation'] != operation:
                raise ControlError('Câu hỏi đã đóng hoặc hết hạn.', 409)
            return {'pending': item['answer'] is None, 'response': copy.deepcopy(item['answer'])}

    def respond(self, thread_id, key, response):
        with self.lock:
            self._prune()
            item = self.requests.get(key)
            if not item or item['row']['thread_id'] != thread_id or item['answer'] is not None:
                raise ControlError('Câu hỏi đã được trả lời hoặc hết hạn.', 409)
            if not isinstance(response, dict) or set(response) != {'answers'} or not isinstance(response['answers'], dict):
                raise ControlError('Câu trả lời không hợp lệ.')
            answers = response['answers']
            expected = {question['id'] for question in item['row']['params']['questions']}
            if answers and set(answers) != expected:
                raise ControlError('Cần trả lời đúng các câu hỏi hiện tại.')
            for value in answers.values():
                if (not isinstance(value, dict) or set(value) != {'answers'}
                        or not isinstance(value['answers'], list) or len(value['answers']) != 1
                        or not isinstance(value['answers'][0], str) or not value['answers'][0].strip()
                        or len(value['answers'][0]) > 8000):
                    raise ControlError('Nội dung trả lời không hợp lệ.')
            item['answer'] = copy.deepcopy(response)
            item['deadline'] = time.monotonic() + 120
        if self.notifier:
            self.notifier.remove(key)
        return {'submitted': True}

    def cancel(self, body):
        self.poll(body)
        with self.lock:
            self.requests.pop(body['request_key'], None)
        if self.notifier:
            self.notifier.remove(body['request_key'])
        return {'closed': True}

    def close(self):
        with self.lock:
            self.closed = True
            self.requests.clear()

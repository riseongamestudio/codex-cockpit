"""Use existing exact-request response paths for explicit notification taps."""
import copy
import re
from control import ControlError, identifier
from notification_actions import response


class NotificationControl:
    def __init__(self, core, external, hook, human, notifier, auth=None):
        self.core, self.external, self.hook, self.human, self.notifier = core, external, hook, human, notifier
        self.auth = auth

    def _identity(self, thread_id, key):
        thread_id = identifier(thread_id)
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key):
            raise ControlError('Mã yêu cầu không hợp lệ')
        return thread_id, key

    def locate(self, thread_id, key):
        thread_id, key = self._identity(thread_id, key)
        for owner, transport in [(self.core, None), (self.external.cli, 'shared-cli-daemon')]:
            with owner.lock:
                row = owner.pending.get(key)
                if row and row.get('thread_id') == thread_id:
                    value = copy.deepcopy({k: v for k, v in row.items() if k != 'connection'})
                    if transport:
                        value['transport'] = transport
                    return value
        for row in [*self.external.relay_pending(), *self.hook.pending(), *self.human.pending()]:
            if row['key'] == key and row['thread_id'] == thread_id:
                return row
        return None

    def status(self, thread_id, key):
        row = self.locate(thread_id, key)
        return {'pending': row is not None, 'state': row.get('state', 'pending') if row else 'resolved'}

    def respond(self, body, *, local=False, paired=False):
        if not isinstance(body, dict):
            raise ControlError('Lựa chọn thông báo không hợp lệ')
        if set(body) == {'token'}:
            if not local:
                raise ControlError('Nút này dành cho thông báo trên máy tính', 403)
            body = self.notifier.notification_action(body['token'])
            if body.get('pair_request_id') and self.auth is not None:
                result = self.auth.approve_pair(body['pair_request_id'], body['decision'])
                self.notifier.remove(body['pair_request_id'])
                return {'accepted': True, 'pair_request_id': body['pair_request_id'], 'state': result['state']}
        if (set(body) - {'thread_id', 'request_key', 'choice', 'operation_id', 'answer'}
                or not {'thread_id', 'request_key', 'choice', 'operation_id'} <= set(body)):
            raise ControlError('Lựa chọn thông báo không hợp lệ')
        if not local and not paired:
            raise ControlError('Cần thiết bị đã ghép nối', 403)
        thread_id, key = self._identity(body['thread_id'], body['request_key'])
        operation = identifier(body['operation_id'])
        row = self.locate(thread_id, key)
        if not row:
            raise ControlError('Yêu cầu đã được xử lý hoặc hết hiệu lực', 409)
        transport = row.get('transport')
        if transport == 'desktop-permission-hook' and local:
            raise ControlError('Duyệt yêu cầu này trên điện thoại đã ghép nối', 403)
        answer = response(row, body['choice'], body.get('answer'))
        command = {'action': 'respond', 'thread_id': thread_id, 'request_key': key,
                   'operation_id': operation, 'response': answer}
        if transport:
            command['transport'] = transport
            receipt = self.external.perform(command)
        else:
            receipt = self.core.perform(command)
        return {**receipt, 'accepted': True, 'thread_id': thread_id, 'request_key': key,
                **self.status(thread_id, key)}

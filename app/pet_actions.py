"""User-initiated floating-pet commands; no model work happens on import."""
from pathlib import Path
import uuid

from control import ControlError, identifier, text


class PetActions:
    def __init__(self, controller, folder, open_thread, known_thread, open_settings=None):
        self.controller = controller
        self.folder = Path(folder)
        self.open_thread = open_thread
        self.known_thread = known_thread
        self.open_settings = open_settings

    def perform(self, body):
        if not isinstance(body, dict):
            raise ControlError('Yêu cầu không hợp lệ')
        action = body.get('action')
        if action == 'open_settings':
            if set(body) - {'action', 'section'} or body.get('section') != 'pet' or not self.open_settings:
                raise ControlError('Thiết lập pet không hợp lệ')
            self.open_settings()
            return {'accepted': True, 'section': 'pet'}
        if action == 'open_thread':
            if set(body) - {'action', 'thread_id'}:
                raise ControlError('Yêu cầu không hợp lệ')
            thread_id = identifier(body.get('thread_id'))
            if not self.known_thread(thread_id):
                raise ControlError('Không tìm thấy hội thoại', 404)
            self.open_thread(thread_id)
            return {'accepted': True, 'thread_id': thread_id}
        if action != 'quick_chat' or set(body) - {'action', 'text', 'operation_id'}:
            raise ControlError('Thao tác pet không được hỗ trợ')
        operation = uuid.UUID(identifier(body.get('operation_id')))
        value = text(body.get('text'))
        # A new private workspace avoids accidentally inheriting a project or
        # granting a quick prompt write access to the entire home directory.
        workspace = self.folder / 'QuickChats'
        workspace.mkdir(parents=True, exist_ok=True)
        created = self.controller.perform({
            'action': 'create', 'cwd': str(workspace),
            'title': value.strip().splitlines()[0][:80],
            'operation_id': str(uuid.uuid5(operation, 'create')),
        })
        thread_id = identifier(created['thread_id'])
        # Stable sub-operation IDs reuse the controller's durable duplicate
        # protection if the native HTTP response was lost after a successful send.
        return self.controller.perform({
            'action': 'send', 'thread_id': thread_id, 'text': value,
            'operation_id': str(uuid.uuid5(operation, 'send')),
        })

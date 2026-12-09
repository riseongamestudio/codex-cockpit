"""Quick chat uses real controller duplicate protection, never a live model."""
from pathlib import Path
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
from control import Controller, ControlError
from pet_actions import PetActions


with tempfile.TemporaryDirectory() as temporary:
    folder = Path(temporary)
    controller = Controller(folder, ROOT, command=[sys.executable, '-u', str(Path(__file__).with_name('fake_monitor_app_server.py'))])
    opened = []
    actions = PetActions(controller, folder, opened.append, lambda key: key in controller.threads)
    try:
        operation = str(uuid.uuid4())
        body = {'action': 'quick_chat', 'text': 'A quick native-pet request', 'operation_id': operation}
        first = actions.perform(body)
        second = actions.perform(body)
        assert first == second and first['accepted']
        assert len(controller.threads) == 1, 'Lost response retry must not create a second chat'
        thread = controller.threads[first['thread_id']]
        assert Path(thread['cwd']) == folder / 'QuickChats'
        assert len([item for item in thread['messages'] if item['role'] == 'user']) == 1
        actions.perform({'action': 'open_thread', 'thread_id': first['thread_id']})
        assert opened == [first['thread_id']]
        for invalid in [
            {'action': 'quick_chat', 'text': 'Changed content', 'operation_id': operation},
            {'action': 'quick_chat', 'text': ' ', 'operation_id': str(uuid.uuid4())},
            {'action': 'quick_chat', 'text': 'hello', 'operation_id': str(uuid.uuid4()), 'cwd': str(folder)},
            {'action': 'open_thread', 'thread_id': str(uuid.uuid4())},
            {'action': 'respond', 'thread_id': first['thread_id']},
        ]:
            try:
                actions.perform(invalid)
            except ControlError:
                pass
            else:
                raise AssertionError('Invalid or stale native command was accepted')
        assert len(controller.threads) == 1 and opened == [first['thread_id']]
    finally:
        controller.close()
print('PASS pet commands: durable duplicate prevention, isolated quick-chat workspace, exact known-chat open, invalid commands rejected; no live model')

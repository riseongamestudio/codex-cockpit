"""Stop requests go only to the verified parent, never to the child/native Stop."""
import copy
from pathlib import Path
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import ControlError
from desktop_relay import RelayError
from external_control import ExternalControl

def uid():return str(uuid.uuid4())
parent, child, other = uid(), uid(), uid()
records = {parent: {'desktop': True, 'title': 'Actual parent'}, child: {'source': 'subagent',
    'parent_id': parent, 'orchestrator_parent_id': parent, 'agent_path': '/root/exact-child'}, other: {'desktop': True}}
class Native:
    flags = {'alive': True, 'human_messages': True}
    failure = False
    def __init__(self):self.messages = []
    def features(self):return copy.deepcopy(self.flags)
    def pending(self):return {'alive': True, 'pending': []}
    def send_message(self, thread, value, operation, images=None):
        self.messages.append((thread, value, operation, images))
        if self.failure:raise RelayError('Unknown parent admission', 504)
        return {'accepted': True, 'thread_id': thread}
class NoDirect:
    def close(self):pass
    def __getattr__(self, name):raise AssertionError('No direct child/CLI/Desktop operation: ' + name)
def command(**changes):
    return {'operation_id': uid(), 'action': 'send', 'transport': 'desktop-agent-parent', 'thread_id': child,
            'agent_operation': 'interrupt', 'expected_parent_thread_id': parent, 'expected_agent_thread_id': child, **changes}
with tempfile.TemporaryDirectory(prefix='cockdex-parent-stop-request-') as temporary:
    native = Native();gateway = ExternalControl(temporary, temporary, 'unused', lambda key: copy.deepcopy(records.get(key)),
        relay=native, desktop=NoDirect(), cli=NoDirect())
    caps = gateway.capabilities(child)
    assert caps['can_request_agent_interrupt'] and not caps['can_interrupt'] and not caps['can_respond']
    body = command();result = gateway.perform(body)
    assert result == {'accepted': True, 'transport': 'desktop-agent-parent', 'parent_thread_id': parent,
        'target_agent_id': child, 'operation_id': body['operation_id'], 'agent_operation': 'interrupt', 'parent_admission_only': True}
    assert len(native.messages) == 1 and native.messages[0][0] == parent
    envelope = native.messages[0][1]
    assert child in envelope and '"/root/exact-child"' in envelope and 'interrupt_agent' in envelope
    assert 'chưa xác nhận agent đã dừng' in envelope and 'mọi bước duyệt bắt buộc' in envelope
    assert gateway.perform(body) == result and len(native.messages) == 1
    for changes in ({'action': 'interrupt'}, {'agent_operation': 'approve'}, {'agent_operation': []},
                    {'text': 'Extra authority'}, {'images': ['file:///private.png']}, {'attachments': [uid()]},
                    {'expected_parent_thread_id': other}, {'expected_agent_thread_id': other},
                    {'thread_id': parent, 'transport': 'desktop-native'}):
        before = len(native.messages), len(gateway.operations)
        try:gateway.perform(command(**changes))
        except ControlError:pass
        else:raise AssertionError('Expected operation/binding rejection')
        assert before == (len(native.messages), len(gateway.operations))
    native.failure = True;uncertain = command()
    for status in (504, 409):
        try:gateway.perform(uncertain)
        except ControlError as error:assert error.status == status
        else:raise AssertionError('Expected uncertainty without repeat')
    assert len(native.messages) == 2
    native.flags['human_messages'] = False
    assert not gateway.capabilities(child)['can_request_agent_interrupt']
    gateway.close()
print('PASS parent stop requests: exact verified parent/child/path, collaboration request only, direct Stop/approval disabled, parent-admission receipt, payload/binding rejection and uncertain dedup')

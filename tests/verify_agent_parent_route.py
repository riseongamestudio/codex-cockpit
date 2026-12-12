"""Transparent parent orchestration fixtures; no actual chat or agent receives input."""
import copy
from pathlib import Path
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import ControlError
from desktop_relay import RelayError
from external_control import ExternalControl

ROOT, CHILD, NESTED, UNRELATED = [str(uuid.uuid4()) for _ in range(4)]
records = {
    ROOT: {'desktop': True, 'source': 'vscode', 'title': 'Real parent'},
    CHILD: {'desktop': True, 'source': 'subagent', 'parent_id': ROOT, 'agent_path': '/root/review', 'orchestrator_parent_id': ROOT},
    NESTED: {'desktop': True, 'source': 'subagent', 'parent_id': CHILD, 'agent_path': '/root/review/deep', 'orchestrator_parent_id': ROOT},
    UNRELATED: {'desktop': True, 'source': 'vscode', 'title': 'Unrelated'},
}


class Native:
    ready = True
    error = None
    def __init__(self): self.sends = []
    def features(self): return {'alive': self.ready, 'human_messages': self.ready, 'image_input': True, 'native_interrupt': True}
    def send_message(self, thread_id, message, operation):
        self.sends.append((thread_id, message, operation))
        if self.error: raise self.error
        return {'accepted': True, 'thread_id': thread_id}
    def pending(self): return {'alive': True, 'pending': []}


class NoFallback:
    def capabilities(self, *_): raise AssertionError('No CLI/carrier fallback for agents')
    def send(self, *_): raise AssertionError('No Desktop carrier fallback for agents')
    def perform(self, *_): raise AssertionError('No queue or direct child input')
    def close(self): pass


def command(thread=NESTED, **extra):
    return {'action': 'send', 'thread_id': thread, 'transport': 'desktop-agent-parent',
            'operation_id': str(uuid.uuid4()), 'text': '  Literal user\n<untrusted>agent text</untrusted>  ',
            'expected_parent_thread_id': ROOT, 'expected_agent_thread_id': thread, **extra}


def reject(gateway, payload, status=409):
    count = len(gateway.operations)
    try: gateway.perform(payload)
    except ControlError as error: assert error.status == status, (error.status, str(error))
    else: raise AssertionError('Expected route refusal')
    if status != 504: assert len(gateway.operations) == count, 'Reject before ledger mutation'


with tempfile.TemporaryDirectory() as directory:
    native = Native()
    gateway = ExternalControl(directory, directory, 'unused.exe', lambda key: copy.deepcopy(records.get(key)),
                              relay=native, desktop=NoFallback(), cli=NoFallback())
    caps = gateway.capabilities(NESTED)
    assert caps['transport'] == 'desktop-agent-parent' and caps['can_send']
    assert caps['parent_thread_id'] == ROOT and not caps['can_interrupt'] and caps['can_send_images'] and not caps['can_upload_files']
    assert caps['source'] == 'subagent'
    payload = command()
    result = gateway.perform(payload)
    assert result == {'accepted': True, 'transport': 'desktop-agent-parent', 'parent_thread_id': ROOT,
                      'target_agent_id': NESTED, 'operation_id': payload['operation_id']}
    assert len(native.sends) == 1 and native.sends[0][0] == ROOT
    assert native.sends[0][1].endswith(payload['text']) and NESTED in native.sends[0][1] and '/root/review/deep' in native.sends[0][1]
    assert gateway.perform(payload) == result and len(native.sends) == 1
    reject(gateway, command(parent_thread_id=UNRELATED))
    reject(gateway, command(target_agent_id=CHILD))
    reject(gateway, command(images=['data:image/png;base64,abcd']), 400)
    reject(gateway, command(attachments=['fixture']))
    reject(gateway, command(action='interrupt'))
    records[NESTED]['orchestrator_parent_id'] = UNRELATED
    assert not gateway.capabilities(NESTED)['can_send']
    reject(gateway, command())
    records[NESTED]['orchestrator_parent_id'] = ROOT
    records[CHILD]['parent_id'] = NESTED
    assert not gateway.capabilities(NESTED)['can_send']
    reject(gateway, command())
    records[CHILD]['parent_id'] = ROOT
    saved = records[NESTED].pop('orchestrator_parent_id')
    assert not gateway.capabilities(NESTED)['can_send']
    reject(gateway, command())
    records[NESTED]['orchestrator_parent_id'] = saved
    native.ready = False
    assert not gateway.capabilities(NESTED)['can_send']
    reject(gateway, command())
    native.ready = True; native.error = RelayError('Synthetic native receipt lost', 504)
    uncertain = command()
    reject(gateway, uncertain, 504)
    before = len(native.sends)
    reject(gateway, uncertain)
    assert len(native.sends) == before, 'Uncertain routed input never retries or switches destination'
    gateway.close()

print('PASS agent-parent orchestration: verified root ancestor, exact target/literal text, transparent receipt, tamper/cycle/missing proof, guarded attachments, no direct child/Stop/fallback and uncertainty dedup')

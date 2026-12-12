"""Automatic bundled updates retain explicit review gates and reject incompatibility."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import desktop_relay as relay
from engine_compatibility import validate_schema, CompatibilityError


def rejects(action, error):
    try: action()
    except error: return
    raise AssertionError('Unsafe or incompatible update was accepted')


old = {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}
additive = {**copy.deepcopy(old), 'properties': {**old['properties'], 'optionalNewField': {'type': 'boolean'}}}
for direction in ('outgoing', 'incoming'):
    validate_schema(old, additive, direction)
rejects(lambda: validate_schema(old, {**additive, 'required': ['text', 'optionalNewField']}, 'outgoing'), CompatibilityError)
rejects(lambda: validate_schema(old, {**old, 'required': []}, 'incoming'), CompatibilityError)
rejects(lambda: validate_schema(old, {**old, 'properties': {'text': {'type': 'integer'}}}, 'incoming'), CompatibilityError)
rejects(lambda: validate_schema(old, {**old, 'properties': {}}, 'outgoing'), CompatibilityError)
# Branch matching may try alternatives; failed branches cannot poison cycle tracking.
union = {'oneOf': [{'type': 'string'}, {'type': 'integer'}]}
validate_schema(union, {'oneOf': list(reversed(union['oneOf']))}, 'incoming')
rejects(lambda: validate_schema(union, {'oneOf': [*union['oneOf'], {'type': 'boolean'}]}, 'incoming'), CompatibilityError)

with tempfile.TemporaryDirectory(prefix='cockdex-upgrade-') as temporary:
    folder = Path(temporary)
    old_engine, current, path = folder / 'old-codex.exe', folder / 'new-codex.exe', folder / 'review.json'
    current.write_bytes(b'new OS-resolved bundled engine fixture')
    plan = {'schemaVersion': 1, 'enabled': True, 'reviewed': True,
            'gates': {gate: True for gate in relay.GATES},
            'engine': str(old_engine), 'engineSha256': '0' * 64,
            'autoUpdateBundledEngine': True, 'registry': str(folder / 'active.json'),
            'preserveBundledMcpLaunchContext': True}
    path.write_text(json.dumps(plan))
    evidence = {'engine': str(current), 'engineSha256': hashlib.sha256(current.read_bytes()).hexdigest(),
                'schemaCompatible': True, 'sandboxReady': True, 'modelCalls': 0}
    with patch('engine_compatibility.verify_bundled_upgrade', return_value=evidence) as probe:
        updated = relay.load_current_plan(path, current)
        assert updated['engine'] == str(current) and updated['gates'] == plan['gates']
        assert updated['registry'] == plan['registry'] and updated['preserveBundledMcpLaunchContext'] is True
        assert relay.load_plan(path)['engineSha256'] == evidence['engineSha256']
        assert relay.load_current_plan(path, current) == updated
        assert probe.call_count == 1, 'Unchanged engine must not re-run checks each launch'
    for field in ('enabled', 'reviewed', 'autoUpdateBundledEngine'):
        path.write_text(json.dumps({**plan, field: False}))
        with patch('engine_compatibility.verify_bundled_upgrade') as probe:
            rejects(lambda: relay.load_current_plan(path, current), relay.RelayError)
            probe.assert_not_called()
    disabled_gate = {**plan, 'gates': {**plan['gates'], 'cua': False}}
    path.write_text(json.dumps(disabled_gate))
    with patch('engine_compatibility.verify_bundled_upgrade') as probe:
        rejects(lambda: relay.load_current_plan(path, current), relay.RelayError)
        probe.assert_not_called()
    path.write_text(json.dumps(plan))
    with patch('engine_compatibility.verify_bundled_upgrade', side_effect=CompatibilityError('breaking schema')):
        rejects(lambda: relay.load_current_plan(path, current), relay.RelayError)
    assert json.loads(path.read_text()) == plan, 'Failed verification must leave the prior review intact'
    with patch('engine_compatibility.verify_bundled_upgrade', side_effect=TypeError('malformed new protocol')):
        rejects(lambda: relay.load_current_plan(path, current), relay.RelayError)
    assert json.loads(path.read_text()) == plan
    def changed_during_probe(_):
        path.write_text(json.dumps({**plan, 'enabled': False}))
        return evidence
    with patch('engine_compatibility.verify_bundled_upgrade', side_effect=changed_during_probe):
        rejects(lambda: relay.load_current_plan(path, current), relay.RelayError)
    assert json.loads(path.read_text())['enabled'] is False, 'A concurrent opt-out must never be overwritten'
    path.write_text(json.dumps(plan))
    with patch('engine_compatibility.verify_bundled_upgrade') as probe:
        rejects(lambda: relay.load_current_plan(path, None), relay.RelayError)
        probe.assert_not_called(), 'Never infer current engine from an environment path'

print('PASS automatic upgrades: optional additions, structural breaks, deleted prior engine, cached verified hash, preserved gates/settings, opt-out and unknown-owner rejection')

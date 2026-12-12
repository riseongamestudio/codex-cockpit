"""Extended MCP schemas use real offline JSON Schema, not a display whitelist."""
import copy
import json
from pathlib import Path
import socket
import sys
import threading
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import ControlError, Controller, validate_form
from form_schema import MAX_JSON_DEPTH, MAX_JSON_NODES, MAX_SCHEMA_BYTES, MAX_VALUE_BYTES
from form_schema import validation_runtime_available

assert validation_runtime_available(), 'Packaged resources must work before the capability is advertised'


def accept(schema, value):
    before = copy.deepcopy((schema, value))
    validate_form(schema, value, extended=True)
    assert (schema, value) == before, 'Validation never injects defaults/coerces or normalizes input'


def reject(schema, value, contains=None, private=None):
    try:
        validate_form(schema, value, extended=True)
    except ControlError as error:
        assert error.status == 400
        assert len(str(error)) < 500
        if contains:
            assert contains in str(error), str(error)
        if private:
            assert private not in str(error), str(error)
        return str(error)
    raise AssertionError('Invalid extended form was accepted')


for dialect in ('http://json-schema.org/draft-04/schema#', 'http://json-schema.org/draft-06/schema#',
                'http://json-schema.org/draft-07/schema#', 'https://json-schema.org/draft/2019-09/schema',
                'https://json-schema.org/draft/2020-12/schema'):
    numeric_integer = 2 if 'draft-04' in dialect else 2.0
    accept({'$schema': dialect, 'type': 'object', 'properties': {'n': {'type': ['integer', 'null']}}, 'required': ['n'], 'additionalProperties': False}, {'n': numeric_integer})
    if 'draft-04' in dialect:
        reject({'$schema': dialect, 'type': 'integer'}, 2.0, 'type')
    accept({'$schema': dialect, 'type': ['integer', 'null']}, None)
    reject({'$schema': dialect, 'type': 'integer'}, 2.5, 'type')
reject({'$schema': 'https://unknown.example/schema', 'type': 'string'}, 'value', 'Phiên bản')
accept({'$schema': 'http://json-schema.org/draft-03/schema#', 'type': 'integer'}, 2)
reject({'$schema': 'http://json-schema.org/draft-03/schema#', 'type': 'integer'}, 2.0, 'type')
accept({'$schema': 'http://json-schema.org/draft-03/schema#', 'type': 'number', 'divisibleBy': .1}, .3)
accept({'$schema': 'http://json-schema.org/draft-03/schema#', 'multipleOf': 2}, 3)  # Unknown keyword in this draft is an annotation.
accept(True, {'arbitrary': [None, False, 0, '']})
reject(False, None)

schema = {'$schema': 'https://json-schema.org/draft/2020-12/schema', 'type': 'object', 'required': ['profile', 'numbers'], 'additionalProperties': False,
          '$defs': {'name': {'type': 'string', 'pattern': '^[A-Z][a-z]+$', 'minLength': 2}},
          'properties': {'profile': {'type': 'object', 'properties': {'name': {'$ref': '#/$defs/name'}, 'email': {'type': 'string', 'format': 'email'}}, 'required': ['name'], 'additionalProperties': False},
                         'numbers': {'type': 'array', 'items': {'type': 'number', 'exclusiveMinimum': 0, 'exclusiveMaximum': 5, 'multipleOf': .1}, 'minItems': 1, 'maxItems': 3, 'uniqueItems': True}}}
accept(schema, {'profile': {'name': 'Alice', 'email': '"quoted local"@example.com'}, 'numbers': [.3, 1.1]})
reject(schema, {'profile': {'name': 'alice'}, 'numbers': [.3]}, '$/profile/name')
reject(schema, {'profile': {'name': 'Alice'}, 'numbers': [0]}, 'exclusiveMinimum')
reject(schema, {'profile': {'name': 'Alice'}, 'numbers': [5]}, 'exclusiveMaximum')
reject(schema, {'profile': {'name': 'Alice'}, 'numbers': [.31]}, 'multipleOf')
reject(schema, {'profile': {'name': 'Alice'}, 'numbers': [.3, .3]}, 'uniqueItems')
reject(schema, {'profile': {'name': 'Alice'}}, '$/numbers')
reject(schema, {'profile': {'name': 'Alice'}, 'numbers': [.3], 'extra': True}, 'additionalProperties')

accept({'allOf': [{'type': 'integer'}, {'minimum': 2}], 'not': {'const': 3}}, 4)
reject({'allOf': [{'type': 'integer'}, {'minimum': 2}], 'not': {'const': 3}}, 3, 'not')
accept({'anyOf': [{'type': 'null'}, {'type': 'string'}]}, 'string')
reject({'oneOf': [{'type': 'number'}, {'type': 'integer'}]}, 2, 'oneOf')
accept({'if': {'type': 'integer'}, 'then': {'minimum': 2}, 'else': {'type': 'null'}}, None)
reject({'if': {'type': 'integer'}, 'then': {'minimum': 2}, 'else': {'type': 'null'}}, 1, 'minimum')
accept({'prefixItems': [{'const': 'first'}, {'type': 'integer'}], 'items': False}, ['first', 2])
reject({'prefixItems': [{'const': 'first'}], 'items': False}, ['first', 'extra'], 'items')
accept({'type': 'array', 'contains': {'const': 2}, 'minContains': 1, 'maxContains': 1}, [1, 2, 3])
reject({'type': 'array', 'contains': {'const': 2}, 'maxContains': 1}, [2, 2], 'maxContains')
accept({'type': 'object', 'dependentRequired': {'a': ['b']}, 'properties': {'a': {}, 'b': {}}, 'unevaluatedProperties': False}, {'a': 1, 'b': 2})
reject({'type': 'object', 'dependentRequired': {'a': ['b']}}, {'a': 1}, 'dependentRequired')

# References are local-document/embedded-resource only, including anchors and
# relative references resolved against an embedded$id; no URL or file retrieval.
accept({'$id': 'https://form.example/root', '$defs': {'number': {'$id': 'number', 'type': 'integer'}}, '$ref': 'number'}, 2)
accept({'$defs': {'number': {'$anchor': 'number', 'type': 'integer'}}, '$ref': '#number'}, 2)
accept({'$defs': {'number': {'type': 'integer'}}, '$ref': '#/%24defs%2Fnumber'}, 2)
reject({'$defs': {'number': {'type': 'integer'}}, '$ref': '#/%24defs%2Fnumber'}, 'not an integer', 'type')
reject({'default': {'$anchor': 'literal-anchor', 'type': 'integer'}, '$ref': '#literal-anchor'}, 2, 'không tải tài nguyên')
reject({'examples': [{'$anchor': 'literal-anchor', 'type': 'integer'}], '$ref': '#literal-anchor'}, 2, 'không tải tài nguyên')
reject({'enum': [{'$anchor': 'literal-anchor', 'type': 'integer'}], '$ref': '#literal-anchor'}, 2, 'không tải tài nguyên')
recursive = {'type': 'object', 'properties': {'value': {'type': 'integer'}, 'next': {'anyOf': [{'type': 'null'}, {'$ref': '#'}]}}, 'additionalProperties': False}
accept(recursive, {'value': 1, 'next': {'value': 2, 'next': None}})
accept({'default': {'$ref': 'https://literal.example/not-a-schema'}, 'type': 'integer'}, 1)
accept({'$schema': 'http://json-schema.org/draft-07/schema#', '$dynamicRef': 'https://unknown-keyword-annotation.example/', 'type': 'integer'}, 2)
with patch.object(socket, 'create_connection', side_effect=AssertionError('Network forbidden')), patch('urllib.request.urlopen', side_effect=AssertionError('URL retrieval forbidden')), patch.object(Path, 'open', side_effect=AssertionError('Filesystem retrieval forbidden')):
    for reference in ('https://external.example/schema', 'file:///C:/private/secret.json', '#/$defs/missing'):
        reject({'$ref': reference}, {'private': 'not printed'}, 'không tải tài nguyên')
        reject({'anyOf': [True, {'$ref': reference}]}, 2, 'không tải tài nguyên')

private = 'SENSITIVE_VALUE_MUST_NEVER_APPEAR'
reject({'type': 'object', 'properties': {'credential': {'enum': ['allowed']}}}, {'credential': private}, '$/credential', private=private)
reject({'type': 'string', 'pattern': '['}, private, 'Biểu mẫu', private=private)
reject({'type': 'integer', 'minimum': 'invalid'}, 1, 'Biểu mẫu')
accept({'type': 'string', 'format': 'vendor-annotation-only'}, private)
accept({'customAnnotation': {'arbitrary': True}, 'type': 'string'}, 'ok')
vectors = json.loads((ROOT / 'tests/elicitation_format_cases.json').read_text(encoding='utf-8'))
for format_name, cases in vectors.items():
    for value in cases['valid']:
        accept({'type': 'string', 'format': format_name}, value)
    for value in cases['invalid']:
        reject({'type': 'string', 'format': format_name}, value, 'format')

for invalid in (float('nan'), float('inf'), {'n': float('-inf')}, {'set': {1}}, {1: 'non-string key'}):
    reject(True, invalid)
deep = 0
for _ in range(MAX_JSON_DEPTH + 1):
    deep = [deep]
reject(True, deep, 'giới hạn độ sâu')
reject(True, [None] * MAX_JSON_NODES, '100000')
reject({'description': 'x' * MAX_SCHEMA_BYTES}, None, str(MAX_SCHEMA_BYTES))
reject(True, 'x' * MAX_VALUE_BYTES, str(MAX_VALUE_BYTES))

# Stricter native typed mode keeps its explicit unsupported boundary; generic
# semantics are enabled only by the declared extended elicitation modes.
try:
    validate_form({'type': 'string', 'pattern': '^x$'}, 'x')
except ControlError:
    pass
else:
    raise AssertionError('Extended validation accidentally changed strict native form mode')

# Exercise the real Controller response dispatch without starting an engine:
# only the two declared custom modes opt into generic validation.
for mode in ('openai/form', 'openaiForm', 'form'):
    sent = []
    connection = SimpleNamespace(closed=False, process=SimpleNamespace(poll=lambda: None), send=sent.append)
    controller = Controller.__new__(Controller)
    controller.lock, controller.version, controller.connection = threading.RLock(), 0, connection
    controller.pending = {'fixture': {'key': 'fixture', 'state': 'pending', 'thread_id': 'fixture-thread', 'connection': connection,
                           'method': 'mcpServer/elicitation/request', 'rpc_id': 7, 'params': {
                               'mode': mode, 'requestedSchema': {'type': 'object', 'properties': {
                                   'nested': {'type': 'object', 'properties': {'n': {'type': 'integer', 'exclusiveMinimum': 0}}, 'required': ['n']}}}}}}
    body = {'thread_id': 'fixture-thread', 'request_key': 'fixture', 'response': {
        'action': 'accept', 'content': {'nested': {'n': 0}}}}
    try:
        controller.respond(body)
    except ControlError:
        pass
    else:
        raise AssertionError('Controller accepted an invalid nested custom value')
    assert not sent and controller.pending['fixture']['state'] == 'pending'
    body['response']['content']['nested']['n'] = 2
    if mode == 'form':
        try:
            controller.respond(body)
        except ControlError:
            pass
        else:
            raise AssertionError('Typed form accidentally accepted custom exclusiveMinimum')
        assert not sent
    else:
        controller.respond(body)
        assert sent == [{'jsonrpc': '2.0', 'id': 7, 'result': body['response']}]
        assert controller.pending['fixture']['state'] == 'sending'

print('PASS extended JSON Schema: known drafts/full assertions, decimal multipleOf, nullable/nested data, local/recursive refs, offline rejection, exact secret-safe paths, RFC formats and finite bounded inputs')

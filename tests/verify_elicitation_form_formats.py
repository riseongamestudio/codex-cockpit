"""Native2770 form constraints/RFC formats; no model, permissions or network."""
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from control import ControlError, validate_form, validate_form_format


def rejected(schema, value, message=None):
    try:
        validate_form(schema, value)
    except ControlError as error:
        if message:
            assert message in str(error), str(error)
    else:
        raise AssertionError('Accepted invalid schema/value: ' + repr((schema, value)))


cases = json.loads((ROOT / 'tests/elicitation_format_cases.json').read_text(encoding='utf-8'))
for format_name, vectors in cases.items():
    schema = {'type': 'string', 'format': format_name}
    for value in vectors['valid']:
        before = copy.deepcopy(value)
        validate_form_format(format_name, value)
        validate_form(schema, value)
        assert value == before, 'Validation never normalizes a quoted address, URI, timezone or fractional seconds'
    for value in vectors['invalid']:
        rejected(schema, value, format_name)

for keyword, value in [('pattern', '^a$'), ('uniqueItems', True), ('exclusiveMinimum', 1), ('exclusiveMaximum', 3), ('multipleOf', .5), ('$ref', '#/$defs/secret')]:
    # Arbitrary openai/form schemas cannot silently lose a constraint, including
    # a constraint on an optional field that the answer omitted entirely.
    rejected({'type': 'object', 'properties': {'optional': {'type': 'string', keyword: value}}}, {}, 'ứng dụng gốc')
rejected({'type': 'string', 'format': 'hostname'}, 'example.com', 'chưa được hỗ trợ')

schema = {'type': 'object', 'required': None, 'properties': {
    'name': {'type': 'string', 'format': None, 'minLength': None, 'maxLength': None},
    'count': {'type': 'number', 'minimum': None, 'maximum': None},
    'picked': {'type': 'array', 'items': {'type': 'string', 'enum': ['a', 'b']}, 'minItems': None, 'maxItems': None}}}
validate_form(schema, {'name': '', 'count': 0.5, 'picked': []})
for invalid in (True, float('nan'), float('inf')):
    rejected({'type': 'number'}, invalid)
validate_form({'type': 'number', 'minimum': .5, 'maximum': 1.5}, .5)
validate_form({'type': 'number', 'minimum': .5, 'maximum': 1.5}, 1.5)
validate_form({'type': 'integer', 'minimum': 0, 'maximum': 10 ** 500}, 10 ** 400)
rejected({'type': 'number', 'minimum': .5, 'maximum': 1.5}, .49)
rejected({'type': 'number', 'minimum': .5, 'maximum': 1.5}, 1.51)
validate_form({'type': 'string', 'minLength': 1, 'maxLength': 1}, '😀')
rejected({'type': 'string', 'minLength': 1}, '')
rejected({'type': 'string', 'maxLength': 1}, 'ab')
rejected({'type': 'string', 'minLength': '1'}, 'a', 'Giới hạn')
rejected({'type': 'number', 'maximum': True}, 0, 'Giới hạn')
validate_form({'type': 'object', 'required': ['empty', 'zero', 'false'], 'properties': {
    'empty': {'type': 'array', 'minItems': 0, 'items': {'type': 'string', 'enum': ['x']}},
    'zero': {'type': 'integer'}, 'false': {'type': 'boolean'}}}, {'empty': [], 'zero': 0, 'false': False})

print('PASS native2770 elicitation: four RFC format vectors, preserved exact values, nullable/inclusive bounds, Unicode lengths, explicit unsupported assertions and typed false/zero/empty selections')

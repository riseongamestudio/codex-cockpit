"""Bounded JSON Schema validation for explicitly extended MCP form modes.

References resolve only within the submitted document/embedded resources. There
is no network or filesystem retriever. Unknown formats remain JSON Schema
annotations; the four native MCP formats are asserted by the caller's checker.
"""
import json
import math
import re
from fractions import Fraction
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import extend, validator_for
from referencing import Registry, Resource
from referencing.exceptions import CannotDetermineSpecification, NoSuchResource, Unresolvable
from referencing.jsonschema import specification_with


MAX_SCHEMA_BYTES = 256 * 1024
MAX_VALUE_BYTES = 2 * 1024 * 1024
MAX_JSON_DEPTH = 64
MAX_JSON_NODES = 100000


class FormSchemaError(Exception):
    """Safe user-facing error: never include a value or upstream error repr."""


@lru_cache(maxsize=1)
def validation_runtime_available():
    """Confirm bundled schema resources work before advertising this capability."""
    try:
        from control import ControlError, validate_form_format
        schema = {'type': 'object', '$defs': {'value': {'type': 'number', 'multipleOf': .1}},
                  'properties': {'items': {'type': 'array', 'items': {'$ref': '#/$defs/value'}}},
                  'required': ['items'], 'additionalProperties': False}
        validate_extended_form(schema, {'items': [.3]}, validate_form_format, ControlError)
        try:
            validate_extended_form(schema, {'items': ['invalid']}, validate_form_format, ControlError)
        except FormSchemaError:
            return True
        return False
    except (ImportError, OSError, ValueError, TypeError, FormSchemaError):
        return False


def _bounded_json(document, byte_limit, label):
    stack, nodes = [(document, 0)], 0
    while stack:
        value, depth = stack.pop()
        nodes += 1
        if depth > MAX_JSON_DEPTH or nodes > MAX_JSON_NODES:
            raise FormSchemaError(label + ' vượt giới hạn độ sâu 64 hoặc 100000 phần tử')
        if value is None or type(value) in (str, bool, int):
            continue
        if type(value) is float:
            if not math.isfinite(value):
                raise FormSchemaError(label + ' phải là JSON hữu hạn, không có NaN hoặc Infinity')
        elif type(value) is list:
            stack.extend((entry, depth + 1) for entry in value)
        elif type(value) is dict:
            if any(type(key) is not str for key in value):
                raise FormSchemaError(label + ' chứa tên trường không hợp lệ')
            stack.extend((entry, depth + 1) for entry in value.values())
        else:
            raise FormSchemaError(label + ' phải là dữ liệu JSON')
    try:
        size = len(json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8', 'surrogatepass'))
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise FormSchemaError(label + ' không thể đọc dưới dạng JSON') from None
    if size > byte_limit:
        raise FormSchemaError(label + ' vượt giới hạn ' + str(byte_limit) + ' byte')


def _no_external_resource(uri):
    # Explicitly supplied to referencing.Registry: never use jsonschema's old
    # implicit URL retrieval or a file URI loader.
    raise NoSuchResource(ref=uri)


def _pointer(path):
    parts = [str(part).replace('~', '~0').replace('/', '~1') for part in path]
    pointer = '$' + ''.join('/' + part for part in parts)
    return pointer if len(pointer) <= 240 else pointer[:237] + '…'


def _multiple_of(validator, divisor, instance, schema):
    # JSON numbers have decimal syntax. Binary float division must not reject
    # valid decimal inputs such as0.3 with multipleOf0.1.
    if validator.is_type(instance, 'number') and Fraction(str(instance)) % Fraction(str(divisor)):
        yield ValidationError('Number does not satisfy multipleOf')


def _registry(schema, validator):
    dialect = validator.META_SCHEMA.get('$id') or validator.META_SCHEMA.get('id')
    specification = specification_with(dialect)
    root = Resource.from_contents(schema, default_specification=specification)
    registry = Registry(retrieve=_no_external_resource).with_resource('urn:cockdex:elicitation-form', root).crawl()
    resolver = registry.resolver_with_root(root)
    # Validate every actual schema resource, even in an unused anyOf branch.
    # Resource.subresources knows which locations are schemas; a literal $ref
    # inside a default/example payload is not interpreted as an assertion.
    stack = [(root, resolver)]
    while stack:
        resource, scope = stack.pop()
        contents = resource.contents
        if isinstance(contents, dict):
            applicable = validator_for(contents, default=validator if '$schema' not in contents else None)
            if applicable is None:
                raise FormSchemaError('Phiên bản JSON Schema chưa được hỗ trợ')
            for keyword in ('$ref', '$dynamicRef', '$recursiveRef'):
                if keyword in contents and keyword in applicable.VALIDATORS:
                    scope.lookup(contents[keyword])
        for child in resource.subresources():
            stack.append((child, scope.in_subresource(child)))
    return registry


def validate_extended_form(schema, value, format_validator, format_error=ValueError):
    """Assert a known JSON Schema draft offline, with bounded JSON inputs.

    No $schema means draft2020-12. Explicit drafts recognized by jsonschema are
    supported; an unrecognized dialect is an unsupported form, never guessed.
    """
    _bounded_json(schema, MAX_SCHEMA_BYTES, 'Biểu mẫu')
    _bounded_json(value, MAX_VALUE_BYTES, 'Câu trả lời')
    if not isinstance(schema, (dict, bool)):
        raise FormSchemaError('Biểu mẫu JSON Schema phải là đối tượng hoặc boolean')
    try:
        validator = validator_for(schema, default=Draft202012Validator if not isinstance(schema, dict) or '$schema' not in schema else None)
        if validator is None:
            raise FormSchemaError('Phiên bản JSON Schema chưa được hỗ trợ')
        validator.check_schema(schema)
        registry = _registry(schema, validator)
        checker = FormatChecker(formats=[])
        for name in ('email', 'uri', 'date', 'date-time'):
            def check(candidate, format_name=name):
                if not isinstance(candidate, str):
                    return True  # JSON Schema format only applies to strings.
                try:
                    format_validator(format_name, candidate)
                    return True
                except format_error:
                    return False
            checker.checks(name)(check)
        overrides = {keyword: _multiple_of for keyword in ('multipleOf', 'divisibleBy') if keyword in validator.VALIDATORS}
        runtime_validator = extend(validator, overrides)
        error = next(runtime_validator(schema, registry=registry, format_checker=checker).iter_errors(value), None)
    except SchemaError as error:
        raise FormSchemaError('Biểu mẫu không hợp lệ tại ' + _pointer(error.absolute_schema_path)) from None
    except (CannotDetermineSpecification, NoSuchResource, Unresolvable, KeyError, ValueError, TypeError, re.error, RecursionError):
        raise FormSchemaError('Biểu mẫu có tham chiếu, biểu thức hoặc cấu trúc chưa được hỗ trợ; không tải tài nguyên bên ngoài') from None
    if error is not None:
        path = list(error.absolute_path)
        if error.validator == 'required' and isinstance(error.instance, dict):
            missing = next((name for name in error.validator_value if name not in error.instance), None)
            if missing is not None:
                path.append(missing)
        raise FormSchemaError('Trường ' + _pointer(path) + ' không thỏa ràng buộc ' + str(error.validator or 'schema'))

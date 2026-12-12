"""Presentation of exact native heartbeat envelopes; never an instruction channel."""
from datetime import datetime
import hashlib
import html
import re

MAX_ENVELOPE = 256 * 1024
_UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
_REQUEST = re.compile(r'\s*<external_automation_run>\s*<heartbeat>\s*'
    r'<automation_id>(' + _UUID + r')</automation_id>\s*'
    r'<current_time_iso>([^<>\r\n]{1,64})</current_time_iso>\s*'
    r'<instructions>([\s\S]*)</instructions>\s*</heartbeat>\s*</external_automation_run>\s*')
_RESPONSE = re.compile(r'\s*<heartbeat>\s*<automation_id>(' + _UUID + r')</automation_id>\s*'
    r'<decision>(DONT_NOTIFY|NOTIFY)</decision>\s*<message>([\s\S]*)</message>\s*</heartbeat>\s*')
_STRUCTURAL = re.compile(r'</?(?:external_automation_run|heartbeat|automation_id|current_time_iso|instructions|decision|message)(?:\s|>)')


def automation_message(role, source):
    """Recognize only an entire known native schema in its original record role.

    Markdown quotes/fences, extra fields, nested protocol tags, malformed IDs and
    arbitrary HTML stay literal. Extracted prose remains untrusted display text.
    """
    if role not in {'user', 'assistant'} or not isinstance(source, str) or len(source) > MAX_ENVELOPE:
        return None
    match = (_REQUEST if role == 'user' else _RESPONSE).fullmatch(source)
    if not match or _STRUCTURAL.search(match[3]):
        return None
    metadata = {'label': 'Hẹn giờ', 'kind': 'heartbeat', 'phase': 'request' if role == 'user' else 'response',
                'automation_id': match[1], 'source_digest': hashlib.sha256(source.encode('utf-8')).hexdigest()}
    if role == 'user':
        try:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})', match[2]):
                return None
            instant = datetime.fromisoformat(match[2].replace('Z', '+00:00'))
            if instant.tzinfo is None:
                return None
        except ValueError:
            return None
        metadata['current_time_iso'] = match[2]
    else:
        metadata['decision'] = match[2]
    return {'text': html.unescape(match[3]).strip(), 'automation': metadata}

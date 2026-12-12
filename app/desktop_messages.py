"""Recognize authoritative incoming Desktop messages, never quoted tool context.

source_thread_id identifies transport. It does not establish a human/Claude/AI
author; consumers should render a generic collaborator role and preserve it as
metadata, rather than infer identity from the prose or carrier chat name.
"""
import html
import hashlib
import json
import re

MAX_ENVELOPE_CHARS = 2 * 1024 * 1024
_UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
_ENVELOPE = re.compile(r'\s*<codex_delegation>\s*<source_thread_id>(' + _UUID
                       + r')</source_thread_id>\s*<input>([\s\S]*?)</input>\s*</codex_delegation>\s*')
_MESSAGE_ID = re.compile(r'[A-Za-z0-9_-]{1,256}')


def extract_incoming(row):
    """Return text/transport/messageID for the two exact native record shapes."""
    if not isinstance(row, dict) or not isinstance(row.get('payload'), dict):
        return None
    payload = row['payload']
    if row.get('type') == 'response_item' and payload.get('type') == 'function_call_output':
        item = payload
    elif (row.get('type') == 'event_msg' and payload.get('type') == 'item_completed'
          and isinstance(payload.get('item'), dict) and payload['item'].get('type') == 'FunctionCallOutput'):
        item = payload['item']
    else:
        return None
    if item.get('name') != 'send_message_to_thread' or item.get('namespace') != 'codex_app':
        return None
    output = item.get('output')
    if not isinstance(output, str) or len(output) > MAX_ENVELOPE_CHARS:
        return None
    match = _ENVELOPE.fullmatch(output)
    if match is None:
        return None
    text = html.unescape(match[2]).strip()
    if not text:
        return None
    identifier = item.get('id')
    return {'text': text, 'source_thread_id': match[1],
            'native_text_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'message_id': identifier if isinstance(identifier, str) and _MESSAGE_ID.fullmatch(identifier) else None}


def extract_worker_event(row, target_thread_id):
    """Promote only a native gateway output addressed to this exact session.

    The registration describes a worker, not a human author or new authority.
    Quoted envelopes in ordinary messages and unrelated tool results stay text.
    """
    if not isinstance(row, dict) or not isinstance(row.get('payload'), dict):
        return None
    payload = row['payload']
    if row.get('type') == 'response_item' and payload.get('type') == 'function_call_output':
        item = payload
    elif (row.get('type') == 'event_msg' and payload.get('type') == 'item_completed'
          and isinstance(payload.get('item'), dict) and payload['item'].get('type') == 'FunctionCallOutput'):
        item = payload['item']
    else:
        return None
    if item.get('name') != 'worker_event' or item.get('namespace') != 'cockdex':
        return None
    from worker_events import MAX_ENVELOPE_BYTES, WorkerEventError, envelope_hash, validate_envelope
    output = item.get('output')
    if not isinstance(output, str) or len(output) > MAX_ENVELOPE_BYTES:
        return None
    try:
        def unique(pairs):
            value = {}
            for key, item_value in pairs:
                if key in value:
                    raise ValueError('Duplicate worker event field')
                value[key] = item_value
            return value
        envelope = json.loads(output, object_pairs_hook=unique)
        validate_envelope(envelope)
    except (ValueError, TypeError, RecursionError, UnicodeError, WorkerEventError):
        return None
    if envelope['main_thread_id'] != target_thread_id:
        return None
    return {'text': envelope['text'], 'source_thread_id': envelope['worker_thread_id'],
            'message_id': 'worker-' + envelope['event_id'],
            'message_source': 'cockdex_worker', 'worker_event_id': envelope['event_id'],
            'worker_event_kind': envelope['kind'], 'worker_registration_id': envelope['registration_id'],
            'worker_payload_hash': envelope_hash(envelope)}

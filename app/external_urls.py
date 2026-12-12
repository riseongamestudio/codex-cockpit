"""Validate a user-reviewed browser URL without fetching or rewriting it."""
from urllib.parse import urlsplit


def validate_external_url(value):
    if (not isinstance(value, str) or not value
            or any(character.isspace() or ord(character) < 32 or 127 <= ord(character) <= 159 for character in value)
            or '\\' in value):
        raise ValueError('URL không hợp lệ')
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme.lower() not in ('https', 'http') or not host
                or parsed.username is not None or parsed.password is not None
                or '%' in host or parsed.port is not None and not 1 <= parsed.port <= 65535):
            raise ValueError()
        if ':' not in host:
            host.encode('idna')
    except (ValueError, UnicodeError):
        raise ValueError('URL phải là HTTP hoặc HTTPS hợp lệ') from None
    return value

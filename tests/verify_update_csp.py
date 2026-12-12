"""Cross-origin APK reachability probes are limited to this PC's exact aliases."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
with tempfile.TemporaryDirectory(prefix='cockdex-csp-') as folder, patch.dict(os.environ, {'LOCALAPPDATA': folder}):
    spec = importlib.util.spec_from_file_location('update_csp_test', ROOT / 'app/server.py')
    m = importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    valid = ['http://192.168.1.112:8765', 'http://host.tailnet.ts.net:8765', 'https://host.tailnet.ts.net']
    invalid = ['https://evil.example/with/path', "http://host; connect-src *", "http://host 'unsafe-inline'", 'file:///private', 'http://user:secret@host', 'http://host/?token=secret', 'http://host/#x', 'http://host:0', 'http://host:bad', 'http://host\\evil']
    with patch.object(m, 'get_connection_info', lambda: {'origins': [*valid, *invalid]}):
        policy = m.content_security_policy()
    connect = next(part.strip() for part in policy.split(';') if part.strip().startswith('connect-src'))
    assert connect == "connect-src 'self' " + ' '.join(valid), connect
    assert '*' not in policy and 'evil.example' not in policy and 'secret' not in policy
    assert "frame-ancestors 'none'" in policy and "form-action 'none'" in policy
    with patch.object(m, 'get_connection_info', side_effect=OSError('network unavailable')):
        assert "connect-src 'self';" in m.content_security_policy()
    m.MONITOR.stop()
print('PASS update CSP: exact advertised PC origins only, malformed/injected URLs rejected, no wildcard, original private-page protections retained')

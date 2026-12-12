"""Code-free pairing and bound-PC proof, using only isolated local HTTP fixtures."""
import hashlib
import hmac
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
from control import ControlAuth, ControlError

vector = 'codex-cockpit-v1\n' + '22' * 32 + '\n00000000-0000-0000-0000-000000000001\nhttp://192.168.1.5:8765'
assert hmac.new(bytes.fromhex('11' * 32), vector.encode(), hashlib.sha256).hexdigest() == '6b0daf0d46690eadda2b65ed9fff18c02f43bb96ae787dcd11748591fe8144f8'

def fails(status, action):
    try:
        action()
    except ControlError as error:
        assert error.status == status
    else:
        raise AssertionError('operation unexpectedly succeeded')

with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    auth = ControlAuth(folder / 'unit', persistent=False)
    nonce = secrets.token_hex(32)
    created = auth.request_pair(nonce, 'A' * 60)
    key = created['request_id']
    assert len(created['label']) == 40 and created['expires_at'] - created['created_at'] == 120
    assert auth.request_pair(nonce)['request_id'] == key, 'request retry must be idempotent'
    assert 'nonce_hash' not in json.dumps(auth.pending_pairs())
    fails(404, lambda: auth.pair_status(key, secrets.token_hex(32)))
    fails(409, lambda: auth.claim_pair(key, nonce))
    auth.approve_pair(key, 'approve')
    fails(409, lambda: auth.approve_pair(key, 'reject'))
    token, csrf = auth.claim_pair(key, nonce)
    assert auth.check(token, csrf)
    fails(404, lambda: auth.claim_pair(key, nonce))
    expired = auth.request_pair(secrets.token_hex(32))
    auth.pair_requests[expired['request_id']]['expires_at'] = time.time() - 1
    fails(404, lambda: auth.approve_pair(expired['request_id'], 'approve'))
    limited = ControlAuth(folder / 'limited', persistent=False)
    requests = [limited.request_pair(secrets.token_hex(32)) for _ in range(8)]
    fails(429, lambda: limited.request_pair(secrets.token_hex(32)))
    for row in requests:
        limited.approve_pair(row['request_id'], 'reject')
    for _ in range(2):
        limited.request_pair(secrets.token_hex(32))
    fails(429, lambda: limited.request_pair(secrets.token_hex(32)))
    spec = importlib.util.spec_from_file_location('pair_flow_server_test', ROOT / 'server.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.CONTROL_FOLDER = folder / 'http'
    m.CONTROL_AUTH = ControlAuth(m.CONTROL_FOLDER)
    pairing_notices = []
    m.NOTIFIER.show_pair = lambda request: pairing_notices.append(request['request_id'])
    first_identity = m.get_connection_identity()
    assert m.get_connection_identity() == first_identity
    server = ThreadingHTTPServer(('127.0.0.1', 0), m.Handler)
    port = server.server_port
    local_host = '127.0.0.1:' + str(port)
    remote_host = 'monitor.test.ts.net:' + str(port)
    m.REMOTE_PROXY_HOSTS = {remote_host}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    def call(path, body=None, host=local_host, cookie='', csrf='', origin=None, forwarded=None):
        headers = {'Host': host}
        if body is not None:
            headers.update({'Content-Type': 'application/json', 'Origin': origin or 'http://' + host})
        if cookie:
            headers['Cookie'] = cookie
        if csrf:
            headers['X-Monitor-CSRF'] = csrf
        if forwarded:
            headers['X-Forwarded-Proto'] = forwarded
        request = Request('http://127.0.0.1:' + str(port) + path,
                          data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response), response.headers
        except HTTPError as response:
            return response.code, json.load(response), response.headers
    try:
        assert call('/api/connection-info', host=remote_host)[0] == 401
        assert call('/api/control/pair/requests')[0] == 401
        _, local, headers = call('/api/control/login', {})
        cookie = headers['Set-Cookie'].split(';')[0]
        local_csrf = local['csrf']
        assert 'Path=/' in headers['Set-Cookie']
        nonce = secrets.token_hex(32)
        status, pending, _ = call('/api/control/pair/request', {'nonce': nonce, 'label': 'Fixture phone'}, host=remote_host)
        assert status == 200
        assert pairing_notices == [pending['request_id']]
        payload = {'request_id': pending['request_id'], 'nonce': nonce}
        assert call('/api/control/pair/claim', payload, host=remote_host)[0] == 409
        decision = {'request_id': pending['request_id'], 'decision': 'approve'}
        assert call('/api/control/pair/approve', decision, cookie=cookie)[0] == 401
        assert call('/api/control/pair/approve', decision, host=remote_host, cookie=cookie, csrf=local_csrf)[0] == 403
        assert call('/api/control/pair/requests', host=remote_host, cookie=cookie)[0] == 403
        assert call('/api/control/pair/approve', decision, cookie=cookie, csrf=local_csrf, origin='http://evil.example')[0] == 403
        assert call('/api/control/pair/approve', decision, cookie=cookie, csrf=local_csrf)[0] == 200
        assert call('/api/control/pair/approve', decision, cookie=cookie, csrf=local_csrf)[0] == 409
        assert call('/api/control/pair/status', payload, host=remote_host)[1]['state'] == 'approved'
        status, claim, headers = call('/api/control/pair/claim', payload, host=remote_host)
        assert status == 200
        remote_cookie = headers['Set-Cookie'].split(';')[0]
        assert 'HttpOnly' in headers['Set-Cookie'] and 'SameSite=Strict' in headers['Set-Cookie'] and 'Path=/' in headers['Set-Cookie']
        assert call('/api/control/pair/claim', payload, host=remote_host)[0] == 404
        assert remote_cookie.split('=', 1)[1] not in json.dumps(claim)
        restarted = ControlAuth(m.CONTROL_FOLDER)
        assert restarted.check(remote_cookie.split('=', 1)[1], claim['csrf'])
        assert not restarted.pair_requests
        m.CONTROL_AUTH = restarted
        status, info, _ = call('/api/connection-info', host=remote_host, cookie=remote_cookie)
        assert status == 200 and info['server_id'] == first_identity['server_id']
        assert len(info['proof_secret']) == 64 and isinstance(info['origins'], list)
        assert info['origins'] == ['http://' + remote_host], 'Advertised route must preserve configured HTTP/HTTPS transport'
        proof_nonce = secrets.token_hex(32)
        status, proof, _ = call('/api/connection-proof?nonce=' + proof_nonce, host=remote_host)
        assert status == 200 and 'proof_secret' not in proof and 'csrf' not in proof
        origin = 'http://' + remote_host
        assert proof['origin'] == origin
        message = 'codex-cockpit-v1\n' + proof_nonce + '\n' + info['server_id'] + '\n' + origin
        assert hmac.compare_digest(proof['proof'], hmac.new(bytes.fromhex(info['proof_secret']), message.encode(), hashlib.sha256).hexdigest())
        another = call('/api/connection-proof?nonce=' + secrets.token_hex(32), host=remote_host)[1]
        assert another['proof'] != proof['proof']
        https_proof = call('/api/connection-proof?nonce=' + proof_nonce, host=remote_host, forwarded='https')[1]
        assert https_proof['origin'] == 'https://' + remote_host and https_proof['proof'] != proof['proof']
        # A forwarded header cannot turn a direct loopback origin into HTTPS.
        assert call('/api/connection-proof?nonce=' + proof_nonce, forwarded='https')[1]['origin'] == 'http://' + local_host
        assert call('/api/connection-proof?nonce=' + proof_nonce, host='attacker.example')[0] == 403
        assert call('/api/connection-proof?nonce=invalid', host=remote_host)[0] == 400
        status, _, renewed = call('/api/control/status', host=remote_host, cookie=remote_cookie, forwarded='https')
        assert status == 200 and 'Path=/' in renewed['Set-Cookie'] and '; Secure' in renewed['Set-Cookie']
        assert call('/api/control/unpair', {}, cookie=cookie, csrf=local_csrf)[0] == 403
        registration = {'token': 'device-fixture:token-1234567890'}
        m.PUSH.validate = lambda token: token == registration['token']
        assert call('/api/control/push', registration, cookie=cookie, csrf=local_csrf)[0] == 400
        status, push, _ = call('/api/control/push', registration, host=remote_host, cookie=remote_cookie, csrf=claim['csrf'])
        assert status == 200 and push['enabled']
        assert ControlAuth(m.CONTROL_FOLDER).push_tokens() == (registration['token'],)
        status, unpaired, revoked_headers = call('/api/control/unpair', {}, host=remote_host, cookie=remote_cookie, csrf=claim['csrf'])
        assert status == 200 and unpaired['unpaired'] and 'Max-Age=0' in revoked_headers['Set-Cookie']
        assert not m.CONTROL_AUTH.check(remote_cookie.split('=', 1)[1]) and not m.CONTROL_AUTH.push_tokens()
        assert m.CONTROL_AUTH.check(cookie.split('=', 1)[1])
    finally:
        server.shutdown()
        server.server_close()
        m.MONITOR.stop()
        m.NOTIFIER.close()
print('PASS code-free pair: local approval+CSRF, expiry/limits, nonce proof, single claim, persistent cookie, authenticated aliases, origin-bound proof, cookie migration.')

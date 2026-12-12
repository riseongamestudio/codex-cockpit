"""Pairing survives restarts without persisting or accepting bearer cookies on disk."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from control import ControlAuth, ControlError

with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    auth = ControlAuth(folder)
    pairing = auth.pairing()
    token, csrf = auth.login(pairing['code'])
    saved_text = auth.session_file.read_text(encoding='utf-8')
    saved = json.loads(saved_text)
    key = hashlib.sha256(token.encode()).hexdigest()
    assert token not in saved_text and pairing['code'] not in saved_text
    assert saved == {'version': 1, 'sessions': {key: {'csrf': csrf, 'expires': auth.sessions[key]['expires'],
                                                     'paired': True, 'notification_preferences': {'questions': True, 'completions': True}}}}
    restarted = ControlAuth(folder)
    assert restarted.is_paired(token)
    assert restarted.check(token) == csrf
    assert restarted.check(token, csrf) == csrf
    assert restarted.check(token, 'wrong') is None
    assert restarted.check(key) is None, 'disk hash must not be a usable bearer cookie'
    assert restarted.pair is None, 'pairing codes must never survive restart'
    for rejected in [auth, restarted]:
        try:
            rejected.login(pairing['code'])
        except ControlError as exc:
            assert exc.status == 401
        else:
            raise AssertionError('used pairing code was accepted')
    # A damaged/tampered key cannot authenticate the old cookie or itself.
    tampered = dict(saved)
    tampered_key = ('0' if key[0] != '0' else '1') + key[1:]
    tampered['sessions'] = {tampered_key: saved['sessions'][key]}
    auth.session_file.write_text(json.dumps(tampered))
    rejected = ControlAuth(folder)
    assert rejected.check(token) is None and rejected.check(tampered_key) is None
    # Expiry persists and is pruned rather than renewed during startup.
    saved['sessions'][key]['expires'] = time.time() - 1
    auth.session_file.write_text(json.dumps(saved))
    expired = ControlAuth(folder)
    assert expired.check(token) is None and not expired.sessions
    assert json.loads(auth.session_file.read_text())['sessions'] == {}
    for malformed in ['{bad-json', '[]', '{"version":99,"sessions":{}}']:
        auth.session_file.write_text(malformed)
        fallback = ControlAuth(folder)
        assert not fallback.sessions and fallback.check(token) is None
    # Successful login repairs an unreadable previous file.
    repair = ControlAuth(folder)
    token2, csrf2 = repair.login(local=True)
    assert ControlAuth(folder).check(token2, csrf2) == csrf2
    assert not repair.is_paired(token2)
    second, second_csrf = repair.login(local=True)
    repair.revoke(token2)
    after_revoke = ControlAuth(folder)
    assert after_revoke.check(token2) is None
    assert after_revoke.check(second, second_csrf) == second_csrf
    after_revoke.revoke()
    assert not ControlAuth(folder).sessions
    # Runtime check prunes expired sessions from both memory and disk.
    expiring = ControlAuth(folder)
    short_token, _ = expiring.login(local=True)
    expiring.sessions[hashlib.sha256(short_token.encode()).hexdigest()]['expires'] = time.time() - 1
    assert expiring.check(short_token) is None
    assert not json.loads(expiring.session_file.read_text())['sessions']
    # Serialize simultaneous logins; readers never see a half-written JSON file.
    simultaneous = ControlAuth(folder)
    with ThreadPoolExecutor(max_workers=5) as executor:
        logins = list(executor.map(lambda _: simultaneous.login(local=True), range(10)))
    restored = ControlAuth(folder)
    assert all(restored.check(cookie, expected) == expected for cookie, expected in logins)
    assert not list(folder.glob('.control-auth-*.tmp'))
    # Explicit ephemeral mode does not read or modify persistent authentication.
    previous = auth.session_file.read_bytes()
    ephemeral = ControlAuth(folder, persistent=False)
    assert not ephemeral.sessions
    ephemeral_token, ephemeral_csrf = ephemeral.login(local=True)
    assert ephemeral.check(ephemeral_token, ephemeral_csrf) == ephemeral_csrf
    assert auth.session_file.read_bytes() == previous

print('PASS persistent pairing: restart, hash-only disk, hash replay/tampering rejection, one-use code, expiry, revoke, corruption, concurrent atomic writes, opt-out.')

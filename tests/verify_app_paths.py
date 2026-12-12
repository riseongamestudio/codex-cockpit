"""Temporary-only identity/pairing migration; no live application data is used."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from app_paths import app_data, migrate_app_data, DataMigrationError, integration_key_path


def rejected(fn):
    try:
        fn()
    except DataMigrationError:
        return
    raise AssertionError('Unsafe migration was accepted')


with tempfile.TemporaryDirectory(prefix='cockdex-paths-') as folder:
    base = Path(folder)
    target, legacy = app_data(base), base / 'CodexPoolMonitor'
    assert target == base / 'Cockdex'
    assert not target.exists(), 'Resolving/importing paths has no write side effect'
    assert migrate_app_data(base) == target and not target.exists()
    legacy.mkdir()
    original = {'connection-identity.json': b'{"server_id":"fixture-stable-identity"}',
                'control-auth-sessions.json': b'{"paired":"fixture-device"}',
                'desktop-permission-hook.key': b'0123456789abcdef' * 4,
                'quota_history.sqlite': b'fixture database', 'quota_history.sqlite-wal': b'fixture pending WAL'}
    for name, content in original.items(): (legacy / name).write_bytes(content)
    (legacy / 'session-cache').mkdir()
    (legacy / 'session-cache' / 'fixture.cache').write_bytes(b'bounded cache')
    assert integration_key_path(base) == legacy / 'desktop-permission-hook.key'
    assert migrate_app_data(base) == target and not legacy.exists()
    assert {name: (target / name).read_bytes() for name in original} == original
    assert (target / 'session-cache' / 'fixture.cache').read_bytes() == b'bounded cache'
    assert integration_key_path(base) == target / 'desktop-permission-hook.key'
    assert migrate_app_data(base) == target and not legacy.exists(), 'Repeat launches never recreate the old data root'
    legacy.mkdir();(legacy / 'other-install.json').write_bytes(b'keep separately')
    rejected(lambda: migrate_app_data(base))
    assert (legacy / 'other-install.json').read_bytes() == b'keep separately'
    assert (target / 'connection-identity.json').read_bytes() == original['connection-identity.json']

with tempfile.TemporaryDirectory(prefix='cockdex-locked-paths-') as folder:
    base = Path(folder);legacy = base / 'CodexPoolMonitor';legacy.mkdir()
    (legacy / 'pairing.json').write_bytes(b'never copy a live pairing store')
    with patch.object(Path, 'rename', side_effect=PermissionError('simulated sharing violation')):
        rejected(lambda: migrate_app_data(base))
    assert (legacy / 'pairing.json').is_file() and not (base / 'Cockdex').exists()

print('PASS Cockdex paths: atomic identity/pairing/SQLite WAL migration, pure resolution, no legacy recreation, locked/conflicting roots preserved')

with tempfile.TemporaryDirectory(prefix='cockdex-placeholder-') as folder:
    base = Path(folder);legacy = base / 'CodexPoolMonitor';legacy.mkdir()
    original = b'private fixture bytes'
    (legacy / 'fcm-service-account.json').write_bytes(original)
    target = base / 'Cockdex';(target / 'fcm-service-account.json').mkdir(parents=True)
    assert migrate_app_data(base) == target and not legacy.exists()
    assert (target / 'fcm-service-account.json').read_bytes() == original

with tempfile.TemporaryDirectory(prefix='cockdex-real-credential-') as folder:
    base = Path(folder);legacy = base / 'CodexPoolMonitor';legacy.mkdir()
    (legacy / 'fcm-service-account.json').write_bytes(b'old fixture')
    target = base / 'Cockdex';target.mkdir();(target / 'fcm-service-account.json').write_bytes(b'new fixture')
    rejected(lambda: migrate_app_data(base))
    assert (target / 'fcm-service-account.json').read_bytes() == b'new fixture'

"""Fixed Android artifact checks and actual public HTTP; no real APK install."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import ThreadingHTTPServer
import http.client
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from android_updates import AndroidUpdates, AndroidUpdateUnavailable, APK_NAME, MAX_APK_BYTES, UNAVAILABLE


def fixture(root, **override):
    folder = root / 'android'
    folder.mkdir(exist_ok=True)
    apk = folder / APK_NAME
    with zipfile.ZipFile(apk, 'w') as archive:
        archive.writestr('AndroidManifest.xml', b'fixture only, not a signed release')
        archive.writestr('classes.dex', b'fixture dex')
    data = apk.read_bytes()
    manifest = {'version': '0.1.20', 'version_code': 21, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)} | override
    (folder / 'android-update.json').write_text(json.dumps(manifest), encoding='utf-8')
    return data, manifest


with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    provider = AndroidUpdates(root)
    assert provider.metadata() == {'available': False, 'error': UNAVAILABLE}
    data, manifest = fixture(root)
    expected = {'available': True, **manifest, 'download_path': '/download/Cockdex-android.apk'}
    assert provider.metadata() == expected
    with patch('android_updates.zipfile.ZipFile', side_effect=AssertionError('Unchanged artifact rehashed/reparsed')):
        assert provider.metadata() == expected, 'Stat-identical packaged artifacts use the validated cache'
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(row == expected for row in pool.map(lambda _: provider.metadata(), range(12)))
    meta, stream = provider.open_artifact()
    with stream:
        assert meta == expected and stream.read() == data
    result = provider.metadata();result['version_code'] = 999
    assert provider.metadata()['version_code'] == 21
    for invalid in ({'version': '../secret'}, {'version': 'v0.1.20'}, {'version_code': True}, {'version_code': 0}, {'size': True}, {'size': MAX_APK_BYTES + 1}, {'sha256': 'a' * 64}, {'path': '../secret.key'}):
        fixture(root, **invalid)
        assert provider.metadata() == {'available': False, 'error': UNAVAILABLE}, invalid
    data, manifest = fixture(root)
    apk = root / 'android' / APK_NAME
    apk.write_bytes(b'not an APK'.ljust(len(data), b'!'))
    assert not provider.metadata()['available'], 'Changed same-size bytes invalidate the stat cache and hash'
    data, manifest = fixture(root)
    (root / 'android/android-update.json').write_text('{not json')
    assert not provider.metadata()['available']
    assert str(root) not in json.dumps(provider.metadata()), 'Missing/corrupt errors never expose local paths'
    data, manifest = fixture(root)
    real = root / 'outside.apk'
    real.write_bytes(data)
    apk.unlink()
    try:
        apk.symlink_to(real)
    except OSError:
        pass
    else:
        assert not provider.metadata()['available'], 'Even hash-matching symlinked artifacts are refused'
        apk.unlink()
    data, manifest = fixture(root)

    spec = importlib.util.spec_from_file_location('android_update_server_fixture', ROOT / 'app/server.py')
    server_module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {'LOCALAPPDATA': str(root / 'profile')}):
        spec.loader.exec_module(server_module)
    server_module.ANDROID_UPDATES = provider
    server_module.REMOTE_PROXY_HOSTS = {'fixture.tailnet.ts.net'}
    http_server = ThreadingHTTPServer(('127.0.0.1', 0), server_module.Handler)
    worker = threading.Thread(target=http_server.serve_forever, daemon=True);worker.start()
    port = http_server.server_port
    def request(path, host=None, **headers):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        connection.request('GET', path, headers={'Host': host or '127.0.0.1:' + str(port), **headers})
        response = connection.getresponse();body = response.read();status = response.status;metadata = dict(response.getheaders());connection.close()
        return status, metadata, body
    try:
        status, headers, body = request('/api/android-update')
        assert status == 200 and json.loads(body) == expected
        assert 'Set-Cookie' not in headers
        status, headers, body = request('/download/Cockdex-android.apk', **{'Accept-Encoding': 'gzip'})
        assert status == 200 and body == data
        assert headers['Content-Type'] == 'application/vnd.android.package-archive'
        assert headers['Content-Disposition'] == 'attachment; filename="Cockdex-android.apk"'
        assert headers['X-Content-Type-Options'] == 'nosniff' and int(headers['Content-Length']) == len(data)
        assert 'Set-Cookie' not in headers and 'Content-Encoding' not in headers
        assert request('/api/android-update', host='fixture.tailnet.ts.net')[0] == 200, 'Known tailnet alias needs no authenticated cookie to distribute APK'
        assert request('/api/android-update', host='evil.example')[0] == 403
        assert request('/download/Cockdex-android.apk', **{'Sec-Fetch-Site': 'cross-site'})[0] == 200, 'Explicit app-to-browser APK download is public'
        assert request('/api/android-update', **{'Sec-Fetch-Site': 'cross-site'})[0] == 200
        assert request('/api/control/status', **{'Sec-Fetch-Site': 'cross-site'})[0] == 403, 'Private API cross-site guard remains'
        for path in ('/download/Cockdex-android.apk?path=../private.key', '/api/android-update?file=private.key', '/api/android-update?force=1'):
            assert request(path)[0] == 400
        for path in ('/download/../private.key', '/download/%2e%2e/private.key', '/download/other.apk'):
            assert request(path)[0] == 404
        apk.unlink()
        assert request('/api/android-update')[0] == 404
        assert request('/download/Cockdex-android.apk')[0] == 404
    finally:
        http_server.shutdown();http_server.server_close();worker.join(timeout=3)

print('PASS Android artifact updates: fixed paths, bounded metadata/APK hash/type checks, cached identity, no cookie/secrets, exact binary public HTTP, private Host/cross-site guards, missing/traversal rejection')

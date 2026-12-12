"""Updater projection, cache, offline fallback and concurrency; no real HTTP."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import threading
from email.message import Message
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
from updates import ASSETS, CURRENT_VERSION, REPOSITORY, UpdateChecker, release_info, version, client_update_status

pc_current = {'current': '0.1.20', 'latest': '0.1.20', 'available': False,
              'android_url': 'https://github.com/riseongamestudio/Cockdex/releases/download/v0.1.20/Cockdex-android.apk'}
for ua in ('Android CockdexAndroid/0.1.16', 'Android CodexCockpitAndroid/0.1.16'):
    phone = client_update_status(pc_current, ua)
    assert phone['current'] == '0.1.16' and phone['available'] and phone['platform'] == 'android'
    assert pc_current['available'] is False, 'A phone projection cannot mutate shared PC state'
for ua in ('Android CockdexAndroid/0.1.20', 'Android CockdexAndroid/0.1.21'):
    assert not client_update_status(pc_current, ua)['available']
assert not client_update_status({**pc_current, 'android_url': None}, 'Android CockdexAndroid/0.1.16')['available']
for ua in ('Windows', 'Android Chrome/130', 'CockdexAndroid/0.1.16.evil'):
    assert client_update_status(pc_current, ua) == pc_current

def release(tag='v0.2.0', **extra):
    return {'tag_name': tag, 'html_url': 'https://github.com/' + REPOSITORY + '/releases/tag/' + tag,
            'assets': [{'name': name, 'browser_download_url': 'https://github.com/' + REPOSITORY + '/releases/download/' + tag + '/' + name}
                       for name in ASSETS.values()], **extra}

def finished(checker):
    checker._worker.join(3)
    assert not checker._worker.is_alive()
    return checker.status()

assert version(CURRENT_VERSION) is not None
for bad in ['0.1', 'latest', '01.2.3', '1.2.3-01', '1.2.3-', '1.2.3.4', '../1.2.3']:
    assert version(bad) is None
assert version('1.10.0') > version('1.9.99')
assert version('1.0.0') > version('1.0.0-rc.9') > version('1.0.0-rc.2')
assert version('1.0.0-rc.10') > version('1.0.0-rc.9')
assert version('v1.0.0+build') == version('1.0.0')
assert release_info([release('v0.9.0-beta.1'), release('v0.2.0')])['latest'] == '0.2.0'
assert release_info([release('v0.9.0-beta.1', prerelease=True)], '0.2.0-beta.1')['latest'] == '0.9.0-beta.1'
assert release_info([release('v0.9.0-rc.1', prerelease=True)], '0.2.0-beta.1')['latest'] is None
assert release_info([release(draft=True)])['latest'] is None
for url in ['http://github.com/' + REPOSITORY + '/releases/tag/v0.2.0',
            'https://github.com.evil.example/' + REPOSITORY + '/releases/tag/v0.2.0',
            'https://evil.example/releases/tag/v0.2.0',
            'https://github.com/other/repo/releases/tag/v0.2.0',
            'https://github.com/' + REPOSITORY + '/releases/tag/v0.2.0?token=secret']:
    invalid = release()
    invalid['html_url'] = url
    assert release_info([invalid])['latest'] is None
invalid = release()
invalid['assets'][0]['browser_download_url'] = 'https://evil.example/CodexCockpit-windows-x64.zip'
invalid['assets'][1]['name'] = 'other.apk'
projected = release_info([invalid])
assert projected['windows_url'] is None and projected['android_url'] is None
with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    now = [1000.0]
    calls = []
    gate = threading.Event()
    def fetch():
        calls.append(1)
        assert gate.wait(2)
        return [release()]
    checker = UpdateChecker(folder, fetcher=fetch, clock=lambda: now[0])
    assert checker.status()['checking']
    with ThreadPoolExecutor(max_workers=8) as pool:
        states = list(pool.map(lambda _: checker.status(force=True), range(30)))
    assert all(state['checking'] for state in states) and len(calls) == 1
    gate.set()
    result = finished(checker)
    assert result['available'] and result['latest'] == '0.2.0' and result['current'] == CURRENT_VERSION
    assert not result['checking'] and not result['error']
    assert result['last_checked'] == 1000
    assert checker.status(force=True)['checking'] is False and len(calls) == 1
    now[0] += 59
    assert checker.status(force=True)['checking'] is False
    now[0] += 1
    assert checker.status(force=True)['checking'] is True
    finished(checker)
    assert len(calls) == 2
    cached = UpdateChecker(folder, fetcher=lambda: (_ for _ in ()).throw(AssertionError('fresh cache fetched')), clock=lambda: now[0])
    assert cached.status()['available'] and cached._worker is None
    # Offline check retains only previously validated links; no arbitrary error payload.
    now[0] += 6 * 3600
    cached.fetcher = lambda: (_ for _ in ()).throw(OSError('private diagnostic must not escape'))
    cached.status()
    offline = finished(cached)
    assert offline['error'] and 'private diagnostic' not in json.dumps(offline)
    assert offline['available'] and offline['windows_url'] == result['windows_url']
    restored_offline = UpdateChecker(folder, clock=lambda: now[0])
    assert restored_offline.status()['error'] and restored_offline._worker is None
    # An assetless release cannot offer a download, equal/downgrade cannot update.
    for rows in [[release('v0.1.0')], [release('v0.0.9')], [invalid]]:
        small = UpdateChecker(fetcher=lambda rows=rows: rows)
        small.status()
        assert not finished(small)['available']
    (folder / 'update-check.json').write_text('{broken')
    corrupt = UpdateChecker(folder, fetcher=lambda: [], clock=lambda: now[0])
    corrupt.status()
    assert finished(corrupt)['latest'] is None
    assert not list(folder.glob('.update-*.tmp'))
    # Exercise route authorization without opening any socket or starting an app.
    spec = importlib.util.spec_from_file_location('update_route_test', ROOT / 'server.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from control import ControlAuth
    m.CONTROL_AUTH = ControlAuth(folder / 'route-auth', persistent=False)
    token, csrf = m.CONTROL_AUTH.login(local=True)
    m.UPDATES = UpdateChecker(fetcher=lambda: [release()])
    def route(path, cookie='', origin=None, fetch_site=None):
        handler = object.__new__(m.Handler)
        handler.path = path
        handler.headers = Message()
        handler.headers['Host'] = '127.0.0.1:19998'
        if cookie:
            handler.headers['Cookie'] = cookie
        if origin:
            handler.headers['Origin'] = origin
        if fetch_site:
            handler.headers['Sec-Fetch-Site'] = fetch_site
        handler.client_address = ('127.0.0.1', 1)
        handler.server = SimpleNamespace(server_port=19998)
        responses = []
        handler.json = lambda *args, **kwargs: responses.append(args)
        handler.do_GET()
        return responses[0]
    assert route('/api/control/updates')[0] == 401
    assert m.UPDATES._worker is None
    cookie = 'monitor_control=' + token
    assert route('/api/control/updates', cookie, origin='http://evil.example')[0] == 403
    assert route('/api/control/updates', cookie, fetch_site='cross-site')[0] == 403
    assert route('/api/control/updates?force=invalid', cookie)[0] == 400
    response = route('/api/control/updates?force=1', cookie, origin='http://127.0.0.1:19998')
    assert response[0] == 200 and response[1]['current'] == CURRENT_VERSION
    finished(m.UPDATES)
    assert route('/api/control/updates', cookie)[1]['available']
    m.NOTIFIER.close()
print('PASS updater: strict semver/channel, fixed-repo HTTPS assets, one async worker, 6h cache/60s force, restart, offline fallback and corrupt cache.')

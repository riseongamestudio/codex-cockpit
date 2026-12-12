"""FCM migration keeps old device tokens without retrying uncertain deliveries."""
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import push_alerts


class Credential:
    def __init__(self, project):
        self.project = project

    def before_request(self, request, method, endpoint, headers):
        assert endpoint.endswith('/' + self.project + '/messages:send')
        headers['Authorization'] = 'Bearer synthetic-test-only'


class Response:
    def __init__(self, status, mismatch=False):
        self.status_code = status
        self.mismatch = mismatch

    def json(self):
        return {'error': {'details': [{
            '@type': 'type.googleapis.com/google.firebase.fcm.v1.FcmError',
            'errorCode': 'SENDER_ID_MISMATCH' if self.mismatch else 'PERMISSION_DENIED',
        }]}}


def document(path, project):
    path.write_text(json.dumps({'type': 'service_account', 'project_id': project,
                               'token_uri': 'https://oauth2.googleapis.com/token'}))


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    document(root / 'fcm-service-account.json', push_alerts.PROJECT)
    document(root / 'fcm-service-account.cockdex-legacy.json', push_alerts.LEGACY_PROJECT)
    with patch.dict('os.environ', {'COCKDEX_FCM_CREDENTIALS': ''}), \
            patch.object(push_alerts.Credentials, 'from_service_account_info',
                         side_effect=lambda doc, scopes: Credential(doc['project_id'])), \
            patch.object(push_alerts.threading, 'Thread'):
        push = push_alerts.PushAlerts(root, lambda: [], lambda: 'test-server')
        assert push.available
        with patch.object(push_alerts.requests, 'post', return_value=Response(200)) as post:
            assert push._send('new-device-token', {'type': 'test'}, validate=True)
            assert post.call_count == 1
            assert '/cockdex-riseon/' in post.call_args.args[0]
            assert post.call_args.kwargs['json']['validate_only'] is True
        with patch.object(push_alerts.requests, 'post', return_value=Response(200)) as post:
            assert push._send('new-device-token', {'type': 'request_resolved', 'request_id': 'original'})
            android = post.call_args.kwargs['json']['message']['android']
            assert android['priority'] == 'normal' and android['ttl'] == '86400s'

        with patch.object(push_alerts.requests, 'post', side_effect=[Response(403, True), Response(200)]) as post:
            assert push._send('old-device-token', {'type': 'test'}, validate=True)
            assert post.call_count == 2
            assert '/cockdex-riseon/' in post.call_args_list[0].args[0]
            assert '/cockdex/' in post.call_args_list[1].args[0]
        with patch.object(push_alerts.requests, 'post', return_value=Response(200)) as post:
            assert push._send('old-device-token', {'type': 'request'})
            assert post.call_count == 1, 'Validated legacy route avoids repeated mismatch delays'
            assert '/cockdex/' in post.call_args.args[0]

        for outcome in (Response(403), Response(500), requests.Timeout()):
            with patch.object(push_alerts.requests, 'post') as post:
                if isinstance(outcome, Exception):
                    post.side_effect = outcome
                else:
                    post.return_value = outcome
                assert not push._send('uncertain-device-token', {'type': 'request'})
                assert post.call_count == 1, 'No second delivery after an uncertain or unrelated failure'

        with patch.object(push_alerts.requests, 'post', return_value=Response(200)):
            for index in range(150):
                assert push.validate('bounded-token-' + str(index))
        assert len(push.token_projects) == 128
        assert 'old-device-token' not in str(push.diagnostics())
        push.close()

        document(root / 'fcm-service-account.json', push_alerts.LEGACY_PROJECT)
        (root / 'fcm-service-account.cockdex-legacy.json').unlink()
        old = push_alerts.PushAlerts(root, lambda: [], lambda: 'test-server')
        with patch.object(push_alerts.requests, 'post', return_value=Response(200)) as post:
            assert old.validate('still-installed-old-app-token')
            assert '/cockdex/' in post.call_args.args[0]
        old.close()

        document(root / 'fcm-service-account.json', 'unapproved-project')
        with patch.object(push_alerts.Credentials, 'from_service_account_info') as credentials:
            invalid = push_alerts.PushAlerts(root, lambda: [], lambda: 'test-server')
            assert not invalid.available
            credentials.assert_not_called()

print('PASS FCM migration: new/legacy routing, bounded route cache, no uncertain retries, unapproved projects rejected')

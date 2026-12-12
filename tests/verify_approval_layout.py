"""Real WebView2 layout fixture: synthetic pending approvals, no native decisions."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
import webview

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
THREAD = '00000000-0000-0000-0000-000000000071'
SESSION = {'id': THREAD, 'title': 'Approval layout fixture', 'desktop': True, 'source': 'desktop',
           'status': 'running', 'cwd': 'C:/Fixture', 'last_activity': time.time(), 'accounts': [], 'tokens': 0, 'errors': 0}
PENDING = {'key': 'layout-file-permission', 'thread_id': THREAD, 'transport': 'desktop-relay', 'state': 'pending',
           'method': 'item/permissions/requestApproval', 'params': {'reason': 'Run tests and install Cockdex', 'permissions': {
               'network': None, 'fileSystem': {'entries': [{'access': access, 'path': {'type': 'path', 'path': path}}
                   for access, path in [('read', 'C:/Users/Owner/Python311'), ('read', 'C:/Temp/cockdex-python311-build'),
                                        ('write', 'C:/Programs/Cockdex'), ('write', 'C:/Cockdex/desktop-relay')]]}}}}
CONTROL = {'version': 1, 'threads': [], 'pending': [PENDING]}
STATE = {'now': time.time(), 'sessions': [SESSION], 'accounts': [], 'stats': {}, 'pool_health': {}, 'warnings': []}
REPORT = {'errors': [], 'sizes': []}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        path = urlsplit(self.path).path
        content_type = 'application/json'
        if path == '/':
            value = (APP / 'index.html').read_bytes();content_type = 'text/html; charset=utf-8'
        elif path[1:] in {'form-fields.js', 'control.js', 'control.css', 'chat-shell.js', 'chat-shell.css', 'view-options.js', 'view-options.css',
                         'accounts.js', 'accounts.css', 'chat-filters.js', 'chat-filters.css', 'monitor.png'}:
            value = (APP / path[1:]).read_bytes();content_type = 'application/javascript' if path.endswith('.js') else 'image/png' if path.endswith('.png') else 'text/css'
        elif path == '/api/state': value = STATE
        elif path == '/api/control/status': value = {'local': False, 'authenticated': True, 'csrf': 'fixture-only'}
        elif path == '/api/control/state': value = CONTROL
        elif path == '/api/control/external/capabilities': value = {'thread_id': THREAD, 'transport': 'desktop', 'can_send': True, 'can_respond': True}
        elif path == '/api/session': value = {'session': SESSION, 'timeline': [], 'history_entries': [{'kind': 'assistant', 'text': 'Synthetic transcript', 'sequence': 1}],
            'history_before': 0, 'entries_seen': 1, 'requests': [], 'request_total': 0, 'offset': 0, 'limit': 20, 'has_more': False}
        else: value = {}
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(200);self.send_header('Content-Type', content_type);self.send_header('Content-Length', str(len(raw)));self.end_headers();self.wfile.write(raw)


server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
if '--http-only' in sys.argv:
    print('Synthetic approval fixture: http://127.0.0.1:' + str(server.server_port) + '/', flush=True)
    try:
        threading.Event().wait()
    finally:
        server.shutdown();server.server_close()
    raise SystemExit(0)
window = webview.create_window('Cockdex approval layout fixture', f'http://127.0.0.1:{server.server_port}/', width=420, height=820)


def loaded():
    def check():
        try:
            time.sleep(1)
            window.evaluate_js('window.chatShell.choose(' + json.dumps(THREAD) + ')')
            time.sleep(.7)
            for width in (420, 1050):
                window.resize(width, 820)
                time.sleep(.4)
                result = window.evaluate_js("""(()=>{
                 const card=document.querySelector('.control-request'),body=card.querySelector('.control-request-body'),toggle=card.querySelector('.control-request-toggle'),scroll=card.closest('.detail-scroll');
                 const result={width:innerWidth,outerScroll:!!scroll,expanded:toggle.getAttribute('aria-expanded'),paths:card.querySelectorAll('.control-permission-paths li').length,buttons:[...card.querySelectorAll('.control-actions button')].map(b=>b.textContent),cardHeight:card.offsetHeight,contentOverflow:getComputedStyle(card.querySelector('.control-request-content')).overflowY,bodyClipped:body.scrollHeight>body.clientHeight+1,horizontalOverflow:card.scrollWidth>card.clientWidth+1};
                 card.scrollIntoView({block:'start'});toggle.click();result.collapsedHeight=card.offsetHeight;result.hidden=body.hidden;toggle.click();result.restored=!body.hidden;return result;
                })()""")
                REPORT['sizes'].append(result)
            if '--hold' in sys.argv:
                window.resize(420, 820);time.sleep(.3)
                window.evaluate_js("document.querySelector('.control-request').scrollIntoView({block:'start'})")
                time.sleep(30)
        except Exception as error: REPORT['errors'].append(str(error))
        finally:
            (ROOT / 'build/approval-layout-report.json').write_text(json.dumps(REPORT, indent=2), encoding='utf-8')
            window.destroy()
    threading.Thread(target=check, daemon=True).start()


window.events.loaded += loaded
def timeout():
    REPORT['errors'].append('WebView2 did not complete the layout fixture before timeout')
    (ROOT / 'build/approval-layout-report.json').write_text(json.dumps(REPORT, indent=2), encoding='utf-8')
    os._exit(1)
watchdog = threading.Timer(25, timeout)
watchdog.daemon = True
watchdog.start()
try:
    with tempfile.TemporaryDirectory(prefix='cockdex-approval-layout-', ignore_cleanup_errors=True) as profile:
        webview.start(gui='edgechromium', private_mode=True, storage_path=profile)
finally:
    watchdog.cancel()
    server.shutdown();server.server_close()
assert not REPORT['errors'], REPORT
for result in REPORT['sizes']:
    assert result['outerScroll'] and result['expanded'] == 'true' and result['paths'] == 4, result
    assert result['contentOverflow'] == 'visible' and not result['bodyClipped'] and not result['horizontalOverflow'], result
    assert result['hidden'] and result['collapsedHeight'] < 80 and result['restored'], result
assert len(REPORT['sizes']) == 2, REPORT
print('PASS WebView2 approval layout: narrow/wide, all four paths/actions, single outer scroll, one-line fold, no clipping')

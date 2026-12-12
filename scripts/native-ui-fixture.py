"""60-second real WebView fixture using current app assets and synthetic data only."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlsplit, parse_qs
import sys

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
sys.path.insert(0, str(APP))
from pet import PetLibrary
import webview

library = PetLibrary(APP / 'pets')
characters = [{'id': c.id, 'name': c.name, 'thumbnail_url': '/api/control/pet/preview?id=' + c.id}
              for c in library.characters]
pet = {'available': True, 'enabled': False, 'character': characters[0]['id'],
       'logical_size': 160, 'reduced_motion': 'system', 'characters': characters}
now = time.time()
sessions = [{'id': '00000000-0000-0000-0000-' + str(i).zfill(12), 'title': title,
             'cwd': 'D:/Fixture/ABook', 'model': 'gpt-fixture', 'status': status, 'last_activity': now-i*50,
             'start': now-400, 'tokens': 12500, 'requests': i+1, 'errors': 0, 'timeline': [], 'local': True}
            for i, (title, status) in enumerate([('Build ABook preview', 'running'), ('Review music export', 'done'),
                                                ('Choose model direction', 'idle'), ('Polish minimal dark UI', 'running')], 1)]
fixture = {'now': now, 'loading_sessions': 0, 'pool_health': {'weekly_remaining': 890, 'hourly_remaining': 1135, 'auth_errors': 2},
           'sessions': sessions, 'accounts': [], 'stats': {}, 'warnings': []}
control = {'version': 1, 'threads': [], 'pending': []}
report = {'status': 'starting', 'events': [], 'errors': []}
report_path = ROOT / 'build/native-ui-fixture.json'
def save():
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def response(self, value, mime='application/json'):
        raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200); self.send_header('Content-Type', mime); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/':
            injection = '<script>window.addEventListener("error",e=>fetch("/fixture/error",{method:"POST",body:JSON.stringify({message:e.message,stack:e.error?.stack})}));startMonitor=function(){applyView();readHash();refresh();};refresh=async()=>{window.chatShell?.update(' + json.dumps(fixture) + ');};</script>'
            html = (APP/'index.html').read_text(encoding='utf-8').replace('<script src="/control.js">', injection+'<script src="/control.js">')
            return self.response(html.encode(), 'text/html; charset=utf-8')
        if path in ('/form-fields.js','/control.js','/control.css','/chat-shell.js','/chat-shell.css','/monitor.png','/monitor.ico','/monitor.svg'):
            mime = 'application/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'image/png' if path.endswith('.png') else 'image/svg+xml' if path.endswith('.svg') else 'image/x-icon'
            return self.response((APP/path[1:]).read_bytes(),mime)
        if path == '/api/control/status': return self.response({'local':True,'authenticated':True,'csrf':'fixture'})
        if path == '/api/control/state': return self.response(control)
        if path == '/api/control/external/capabilities':
            thread_id=parse_qs(urlsplit(self.path).query)['thread_id'][0]
            return self.response({'thread_id':thread_id,'transport':'cockpit' if thread_id==sessions[0]['id'] else 'desktop',
                                  'can_send':True,'can_respond':thread_id==sessions[0]['id'],
                                  'reason':'Synthetic route; no real Codex runtime is contacted.'})
        if path == '/api/control/pet': return self.response(pet)
        if path == '/api/control/desktop': return self.response({'supported':True,'startup':{'enabled':False}})
        if path == '/api/control/updates': return self.response({'current':'0.1.1','latest':'0.1.1','available':False,'checking':False})
        if path == '/api/control/pet/preview':
            from PIL import Image,ImageOps
            import io
            character = library.character(parse_qs(urlsplit(self.path).query)['id'][0])
            asset = character.states['idle']
            with Image.open(asset.path if hasattr(asset,'path') else asset) as image:
                output=io.BytesIO(); ImageOps.contain(image.convert('RGBA'),(160,160)).save(output,format='PNG')
            return self.response(output.getvalue(),'image/png')
        if path == '/api/state': return self.response(fixture)
        return self.response({})
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or '{}')
        path = urlsplit(self.path).path
        if path == '/fixture/error': report['errors'].append(data); save(); return self.response({})
        if path == '/api/control/pet': pet.update(data); report['events'].append({'pet_patch':data}); save(); return self.response(pet)
        if path == '/api/control/action' and data.get('action')=='attach':
            control['version']+=1
            control['threads']=[{'id':data['thread_id'],'title':'Synthetic auto-open chat','status':'idle','messages':[]}]
            report['events'].append({'auto_attach':data['thread_id']});save()
            return self.response({'accepted':True,'thread_id':data['thread_id']})
        return self.response({'csrf':'fixture'})

server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
window=webview.create_window('Cockdex - UI fixture',f'http://127.0.0.1:{server.server_port}/',width=1280,height=880,zoomable=True,on_top=True)
def loaded():
    report.update(status='ready',port=server.server_port);save()
    def sequence():
        try:
            time.sleep(1)
            window.evaluate_js("document.getElementById('page-overview').click()")
            time.sleep(1)
            report['overview']=window.evaluate_js("({cards:document.querySelectorAll('#overview-collection .card').length,visible:!document.getElementById('overview-workspace').hidden})")
            if '--overview' in sys.argv:
                report['stage']='overview';save();return
            window.evaluate_js("document.getElementById('shell-filter').click()")
            time.sleep(.2)
            report['filter']=window.evaluate_js("(()=>{const p=document.getElementById('display-panel'),s=p.querySelector('select');s.click();const staysOpen=!p.hidden;document.querySelector('.sidebar-brand').click();return {staysOpen,inside:document.querySelector('#shell-filter').parentElement.contains(p)}})()")
            time.sleep(1)
            report['filter']['outsideClosed']=window.evaluate_js("document.getElementById('display-panel').hidden")
            window.evaluate_js("document.querySelector('.chat-list-row').click()")
            time.sleep(1)
            report['chat']=window.evaluate_js("({overviewHidden:document.getElementById('overview-workspace').hidden,composerVisible:[...document.querySelectorAll('.control-composer')].some(e=>!e.hidden),connectButtons:document.querySelectorAll('.external-connect').length})")
            window.evaluate_js("document.getElementById('shell-settings').click()")
            time.sleep(2)
            report['picker']=window.evaluate_js("({cards:document.querySelectorAll('#settings-pet-character button').length,loaded:[...document.querySelectorAll('#settings-pet-character img')].filter(i=>i.complete&&i.naturalWidth>0).length})")
            report['stage']='picker';save()
            window.evaluate_js("document.querySelectorAll('#settings-pet-character button')[1].click()")
            time.sleep(.5)
            report['selection']=window.evaluate_js("document.querySelectorAll('#settings-pet-character button')[1].getAttribute('aria-pressed')")
            report['stage']='picker';save()
        except Exception as error:
            report['errors'].append(str(error));save()
    threading.Thread(target=sequence,daemon=True).start()
    def inspect():
        try:
            report['dom']=window.evaluate_js("({title:document.title,rows:document.querySelectorAll('.chat-list-row').length,overviewCards:document.querySelectorAll('#overview-collection .card').length,pickerImages:[...document.querySelectorAll('#settings-pet-character img')].map(i=>({loaded:i.complete&&i.naturalWidth>0,src:i.getAttribute('src')})),filterHidden:document.getElementById('display-panel').hidden})")
            save()
        finally: window.destroy()
    threading.Timer(55,inspect).start()
window.events.loaded+=loaded
save()
try:
    with tempfile.TemporaryDirectory(prefix='cockpit-ui-profile-',ignore_cleanup_errors=True) as profile:
        webview.start(gui='edgechromium',private_mode=True,storage_path=profile,icon=str(APP/'monitor.ico'))
    report['status']='closed';save()
finally: server.shutdown();server.server_close()

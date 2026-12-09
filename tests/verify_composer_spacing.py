"""Measure inline composer spacing in an isolated, hidden WebView2 fixture."""
import json
from pathlib import Path
import re
import tempfile
import threading
import time

import webview

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
html = (APP / 'index.html').read_text(encoding='utf-8')
html = re.sub(r'<script\b[^>]*>.*?</script>', '', html, flags=re.S)
for name in ('control.css', 'chat-shell.css'):
    html = html.replace(f'<link rel="stylesheet" href="/{name}">',
                        '<style>' + (APP / name).read_text(encoding='utf-8') + '</style>')

window = webview.create_window('Composer spacing fixture', html=html,
                               width=1280, height=880, hidden=True)
results = []
errors = []


def run():
    try:
        window.evaluate_js("""(() => {
          document.querySelector('#shell-welcome').hidden=true;
          document.querySelector('#warnings').hidden=true;
          const main=document.createElement('div'); main.className='control-main';
          const stream=document.createElement('div'); stream.className='control-timeline';
          stream.innerHTML=Array.from({length:100},(_,i)=>'<p>Fixture message '+i+'</p>').join('');
          const form=document.createElement('form'); form.className='control-composer';
          const input=document.createElement('textarea'); input.rows=1; input.value='Preserve this draft';
          form.append(input); const status=document.createElement('div'); status.className='control-state';
          const activity=document.createElement('div');activity.className='control-activity';activity.dataset.state='waiting';
          activity.innerHTML='<i class="control-activity-dot"></i><span>Codex đang xử lý…</span>';
          main.append(stream,status,form);
          window.fixture={main,stream,input,status,form,activity};
        })()""")
        for mobile in (False, True):
            window.resize(420 if mobile else 1280, 880)
            time.sleep(.3)
            for owned in (False, True):
                window.evaluate_js("""((owned) => {
                  const detail=document.querySelector('#detail'), controlled=document.querySelector('#controlled-detail'), readonly=document.querySelector('#readonly-detail');
                  controlled.hidden=!owned; readonly.hidden=owned; detail.hidden=owned;
                  detail.replaceChildren(); (owned?controlled:readonly).append(fixture.main);
                  fixture.stream.innerHTML=owned?Array.from({length:100},(_,i)=>'<p>Fixture message '+i+'</p>').join(''):'<div class="control-empty">Synthetic external CLI queue route.</div>';
                  if(owned)fixture.stream.append(fixture.activity);
                  fixture.status.textContent='';
                  fixture.input.focus();fixture.stream.scrollTop=40;
                })(""" + json.dumps(owned) + ')')
                for keyboard in ((False, True) if mobile else (False,)):
                    window.evaluate_js("""((keyboard) => {
                      document.documentElement.classList.toggle('keyboard-open',keyboard);
                      document.documentElement.style.setProperty('--app-height',keyboard?'440px':innerHeight+'px');
                    })(""" + json.dumps(keyboard) + ')')
                    value = window.evaluate_js("""(() => {
                      const host=fixture.main.parentElement,box=fixture.form.getBoundingClientRect(),outer=host.getBoundingClientRect();
                      const before={focus:document.activeElement,scroll:fixture.stream.scrollTop};
                      // An unchanged background state must not replace or reposition the input.
                      fixture.status.textContent='';
                      return {mobile:matchMedia('(max-width:760px)').matches,host:host.id,
                        gap:outer.bottom-box.bottom,padding:parseFloat(getComputedStyle(host).paddingBottom),
                        keyboard:document.documentElement.classList.contains('keyboard-open'),
                        viewport:parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--app-height')),
                        bottom:box.bottom,footerBottom:document.querySelector('.shell-footer').getBoundingClientRect().bottom,
                        focused:document.activeElement===fixture.input&&before.focus===fixture.input,
                        draft:fixture.input.value,scrollStable:fixture.stream.scrollTop===before.scroll,
                        activity:fixture.activity.isConnected,
                        activityCycles:getComputedStyle(fixture.activity.firstChild).animationIterationCount,
                        bodyOverflow:document.documentElement.scrollHeight>innerHeight+1};
                    })()""")
                    expected = 8 if mobile else 20
                    assert value['mobile'] == mobile, value
                    assert abs(value['gap'] - expected) < 1, value
                    assert value['padding'] == expected, value
                    assert value['bottom'] <= value['viewport'] - expected + 1, value
                    assert value['focused'] and value['draft'] == 'Preserve this draft', value
                    assert value['scrollStable'] and not value['bodyOverflow'], value
                    assert value['activity'] == owned, value
                    if owned:
                        assert value['activityCycles'] in ('1', '3'), value  # Reduced motion can disable it.
                    results.append(value)
    except Exception as error:
        errors.append(repr(error))
    finally:
        window.destroy()


window.events.loaded += lambda: threading.Thread(target=run, daemon=True).start()
with tempfile.TemporaryDirectory(prefix='composer-spacing-', ignore_cleanup_errors=True) as profile:
    webview.start(gui='edgechromium', private_mode=True, storage_path=profile)
assert not errors, errors
assert len(results) == 6, results
print('PASS composer spacing: desktop 20px; mobile/keyboard 8px; real activity row, controlled/read-only, focus/draft/scroll preserved.')
print(json.dumps(results, indent=2))

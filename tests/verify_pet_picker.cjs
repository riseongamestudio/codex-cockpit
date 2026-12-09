const fs=require('fs'),assert=require('assert/strict'),path=require('path');
const {JSDOM}=require('jsdom');
const app=path.join(__dirname,'../app');
const dom=new JSDOM(fs.readFileSync(path.join(app,'index.html'),'utf8'),{url:'http://127.0.0.1:8765/',runScripts:'dangerously',pretendToBeVisual:true});
const w=dom.window;w.scrollTo=()=>{};w.matchMedia=()=>({matches:false,addEventListener(){}});
const cards=[{id:'a',name:'First pet',thumbnail_url:'/api/control/pet/preview?id=a'},
{id:'b',name:'Second pet',thumbnail_url:'/api/control/pet/preview?id=b'},
{id:'evil',name:'Unsafe image',thumbnail_url:'https://evil.example/tracker.png'}];
let state={available:true,enabled:true,character:'a',logical_size:160,reduced_motion:'system',characters:cards},calls=[],release=null,fail=false;
w.monitorControl={owns:()=>false,getState:()=>({threads:[],pending:[]}),
 petSettings:async patch=>{calls.push(patch);if(patch){if(release)await new Promise(resolve=>release.resolve=resolve);if(fail)throw new Error('Fixture selection failed');state={...state,...patch};}return structuredClone(state);},
 desktopSettings:async()=>({supported:false}),updates:async()=>({current:'0.1.0',checking:false})};
w.eval('startMonitor=function(){applyView();readHash();};refresh=async()=>{};');
w.eval(fs.readFileSync(path.join(app,'view-options.js'),'utf8'));
w.eval(fs.readFileSync(path.join(app,'chat-shell.js'),'utf8'));
const tick=()=>new Promise(resolve=>setTimeout(resolve,15));
(async()=>{
 const d=w.document;d.getElementById('shell-settings').click();await tick();
 const grid=d.getElementById('settings-pet-character');assert.equal(grid.tagName,'DIV');
 const a=grid.querySelector('[data-character=a]'),b=grid.querySelector('[data-character=b]');
 assert.equal(grid.querySelectorAll('button').length,3);assert.equal(a.querySelector('img').src,'http://127.0.0.1:8765/api/control/pet/preview?id=a');
 assert.equal(a.getAttribute('aria-pressed'),'true');assert.equal(b.getAttribute('aria-label'),'Second pet');
 assert.equal(grid.querySelector('[data-character=evil] img'),null,'untrusted image origin must not load');
 release={};b.click();await tick();assert.equal(calls.length,2);assert(b.disabled&&a.disabled);
 assert.equal(a.getAttribute('aria-pressed'),'true','server-confirmed old selection remains while saving');
 b.click();assert.equal(calls.length,2,'duplicate selection cannot race');
 release.resolve();release=null;await tick();assert.equal(b.getAttribute('aria-pressed'),'true');assert.equal(a.getAttribute('aria-pressed'),'false');
 assert.equal(grid.querySelector('[data-character=b]'),b,'successful save preserves button/image DOM');
 fail=true;a.click();await tick();assert.equal(b.getAttribute('aria-pressed'),'true');assert.equal(a.getAttribute('aria-pressed'),'false');
 assert(d.querySelector('.settings-pet:last-of-type [role=status]').textContent.includes('Fixture selection failed'));
 assert.equal(calls.length,3,'selection performs one request and starts no poll');
 b.focus();b.dispatchEvent(new w.KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true,cancelable:true}));assert.equal(d.activeElement,a);
 console.log('PASS pet picker: authenticated image URLs, accessible image selection, stable DOM, single save, confirmed selection, rollback on error and keyboard navigation.');
 dom.window.close();
})().catch(error=>{console.error(error);dom.window.close();process.exitCode=1;});

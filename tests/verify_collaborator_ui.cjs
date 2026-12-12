const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const html=fs.readFileSync(path.join(__dirname,'../app/index.html'),'utf8'),css=fs.readFileSync(path.join(__dirname,'../app/control.css'),'utf8');
const thread='00000000-0000-0000-0000-000000000201',source='00000000-0000-0000-0000-000000000202',other='00000000-0000-0000-0000-000000000203';
const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
(async()=>{
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
 try{
  w.scrollTo=()=>{};w.matchMedia=()=>({matches:false});w.eval('startMonitor=function(){};window.IncomingQA={renderUnit};');
  const requests=[],chosen=[];w.chatShell={choose:id=>chosen.push(id)};
  w.fetch=(url,options={})=>new Promise(resolve=>requests.push({url:new URL(url,w.location),options,reply:value=>resolve({ok:true,json:async()=>value})}));
  const mount=(unit,id=thread,scope='detail')=>{const n=w.IncomingQA.renderUnit(unit,id,scope);w.document.body.append(n);return n;};
  const short=mount({kind:'collaborator',text:'Short incoming message',source_thread_id:source,source_title:'Main <img src=x onerror=alert(1)>',message_id:'native-message-1',sequence:1,history_version:'v1'});
  const link=short.querySelector('.chat-collaborator-source a');
  assert.equal(link.textContent,'Main <img src=x onerror=alert(1)>');assert.equal(short.querySelector('.chat-collaborator-source').textContent,'Qua chat Main <img src=x onerror=alert(1)>');assert(link.title.includes('Chat chuyển tin'));
  assert.equal(link.getAttribute('href'),'#s='+source);assert(!short.querySelector('img,script'));assert(!short.querySelector('.more-button'));link.click();assert.deepEqual(chosen,[source]);
  const unknown=mount({kind:'collaborator',text:'Unknown title',source_thread_id:source,sequence:2});assert.equal(unknown.querySelector('.chat-collaborator-link').textContent,source.slice(0,8));
  const invalid=mount({kind:'collaborator',text:'Invalid route',source_thread_id:'javascript:alert(1)',sequence:3});assert(!invalid.querySelector('.chat-collaborator-source a'));
  const unit={kind:'collaborator',text:'Long incoming body '.repeat(30)+'<script>window.bad=true</script>',source_thread_id:source,source_title:'Named chat',message_id:'stable-message',sequence:4,history_version:'v1'};
  let long=mount(unit),body=long.querySelector('.chat-collaborator-body'),toggle=long.querySelector('.more-button');
  assert(body.classList.contains('collaborator-clamped'));assert.equal(toggle.getAttribute('aria-expanded'),'false');assert.equal(toggle.getAttribute('aria-controls'),body.id);assert(!long.querySelector('script'));
  toggle.click();assert(!body.classList.contains('collaborator-clamped'));assert.equal(toggle.textContent,'Thu gọn');assert.equal(requests.length,0);
  long=mount({...unit,source_title:'Renamed chat',sequence:99});assert(!long.querySelector('.chat-collaborator-body').classList.contains('collaborator-clamped'),'stable message ID preserves expansion across poll/sequence update');assert(long.textContent.includes('Renamed chat'));
  assert(mount({...unit,history_version:'v2'}).querySelector('.collaborator-clamped'),'new history version resets old expansion');assert(mount(unit,other).querySelector('.collaborator-clamped'),'different recipient has separate expansion');
  long.querySelector('.more-button').click();assert(mount(unit).querySelector('.collaborator-clamped'),'collapse survives rerender');
  const worker=mount({...unit,message_id:undefined,worker_event_id:'worker-event',message_source:'cockdex_worker',worker_event_kind:'completed'});assert(worker.querySelector('.chat-collaborator-source').textContent.startsWith('Worker '+source.slice(0,8)+' · Hoàn tất'));assert(worker.querySelector('.collaborator-clamped'));worker.querySelector('.more-button').click();assert(!mount({...unit,message_id:undefined,worker_event_id:'worker-event',message_source:'cockdex_worker'}).querySelector('.collaborator-clamped'));
  const lazyUnit={...unit,message_id:'lazy-message',sequence:8,text_more:true,history_version:'lazy-v1'};
  const lazy=mount(lazyUnit),outer=()=>lazy.querySelector(':scope > .more-button');assert.equal(lazy.querySelectorAll('.more-button').length,1,'lazy incoming has one toggle, no nested fold');assert(lazy.querySelector('.collaborator-clamped'));assert.equal(requests.length,0);
  outer().click();assert(outer().disabled);assert.equal(requests.length,1);assert.equal(requests[0].url.pathname,'/api/control/chat-message');assert.equal(requests[0].url.searchParams.get('thread_id'),thread);assert.equal(requests[0].url.searchParams.get('entry'),'8');
  requests[0].reply({message:{...lazyUnit,text:'Full incoming\n'+'Complete content\n'.repeat(60)+'FULL END <script>window.bad=true</script>',source_title:'Old cached title',text_more:false}});await tick();
  assert(lazy.textContent.includes('FULL END'));assert(!lazy.querySelector('.collaborator-clamped'));assert.equal(lazy.querySelectorAll('.more-button').length,1);assert(!w.bad&&!lazy.querySelector('script'));
  const rerender=mount({...lazyUnit,source_title:'Current title'});assert(rerender.textContent.includes('FULL END'));assert(rerender.querySelector('.chat-collaborator-source').textContent.includes('Current title'),'fresh source title wins over cached full-message metadata');assert.equal(requests.length,1);
  rerender.querySelector(':scope > .more-button').click();assert(rerender.querySelector('.collaborator-clamped'));assert(!rerender.textContent.includes('FULL END'));
  assert(css.includes('-webkit-line-clamp:3')&&css.includes('.chat-collaborator-body.collaborator-clamped'));
 }finally{dom.window.close();}
 console.log('PASS collaborator UI: safe exact transport-title links, short/long/worker folds, stable versioned expansion and single lazy full-message toggle/cache');
})().catch(error=>{console.error(error);process.exitCode=1;});

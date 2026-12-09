const fs=require('fs'),path=require('path'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(path.join(__dirname,'../app/control.js'),'utf8');
const wait=()=>new Promise(resolve=>setTimeout(resolve,25));
(async()=>{
 const a='00000000-0000-0000-0000-000000000001',b='00000000-0000-0000-0000-000000000002';
 const dom=new JSDOM('<body><div class="topbar"></div><div id="host"></div></body>',{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;w.matchMedia=()=>({matches:true});w.HTMLElement.prototype.scrollIntoView=()=>{};
 let blockA=false,blocked=false,aborted=false,requestsB=0,writeSignal,releaseWrite;
 const writeGate=new Promise(resolve=>releaseWrite=resolve);
 const state=()=>({version:1,threads:[{id:a,title:'A',status:'idle',messages:[]},{id:b,title:'B',status:'idle',messages:[{id:'b',role:'assistant',text:'Fresh B'}]}],pending:[]});
 w.fetch=async(url,options={})=>{
  if(url.endsWith('status'))return {ok:true,json:async()=>({local:true,authenticated:true,csrf:'fixture'})};
  if(options.body){writeSignal=options.signal;await writeGate;return {ok:true,json:async()=>({accepted:true})};}
  const selected=new URL(url,w.location).searchParams.get('thread_id');
  if(selected===a&&blockA){blocked=true;await new Promise((resolve,reject)=>{options.signal.addEventListener('abort',()=>{aborted=true;reject(new w.DOMException('Fixture canceled','AbortError'));},{once:true});if(options.signal.aborted)reject(new w.DOMException('Fixture canceled','AbortError'));});}
  if(selected===b)requestsB++;
  return {ok:true,json:async()=>state()};
 };
 try{
  w.eval(code);await wait();const host=w.document.getElementById('host');w.monitorControl.embed(host,a);await wait();
  const input=host.querySelector('textarea');input.value='Keep write running';host.querySelector('form').dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await wait();assert(writeSignal&&!writeSignal.aborted);
  blockA=true;w.document.dispatchEvent(new w.Event('visibilitychange'));await wait();assert(blocked);
  w.monitorControl.embed(host,b);await wait();await wait();
  assert(aborted,'switch aborts only stale selected state GET');assert(requestsB>0,'new chat does not wait for prior GET timeout');assert.equal(host.querySelector('[data-message=b]').textContent,'Fresh B');assert.equal(writeSignal.aborted,false,'switch must never cancel a send POST');assert(!host.textContent.includes('Fixture canceled'));
  releaseWrite();await wait();console.log('PASS: stale selected-state GET aborted promptly; new chat renders while existing send POST remains untouched');
 }finally{releaseWrite();w.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

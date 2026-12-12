const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const html=fs.readFileSync(path.join(__dirname,'../app/index.html'),'utf8');
const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
(async()=>{
 try{
  w.scrollTo=()=>{};w.matchMedia=()=>({matches:false});
  w.eval('startMonitor=function(){};window.WorkerUI={renderUnit};');
  const worker='00000000-0000-0000-0000-000000000091';
  const unit={kind:'collaborator',text:'Worker result\n<script>window.workerInjected=true</script>',sequence:1,
   message_source:'cockdex_worker',source_thread_id:worker,worker_event_kind:'blocked'};
  const row=w.WorkerUI.renderUnit(unit,worker,'detail');w.document.body.append(row);
  assert.equal(row.querySelector('.chat-collaborator-source').textContent,'Worker 00000000 · Bị chặn');
  assert(row.classList.contains('collaborator')&&!row.classList.contains('user'));
  assert(!row.querySelector('script')&&!w.workerInjected);
  const generic=w.WorkerUI.renderUnit({...unit,message_source:undefined},worker,'detail');
  assert.equal(generic.querySelector('.chat-collaborator-source').textContent,'Qua chat 00000000');
  const long={...unit,text:'Short preview',text_more:true,history_version:'worker-generation',sequence:2};
  let calls=0;
  w.fetch=async()=>{calls++;return{ok:true,json:async()=>({message:{...unit,sequence:2,text:'Complete worker result\nFinal line',history_version:'worker-generation'}})}};
  const expanded=w.WorkerUI.renderUnit(long,worker,'detail');w.document.body.append(expanded);
  expanded.querySelector(':scope > .more-button').click();await new Promise(r=>setTimeout(r,0));
  assert.equal(calls,1);assert(expanded.textContent.includes('Final line'));
  assert.equal(expanded.querySelector('.chat-collaborator-source').textContent,'Worker 00000000 · Bị chặn');
  console.log('PASS worker UI: explicit worker/status label, tool-context role, literal safe text, generic legacy attribution and provenance retained after lazy expansion');
 }finally{dom.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

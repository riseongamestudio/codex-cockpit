const fs=require('fs'),path=require('path'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const source=fs.readFileSync(path.join(__dirname,'../app/control.js'),'utf8');
const thread='00000000-0000-0000-0000-000000000731',tick=()=>new Promise(resolve=>setTimeout(resolve,20));
async function run(becomesUncertain){
 const dom=new JSDOM('<body><div class="topbar"></div><section id="readonly-detail"></section></body>',{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 try{
  w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=()=>{};
  const realSet=w.setTimeout.bind(w),realClear=w.clearTimeout.bind(w),longTimers=new Map();let nextTimer=100000,version=1;
  w.setTimeout=(fn,delay,...args)=>{if(delay===18000){const id=nextTimer++;longTimers.set(id,()=>fn(...args));return id;}return realSet(fn,delay,...args);};
  w.clearTimeout=id=>{if(longTimers.has(id))longTimers.delete(id);else realClear(id);};
  const posts=[],question={key:'original-delayed-question',thread_id:thread,transport:'desktop-async-relay',state:'pending',method:'item/tool/requestUserInput',params:{questions:[{id:'exact-question-id',question:'Continue the existing task?',isOther:false,options:[{label:'Continue'},{label:'Wait'}]}]}};
  let pending=[question];
  w.fetch=async(url,options={})=>{let data={version,threads:[],pending:structuredClone(pending)};
   if(url.endsWith('/status'))data={local:false,authenticated:true,csrf:'fixture'};
   else if(url.includes('external/capabilities'))data={thread_id:thread,transport:'desktop-native',can_send:true};
   else if(options.body){posts.push(JSON.parse(options.body));question.state='submitted';version++;data={submitted:true,accepted:true,pending:true};}
   return{ok:true,json:async()=>data};};
  w.eval(source);await tick();w.monitorControl.embed(w.document.getElementById('readonly-detail'),thread);await tick();
  const form=w.document.querySelector('.control-request'),radio=form.querySelector('input[type=radio]'),send=form.querySelector('.control-primary');
  radio.click();send.click();await tick();await tick();assert.equal(posts.length,1);assert(send.disabled);assert(form.querySelector('.control-request-status').classList.contains('busy'));
  async function refresh(){version++;w.document.dispatchEvent(new w.Event('visibilitychange'));await tick();await tick();}
  if(becomesUncertain){question.state='uncertain';await refresh();}
  assert.equal(longTimers.size,1,'The18-second informational threshold is exercised');
  for(const callback of longTimers.values())callback();longTimers.clear();await tick();
  await refresh();const status=form.querySelector('.control-request-status');
  assert(form.isConnected&&send.disabled,'Elapsed time never removes the form or unlocks a second submit');
  send.click();assert.equal(posts.length,1,'No resend after the informational threshold');
  if(becomesUncertain){assert(!status.classList.contains('busy'));assert(status.textContent.includes('Chưa xác định'));assert(status.textContent.includes('không gửi lại'));}
  else{assert(status.classList.contains('busy'),'A submitted pending answer remains visibly busy past18seconds');assert(status.querySelector('.spinner'));assert(status.textContent.includes('Tiếp tục chờ'));assert(!/thất bại|gửi lại|chưa xác nhận/.test(status.textContent));}
  pending=[];await refresh();assert(!w.document.querySelector('.control-request'),'Only authoritative native resolution removes the form');
 }finally{dom.window.close();}
}
(async()=>{await run(false);await run(true);console.log('PASS delayed native acknowledgment: submitted answer stays busy/locked past18s, onePOST/no failure-or-resend hint, real uncertain state wins over timer, authoritative resolution removes form');})().catch(error=>{console.error(error);process.exitCode=1;});

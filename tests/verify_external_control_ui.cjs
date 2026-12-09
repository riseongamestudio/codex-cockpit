const fs=require('fs'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(require('path').join(__dirname,'../app/control.js'),'utf8');
const tid='00000000-0000-0000-0000-000000000031';
const tick=()=>new Promise(resolve=>setTimeout(resolve,25));
async function fixture(route,configuration={}){
 const dom=new JSDOM('<body><div class="topbar"></div><section id="readonly-detail"></section></body>',{url:'http://127.0.0.1:8777/',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;w.matchMedia=()=>({matches:true});w.HTMLElement.prototype.scrollIntoView=()=>{};
 const requests=[],posts=[];let state={version:1,threads:[],pending:structuredClone(configuration.pending||[])},rejectSend=false;
 w.fetch=async(url,options={})=>{
  requests.push(url);const body=options.body?JSON.parse(options.body):null;if(body)posts.push({url,body});
  let data=structuredClone(state),ok=true;
  if(url.endsWith('/status'))data={local:true,authenticated:true,csrf:'fixture-csrf'};
  else if(url.includes('external/capabilities'))data=typeof route==='function'?await route(new URL(url,w.location).searchParams.get('thread_id')):route;
  else if(url.endsWith('/action')&&!url.endsWith('external/action')&&body?.action==='attach'){
   assert.equal(options.headers['X-Monitor-CSRF'],'fixture-csrf');
   if(configuration.attach)await configuration.attach;
   state={version:++state.version,threads:[...state.threads,{id:body.thread_id,title:'Closed CLI fixture',status:'idle',messages:[]}],pending:[]};data={accepted:true,thread_id:body.thread_id};
  }
  else if(url.endsWith('external/action')){
   assert.equal(options.headers['X-Monitor-CSRF'],'fixture-csrf');
   if(body.action==='respond'){if(configuration.response)await configuration.response;state.pending=state.pending.filter(item=>item.key!==body.request_key);state.version++;}
   if(body.action==='connect'){state={version:++state.version,threads:[{id:tid,title:'Shared CLI fixture',external:true,status:'idle',messages:[]}],pending:[]};}
   if(body.action==='send'&&rejectSend){ok=false;data={error:'Fake Desktop timeout'};}
   else data={accepted:true};
  }
  return {ok,status:ok?200:504,json:async()=>data};
 };
 w.eval(code);await tick();
 const host=w.document.getElementById('readonly-detail');w.monitorControl.embed(host,tid);await tick();
 return {dom,w,host,requests,posts,setUncertain(){rejectSend=true;},pending(requests){state.pending=requests;state.version++;w.document.dispatchEvent(new w.Event('visibilitychange'));}};
}
(async()=>{
 const desktop=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:false,can_interrupt:false,reason:'Desktop accepts text only'});
 try{
  const {w,host,requests,posts}=desktop;
  assert.equal(posts.length,0,'Opening Desktop chat never sends a message or starts a replacement chat');
  assert.equal(host.querySelector('.external-connect'),null,'Connection management is not exposed as a required user step');await tick();await tick();
  assert.equal(requests.filter(url=>url.includes('external/capabilities')).length,1);
  assert.equal(posts.length,0,'Desktop Connect only reads capabilities, never starts a replacement chat');
  const form=host.querySelector('.control-composer'),input=form.querySelector('textarea');
  assert(!form.hidden&&!input.disabled);assert(input.placeholder.includes('Desktop'));
  assert.equal((host.textContent.match(/Các yêu cầu chấp thuận cần xử lý trong ứng dụng gốc\./g)||[]).length,1,'one concise capability note, without duplicate transport internals');
  input.value='Đúng nội dung desktop <quoted>';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(posts.length,1);assert.equal(posts[0].url,'/api/control/external/action');
  assert.deepEqual({...posts[0].body,operation_id:'id'},{action:'send',thread_id:tid,text:'Đúng nội dung desktop <quoted>',transport:'desktop',operation_id:'id'});
  assert.match(posts[0].body.operation_id,/^[a-f0-9-]{36}$/);assert.equal(input.value,'');
  desktop.setUncertain();input.value='Uncertain fixture';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(posts.length,2);assert.equal(input.value,'Uncertain fixture');assert(form.querySelector('button[type=submit]').disabled);
  form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();assert.equal(posts.length,2,'An uncertain send is not retried or routed through the local action endpoint');
  assert(posts.every(post=>post.url==='/api/control/external/action'));
 }finally{desktop.dom.window.close();}
 const shared=await fixture({thread_id:tid,transport:'shared-cli-daemon',can_send:true,can_respond:true,can_interrupt:true});
 try{
  await tick();await tick();
  assert.equal(shared.posts.length,1);assert.equal(shared.posts[0].body.action,'connect');assert.equal(shared.posts[0].body.transport,'shared-cli-daemon');
  const form=shared.host.querySelector('.control-composer');form.querySelector('textarea').value='Shared explicit send';form.dispatchEvent(new shared.w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(shared.posts[1].url,'/api/control/external/action');assert.equal(shared.posts[1].body.transport,'shared-cli-daemon');
  shared.pending([{key:'exact-shared-question',thread_id:tid,state:'pending',method:'item/tool/requestUserInput',params:{questions:[{id:'q',header:'Pick',question:'Choose fixture?',options:[{label:'A'},{label:'B'}]}]}}]);await tick();
  const question=shared.host.querySelector('.control-request');assert(question);question.querySelector('input[value="B"]').checked=true;
  [...question.querySelectorAll('button')].find(button=>button.textContent==='Gửi câu trả lời').click();await tick();await tick();
  assert.equal(shared.posts[2].url,'/api/control/external/action');assert.equal(shared.posts[2].body.action,'respond');
  assert.equal(shared.posts[2].body.transport,'shared-cli-daemon');assert.equal(shared.posts[2].body.request_key,'exact-shared-question');
  assert.deepEqual(shared.posts[2].body.response,{answers:{q:{answers:['B']}}});
 }finally{shared.dom.window.close();}
 const unsupported=await fixture({thread_id:tid,transport:'desktop',can_send:false,can_respond:false,reason:'Desktop interface unavailable'});
 try{await tick();await tick();assert(unsupported.host.querySelector('.control-composer').hidden);assert.equal(unsupported.posts.length,0);}finally{unsupported.dom.window.close();}
 const closed=await fixture({thread_id:tid,transport:'cockpit',can_send:true,can_respond:true});
 try{
  await tick();await tick();assert.equal(closed.posts.length,1);
  assert.equal(closed.posts[0].url,'/api/control/action');assert.equal(closed.posts[0].body.action,'attach');
  assert.equal(closed.posts[0].body.thread_id,tid);assert(!('text' in closed.posts[0].body));
  assert(!closed.host.querySelector('.control-composer').hidden);assert.equal(closed.host.querySelector('.external-connect'),null);
  const input=closed.host.querySelector('textarea');input.value='Closed CLI draft';input.dispatchEvent(new closed.w.Event('input'));
  for(let i=0;i<4;i++){closed.w.monitorControl.embed(closed.host,tid);closed.w.document.dispatchEvent(new closed.w.Event('visibilitychange'));}
  await tick();await tick();assert.equal(closed.requests.filter(url=>url.includes('external/capabilities')).length,1);
  assert.equal(closed.posts.length,1,'Opening/polling an autoattached closed CLI must not attach twice or start a model turn');assert.equal(input.value,'Closed CLI draft');
 }finally{closed.dom.window.close();}
 let releaseAttach;const attachPending=new Promise(resolve=>releaseAttach=resolve);
 const connecting=await fixture({thread_id:tid,transport:'cockpit',can_send:true,can_respond:true},{attach:attachPending});
 try{
  assert.equal(connecting.posts.length,1);assert.equal(connecting.posts[0].body.action,'attach');
  const form=connecting.host.querySelector('.control-composer');assert(form.hidden,'A capability promise cannot enable send before Cockpit attachment completes');
  for(let i=0;i<4;i++){connecting.w.monitorControl.embed(connecting.host,tid);connecting.w.document.dispatchEvent(new connecting.w.Event('visibilitychange'));}
  await tick();await tick();assert(form.hidden);assert.equal(connecting.posts.length,1);
  assert.equal(connecting.requests.filter(url=>url.includes('external/capabilities')).length,1,'Attach in flight coalesces probes and duplicate attaches');
  releaseAttach();await tick();await tick();assert(!form.hidden&&!form.querySelector('textarea').disabled);
  assert.equal(connecting.posts.length,1,'Completing autoattach never sends input or starts a model turn');
 }finally{releaseAttach();connecting.dom.window.close();}
 let releaseFirst;const delayed=new Promise(resolve=>releaseFirst=resolve),other='00000000-0000-0000-0000-000000000032';
 const race=await fixture(async id=>id===tid?delayed:{thread_id:other,transport:'desktop',can_send:true,can_respond:false,reason:'Other Desktop'});
 try{
  for(let i=0;i<3;i++)race.w.monitorControl.embed(race.host,tid);await tick();
  assert.equal(race.requests.filter(url=>url.includes('external/capabilities')&&url.includes(tid)).length,1,'One capability read while the route is in flight');
  race.w.monitorControl.embed(race.host,other);await tick();await tick();
  const input=race.host.querySelector('textarea');input.value='Keep current Desktop draft';input.dispatchEvent(new race.w.Event('input'));
  releaseFirst({thread_id:tid,transport:'cockpit',can_send:true,can_respond:true});await tick();await tick();
  assert.equal(race.posts.length,0,'A stale capability reply after selecting another chat must not autoattach or start anything');
  assert.equal(input.value,'Keep current Desktop draft');assert(input.placeholder.includes('Desktop'));
  race.w.monitorControl.embed(race.host,tid);await tick();await tick();race.w.monitorControl.embed(race.host,other);await tick();
  assert.equal(input.value,'Keep current Desktop draft','Automatic route discovery preserves per-chat drafts');
 }finally{race.dom.window.close();}
 let rejectFirst,reads=0;const oldFailure=new Promise((_,reject)=>rejectFirst=reject);
 const failureRace=await fixture(async id=>id===tid&&reads++===0?oldFailure:{thread_id:id,transport:'desktop',can_send:true,can_respond:false});
 try{
  failureRace.w.monitorControl.embed(failureRace.host,other);await tick();await tick();
  rejectFirst(new Error('Old route failed after leaving the chat'));await tick();await tick();
  failureRace.w.monitorControl.embed(failureRace.host,tid);await tick();await tick();
  assert.equal(failureRace.requests.filter(url=>url.includes('external/capabilities')&&url.includes(tid)).length,2,'A stale failed discovery must not poison the route cache when returning to that chat');
  assert(!failureRace.host.querySelector('.control-composer').hidden);assert.equal(failureRace.posts.length,0);
 }finally{failureRace.dom.window.close();}
 let releaseCapability,releaseAnswer;const capability=new Promise(resolve=>releaseCapability=resolve),answer=new Promise(resolve=>releaseAnswer=resolve);
 const relayQuestion={key:'desktop-relay-question',thread_id:tid,transport:'desktop-relay',state:'pending',method:'item/tool/requestUserInput',params:{questions:[{id:'exact-question-id',question:'Desktop question?',options:[{label:'A'},{label:'B'}]}]}};
 const relay=await fixture(()=>capability,{pending:[relayQuestion],response:answer});
 try{
  const question=relay.host.querySelector('.control-request');assert(question);const free=question.querySelector('textarea');free.value='Draft answer';free.focus();
  releaseCapability({thread_id:tid,transport:'desktop',can_send:true,can_respond:true});await tick();await tick();
  assert.equal(relay.host.querySelector('.control-request'),question,'Capability completion must preserve the existing native request form');
  assert.equal(relay.w.document.activeElement,free);assert.equal(free.value,'Draft answer');
  assert.equal(relay.w.monitorControl.getState().threads.length,0);assert.equal(relay.w.monitorControl.owns(tid),false,'A relay request is not an owned synthetic Desktop thread');
  free.value='';question.querySelector('input[value="B"]').checked=true;
  const submit=[...question.querySelectorAll('button')].find(button=>button.textContent==='Gửi câu trả lời');submit.click();await tick();submit.click();await tick();
  assert.equal(relay.posts.length,1);assert.equal(relay.posts[0].url,'/api/control/external/action');
  assert.deepEqual({...relay.posts[0].body,operation_id:'id'},{action:'respond',thread_id:tid,request_key:'desktop-relay-question',response:{answers:{'exact-question-id':{answers:['B']}}},transport:'desktop-relay',operation_id:'id'});
  assert(submit.disabled,'Submitting a native answer blocks a second response');
  releaseAnswer();await tick();await tick();assert.equal(relay.host.querySelector('.control-request'),null,'Confirmed native response removes the form');
  const composer=relay.host.querySelector('.control-composer');composer.querySelector('textarea').value=' Raw Desktop text\n<quoted> ';composer.dispatchEvent(new relay.w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(relay.posts[1].body.transport,'desktop');assert.equal(relay.posts[1].body.text,' Raw Desktop text\n<quoted> ');assert.equal(relay.posts[1].body.action,'send');
 }finally{releaseCapability({thread_id:tid,transport:'desktop',can_send:true});releaseAnswer();relay.dom.window.close();}
 let releaseAccept;const acceptPending=new Promise(resolve=>releaseAccept=resolve);
 const approval=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{response:acceptPending,pending:[{key:'desktop-relay-approval',thread_id:tid,transport:'desktop-relay',state:'pending',method:'item/fileChange/requestApproval',params:{reason:'Review fixture diff'},item:{changes:[{path:'fixture.txt',diff:'+safe fixture'}]}}]});
 try{
  const form=approval.host.querySelector('.control-request');assert(form.querySelector('pre').textContent.includes('+safe fixture'));
  const accept=[...form.querySelectorAll('button')].find(button=>button.textContent==='Chấp thuận lần này');assert(accept);accept.click();await tick();accept.click();await tick();
  assert.equal(approval.posts.length,1);assert.equal(approval.posts[0].url,'/api/control/external/action');
  assert.equal(approval.posts[0].body.transport,'desktop-relay');assert.equal(approval.posts[0].body.request_key,'desktop-relay-approval');
  assert.deepEqual(approval.posts[0].body.response,{decision:'accept'});assert.equal(approval.w.monitorControl.getState().threads.length,0);
  releaseAccept();await tick();await tick();assert.equal(approval.host.querySelector('.control-request'),null);
 }finally{releaseAccept();approval.dom.window.close();}
 console.log('PASS external UI: automatic connection on chat open, exact Desktop/CLI route, no startup sends/replacement/fallback, CSRF, payload fidelity and uncertain-send guard');
})().catch(error=>{console.error(error);process.exitCode=1;});

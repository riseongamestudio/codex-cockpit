const fs=require('fs'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(require('path').join(__dirname,'../app/control.js'),'utf8');
const crypto=require('crypto'),vm=require('vm');
const formatSource=code.slice(code.indexOf("    const formats=new Set(['email'"),code.indexOf('    const choices=f=>'));
const validFormat=vm.runInNewContext(formatSource+';validFormat;',{URL,Date,Set});
const formatCases=JSON.parse(fs.readFileSync(require('path').join(__dirname,'elicitation_format_cases.json'),'utf8'));
for(const [format,cases]of Object.entries(formatCases))for(const [kind,values]of Object.entries(cases))for(const value of values)
 assert.equal(validFormat(format,value),kind==='valid',format+' standards parity: '+JSON.stringify(value));
const digestSource=code.slice(code.indexOf(' function inputDigest'),code.indexOf('\n const el='));
for(const globals of [{TextEncoder},{}]){
 const digest=vm.runInNewContext(digestSource+';inputDigest;',globals);
 for(const value of ['', 'abc', 'x'.repeat(55), 'x'.repeat(56), 'x'.repeat(10000), 'Tiếng Việt 🐈\n'.repeat(500)])
  assert.equal(digest(value),crypto.createHash('sha256').update(value).digest('hex'));
}
const tid='00000000-0000-0000-0000-000000000031';
const tick=()=>new Promise(resolve=>setTimeout(resolve,25));
async function fixture(route,configuration={}){
 const dom=new JSDOM('<body><div class="topbar"></div>'+(configuration.detail?'<section id="detail"><div class="detail-scroll"><p>Original transcript</p></div></section>':'')+'<section id="readonly-detail"></section></body>',{url:'http://127.0.0.1:8777/',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;w.matchMedia=query=>({matches:query!=='(pointer:coarse)'});w.HTMLElement.prototype.scrollIntoView=()=>{};
 if(configuration.userAgent)Object.defineProperty(w.navigator,'userAgent',{value:configuration.userAgent,configurable:true});
 if(configuration.nativeOpen)w.pywebview={api:{open_external_url:configuration.nativeOpen}};
 const requests=[],posts=[];let state={version:1,threads:[],pending:structuredClone(configuration.pending||[])},rejectSend=false;
 w.fetch=async(url,options={})=>{
  requests.push(url);const body=options.body?JSON.parse(options.body):null;if(body)posts.push({url,body});
  let data=structuredClone(state),ok=true;
  if(url.endsWith('/status'))data={local:configuration.local!==false,authenticated:true,csrf:'fixture-csrf'};
  else if(url.includes('external/capabilities'))data=typeof route==='function'?await route(new URL(url,w.location).searchParams.get('thread_id')):route;
  else if(url.endsWith('/upload')){assert.equal(options.headers['X-Monitor-CSRF'],'fixture-csrf');data={id:'00000000-0000-0000-0000-000000000099',name:body.name,size:12};}
  else if(url.endsWith('/action')&&!url.endsWith('external/action')&&body?.action==='attach'){
   assert.equal(options.headers['X-Monitor-CSRF'],'fixture-csrf');
   if(configuration.attach)await configuration.attach;
   state={version:++state.version,threads:[...state.threads,{id:body.thread_id,title:'Closed CLI fixture',status:'idle',messages:[]}],pending:[]};data={accepted:true,thread_id:body.thread_id};
  }
  else if(url.endsWith('external/action')){
   assert.equal(options.headers['X-Monitor-CSRF'],'fixture-csrf');
   if(body.action==='send'&&configuration.send)await configuration.send;
   if(body.action==='respond'){if(configuration.response)await configuration.response;if(!configuration.validationError){state.pending=state.pending.filter(item=>item.key!==body.request_key);state.version++;}}
   if(body.action==='connect'){state={version:++state.version,threads:[{id:tid,title:'Shared CLI fixture',external:true,status:'idle',messages:[]}],pending:[]};}
   if(body.action==='send'&&rejectSend){ok=false;data={error:'Fake Desktop timeout'};}
   else data={accepted:true};
   if(body.action==='respond'&&configuration.validationError){ok=false;data={error:configuration.validationError};}
  }
  return {ok,status:ok?200:configuration.validationError?400:504,json:async()=>data};
 };
 w.eval(fs.readFileSync(require('path').join(__dirname,'../app/form-fields.js'),'utf8'));w.eval(code);await tick();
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
  assert.equal(host.querySelector('.control-empty'),null,'a ready Desktop chat needs only its composer');
  input.value='Đúng nội dung desktop <quoted>';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(posts.length,1);assert.equal(posts[0].url,'/api/control/external/action');
  assert.deepEqual({...posts[0].body,operation_id:'id'},{action:'send',thread_id:tid,text:'Đúng nội dung desktop <quoted>',transport:'desktop',operation_id:'id'});
  assert.match(posts[0].body.operation_id,/^[a-f0-9-]{36}$/);assert.equal(input.value,'');
  desktop.setUncertain();input.value='Uncertain fixture';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(posts.length,2);assert.equal(input.value,'Uncertain fixture');assert(form.querySelector('button[type=submit]').disabled);
  form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();assert.equal(posts.length,2,'An uncertain send is not retried or routed through the local action endpoint');
  assert(posts.every(post=>post.url==='/api/control/external/action'));
 }finally{desktop.dom.window.close();}
 let releaseSend;const delayedSend=new Promise(resolve=>releaseSend=resolve);
 const deliveryClient=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:false},{send:delayedSend});
 try{
  const {w,host,posts}=deliveryClient,form=host.querySelector('.control-composer'),input=form.querySelector('textarea');
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:1,text:'Repeated message'}]);
  input.value='Repeated message';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();
  let outgoing=host.querySelector('.control-outgoing');assert(outgoing&&outgoing.textContent.includes('Repeated message'));
  assert.equal(outgoing.dataset.deliveryState,'sending');assert(outgoing.querySelector('.spinner'));
  assert.equal(input.value,'Repeated message','slow HTTP retains the draft');
  assert.equal(posts.length,1);form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();assert.equal(posts.length,1);
  releaseSend();await tick();await tick();outgoing=host.querySelector('.control-outgoing');
  assert(outgoing&&outgoing.dataset.deliveryState==='accepted','HTTP receipt keeps the visible message until transcript echo');
  assert.equal(input.value,'');assert(outgoing.textContent.includes('đang đồng bộ'));
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:1,text:'Repeated message'}]);
  assert(host.querySelector('.control-outgoing'),'an identical earlier message cannot acknowledge the new delivery');
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:1,text:'Repeated message'},{kind:'user',sequence:2,text:'Repeated message'}]);
  assert.equal(host.querySelector('.control-outgoing'),null,'actual new transcript echo removes the provisional bubble');
  for(let i=0;i<2;i++){input.value='Two equal new messages';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();}
  assert.equal(host.querySelectorAll('.control-outgoing').length,2);
  const firstEcho=[{kind:'user',sequence:3,text:'Two equal new messages'}];w.monitorControl.observeMessages(tid,firstEcho);
  assert.equal(host.querySelectorAll('.control-outgoing').length,1,'one transcript item confirms only one delivery');
  w.monitorControl.observeMessages(tid,firstEcho);assert.equal(host.querySelectorAll('.control-outgoing').length,1,'repeated snapshots cannot reuse a claimed echo');
  w.monitorControl.observeMessages(tid,[...firstEcho,{kind:'user',sequence:4,text:'Two equal new messages'}]);assert.equal(host.querySelectorAll('.control-outgoing').length,0);
  const long='Long input\n'+'x'.repeat(5000)+'\nDistinct suffix';
  input.value=long;form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert(host.querySelector('.control-outgoing'));
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:5,text_digest:crypto.createHash('sha256').update(long+'wrong').digest('hex')}]);
  assert(host.querySelector('.control-outgoing'),'a similar prefix with different full content cannot confirm a send');
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:6,text_digest:crypto.createHash('sha256').update(long).digest('hex')}]);
  assert.equal(host.querySelector('.control-outgoing'),null,'a complete-input digest reconciles long text without transferring it again');
 }finally{releaseSend();deliveryClient.dom.window.close();}
 const imageClient=await fixture({thread_id:tid,transport:'desktop-native',can_send:true,can_send_images:true});
 try{
  const {w,host,posts}=imageClient,form=host.querySelector('.control-composer');
  const source='data:image/jpeg;base64,/9j/Zml4dHVyZQ==';
  w.FileReader=class { readAsDataURL(){this.result=source;this.onload();} };
  w.Image=class {naturalWidth=800;naturalHeight=600;set src(value){queueMicrotask(()=>this.onload());}};
  w.HTMLCanvasElement.prototype.getContext=()=>({drawImage(){}});
  w.HTMLCanvasElement.prototype.toDataURL=()=>source;
  const picker=form.querySelector('input[type=file]');
  assert(!form.querySelector('.control-attach').disabled);
  Object.defineProperty(picker,'files',{configurable:true,value:[{type:'image/jpeg',size:120}]});
  await picker.onchange();assert.equal(form.querySelectorAll('.control-attachment img').length,1);
  form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  assert.equal(posts.length,1);assert.equal(posts[0].body.transport,'desktop-native');assert.deepEqual(posts[0].body.images,[source]);assert.equal(posts[0].body.text,'');
  assert.equal(form.querySelectorAll('.control-attachment img').length,0);
  assert(host.querySelector('.control-outgoing img'),'image-only delivery retains a visible preview');
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:1,text:'',image_count:0}]);
  assert(host.querySelector('.control-outgoing'),'unrelated empty text cannot confirm an image send');
  w.monitorControl.observeMessages(tid,[{kind:'user',sequence:2,text:'',image_count:1}]);
  assert.equal(host.querySelector('.control-outgoing'),null);
  const paste=new w.Event('paste',{cancelable:true});Object.defineProperty(paste,'clipboardData',{value:{items:[{kind:'file',type:'image/png',getAsFile:()=>({type:'image/png',size:120})}],getData:()=>''}});
  form.querySelector('textarea').dispatchEvent(paste);await tick();assert(paste.defaultPrevented);assert.equal(form.querySelectorAll('.control-attachment img').length,1,'pasted image has the same attachment preview');
  form.querySelector('.control-attachment-remove').click();
  const uploader=form.querySelector('input[aria-label="Chọn tệp đính kèm"]');
  Object.defineProperty(uploader,'files',{configurable:true,value:[{name:'Build config.json',type:'application/json',size:12}]});
  await uploader.onchange();assert(form.querySelector('.control-file-preview').textContent.includes('Build config.json'));
  w.monitorControl.quoteSelection('Original selected passage');
  assert(!form.querySelector('.control-quote-preview').hidden);
  form.querySelector('textarea').value='Explain this';form.dispatchEvent(new w.Event('submit',{cancelable:true,bubbles:true}));await tick();await tick();
  const uploaded=posts.find(post=>post.url.endsWith('/upload'));assert.equal(uploaded.body.name,'Build config.json');
  const sent=posts.at(-1);assert.deepEqual(sent.body.attachments,['00000000-0000-0000-0000-000000000099']);
  assert(sent.body.text.includes('> Original selected passage')&&sent.body.text.endsWith('## My request:\nExplain this'));
  assert(form.querySelector('.control-quote-preview').hidden);
  const before=posts.length;Object.defineProperty(w.navigator,'userAgent',{configurable:true,value:'Android Cockdex'});
  const enter=new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});form.querySelector('textarea').dispatchEvent(enter);await tick();assert(!enter.defaultPrevented&&posts.length===before,'Android Enter keeps its default newline instead of submitting');
 }finally{imageClient.dom.window.close();}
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
 const updateBlocked=await fixture({thread_id:tid,transport:'desktop-native',can_send:false,can_respond:false,integration_status:'desktop_protocol_incompatible',reason:'Bản Codex mới chưa qua kiểm tra tương thích giao thức.'});
 try{await tick();await tick();assert(updateBlocked.host.textContent.includes('Bản Codex mới chưa qua kiểm tra'));assert(updateBlocked.host.querySelector('.control-composer').hidden);assert.equal(updateBlocked.posts.length,0);}finally{updateBlocked.dom.window.close();}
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
 const relayQuestion={key:'desktop-relay-question',thread_id:tid,transport:'desktop-relay',state:'pending',method:'item/tool/requestUserInput',params:{questions:[{id:'exact-question-id',question:'Desktop question?',isOther:true,options:[{label:'A'},{label:'B'}]}]}};
 const relay=await fixture(()=>capability,{pending:[relayQuestion],response:answer});
 try{
  const question=relay.host.querySelector('.control-request');assert(question);
  const free=question.querySelector('textarea');assert(free.hidden);
  question.querySelector('.control-question-other').click();assert(!free.hidden);
  free.value='Draft answer';free.focus();
  releaseCapability({thread_id:tid,transport:'desktop',can_send:true,can_respond:true});await tick();await tick();
  assert.equal(relay.host.querySelector('.control-request'),question,'Capability completion must preserve the existing native request form');
  assert.equal(relay.w.document.activeElement,free);assert.equal(free.value,'Draft answer');
  assert.equal(relay.w.monitorControl.getState().threads.length,0);assert.equal(relay.w.monitorControl.owns(tid),false,'A relay request is not an owned synthetic Desktop thread');
  free.value='';question.querySelector('input[value="B"]').checked=true;
  const submit=[...question.querySelectorAll('button')].find(button=>button.textContent==='Gửi câu trả lời');submit.click();await tick();submit.click();await tick();
  assert.equal(relay.posts.length,1);assert.equal(relay.posts[0].url,'/api/control/external/action');
  assert.deepEqual({...relay.posts[0].body,operation_id:'id'},{action:'respond',thread_id:tid,request_key:'desktop-relay-question',response:{answers:{'exact-question-id':{answers:['B']}}},transport:'desktop-relay',operation_id:'id'});
  assert(submit.disabled,'Submitting a native answer blocks a second response');
  assert.equal(question.getAttribute('aria-busy'),'true');
  assert(question.querySelector('.control-request-status .spinner'));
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
 const nativePermission={key:'desktop-relay-permissions',thread_id:tid,transport:'desktop-relay',state:'pending',
  method:'item/permissions/requestApproval',params:{reason:'Native network request',permissions:{network:{enabled:true},fileSystem:null}}};
 const permissionClient=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[nativePermission]});
 try{
  const form=permissionClient.host.querySelector('.control-request'),grant=[...form.querySelectorAll('button')].find(b=>b.textContent==='Cho phép một lần');
  assert.equal(form.querySelectorAll('input[type=checkbox]').length,0,'Native full permission grant has the same one-tap choice as Desktop');
  assert(!form.textContent.includes('null'));
  grant.click();await tick();await tick();
  assert.equal(permissionClient.posts.length,1);
  assert.equal(permissionClient.posts[0].body.transport,'desktop-relay');
  assert.deepEqual(permissionClient.posts[0].body.response,{permissions:{network:{enabled:true}},scope:'turn'});
 }finally{permissionClient.dom.window.close();}
 const permissionDecline=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[nativePermission]});
 try{
  [...permissionDecline.host.querySelectorAll('.control-request button')].find(b=>b.textContent==='Từ chối').click();await tick();await tick();
  assert.deepEqual(permissionDecline.posts[0].body.response,{permissions:{},scope:'turn'},'Explicit denial remains available');
 }finally{permissionDecline.dom.window.close();}
 const asyncQuestion={...relayQuestion,key:'desktop-async-question',transport:'desktop-question'};
 const questionClient=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[asyncQuestion]});
 try{
  const form=questionClient.host.querySelector('.control-request');
  assert(form&&form.textContent.includes('Desktop question?'));
  assert(form.textContent.includes('Trả lời trong Codex Desktop.'));
  assert.equal(form.querySelectorAll('.control-request-body button').length,0);
  assert(form.querySelector('.control-request-toggle'));
  assert.equal(questionClient.posts.length,0);
 }finally{questionClient.dom.window.close();}
 const nativeAsync={...relayQuestion,key:'async-native-reply',transport:'desktop-async-relay'};
 const nativeAsyncClient=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[nativeAsync],local:false});
 try{
  const form=nativeAsyncClient.host.querySelector('.control-request');assert(!form.textContent.includes('Trả lời trong Codex Desktop'));
  form.querySelector('input[value="B"]').checked=true;form.querySelector('.control-primary').click();await tick();
  assert.equal(nativeAsyncClient.posts[0].body.transport,'desktop-async-relay');assert.deepEqual(nativeAsyncClient.posts[0].body.response,{answers:{'exact-question-id':{answers:['B']}}});
 }finally{nativeAsyncClient.dom.window.close();}
 const humanQuestion={...relayQuestion,key:'cockdex-human-question',transport:'cockdex-human-input'};
 const humanClient=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:false},{pending:[humanQuestion],local:false});
 try{
  const form=humanClient.host.querySelector('.control-request');
  assert(form.querySelector('.control-request-content').contains(form.querySelector('fieldset')));
  form.querySelector('input[type=radio]').checked=true;
  [...form.querySelectorAll('button')].find(b=>b.textContent==='Gửi câu trả lời').click();await tick();await tick();
  assert.equal(humanClient.posts[0].url,'/api/control/external/action');
  assert.equal(humanClient.posts[0].body.transport,'cockdex-human-input');
  assert.equal(humanClient.posts[0].body.action,'respond');
  assert(!('text' in humanClient.posts[0].body));
  assert.equal(humanClient.host.querySelector('.control-request'),null);
 }finally{humanClient.dom.window.close();}
 const hook={...relayQuestion,key:'hook-approval',transport:'desktop-permission-hook',
  method:'item/commandExecution/requestApproval',params:{command:'Write-Output "fixture"'}};
 const phone=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[hook],local:false});
 try{
  const form=phone.host.querySelector('.control-request');
  assert.equal(form.querySelector('pre').textContent,hook.params.command);
  form.querySelector('.control-primary').click();await tick();
  assert.equal(phone.posts[0].url,'/api/control/external/action');
  assert.equal(phone.posts[0].body.request_key,hook.key);
  assert.deepEqual(phone.posts[0].body.response,{decision:'accept'});
 }finally{phone.dom.window.close();}
 const hookPC=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[hook]});
 try{
  const form=hookPC.host.querySelector('.control-request');
  assert.equal(form.querySelector('.control-primary'),null);
  assert(form.textContent.includes('Chờ duyệt trên điện thoại đã ghép nối.'));
  [...form.querySelectorAll('button')].find(b=>b.textContent==='Duyệt trên máy tính').click();await tick();
  assert.deepEqual(hookPC.posts[0].body.response,{decision:'defer'});
 }finally{hookPC.dom.window.close();}
 const permissionHook={...hook,key:'hook-permissions',method:'item/permissions/requestApproval',
  params:{reason:'Fixture permission access',permissions:{network:{enabled:true},file_system:{entries:[{access:'write',path:{type:'path',path:'C:/fixture/allowed.txt'}}]}},scope:'turn'}};
 for(const [label,decision]of [['Cho phép lượt này','accept'],['Từ chối','decline'],['Duyệt trên máy tính','defer']]){
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[permissionHook],local:false});
  try{
   const form=client.host.querySelector('.control-request');
   assert(form.textContent.includes('C:/fixture/allowed.txt'));
   assert(form.textContent.includes('Phạm vi lượt hiện tại'));
   assert.equal(form.querySelector('select'),null);
   [...form.querySelectorAll('button')].find(b=>b.textContent===label).click();await tick();
   assert.equal(client.posts[0].body.transport,'desktop-permission-hook');
   assert.equal(client.posts[0].body.request_key,permissionHook.key);
   assert.deepEqual(client.posts[0].body.response,{decision});
  }finally{client.dom.window.close();}
 }
 const permissionsPC=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[permissionHook]});
 try{
  const form=permissionsPC.host.querySelector('.control-request');
  assert.equal(form.querySelector('.control-primary'),null);
  assert.equal(form.querySelectorAll('.control-actions button').length,1);
  assert.equal(form.querySelector('.control-actions button').textContent,'Duyệt trên máy tính');
 }finally{permissionsPC.dom.window.close();}
 const skip=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[relayQuestion]});
 try{
  skip.host.querySelector('.control-skip').click();await tick();
  assert.deepEqual(skip.posts[0].body.response,{answers:{}});
 }finally{skip.dom.window.close();}
 const browserApproval={...relayQuestion,key:'browser-download',method:'mcpServer/elicitation/request',params:{mode:'form',message:'Allow download from https://docs.google.com?',requestedSchema:{type:'object',properties:{}},_meta:{codex_approval_kind:'mcp_tool_call',origin:'https://docs.google.com',persist:['session','always']}}};
 for(const [label,response]of [['Cho phép một lần',{action:'accept',content:{}}],['Cho phép trong phiên',{action:'accept',content:{},_meta:{persist:'session'}}],['Luôn cho phép',{action:'accept',content:{},_meta:{persist:'always'}}],['Từ chối',{action:'decline'}]]){
  let release;const wait=new Promise(resolve=>release=resolve);
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true,can_respond:true},{pending:[browserApproval],local:false,response:wait});
  try{
   const form=client.host.querySelector('.control-request'),toggle=form.querySelector('.control-request-toggle'),body=form.querySelector('.control-request-body');
   assert.equal(toggle.getAttribute('aria-expanded'),'true');assert(!body.hidden);
   assert(form.textContent.includes('Nguồn: https://docs.google.com'));
   toggle.click();assert(body.hidden);assert.equal(client.posts.length,0);
   client.pending([browserApproval]);await tick();assert(body.hidden,'poll preserves folding');
   toggle.click();assert(!body.hidden);
   [...form.querySelectorAll('.control-actions button')].find(b=>b.textContent===label).click();await tick();
   assert.deepEqual(client.posts[0].body.response,response);assert(form.querySelector('.spinner'));
   assert(!toggle.disabled,'busy card can still fold');toggle.click();assert(body.hidden);toggle.click();
   assert.equal(client.posts.length,1,'folding never resubmits approval');
   release();await tick();await tick();
  }finally{release();client.dom.window.close();}
 }
 const titledForm={...browserApproval,key:'titled-form',supports_titled_multi_select:true,params:{mode:'form',message:'Native titled selections',requestedSchema:{type:'object',required:['single','multiple','legacy','count'],properties:{
  single:{type:'string',oneOf:[{const:'a',title:'Alpha'},{const:'b',title:'Beta'}]},
  multiple:{type:'array',minItems:1,maxItems:1,items:{anyOf:[{const:'x',title:'First'},{const:'y',title:'Second'}]}},
  legacy:{type:'string',enum:['raw'],enumNames:['Readable label']},count:{type:'number',minimum:0,maximum:2}
 }}}};
 const formClient=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[titledForm],local:false});
 try{
  const form=formClient.host.querySelector('.control-request');
  assert.deepEqual([...form.querySelector('[data-field="single"]').options].map(o=>o.textContent),['Chọn…','Alpha','Beta']);
  assert.equal(form.querySelector('[data-field="legacy"]').options[1].textContent,'Readable label');
  form.querySelector('[data-field="single"]').value='"b"';form.querySelector('[data-field="legacy"]').value='"raw"';form.querySelector('[data-field="count"]').value='1.5';
  form.querySelector('.control-primary').click();await tick();assert.equal(formClient.posts.length,0,'required multi-select minItems enforced');
  const checks=form.querySelectorAll('[data-field="multiple"] input');checks[0].checked=true;checks[1].checked=true;
  form.querySelector('.control-primary').click();await tick();assert.equal(formClient.posts.length,0,'maxItems enforced');
  checks[1].checked=false;form.querySelector('[data-field="count"]').value='3';
  form.querySelector('.control-primary').click();await tick();assert.equal(formClient.posts.length,0,'numeric maximum enforced');
  form.querySelector('[data-field="count"]').value='1.5';form.querySelector('.control-primary').click();await tick();
  assert.deepEqual(formClient.posts[0].body.response,{action:'accept',content:{single:'b',multiple:['x'],legacy:'raw',count:1.5}});
 }finally{formClient.dom.window.close();}
 const defaultForm={...titledForm,key:'native-defaults',params:{mode:'form',requestedSchema:{type:'object',required:['title','enabled','count','choice','many'],properties:{title:{type:'string',default:'Native text'},enabled:{type:'boolean',default:false},count:{type:'number',default:0},choice:{type:'string',enum:['a','b'],default:'b'},many:{type:'array',items:{type:'string',enum:['x','y']},default:['y']}}}}};
 const defaultsClient=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[defaultForm],local:false});
 try{
  const form=defaultsClient.host.querySelector('.control-request');
  assert.equal(form.querySelector('[data-field="title"]').value,'Native text');
  assert.equal(form.querySelector('[data-field="enabled"]').value,'false');
  assert.equal(form.querySelector('[data-field="count"]').value,'0');
  assert.equal(form.querySelector('[data-field="choice"]').value,'"b"');
  assert.deepEqual([...form.querySelectorAll('[data-field="many"] input:checked')].map(input=>JSON.parse(input.value)),['y']);
  form.querySelector('.control-primary').click();await tick();
  assert.deepEqual(defaultsClient.posts[0].body.response,{action:'accept',content:{title:'Native text',enabled:false,count:0,choice:'b',many:['y']}});
 }finally{defaultsClient.dom.window.close();}
 const formatValues={
  email:['"a b"@example','"a@b"@example.com','user(comment)@example','user@[IPv6:2001:db8::1]','a+b@example.com','person\r\n @example.com','person@-example.com'],
  uri:['urn:example:a%20b?x=1#part','mailto:user@example.com','data:text/plain;base64,SGVsbG8=','file:///C:/QA/file.txt','custom+thing:opaque%2Fpath','http://[v1.a]/path','https://[2001:db8::1]/a?b=c#frag'],
  date:['0000-02-29','2024-02-29'],
  'date-time':['2016-12-31T23:59:60Z','2017-01-01T06:59:60+07:00','2016-12-31t23:59:60.25z','2026-12-12T12:34:56.123456789-00:00']
 };
 for(const [format,values]of Object.entries(formatValues))for(const value of values){
  const request={...browserApproval,key:'format-'+format,params:{mode:'form',requestedSchema:{type:'object',required:['value'],properties:{value:{type:'string',format,default:value}}}}};
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[request],local:false});
  try{const form=client.host.querySelector('.control-request'),input=form.querySelector('[data-field="value"]');
   assert.equal(input.type,'text','format controls do not reject valid RFC values or normalize timezone/year');assert.equal(input.value,value.replace(/[\r\n]/g,''),'HTML displays an unfolded default while the original native value is retained for submission');
   if(format==='email'||format==='uri')assert.equal(input.inputMode,format==='email'?'email':'url');
   form.querySelector('.control-primary').click();await tick();assert.deepEqual(client.posts[0]?.body.response,{action:'accept',content:{value}},'format value sent exactly: '+value);
  }finally{client.dom.window.close();}
 }
 const invalidFormats={email:['missing-at','a..b@example','a@ex ample','a@'],uri:['/relative','https://example/%ZZ','http://[not-ip]/','https://host:bad/path','mailto:a#b#c'],date:['2026-02-29','2026-13-01','2026-04-31','26-01-01'],'date-time':['2026-12-12T12:00:00','2026-12-12T12:00:60Z','2026-02-30T12:00:00Z','2026-12-12T23:00:00+24:00']};
 for(const [format,values]of Object.entries(invalidFormats)){
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...browserApproval,key:'invalid-'+format,params:{mode:'form',requestedSchema:{type:'object',required:['value'],properties:{value:{type:'string',format}}}}}],local:false});
  try{const form=client.host.querySelector('.control-request'),input=form.querySelector('[data-field="value"]');
   for(const value of values){input.value=value;form.querySelector('.control-primary').click();await tick();assert.equal(client.posts.length,0,format+' invalid value must not be submitted: '+value);assert.equal(input.getAttribute('aria-invalid'),'true');assert(form.querySelector('.control-error').textContent.includes(format));}
  }finally{client.dom.window.close();}
 }
 const emptyRequest={...browserApproval,key:'empty-fidelity',params:{mode:'form',requestedSchema:{type:'object',required:['requiredText','requiredList'],properties:{
  requiredText:{type:'string',minLength:0},requiredList:{type:'array',minItems:0,items:{type:'string',enum:['a']}},
  explicitText:{type:'string',default:''},untouchedText:{type:'string'},explicitList:{type:'array',items:{type:'string',enum:['a']},default:[]},untouchedList:{type:'array',items:{type:'string',enum:['a']}},flag:{type:'boolean',default:false},count:{type:'integer',default:0},emoji:{type:'string',minLength:1,maxLength:1,default:'🐈'}
 }}}};
 const emptyClient=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[emptyRequest],local:false});
 try{const form=emptyClient.host.querySelector('.control-request');form.querySelector('.control-primary').click();await tick();
  assert.deepEqual(emptyClient.posts[0]?.body.response,{action:'accept',content:{requiredText:'',requiredList:[],explicitText:'',explicitList:[],flag:false,count:0,emoji:'🐈'}},'required empty values/default empty/false/0 are explicit; untouched optional fields omitted; lengths count Unicode code points');
 }finally{emptyClient.dom.window.close();}
 const editedEmpty=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...emptyRequest,key:'edited-empty'}],local:false});
 try{const form=editedEmpty.host.querySelector('.control-request'),input=form.querySelector('[data-field="untouchedText"]'),check=form.querySelector('[data-field="untouchedList"] input');
  input.value='Draft';input.dispatchEvent(new editedEmpty.w.Event('input',{bubbles:true}));input.value='';input.dispatchEvent(new editedEmpty.w.Event('input',{bubbles:true}));
  check.checked=true;check.dispatchEvent(new editedEmpty.w.Event('change',{bubbles:true}));check.checked=false;check.dispatchEvent(new editedEmpty.w.Event('change',{bubbles:true}));
  form.querySelector('.control-primary').click();await tick();assert.equal(editedEmpty.posts[0].body.response.content.untouchedText,'');assert.deepEqual(editedEmpty.posts[0].body.response.content.untouchedList,[]);
 }finally{editedEmpty.dom.window.close();}
 for(const field of [{type:'string',format:'uuid'},{type:'string',pattern:'^safe$'},{type:'object',properties:{nested:{type:'string'}}},{type:'array',uniqueItems:true,items:{type:'string',enum:['a']}}]){
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...browserApproval,key:'unsupported-shape',params:{mode:'form',requestedSchema:{type:'object',properties:{field}}}}],local:false});
  try{const form=client.host.querySelector('.control-request');assert(!form.querySelector('.control-primary'),'unsupported generic schema must not become an unconstrained plain input');assert(form.textContent.includes('ứng dụng gốc'));assert.equal(client.posts.length,0);assert([...form.querySelectorAll('.control-actions button')].some(button=>button.textContent==='Hủy'));}finally{client.dom.window.close();}
 }
 const recursiveSchema={$defs:{Profile:{type:'object',required:['name','enabled'],properties:{name:{type:'string',minLength:1},enabled:{type:'boolean'},note:{type:['string','null'],default:null}},additionalProperties:false}},type:'object',required:['profile','labels'],properties:{profile:{$ref:'#/$defs/Profile'},labels:{type:'array',minItems:1,maxItems:3,items:{type:'string',enum:['a','b']}},optional:{type:'string'}},additionalProperties:false,default:{profile:{name:'Native nested',enabled:false},labels:['b']}};
 const extendedRequest={...browserApproval,key:'extended-json-form',supports_extended_forms:true,params:{mode:'openai/form',serverName:'Example MCP',message:'Nested form',requestedSchema:recursiveSchema}};
 const extendedClient=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[extendedRequest],local:false});
 try{const form=extendedClient.host.querySelector('.control-request');assert(form.querySelector('.form-object'));assert(form.querySelector('.form-array'));assert(!form.querySelector('textarea[placeholder*="JSON"]'));
  form.querySelector('.control-primary').click();await tick();assert.deepEqual(extendedClient.posts[0]?.body.response,{action:'accept',content:{profile:{name:'Native nested',enabled:false,note:null},labels:['b']}});
 }finally{extendedClient.dom.window.close();}
 const oldExtended=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...extendedRequest,supports_extended_forms:false}],local:false});
 try{const form=oldExtended.host.querySelector('.control-request');assert(!form.querySelector('.control-primary'));assert(form.textContent.includes('Relay đang chạy chưa hỗ trợ biểu mẫu đầy đủ'));assert([...form.querySelectorAll('.form-field input,.form-field textarea,.form-field select,.form-field button')].every(control=>control.disabled));assert.equal(oldExtended.posts.length,0);assert([...form.querySelectorAll('.control-actions button')].some(button=>button.textContent==='Từ chối'));}finally{oldExtended.dom.window.close();}
 for(const mode of ['openai/form','openaiForm']){
  const empty=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...browserApproval,key:'old-empty-'+mode,supports_extended_forms:false,params:{...browserApproval.params,mode}}],local:false});
  try{const form=empty.host.querySelector('.control-request');assert(form.querySelector('.control-primary'),'old helper retains its existing empty custom approval');form.querySelector('.control-primary').click();await tick();assert.deepEqual(empty.posts[0]?.body.response,{action:'accept',content:{}});}finally{empty.dom.window.close();}
  const flat=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...browserApproval,key:'old-flat-'+mode,supports_extended_forms:false,params:{mode,requestedSchema:{type:'object',required:['date','enabled','count'],properties:{date:{type:'string',format:'date-time',default:'2024-02-29T12:34:56+07:30'},enabled:{type:'boolean',default:false},count:{type:'integer',default:0}}}}}],local:false});
  try{const form=flat.host.querySelector('.control-request');assert(form.querySelector('.control-primary'),'typed-compatible flat custom form does not require a new helper');assert(!form.querySelector('.form-object'),'legacy flat forms retain the typed renderer and its exact choices');form.querySelector('.control-primary').click();await tick();assert.deepEqual(flat.posts[0]?.body.response,{action:'accept',content:{date:'2024-02-29T12:34:56+07:30',enabled:false,count:0}});}finally{flat.dom.window.close();}
 }
 const backendRejected=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[extendedRequest],local:false,validationError:'$.profile.name: không khớp mẫu <script>untrusted()</script>'});
 try{const form=backendRejected.host.querySelector('.control-request');form.querySelector('.control-primary').click();await tick();assert(form.isConnected,'backend validation failure keeps the real pending form');assert([...form.querySelectorAll('.control-error')].some(element=>element.textContent.includes('$.profile.name')));assert(!form.querySelector('script'));assert(!form.querySelector('.control-primary').disabled,'user can correct and retry after a deterministic schema error');}finally{backendRejected.dom.window.close();}
 const impossible=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...extendedRequest,params:{mode:'openaiForm',requestedSchema:false}}],local:false});
 try{assert(!impossible.host.querySelector('.control-request .control-primary'));assert(impossible.host.textContent.includes('Không có giá trị'));assert.equal(impossible.posts.length,0);}finally{impossible.dom.window.close();}
 const exactURL='HTTPS://Example.COM:443/connect?state=a%2Fb#done',urlRequest={...browserApproval,key:'url-exact-request',supports_url_elicitation:true,params:{mode:'url',serverName:'Trusted MCP name',message:'Review this external interaction',elicitationId:'opaque-original-id',url:exactURL}};
 let openedResolve,responseResolve;const openedWait=new Promise(resolve=>openedResolve=resolve),responseWait=new Promise(resolve=>responseResolve=resolve),openedURLs=[];
 const windowsURL=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[urlRequest],local:false,response:responseWait,nativeOpen:async url=>{openedURLs.push(url);return openedWait;}});
 try{const form=windowsURL.host.querySelector('.control-request'),open=form.querySelector('.control-url-open');
  assert(form.querySelector('.control-elicitation-server').textContent.includes('Trusted MCP name'));assert(form.textContent.includes('Review this external interaction'));assert.equal(form.querySelector('.control-elicitation-url').textContent,exactURL);assert(form.querySelector('.control-elicitation-domain').textContent.includes('example.com'));
  assert.equal(openedURLs.length,0);assert.equal(windowsURL.posts.length,0,'rendering URL consent does not open or accept anything');
  open.click();open.click();await tick();assert.deepEqual(openedURLs,[exactURL]);assert.equal(windowsURL.posts.length,0,'Windows must acknowledge external open before consent is submitted');
  assert([...form.querySelectorAll('.control-actions button')].every(button=>button.disabled));
  openedResolve({opened:true});await tick();assert.equal(windowsURL.posts.length,1);assert.deepEqual(windowsURL.posts[0].body.response,{action:'accept'});assert.equal(windowsURL.posts[0].body.request_key,urlRequest.key);assert.equal(windowsURL.posts[0].body.thread_id,tid);
  open.click();assert.deepEqual(openedURLs,[exactURL]);assert.equal(windowsURL.posts.length,1,'busy/repeated click cannot open a second browser or send a second acceptance');
  assert(!windowsURL.requests.some(url=>String(url).startsWith('http')),'Cockdex does not fetch/inspect the external URL');assert(!form.textContent.includes('Đã đăng nhập'));
 }finally{openedResolve({opened:true});responseResolve();await tick();windowsURL.dom.window.close();}
 let attempts=0;
 for(const url of ['http://192.168.1.112:8765/consent','http://localhost:1234/dev','https://[::1]:443/','https://bücher.example/']){
  const opens=[],client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...urlRequest,params:{...urlRequest.params,url}}],local:false,nativeOpen:async exact=>{opens.push(exact);return{opened:true};}});
  try{const form=client.host.querySelector('.control-request');assert.equal(form.querySelector('.control-elicitation-url').textContent,url);form.querySelector('.control-url-open').click();await tick();assert.deepEqual(opens,[url]);assert.deepEqual(client.posts[0]?.body.response,{action:'accept'});}finally{client.dom.window.close();}
 }
 const failedURL=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[urlRequest],local:false,nativeOpen:async()=>{attempts++;throw Error('OS opener unavailable');}});
 try{const form=failedURL.host.querySelector('.control-request'),open=form.querySelector('.control-url-open');open.click();await tick();assert.equal(attempts,1);assert.equal(failedURL.posts.length,0);assert(form.isConnected);assert(form.textContent.includes('OS opener unavailable'));assert(!open.disabled);open.click();await tick();assert.equal(attempts,2,'a reported OS-open failure permits an explicit retry without fake acceptance');assert.equal(failedURL.posts.length,0);}finally{failedURL.dom.window.close();}
 for(const android of [true,false]){
  let finish;const wait=new Promise(resolve=>finish=resolve);
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[urlRequest],local:false,userAgent:android?'Android CockdexAndroid/0.1.20':'Desktop Browser',response:wait});
  try{const form=client.host.querySelector('.control-request'),open=form.querySelector('a.control-url-open');assert(open);assert.equal(client.posts.length,0);
   if(android){assert.equal(open.getAttribute('href'),'cockdex://external?url='+encodeURIComponent(exactURL));assert(!open.hasAttribute('target'));}
   else{assert.equal(open.getAttribute('href'),exactURL);assert.equal(open.target,'_blank');assert.equal(open.rel,'noopener noreferrer');}
   const prevented=[];open.addEventListener('click',event=>{prevented.push(event.defaultPrevented);event.preventDefault();});
   open.dispatchEvent(new client.w.MouseEvent('click',{bubbles:true,cancelable:true}));await tick();assert.equal(prevented[0],false,'actual anchor default gesture is retained until the test harness cancels navigation');assert.deepEqual(client.posts[0]?.body.response,{action:'accept'});
   open.dispatchEvent(new client.w.MouseEvent('click',{bubbles:true,cancelable:true}));await tick();assert.equal(prevented[1],true);assert.equal(client.posts.length,1);assert.equal(open.getAttribute('aria-disabled'),'true');assert(!client.requests.some(url=>String(url).startsWith('http')));
  }finally{finish();await tick();client.dom.window.close();}
 }
 const unsafeURLs=['javascript:alert(1)','data:text/html,no','file:///tmp/x','ftp://example.com/a','https://user:pass@example.com/','https://@example.com/','https://example.com:0/','https://example.com:65536/','https://example.com:bad/','https://example.com/a\nb',' https://example.com/','https://example.com/a b','https://example.com\\evil','https:///missing','https://%65xample.com/'];
 for(const url of unsafeURLs){const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...urlRequest,params:{...urlRequest.params,url}}],local:false,nativeOpen:()=>{throw Error('must not open');}});try{const form=client.host.querySelector('.control-request');assert(!form.querySelector('.control-url-open'));assert(!form.querySelector('.control-primary'));assert.equal(client.posts.length,0);assert(!form.querySelector('iframe'));}finally{client.dom.window.close();}}
 for(const field of ['attestation','verificationId','challenge']){const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...urlRequest,params:{...urlRequest.params,[field]:null}}],local:false});try{assert(!client.host.querySelector('.control-url-open'));assert(!client.host.querySelector('.control-request .control-primary'));assert.equal(client.posts.length,0);}finally{client.dom.window.close();}}
 const oldURL=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...urlRequest,supports_url_elicitation:false}],local:false});
 try{const form=oldURL.host.querySelector('.control-request');assert.equal(form.querySelector('.control-elicitation-url').textContent,exactURL);assert(!form.querySelector('.control-url-open'));assert(form.textContent.includes('Relay đang chạy chưa hỗ trợ'));assert.equal(form.querySelectorAll('.control-actions button,.control-actions a').length,0,'old owner URL cards are read-only, without known-failing native decisions');assert.equal(oldURL.posts.length,0);}finally{oldURL.dom.window.close();}
 for(const [label,action]of [['Từ chối','decline'],['Hủy','cancel']]){
  const client=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[urlRequest],local:false});
  try{const form=client.host.querySelector('.control-request');[...form.querySelectorAll('.control-actions button')].find(button=>button.textContent===label).click();await tick();assert.deepEqual(client.posts[0]?.body.response,{action});}finally{client.dom.window.close();}
 }
 const cancelForm=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[titledForm],local:false});
 try{[...cancelForm.host.querySelectorAll('.control-actions button')].find(b=>b.textContent==='Hủy').click();await tick();assert.deepEqual(cancelForm.posts[0].body.response,{action:'cancel'});}finally{cancelForm.dom.window.close();}
 const olderHelper=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[{...titledForm,supports_titled_multi_select:false}],local:false});
 try{const form=olderHelper.host.querySelector('.control-request');assert(form.textContent.includes('First'));assert(form.textContent.includes('Relay đang chạy chưa hỗ trợ'));assert.equal(form.querySelector('.control-primary'),null);assert.equal(olderHelper.posts.length,0);}finally{olderHelper.dom.window.close();}
 const filePermission={...nativePermission,key:'read-write-only',params:{reason:'Run tests and install the fix',permissions:{network:null,fileSystem:{entries:[{access:'read',path:{type:'path',path:'C:\\Users\\Owner\\Python311'}},{access:'write',path:{type:'path',path:'C:\\Programs\\Cockdex'}}]}}}};
 const filesClient=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[filePermission],local:false});
 try{
  const form=filesClient.host.querySelector('.control-request');assert(!form.textContent.includes('Truy cập mạng'));assert(!form.textContent.includes('null'));
  assert(form.textContent.includes('Đọc')&&form.textContent.includes('Ghi'));assert.equal(form.querySelectorAll('.control-permission-paths li').length,2);
  form.querySelector('.control-primary').click();await tick();
  assert.deepEqual(filesClient.posts[0].body.response,{permissions:{fileSystem:filePermission.params.permissions.fileSystem},scope:'turn'});
 }finally{filesClient.dom.window.close();}
 const inlineClient=await fixture({thread_id:tid,transport:'desktop',can_send:true},{pending:[relayQuestion],detail:true,local:false});
 try{
  const d=inlineClient.w.document,outer=d.querySelector('.detail-scroll'),form=d.querySelector('.control-request'),composer=inlineClient.host.querySelector('.control-composer');
  assert(outer.contains(form),'pending approval shares the transcript outer scroll');assert(composer&&!outer.contains(composer),'composer stays outside the scrolling transcript');
  const toggle=form.querySelector('.control-request-toggle');toggle.click();inlineClient.pending([relayQuestion]);await tick();
  assert.equal(d.querySelector('.control-request'),form);assert(form.querySelector('.control-request-body').hidden);assert.equal(outer.querySelectorAll('.control-timeline').length,1);
  assert.equal(inlineClient.posts.length,0,'moving and folding the form never sends a response');
 }finally{inlineClient.dom.window.close();}
 console.log('PASS external UI: exact native choices, persistence payloads, file access fidelity, folding and busy guard');
})().catch(error=>{console.error(error);process.exitCode=1;});

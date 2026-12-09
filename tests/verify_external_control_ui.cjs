const fs=require('fs'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(require('path').join(__dirname,'../app/control.js'),'utf8');
const tid='00000000-0000-0000-0000-000000000031';
const tick=()=>new Promise(resolve=>setTimeout(resolve,25));
async function fixture(route){
 const dom=new JSDOM('<body><div class="topbar"></div><section id="readonly-detail"></section></body>',{url:'http://127.0.0.1:8777/',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;w.matchMedia=()=>({matches:true});w.HTMLElement.prototype.scrollIntoView=()=>{};
 const requests=[],posts=[];let state={version:1,threads:[],pending:[]},rejectSend=false;
 w.fetch=async(url,options={})=>{
  requests.push(url);const body=options.body?JSON.parse(options.body):null;if(body)posts.push({url,body});
  let data=structuredClone(state),ok=true;
  if(url.endsWith('/status'))data={local:true,authenticated:true,csrf:'fixture-csrf'};
  else if(url.includes('external/capabilities'))data=route;
  else if(url.endsWith('external/action')){
   assert.equal(options.headers['X-Monitor-CSRF'],'fixture-csrf');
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
  assert.equal(posts.length,0,'Initializing/selecting read-only Desktop chat never sends or connects');
  assert.equal(requests.filter(url=>url.includes('external/capabilities')).length,0,'External probe requires the explicit connect gesture');
  assert(host.querySelector('.control-composer').hidden);
  host.querySelector('.external-connect').click();await tick();await tick();
  assert.equal(requests.filter(url=>url.includes('external/capabilities')).length,1);
  assert.equal(posts.length,0,'Desktop Connect only reads capabilities, never starts a replacement chat');
  const form=host.querySelector('.control-composer'),input=form.querySelector('textarea');
  assert(!form.hidden&&!input.disabled);assert(input.placeholder.includes('Desktop'));
  assert(host.textContent.includes('Desktop accepts text only'));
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
  assert.equal(shared.posts.length,0);shared.host.querySelector('.external-connect').click();await tick();await tick();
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
 try{unsupported.host.querySelector('.external-connect').click();await tick();await tick();assert(unsupported.host.querySelector('.control-composer').hidden);assert.equal(unsupported.posts.length,0);}finally{unsupported.dom.window.close();}
 console.log('PASS external UI: explicit capability probe, exact Desktop/CLI route, no startup sends/replacement/fallback, CSRF, payload fidelity and uncertain-send guard');
})().catch(error=>{console.error(error);process.exitCode=1;});

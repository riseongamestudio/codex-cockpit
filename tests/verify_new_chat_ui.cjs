const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const {JSDOM}=require('jsdom');
const source=fs.readFileSync(path.join(__dirname,'../app/control.js'),'utf8');
const tick=()=>new Promise(resolve=>setTimeout(resolve,25));
async function check(native){
 const prior='00000000-0000-0000-0000-000000000001',created='00000000-0000-0000-0000-000000000002',folder='D:\\VerifiedProject';
 let snapshot={version:1,threads:native?[{id:prior,cwd:folder,title:'Project',status:'idle',messages:[]}]:[],pending:[]},posts=[],pickerResult=null,picks=0,releaseCreate;
 const createGate=new Promise(resolve=>releaseCreate=resolve);
 const dom=new JSDOM('<body><div class="topbar"></div></body>',{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;w.matchMedia=query=>({matches:query!=='(pointer:coarse)'});w.HTMLElement.prototype.scrollIntoView=()=>{};
 if(native)w.pywebview={api:{pick_folder:async()=>{picks++;return pickerResult;}}};
 w.fetch=async(url,options={})=>{
  if(url.endsWith('status'))return {ok:true,json:async()=>({local:true,authenticated:true,csrf:'test-csrf'})};
  if(options.body){const data=JSON.parse(options.body);posts.push(data);assert.equal(options.headers['X-Monitor-CSRF'],'test-csrf');
   if(data.action==='create'){await createGate;snapshot.threads.push({id:created,title:'New chat',status:'idle',messages:[]});snapshot.version++;return {ok:true,json:async()=>({thread_id:created})};}
   if(data.action==='send'){const thread=snapshot.threads.find(t=>t.id===created);thread.messages.push({id:'user',role:'user',text:data.text});thread.status='running';snapshot.version++;}
   return {ok:true,json:async()=>({accepted:true})};
  }
  return {ok:true,json:async()=>structuredClone(snapshot)};
 };
 try{
  w.eval(source);await tick();if(native){w.monitorControl.open(prior);await tick();}w.monitorControl.newChat();await tick();
  const doc=w.document,form=doc.querySelector('.control-create'),first=form.querySelector('textarea');
  assert(first&&!first.value);assert.equal(form.querySelectorAll('input').length,0,'no title or manual filesystem path');assert.equal(posts.length,0,'opening composer cannot create a runtime');
  first.value='Chỉnh giao diện\nGiữ nguyên dữ liệu';first.focus();
  if(native){const pick=[...form.querySelectorAll('button')].find(b=>b.textContent==='Chọn thư mục…');assert(pick);pick.click();await tick();assert.equal(picks,1);assert.equal(first.value,'Chỉnh giao diện\nGiữ nguyên dữ liệu','cancel keeps draft');assert.equal(form.querySelector('select').value,folder,'verified selected context is retained');pickerResult={cwd:'D:\\Chosen'};pick.click();await tick();assert.equal(form.querySelector('select').value,'D:\\Chosen');}
  for(const options of [{shiftKey:true},{isComposing:true},{keyCode:229}]){const event=new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...options});first.dispatchEvent(event);assert.equal(event.defaultPrevented,false);}
  assert.equal(posts.length,0,'newline and IME do not send');
  const sendEvent=()=>first.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));sendEvent();sendEvent();await tick();assert.equal(posts.filter(p=>p.action==='create').length,1,'repeated Enter cannot duplicate creation');assert.equal(posts[0].title,undefined);assert.equal(posts[0].text,first.value);assert.equal(posts[0].cwd,native?'D:\\Chosen':undefined);
  releaseCreate();await tick();await tick();assert.deepEqual(posts.map(p=>p.action),['create','send']);assert.equal(posts[1].text,'Chỉnh giao diện\nGiữ nguyên dữ liệu');assert.equal(posts[1].thread_id,created);
  assert.equal(doc.querySelector('.control-activity').dataset.state,'waiting');assert.equal(doc.querySelector('.control-activity span').textContent,'Đang chờ phản hồi…');
  const thread=snapshot.threads.find(t=>t.id===created);thread.messages.push({id:'tool',role:'tool',text:'Read',item:{status:'inProgress'}});snapshot.version++;doc.dispatchEvent(new w.Event('visibilitychange'));await tick();assert.equal(doc.querySelector('.control-activity').dataset.state,'tool');
  thread.messages.at(-1).item.status='completed';thread.messages.push({id:'answer',role:'assistant',text:'Đã bắt đầu'});snapshot.version++;doc.dispatchEvent(new w.Event('visibilitychange'));await tick();assert.equal(doc.querySelector('.control-activity').dataset.state,'streaming');
  thread.status='idle';snapshot.version++;doc.dispatchEvent(new w.Event('visibilitychange'));await tick();assert.equal(doc.querySelector('.control-activity'),null);
 }finally{releaseCreate();w.close();}
}
async function selectedContext(){
 const dom=new JSDOM('<body><div class="topbar"></div></body>',{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 w.matchMedia=()=>({matches:true});let context={cwd:'D:\\ReadonlyProject',project:'Readonly project'};
 w.chatShell={selectedContext:()=>context};w.fetch=async(url,options={})=>{assert(!options.body,'opening contextual composer never starts runtime');return {ok:true,json:async()=>url.endsWith('status')?{local:true,authenticated:true,csrf:'fixture'}:{version:1,threads:[],pending:[]}};};
 try{
  w.eval(source);await tick();w.monitorControl.newChat();await tick();
  const d=w.document,overlay=d.querySelector('.control-overlay');
  assert.equal(d.querySelector('.control-create select').value,'D:\\ReadonlyProject','verified readonly Desktop/CLI selected metadata supplies project');
  assert.equal(d.querySelector('.control-bar h2').textContent,'Chat mới');
  const cancel=[...d.querySelectorAll('.control-create button')].find(b=>b.textContent==='Quay lại');
  const returned=new Promise(resolve=>w.addEventListener('popstate',resolve,{once:true}));
  cancel.click();
  assert(overlay.hidden,'cancelling returns directly to the underlying screen');
  await returned;
  context=null;w.monitorControl.newChat();await tick();
  assert.equal(d.querySelector('.control-create select').value,'','overview explicitly stays outside a project');
  const back=new Promise(resolve=>w.addEventListener('popstate',resolve,{once:true}));
  w.history.back();await back;
  assert(overlay.hidden,'native WebView Back dismisses new chat without revealing control chat');
 }finally{w.close();}
}
(async()=>{await check(true);await check(false);await selectedContext();console.log('PASS: blank first-message composer, optional verified/native folder, cancel/IME/Shift+Enter, single create/send, CSRF and real activity lifecycle');})().catch(error=>{console.error(error);process.exitCode=1;});

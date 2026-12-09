const fs=require('fs'),assert=require('assert/strict');
const {JSDOM}=require('jsdom');
const root=require('path').join(__dirname,'../app/');
const html=fs.readFileSync(root+'index.html','utf8');
const shell=fs.readFileSync(root+'chat-shell.js','utf8');
const css=fs.readFileSync(root+'chat-shell.css','utf8');
{
 const parsed=new JSDOM(html),document=parsed.window.document;
 assert.equal(document.compatMode,'CSS1Compat','standards doctype must survive shell generation');
 const styles=[...document.head.querySelectorAll('style,link[rel=stylesheet]')];
 assert.equal(styles.at(-1).getAttribute('href'),'/view-options.css','shared toolbar overrides belong last in head');
 assert.equal(styles.at(-2).getAttribute('href'),'/chat-shell.css','shell follows account presentation');
 assert.equal(styles.at(-3).getAttribute('href'),'/accounts.css','account stylesheet follows controller');
 assert.equal(document.body.querySelector('meta,title,style,link[rel=stylesheet]'),null,'BOM/body parsing must not move stylesheet nodes out of head');
 assert(!/animation[^;{}]*infinite|backdrop-filter\s*:|\bfilter\s*:\s*blur/i.test(css),'shell has no perpetual repaint or backdrop blur');
 parsed.window.close();
}
const ids={a:'00000000-0000-0000-0000-000000000001',b:'00000000-0000-0000-0000-000000000002',c:'00000000-0000-0000-0000-000000000003',desktop:'00000000-0000-0000-0000-000000000004'};
const now=Date.now()/1000;
const base={now,loading_sessions:0,pool_health:{weekly_remaining:890,hourly_remaining:1135,auth_errors:2},sessions:[
 {id:ids.a,title:'# Build release ## Context hidden details',cwd:'D:/Project',model:'gpt-test',status:'running',last_activity:now-10,conversation_preview:[{kind:'user',text:'Please build this release.',sequence:1,timestamp:now-20},{kind:'assistant',text:'Checking release files.',sequence:2,timestamp:now-10}],timeline:[{kind:'group',calls:[],sequence:3}]},
 {id:ids.b,title:'Review changes',cwd:'D:/Other',model:'gpt-test',status:'done',last_activity:now-100},
 {id:ids.desktop,title:'Private desktop',status:'running',last_activity:now,desktop:true},
]};
function setup(mobile=false,url='http://127.0.0.1:8765/',userAgent='',storage={}){
 const dom=new JSDOM(html,{url,runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
 w.scrollTo=()=>{};
 for(const [key,value]of Object.entries(storage))w.localStorage.setItem(key,value);
 if(userAgent)Object.defineProperty(w.navigator,'userAgent',{value:userAgent,configurable:true});
 let isMobile=mobile;
 const mql=new w.EventTarget();Object.defineProperty(mql,'matches',{get:()=>isMobile});mql.media='(max-width:760px)';
 w.matchMedia=query=>query==='(max-width:760px)'?mql:{matches:false,addEventListener(){}};
 Object.defineProperty(w,'innerHeight',{value:840,writable:true,configurable:true});
 const viewport=new w.EventTarget();viewport.height=840;Object.defineProperty(w,'visualViewport',{value:viewport,configurable:true});
 const embeds=[],newCalls=[],pairCalls=[];
 let currentControl={threads:[],pending:[]};
 const main=w.document.createElement('div');main.className='control-main';const draft=w.document.createElement('textarea');draft.className='test-draft';main.append(draft);
 w.monitorControl={owns:id=>currentControl.threads.some(t=>t.id===id),getState:()=>currentControl,
  embed(host,id){embeds.push({host:host.id,id});if(main.parentNode!==host)host.replaceChildren(main);},
  newChat(){newCalls.push(true);},pairPhone(){pairCalls.push(true);}};
 w.eval(`startMonitor=function(){applyView();readHash();};refresh=async()=>{};window.T={settings,views,getSelected:()=>selected,setPage};`);
 w.eval(fs.readFileSync(root+'view-options.js','utf8'));w.eval(shell);
 const deliver=control=>{currentControl=structuredClone(control);w.dispatchEvent(new w.CustomEvent('monitor-control-state',{detail:currentControl}));};
 return {dom,w,embeds,newCalls,pairCalls,draft,deliver,mobile(value){isMobile=value;mql.dispatchEvent(new w.Event('change'));},viewport};
}
function mutations(w,fn){const obs=new w.MutationObserver(()=>{});obs.observe(w.document.documentElement,{attributes:true,characterData:true,childList:true,subtree:true});fn();const records=obs.takeRecords();obs.disconnect();return records;}
{
 const {dom,w,embeds,newCalls,pairCalls,draft,deliver}=setup();
 try{
  const d=w.document,app=d.querySelector('.app-shell');
  assert.equal(d.querySelector('.sidebar-brand strong').textContent,'Codex Cockpit');
  assert.equal(d.querySelector('.shell-welcome h2').textContent,'Codex Cockpit');
  assert.equal(d.getElementById('shell-chat-title').textContent,'Tất cả phiên');
  assert.equal(d.getElementById('overview-workspace').hidden,false,'normal startup opens all sessions');
  assert.equal(d.querySelectorAll('.shell-mark img').length,2,'brand uses the combined Cockpit knot icon');
  assert.equal(d.querySelector('.shell-mark img').getAttribute('src'),'/monitor.png');
  w.T.setPage('tasks');
  assert.equal(d.querySelector('.sidebar-filter').hidden,true,'search input is not duplicated in the sidebar at rest');
  d.getElementById('shell-search').click();assert.equal(d.querySelector('.sidebar-filter').hidden,false);
  assert.equal(d.activeElement,d.getElementById('search'));
  d.getElementById('search').dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  assert.equal(d.querySelector('.sidebar-filter').hidden,true);assert.equal(d.activeElement,d.getElementById('shell-search'));
  d.dispatchEvent(new w.KeyboardEvent('keydown',{key:'k',ctrlKey:true,bubbles:true}));assert.equal(d.querySelector('.sidebar-filter').hidden,false);
  d.getElementById('search').dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  w.T.setPage('overview');
  w.chatShell.update(structuredClone(base));
  const overviewCard=d.querySelector(`#overview-collection [data-session="${ids.a}"]`);
  assert(overviewCard.querySelector('.feed').textContent.includes('Please build this release.'),'running overview card shows recent user text even when newest timeline unit is a tool');
  assert(overviewCard.querySelector('.feed').textContent.includes('Checking release files.'),'overview card shows recent assistant text');
  assert.equal(d.querySelectorAll('.chat-list-row').length,2,'desktop source hidden by default');
  assert.equal(d.querySelector('.chat-list-title').textContent,'Build release','title strips appended context');
  assert.equal(d.getElementById('mobile-hourly').textContent,'1.135%','pool sum preserved above 100%');
  assert.equal(d.getElementById('mobile-auth').textContent,'2');
  d.querySelector('.overview-toolbar .view-options-filter').click();const search=d.getElementById('search');search.focus();
  assert.equal(mutations(w,()=>{for(let i=0;i<5;i++)w.chatShell.update(structuredClone(base));}).length,0,'overview poll preserves the opened shared sheet and its focused fields');
  assert.equal(d.activeElement,search);search.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
  assert.equal(d.querySelector('.view-options-panel').open,false,'Escape closes the sheet while search is focused');
  const a=d.querySelector(`[data-session="${ids.a}"]`);a.focus();
  let scrollMeasures=0;const feed=overviewCard.querySelector('.feed');
  Object.defineProperty(feed,'scrollHeight',{get(){scrollMeasures++;return 0;},configurable:true});
  const idleMutations=mutations(w,()=>{for(let i=0;i<20;i++)w.chatShell.update({...structuredClone(base),now:now+i});});
  assert.equal(idleMutations.length,0,'unchanged polls produce zero mutations across the shell');
  assert.equal(scrollMeasures,0,'unchanged medium snippets do not force scroll geometry measurements');
  assert.equal(d.activeElement,a);assert.equal(d.querySelector(`[data-session="${ids.a}"]`),a);
  a.click();assert.equal(w.T.getSelected(),ids.a);assert.equal(d.getElementById('detail').hidden,false);
  assert.equal(embeds.at(-1).host,'readonly-detail');assert.equal(d.getElementById('shell-chat-title').textContent,'Build release');
  assert(!app.classList.contains('sidebar-collapsed'),'choosing a desktop chat keeps sidebar open');
  const embedCount=embeds.length;a.click();assert.equal(embeds.length,embedCount,'same chat does not remount controller');
  // A pending controller chat joins the rail, keeps its original route and mounts inline.
  deliver({threads:[{id:ids.c,title:'Interactive chat',cwd:'D:/Interactive',status:'running',messages:[]}],pending:[{key:'request-1',thread_id:ids.c}]});
  const c=d.querySelector(`[data-session="${ids.c}"]`);assert(c);assert.equal(d.querySelector('.chat-list-heading').textContent,'Cần bạn trả lời');
  c.click();assert.equal(embeds.at(-1).host,'controlled-detail');assert.equal(d.getElementById('detail').hidden,true);
  assert.equal(d.getElementById('controlled-detail').hidden,false);draft.value='Keep this draft';draft.focus();
  assert.equal(mutations(w,()=>deliver({threads:[{id:ids.c,title:'Interactive chat',cwd:'D:/Interactive',status:'running',messages:[]}],pending:[{key:'request-1',thread_id:ids.c}]})).length,0,'same control snapshot does not mutate forms or rail');
  assert.equal(d.activeElement,draft);assert.equal(draft.value,'Keep this draft');
  w.T.settings.search='Review';w.chatShell.update(structuredClone(base));assert.equal(d.querySelectorAll('.chat-list-row').length,1);
  assert.equal(d.getElementById('shell-chat-title').textContent,'Interactive chat','filtering sidebar never changes selected header');
  w.T.settings.search='no such conversation';w.chatShell.update(structuredClone(base));
  const empty=d.querySelector('#collection > .empty');assert(empty);
  assert.equal(mutations(w,()=>w.chatShell.update(structuredClone(base))).length,0,'empty list is stable');assert.equal(d.querySelector('#collection > .empty'),empty);
  w.T.settings.search='';w.chatShell.update(structuredClone(base));
  w.T.setPage('accounts');assert.equal(d.getElementById('shell-chat-title').textContent,'Tài khoản');assert(!app.classList.contains('sidebar-collapsed'));
  w.T.setPage('stats');assert.equal(d.getElementById('shell-chat-title').textContent,'Thống kê');assert.equal(d.querySelector('.shell-footer').hidden,true);
  d.getElementById('shell-new').click();d.getElementById('shell-phone').click();assert.equal(newCalls.length,1);assert.equal(pairCalls.length,1);
  d.getElementById('sidebar-close').click();assert(app.classList.contains('sidebar-collapsed'));assert.equal(d.getElementById('app-sidebar').inert,true);
  d.getElementById('sidebar-open').click();assert(!app.classList.contains('sidebar-collapsed'));assert.equal(d.getElementById('app-sidebar').inert,false);
 }finally{dom.window.close();}
}
{
 const {dom,w,mobile,viewport,draft}=setup(true);
 try{
  const d=w.document,app=d.querySelector('.app-shell'),rail=d.getElementById('app-sidebar'),content=d.querySelector('.app-content');
  w.chatShell.update(structuredClone(base));
  assert.equal(rail.inert,true,'closed mobile rail is not keyboard-accessible');
  const open=d.getElementById('sidebar-open');open.focus();open.click();
  assert(app.classList.contains('sidebar-open'));assert.equal(content.inert,true);assert.equal(rail.inert,false);assert.equal(d.activeElement,d.getElementById('sidebar-close'));
  d.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert(!app.classList.contains('sidebar-open'));assert.equal(d.activeElement,open);assert.equal(content.inert,false);
  open.click();d.querySelector(`[data-session="${ids.a}"]`).click();assert(!app.classList.contains('sidebar-open'));
  mobile(false);assert.equal(rail.inert,false,'desktop breakpoint restores rail');mobile(true);assert.equal(rail.inert,true);
  // VisualViewport shrink follows keyboard without scrolling or replacing the draft.
  d.body.append(draft);draft.focus();viewport.height=450;viewport.dispatchEvent(new w.Event('resize'));
  assert.equal(d.documentElement.style.getPropertyValue('--app-height'),'450px');assert(d.documentElement.classList.contains('keyboard-open'));
  viewport.height=840;viewport.dispatchEvent(new w.Event('resize'));assert(!d.documentElement.classList.contains('keyboard-open'));
  assert.equal(d.activeElement,draft);
 }finally{dom.window.close();}
}
{
 const {dom,w,draft}=setup();
 try{
  const d=w.document;w.T.setPage('tasks');w.chatShell.update(structuredClone(base));
  const filter=d.getElementById('shell-filter'),panel=d.getElementById('display-panel');
  filter.click();assert.equal(panel.hidden,false,'the opening click must not immediately dismiss its own popover');
  assert.equal(filter.getAttribute('aria-expanded'),'true');assert.equal(d.querySelector('.sidebar-filter').hidden,true,'filters do not force open a duplicate search field');
  d.getElementById('sort').click();assert.equal(panel.hidden,false,'interacting inside popover leaves it open');
  d.getElementById('sort').dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  assert.equal(panel.hidden,true);assert.equal(d.activeElement,filter,'Escape returns to the visible trigger');
  filter.click();d.getElementById('shell-chat-title').click();assert.equal(panel.hidden,true,'outside clicks dismiss filters');
  d.getElementById('page-overview').click();
  assert.equal(d.getElementById('overview-workspace').hidden,false);assert.equal(d.getElementById('workspace').hidden,true);
  assert.equal(d.querySelectorAll('#overview-collection .card').length,2);assert.equal(d.getElementById('shell-chat-title').textContent,'Tất cả phiên');
  const cards=[...d.querySelectorAll('#overview-collection .card')];w.chatShell.update(structuredClone(base));
  assert.deepEqual([...d.querySelectorAll('#overview-collection .card')],cards,'unchanged background data preserves overview cards');
  cards[0].click();assert.equal(d.getElementById('overview-workspace').hidden,true);assert.equal(w.T.settings.view,'split');
  assert.equal(d.getElementById('overlay').hidden,true,'overview cards open the normal chat instead of a second overlay');
  assert.equal(w.T.getSelected(),ids.a);
  const many=structuredClone(base);many.sessions=Array.from({length:130},(_,n)=>({...base.sessions[0],id:'00000000-0000-0000-0001-'+String(n).padStart(12,'0'),title:'Fixture '+n}));
  w.chatShell.update(many);d.getElementById('page-overview').click();
  assert.equal(d.querySelectorAll('#overview-collection .card').length,60);
  d.querySelector('.overview-more').click();assert.equal(d.querySelectorAll('#overview-collection .card').length,120);
  d.querySelector('.overview-more').click();assert.equal(d.querySelectorAll('#overview-collection .card').length,130);assert(d.querySelector('.overview-more').hidden);
 }finally{dom.window.close();}
}
{
 const {dom,w}=setup(false,'http://127.0.0.1:8765/','',{'monitor-selected-chat':ids.a});
 try{
  assert.equal(w.document.getElementById('overview-workspace').hidden,false,'stored chat selection never overrides normal overview startup');
  assert(!w.T.getSelected());
  const calls=[];w.fetch=async url=>{calls.push(url);return{ok:true,json:async()=>({})};};
  const fixture=structuredClone(base);fixture.sessions[0].status='idle';
  fixture.sessions.push({id:ids.c,title:'Reply with the single word OK.',status:'done',last_activity:now,system_probe:true},
   {id:'00000000-0000-0000-0000-000000000005',title:'Reply with the single word OK.',status:'done',last_activity:now},
   {id:'unknown',title:'Log API không có mã hội thoại',status:'unknown',last_activity:now,request_only:true},
   {id:'00000000-0000-0000-0000-000000000006',title:'Log API · 00000000',status:'unknown',last_activity:now,request_only:true});
  w.chatShell.update(fixture);
  assert(w.document.querySelector(`#overview-collection [data-session="${ids.a}"] .feed`).textContent.includes('Checking release files.'),'idle cards retain conversation snippets');
  assert.equal(w.document.querySelector(`[data-session="${ids.c}"]`),null,'verified probes excluded from normal conversation list');
  w.dispatchEvent(new w.CustomEvent('monitor-control-state',{detail:{threads:[{id:ids.c,title:'Reply with the single word OK.',status:'disconnected',messages:[]}],pending:[]}}));
  assert.equal(w.document.querySelector(`[data-session="${ids.c}"]`),null,'controller metadata cannot reintroduce a verified probe');
  assert(w.document.querySelector('[data-session="00000000-0000-0000-0000-000000000005"]'),'same prompt without verified probe provenance remains visible');
  assert.equal(w.document.querySelector('[data-session="unknown"]'),null,'unkeyed usage aggregate is not a chat');
  assert(w.document.querySelector('.chat-list-heading').textContent);
  assert([...w.document.querySelectorAll('.chat-list-heading')].some(h=>h.textContent==='Chỉ có log API'));
  assert.equal(calls.filter(url=>String(url).includes('/api/history')||String(url).includes('/api/session')).length,0,'overview snippets do not eagerly request individual history pages');
 }finally{dom.window.close();}
}
for(const hash of ['s','control']){
 const {dom,w}=setup(false,'http://127.0.0.1:8765/#'+hash+'='+ids.b);
 try{
  assert.equal(w.T.getSelected(),ids.b,'explicit notification/chat route preserves exact selected conversation');
  assert.equal(w.document.getElementById('overview-workspace').hidden,true);
 }finally{dom.window.close();}
}
{
 const {dom,w,mobile}=setup();
 try{
  const d=w.document,density=d.getElementById('density'),view=d.getElementById('view');
  w.chatShell.update(structuredClone(base));
  density.value='full';density.dispatchEvent(new w.Event('change',{bubbles:true}));
  w.T.setPage('tasks');mobile(true);
  assert.equal(density.closest('#display-panel'),d.getElementById('display-panel'),'inactive overview cannot steal sidebar controls on breakpoint change');
  w.T.setPage('overview');assert.equal(density.closest('.view-options-panel')!==null,true);
  assert.equal(density.value,'full');assert.equal(d.getElementById('density'),density);assert.equal(d.getElementById('view'),view);
  w.T.setPage('tasks');mobile(false);w.T.setPage('overview');
  assert.equal(density.closest('.overview-toolbar')!==null,true);assert.equal(density.value,'full');
 }finally{dom.window.close();}
}
assert(css.includes('@media(max-width:760px)')&&css.includes('.sidebar-open .app-sidebar'));
assert(css.includes('.control-composer')&&css.includes('env(safe-area-inset-bottom)'));
assert(css.includes('@media(prefers-reduced-motion:reduce)'));
async function settingsUpdates(){
 for(const android of [false,true]){
  const {dom,w}=setup(false,'http://127.0.0.1:8765/',android?'Android CodexCockpitAndroid/0.1.0':'Windows');
  try{
   const calls=[];let payload={current:'0.1.0',latest:'0.2.0',available:true,checking:false,windows_url:'https://github.com/riseongamestudio/codex-cockpit/releases/download/v0.2.0/windows.zip',android_url:'https://github.com/riseongamestudio/codex-cockpit/releases/download/v0.2.0/android.apk'};
   w.fetch=async url=>{calls.push(url);return{ok:true,json:async()=>payload};};
   const button=w.document.getElementById('shell-settings');button.focus();button.click();
   await new Promise(resolve=>setTimeout(resolve,0));
   const modal=w.document.getElementById('shell-settings-dialog'),download=modal.querySelector('a');
   assert(modal.open);assert(button.classList.contains('has-update'));assert.equal(download.hidden,false);
   assert.equal(download.getAttribute('rel'),'noopener noreferrer');assert(download.href.endsWith(android?'android.apk':'windows.zip'));
   assert(modal.querySelector('.settings-version').textContent.includes('0.1.0'));
   modal.querySelector('.settings-check').click();await new Promise(resolve=>setTimeout(resolve,0));assert(calls.at(-1).endsWith('?force=1'));
   payload={...payload,windows_url:'javascript:alert(1)',android_url:'https://evil.test/releases/download/malware.apk'};
   modal.querySelector('.settings-check').click();await new Promise(resolve=>setTimeout(resolve,0));assert.equal(download.hidden,true);assert.equal(download.hasAttribute('href'),false);
   modal.querySelector('[aria-label="Đóng cài đặt"]').click();assert.equal(modal.open,false);assert.equal(w.document.activeElement,button);
  }finally{dom.window.close();}
 }
}
async function fullControllerIntegration(){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/#control='+ids.c,runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
 const style=w.document.createElement('style');style.textContent=css;w.document.head.append(style);
 w.scrollTo=()=>{};w.matchMedia=()=>({matches:false,addEventListener(){}});w.HTMLElement.prototype.scrollIntoView=()=>{};
 let calls=0,current={version:1,connected:true,threads:[{id:ids.c,title:'Interactive chat',cwd:'D:/Interactive',status:'running',messages:[{id:'message',role:'assistant',text:'Hello **Codex**'}]}],pending:[{key:'question',thread_id:ids.c,state:'pending',method:'item/tool/requestUserInput',params:{questions:[{id:'q1',question:'Choose a direction?',options:[{label:'A'},{label:'B'}]}]}}]};
 w.fetch=async(url,options={})=>{
  calls++;
  if(url.endsWith('/status'))return{ok:true,json:async()=>({local:true,authenticated:true,csrf:'csrf'})};
  if(options.body)return{ok:true,json:async()=>({accepted:true})};
  const query=new URL(url,w.location.href).searchParams;
  return{ok:true,json:async()=>query.get('version')===String(current.version)?{version:current.version,unchanged:true}:structuredClone(current)};
 };
 w.eval(`startMonitor=function(){applyView();readHash();};refresh=async()=>{};window.T={settings,views,getSelected:()=>selected,setPage};`);
 w.eval(fs.readFileSync(root+'control.js','utf8'));
 w.eval(fs.readFileSync(root+'view-options.js','utf8'));w.eval(shell);
 const tick=()=>new Promise(resolve=>setTimeout(resolve,30));
 try{
  await tick();await tick();
  const d=w.document,host=d.getElementById('controlled-detail');
  assert.equal(w.T.getSelected(),ids.c,'notification deep link selects exact controller chat');
  assert.equal(host.hidden,false,'owned thread switches from read-only host to embedded controller');
  assert(host.querySelector('.control-main'));assert(!d.getElementById('readonly-detail').querySelector('.control-main'));
  assert.equal(d.querySelectorAll('.control-main').length,1,'one controller DOM across modal/inline transitions');
  const form=host.querySelector('.control-request'),free=form.querySelector('textarea');
  assert(form&&free);assert.equal(host.querySelector('.control-message.assistant').textContent,'Hello **Codex**','running text remains a stable streaming node');
  const composer=host.querySelector('.control-composer'),context=composer.querySelector('.shell-composer-context');
  assert(context);assert.equal(context.querySelector('.composer-folder').textContent,'Interactive');
  assert.equal(context.querySelector('.composer-folder').title,'D:/Interactive','composer displays actual project metadata');
  free.value='Keep typed answer';free.focus();
  const observer=new w.MutationObserver(()=>{});observer.observe(form,{attributes:true,characterData:true,childList:true,subtree:true});
  d.dispatchEvent(new w.Event('visibilitychange'));await tick();
  assert.equal(observer.takeRecords().length,0,'unchanged controller response preserves inline request exactly');
  assert.equal(composer.querySelector('.shell-composer-context'),context,'context row is attached once');
  current.version=2;current.threads[0].messages[0].text+=' streaming';
  d.dispatchEvent(new w.Event('visibilitychange'));await tick();
  assert.equal(d.activeElement,free);assert.equal(free.value,'Keep typed answer');assert.equal(host.querySelector('.control-request'),form);
  current.version=3;current.threads[0].status='idle';d.dispatchEvent(new w.Event('visibilitychange'));await tick();
  assert.equal(host.querySelector('.control-message.assistant strong').textContent,'Codex','completed message reuses Markdown renderer');
  current.version=4;current.threads[0].messages[0].text='Hello **Codex**\n\nSecond paragraph\n\n- First item\n- Second item\n\n```\nfirst line\nsecond line\n```';
  d.dispatchEvent(new w.Event('visibilitychange'));await tick();
  const completed=host.querySelector('.control-message.assistant'),markdown=completed.querySelector('.chat-markdown');
  assert.equal(w.getComputedStyle(completed).whiteSpace,'normal','completed Markdown does not inherit raw-stream whitespace');
  assert.equal(w.getComputedStyle(markdown).whiteSpace,'normal');
  for(const blank of markdown.querySelectorAll('p:has(>br:only-child)'))assert.equal(w.getComputedStyle(blank).display,'none','blank source line is not another full line-height block');
  assert.equal(w.getComputedStyle(markdown.querySelector('pre')).whiteSpace,'pre-wrap','code preserves line breaks');
  observer.disconnect();
  w.monitorControl.pairPhone();await tick();
  assert.equal(d.querySelector('.control-overlay').hidden,false,'phone pairing remains a modal action');
  const close=[...d.querySelectorAll('.control-bar button')].find(button=>button.textContent==='Đóng');close.click();await tick();
  assert.equal(host.querySelector('.control-main')!==null,true,'closing pairing returns same controller to selected chat');
  assert.equal(host.querySelector('.control-request'),form,'modal did not rebuild pending question');
  assert(calls<20,'no recursive poll/mount request loop');
  await tick();
 }finally{dom.window.close();}
}
async function keyboardAnswerRegression(){
 const {dom,w,viewport}=setup(true);
 try{
  const d=w.document,form=d.createElement('div'),answer=d.createElement('textarea'),other=d.createElement('input');
  form.className='control-request';form.append(answer);d.body.append(form,other);
  let scrolls=0;answer.scrollIntoView=options=>{scrolls++;assert.equal(options.block,'center');};
  answer.value='Preserve answer';answer.focus();viewport.height=450;viewport.dispatchEvent(new w.Event('resize'));
  await new Promise(resolve=>w.requestAnimationFrame(resolve));
  assert.equal(scrolls,1,'focused response is brought above mobile keyboard');
  assert.equal(d.activeElement,answer);assert.equal(answer.value,'Preserve answer');
  viewport.dispatchEvent(new w.Event('resize'));other.focus();
  await new Promise(resolve=>w.requestAnimationFrame(resolve));
  assert.equal(scrolls,1,'deferred scroll cannot pull focus back after user changes fields');
 }finally{dom.window.close();}
}
keyboardAnswerRegression().then(settingsUpdates).then(fullControllerIntegration).then(()=>console.log('PASS chat shell: zero unchanged DOM writes; stable sidebar/focus/drafts; responsive drawer/keyboard; update settings/platform links/unsafe URL rejection; actual controller deep link/request/markdown/modal return; no polling loop.')).catch(error=>{console.error(error);process.exitCode=1;});

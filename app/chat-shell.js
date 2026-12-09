/* Desktop conversation rail and mobile drawer. Preserve DOM and the active wheel target. */
(()=>{'use strict';
 const by=id=>document.getElementById(id),app=document.querySelector('.app-shell');
 const rail=by('app-sidebar'),content=document.querySelector('.app-content');
 const searchRegion=document.querySelector('.sidebar-filter');
 const rows=new Map(),headings=new Map(),firstSeen=new Map();
 const numberFormat=new Intl.NumberFormat('vi-VN',{maximumFractionDigits:1});
 const mobileQuery=matchMedia('(max-width:760px)');
 let data=null,control={threads:[],pending:[]},selection='',mounted='',sidebarRestore=null;
 let known=[],pendingIds=new Set(),emptyNode=null,viewportHeight=0,fullViewportHeight=window.innerHeight;
 const mobile=()=>mobileQuery.matches;
 const setText=(node,value)=>{if(node.textContent!==value)node.textContent=value;};
 const setAttribute=(node,name,value)=>{if(node.getAttribute(name)!==value)node.setAttribute(name,value);};
 const setHidden=(node,value)=>{if(node.hidden!==value)node.hidden=value;};
 const setClass=(node,value)=>{if(node.className!==value)node.className=value;};
 function initializeBrand(){
  const name='Codex Cockpit';
  const brand=document.querySelector('.sidebar-brand strong'),welcome=document.querySelector('.shell-welcome h2');
  if(brand)setText(brand,name);if(welcome)setText(welcome,name);
  setText(by('shell-chat-title'),name);
  for(const mark of document.querySelectorAll('.shell-mark')){
   const image=document.createElement('img');image.src='/monitor.png';image.alt='';image.width=32;image.height=32;
   image.decoding='async';mark.replaceChildren(image);
  }
 }
 function drawerOpen(){return app.classList.contains('sidebar-open');}
 function sidebar(open,focus=true){
  if(mobile()){
   const changed=drawerOpen()!==open;
   app.classList.toggle('sidebar-open',open);
   rail.inert=!open;content.inert=open;
   setAttribute(by('sidebar-open'),'aria-expanded',String(open));
   setAttribute(rail,'aria-hidden',String(!open));
   if(changed&&focus){if(open){sidebarRestore=document.activeElement;by('sidebar-close').focus({preventScroll:true});}
    else if(sidebarRestore?.isConnected)sidebarRestore.focus({preventScroll:true});}
  }else{
   app.classList.toggle('sidebar-collapsed',!open);rail.inert=!open;content.inert=false;
   setAttribute(rail,'aria-hidden',String(!open));
   setAttribute(by('sidebar-open'),'aria-expanded',String(open));
   try{localStorage.setItem('monitor-sidebar-collapsed',String(!open));}catch{}
  }
 }
 function closeMobileDrawer(){if(mobile()&&drawerOpen())sidebar(false);}
 const appVersion=(navigator.userAgent.match(/CodexCockpitAndroid\/([\w.-]+)/)||[])[1]||'0.1.5';
 let updatesStarted=false,updatesBusy=false,updatesTimer,updatesState=null,updatesReturn=null;
 const updatesButton=document.createElement('button');updatesButton.type='button';updatesButton.id='shell-settings';updatesButton.className='shell-icon shell-settings';
 updatesButton.title='Cài đặt';updatesButton.setAttribute('aria-label','Cài đặt');
 updatesButton.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.7 3.5h4.6l.5 2.2 1.5.9 2.2-.7 2.3 4-1.7 1.5v1.8l1.7 1.5-2.3 4-2.2-.7-1.5.9-.5 2.2H9.7l-.5-2.2-1.5-.9-2.2.7-2.3-4 1.7-1.5v-1.8L3.2 9.9l2.3-4 2.2.7 1.5-.9.5-2.2Z"/><circle cx="12" cy="12" r="3.25"/></svg>';
 document.querySelector('.sidebar-footer-head').append(updatesButton);
 const updatesDialog=document.createElement('dialog');updatesDialog.id='shell-settings-dialog';updatesDialog.className='shell-settings-dialog';updatesDialog.setAttribute('aria-labelledby','shell-settings-title');
 const updatesHead=document.createElement('div');updatesHead.className='settings-heading';
 const updatesTitle=document.createElement('h2');updatesTitle.id='shell-settings-title';updatesTitle.textContent='Cài đặt';
 const updatesClose=document.createElement('button');updatesClose.type='button';updatesClose.className='shell-icon';updatesClose.textContent='×';updatesClose.setAttribute('aria-label','Đóng cài đặt');
 updatesHead.append(updatesTitle,updatesClose);
 const updatesProduct=document.createElement('p');updatesProduct.className='settings-product';updatesProduct.textContent='Codex Cockpit';
 const updatesVersion=document.createElement('p');updatesVersion.className='settings-version';
 const updatesStatus=document.createElement('p');updatesStatus.className='settings-status';updatesStatus.setAttribute('role','status');
 const updatesActions=document.createElement('div');updatesActions.className='settings-update-actions';
 const updatesCheck=document.createElement('button');updatesCheck.type='button';updatesCheck.className='settings-check';updatesCheck.textContent='Kiểm tra cập nhật';
 const updatesDownload=document.createElement('a');updatesDownload.className='settings-download';updatesDownload.target='_blank';updatesDownload.rel='noopener noreferrer';updatesDownload.hidden=true;
 updatesActions.append(updatesCheck,updatesDownload);
 const updatesNote=document.createElement('p');updatesNote.className='settings-note';updatesNote.textContent='Khi có bản mới, tải bộ cài rồi cập nhật thủ công.';
 updatesDialog.append(updatesHead,updatesProduct,updatesVersion,updatesStatus,updatesActions,updatesNote);document.body.append(updatesDialog);
 const androidPlatform=/Android/i.test(navigator.userAgent);
 const desktopSection=document.createElement('section');desktopSection.className='settings-pet';desktopSection.hidden=androidPlatform;
 const desktopTitle=document.createElement('h3');desktopTitle.textContent='Ứng dụng';
 const startupLabel=document.createElement('label');startupLabel.className='settings-pet-toggle';
 const startupText=document.createElement('span');startupText.textContent='Khởi động cùng Windows';
 const startupToggle=document.createElement('input');startupToggle.type='checkbox';startupToggle.id='settings-startup';startupLabel.append(startupText,startupToggle);
 const startupStatus=document.createElement('p');startupStatus.className='settings-note';startupStatus.setAttribute('role','status');
 desktopSection.append(desktopTitle,startupLabel,startupStatus);updatesDialog.append(desktopSection);
 let desktopBusy=false,desktopSupported=true;
 async function loadDesktop(patch){
  if(androidPlatform||desktopBusy)return;desktopBusy=true;startupToggle.disabled=true;
  try{const state=await window.monitorControl.desktopSettings(patch);startupToggle.checked=!!state.enabled;desktopSupported=state.supported!==false;setText(startupStatus,state.error||'Đóng cửa sổ để ẩn xuống tray. Chọn Thoát trong menu tray để dừng ứng dụng.');}
  catch(error){setText(startupStatus,error.message||'Chưa đọc được cài đặt ứng dụng.');}
  finally{desktopBusy=false;startupToggle.disabled=!desktopSupported;}
 }
 startupToggle.onchange=()=>loadDesktop({startup:startupToggle.checked});
 const petSection=document.createElement('section');petSection.className='settings-pet';petSection.hidden=androidPlatform;
 const petTitle=document.createElement('h3');petTitle.textContent='Pet trên máy tính';
 const petEnableLabel=document.createElement('label');petEnableLabel.className='settings-pet-toggle';
 const petEnableText=document.createElement('span');petEnableText.textContent='Hiện pet';
 const petEnable=document.createElement('input');petEnable.type='checkbox';petEnable.id='settings-pet-enabled';petEnableLabel.append(petEnableText,petEnable);
 const petChoiceLabel=document.createElement('div');petChoiceLabel.className='settings-pet-choices';
 const petChoiceTitle=document.createElement('p');petChoiceTitle.id='settings-pet-characters-title';petChoiceTitle.textContent='Chọn hình pet';
 const petChoice=document.createElement('div');petChoice.id='settings-pet-character';petChoice.className='settings-pet-grid';petChoice.setAttribute('role','group');petChoice.setAttribute('aria-labelledby',petChoiceTitle.id);petChoiceLabel.append(petChoiceTitle,petChoice);
 const petCards=new Map();let pendingPetCharacter='';
 const petMotionLabel=document.createElement('label');petMotionLabel.textContent='Chuyển động';
 const petMotion=document.createElement('select');petMotion.id='settings-pet-motion';
 for(const [value,label] of [['system','Theo hệ thống'],['on','Giảm chuyển động'],['off','Đầy đủ']]){const option=document.createElement('option');option.value=value;option.textContent=label;petMotion.append(option);}petMotionLabel.append(petMotion);
 const petStatus=document.createElement('p');petStatus.className='settings-note';petStatus.setAttribute('role','status');
 const petSizeLabel=document.createElement('label');petSizeLabel.textContent='Kích thước';
 const petSize=document.createElement('select');petSize.id='settings-pet-size';
 for(const [value,label] of [[128,'Nhỏ'],[160,'Vừa'],[192,'Lớn']]){const option=document.createElement('option');option.value=String(value);option.textContent=label;petSize.append(option);}petSizeLabel.append(petSize);
 const petShow=document.createElement('button');petShow.type='button';petShow.className='settings-check';petShow.textContent='Hiện lại pet';
 petSection.append(petTitle,petEnableLabel,petChoiceLabel,petSizeLabel,petMotionLabel,petShow,petStatus);updatesDialog.append(petSection);
 let petBusy=false,petState=null;
 function renderPet(){
  petEnable.disabled=petMotion.disabled=petSize.disabled=petShow.disabled=petBusy||petState?.available===false;
  setAttribute(petChoice,'aria-busy',String(petBusy));
  for(const [id,card]of petCards){card.disabled=petBusy||petState?.available===false;setAttribute(card,'aria-pressed',String(id===petState?.character));card.classList.toggle('is-pending',petBusy&&id===pendingPetCharacter);}
  petShow.hidden=!petState?.enabled;
  if(petState){petEnable.checked=!!petState.enabled;petMotion.value=petState.reduced_motion||'system';petSize.value=String(petState.logical_size||160);}
  setText(petStatus,petBusy?'Đang cập nhật…':petState?.error||(!petState?'':petState.enabled?'Kéo pet để di chuyển; bấm phải để đổi nhanh hoặc ẩn.':'Bật để pet hiển thị trạng thái công việc.'));
 }
 async function loadPet(patch){
  if(androidPlatform||petBusy)return;pendingPetCharacter=patch?.character||'';petBusy=true;renderPet();
  try{
   petState=await window.monitorControl.petSettings(patch);
   const choices=petState.characters||[];
   if(JSON.stringify(choices)!==petChoice.dataset.choices){
    const ids=new Set();for(const item of choices){if(typeof item.id!=='string')continue;ids.add(item.id);let card=petCards.get(item.id);if(!card){card=document.createElement('button');card.type='button';card.className='settings-pet-card';card.dataset.character=item.id;card.onclick=()=>{if(item.id!==petState?.character)loadPet({character:item.id});};petCards.set(item.id,card);petChoice.append(card);}card.setAttribute('aria-label',item.name||'Pet');card.title=item.name||'Pet';
     let thumbnail='';try{const url=new URL(item.thumbnail_url,location.origin);if(url.origin===location.origin&&url.pathname==='/api/control/pet/preview'&&url.searchParams.get('id')===item.id&&[...url.searchParams.keys()].length===1&&!url.hash)thumbnail=url.pathname+url.search;}catch{}
     if(card.dataset.thumbnail!==thumbnail){card.replaceChildren();card.classList.remove('image-error');card.dataset.thumbnail=thumbnail;if(thumbnail){const image=document.createElement('img');image.alt='';image.width=image.height=160;image.loading='lazy';image.decoding='async';image.src=thumbnail;image.onerror=()=>{card.classList.add('image-error');card.title=(item.name||'Pet')+' · Chưa tải được ảnh';};card.append(image);}else card.classList.add('image-error');}
    }for(const[id,card]of petCards)if(!ids.has(id)){card.remove();petCards.delete(id);}petChoice.dataset.choices=JSON.stringify(choices);
   }
  }catch(error){petState={...(petState||{}),error:error.message||'Chưa kết nối được pet.'};}
  finally{petBusy=false;pendingPetCharacter='';renderPet();}
 }
 petChoice.onkeydown=event=>{const cards=[...petCards.values()],index=cards.indexOf(document.activeElement);if(index<0||petBusy)return;const columns=getComputedStyle(petChoice).gridTemplateColumns.split(' ').filter(Boolean).length||4;let next=index;if(event.key==='ArrowRight')next++;else if(event.key==='ArrowLeft')next--;else if(event.key==='ArrowDown')next+=columns;else if(event.key==='ArrowUp')next-=columns;else if(event.key==='Home')next=0;else if(event.key==='End')next=cards.length-1;else return;event.preventDefault();cards[Math.max(0,Math.min(cards.length-1,next))]?.focus();};
 petEnable.onchange=()=>loadPet({enabled:petEnable.checked});petMotion.onchange=()=>loadPet({reduced_motion:petMotion.value});petSize.onchange=()=>loadPet({logical_size:Number(petSize.value)});petShow.onclick=()=>loadPet({show:true});
 function safeReleaseLink(value){try{const url=new URL(value);return url.protocol==='https:'&&url.hostname==='github.com'&&!url.username&&!url.password&&url.pathname.startsWith('/riseongamestudio/codex-cockpit/releases/')?url.href:'';}catch{return '';}}
 function renderUpdates(){
  const state=updatesState||{},current=androidPlatform?appVersion:state.current||appVersion;
  setText(updatesVersion,'Phiên bản '+current+(androidPlatform?' · Android':' · Windows'));
  updatesCheck.disabled=updatesBusy||!!state.checking;
  setText(updatesStatus,updatesBusy||state.checking?'Đang kiểm tra…':state.error?'Chưa kiểm tra được. '+state.error:state.available?'Có phiên bản '+state.latest+'.':state.latest?'Bạn đang dùng phiên bản mới nhất.':'Kiểm tra bản phát hành mới cho ứng dụng.');
  updatesButton.classList.toggle('has-update',!!state.available);setAttribute(updatesButton,'aria-label',state.available?'Cài đặt · Có bản cập nhật':'Cài đặt');
  const link=state.available?safeReleaseLink(androidPlatform?state.android_url:state.windows_url):'';
  if(link)updatesDownload.href=link;else updatesDownload.removeAttribute('href');
  setHidden(updatesDownload,!link);setText(updatesDownload,androidPlatform?'Tải APK Android':'Tải bản Windows');
 }
 async function checkUpdates(force=false,started=Date.now()){
  if(updatesBusy)return;clearTimeout(updatesTimer);updatesBusy=true;renderUpdates();
  const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),Math.min(4500,Math.max(50,8000-(Date.now()-started))));
  try{
   const response=await fetch('/api/control/updates'+(force?'?force=1':''),{credentials:'same-origin',cache:'no-store',signal:abort.signal});
   if(!response.ok){if(response.status===401)updatesStarted=false;throw new Error(response.status===401?'Cần kết nối thiết bị trước.':'Máy chủ chưa trả lời.');}
   updatesState=await response.json();
  }catch(error){updatesState={...(updatesState||{}),checking:false,error:error.name==='AbortError'?'Máy chủ phản hồi quá lâu.':error.message};}
  finally{clearTimeout(timeout);updatesBusy=false;renderUpdates();}
  if(updatesState?.checking&&Date.now()-started<6000&&!document.hidden)updatesTimer=setTimeout(()=>checkUpdates(false,started),2000);
  else if(updatesState?.checking){updatesState={...updatesState,checking:false,error:'Đang kiểm tra ở nền. Bạn có thể kiểm tra lại sau.'};renderUpdates();}
 }
 function initialUpdates(){if(!updatesStarted){updatesStarted=true;checkUpdates();}}
 updatesButton.onclick=()=>{updatesReturn=document.activeElement;closeMobileDrawer();renderUpdates();if(updatesDialog.showModal)updatesDialog.showModal();else updatesDialog.setAttribute('open','');updatesClose.focus({preventScroll:true});initialUpdates();loadPet();loadDesktop();};
 function closeSettings(){if(updatesDialog.close)updatesDialog.close();else updatesDialog.removeAttribute('open');if(updatesReturn?.isConnected&&!updatesReturn.closest('[inert]'))updatesReturn.focus({preventScroll:true});else by('sidebar-open').focus({preventScroll:true});}
 updatesClose.onclick=closeSettings;updatesDialog.addEventListener('click',event=>{if(event.target===updatesDialog)closeSettings();});
 updatesDialog.addEventListener('cancel',event=>{event.preventDefault();closeSettings();});
 updatesCheck.onclick=()=>checkUpdates(true);
 function searchBox(open,focus=true){
  if(activePage==='overview'){if(open&&focus){closeMobileDrawer();overviewOptions.open();by('search').focus({preventScroll:true});}return;}
  setHidden(searchRegion,!open);setAttribute(by('shell-search'),'aria-expanded',String(open));
  if(open&&focus){if(mobile())sidebar(true);by('search').focus({preventScroll:true});}
 }
 function stateOf(session){return pendingIds.has(session.id)?'waiting':session.status;}
 function choose(id){
  if(!/^(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|unknown)$/.test(id))return;
  const alreadySelected=selection===id&&(activePage==='tasks'||overviewIsSplit());
  if(!overviewIsSplit()){if(activePage==='overview')applyPage('tasks');else setPage('tasks');}if(!alreadySelected)openTask(id);
  closeMobileDrawer();
 }
 function rebuildKnown(){
  pendingIds=new Set((control.pending||[]).map(request=>request.thread_id));
  const map=new Map((data?.sessions||[]).filter(s=>!s.system_probe&&!(s.request_only&&s.id==='unknown')&&(!s.desktop||settings.source==='all')).map(s=>[s.id,s]));
  for(const thread of control.threads||[]){
   if(!pendingIds.has(thread.id)&&data?.sessions?.some(session=>session.id===thread.id&&session.system_probe))continue;
   const previous=map.get(thread.id);
   if(!firstSeen.has(thread.id))firstSeen.set(thread.id,thread.created_at||data?.now||Date.now()/1000);
   // The rail projects metadata only; it does not duplicate controller messages.
   map.set(thread.id,{...(previous||{}),id:thread.id,cwd:thread.cwd,title:thread.title||previous?.title,
    status:thread.status,model:thread.model||previous?.model,controlled:true,local:true,request_only:false,
    last_activity:previous?.last_activity||thread.last_activity||firstSeen.get(thread.id)});
  }
  known=[...map.values()].filter(s=>s.title&&!/^Đang đọc nội dung/.test(s.title));
  known.sort((a,b)=>(pendingIds.has(b.id)?1:0)-(pendingIds.has(a.id)?1:0)||
   compareSessions(a,b,settings.sort,data?.now||Date.now()/1000));
 }
 function filteredSessions(){
  const search=settings.search.trim().toLocaleLowerCase('vi'),now=data?.now||Date.now()/1000;
  return known.filter(session=>{
   if(window.chatFilters&&!window.chatFilters.matches(session))return false;
   if(search&&![session.title,session.cwd,session.id,session.model].join(' ').toLocaleLowerCase('vi').includes(search))return false;
   const state=stateOf(session),recent=['done','stopped'].includes(state)&&now-session.last_activity<=1800;
   return pendingIds.has(session.id)||settings.status==='all'||
    settings.status==='active'&&(['running','idle','loading'].includes(state)||recent)||
    settings.status==='running'&&state==='running'||settings.status==='idle'&&state==='idle'||settings.status==='recent'&&recent;
  });
 }
 function sectionOf(session){if(session.request_only)return 'Chỉ có log API';if(pendingIds.has(session.id))return 'Cần bạn trả lời';
  if(settings.group==='project')return session.project||session.cwd?.replace(/\\/g,'/').split('/').at(-1)||'Không rõ dự án';
  if(settings.group==='model')return session.model||'Không rõ model';
  if(settings.group==='status')return labels[stateOf(session)]||stateOf(session);
  if(settings.group==='account')return session.current_account||'Chưa có tài khoản';
  return (data?.now||Date.now()/1000)-(session.last_activity||0)<86400?'Gần đây':'Trước đó';}
 function update(next){
  data=next;rebuildKnown();window.chatFilters?.update({accounts:next.accounts||[],sessions:known});renderList();renderOverview();
  const health=next.pool_health||{},percent=value=>value==null?'—':numberFormat.format(value)+'%';
  setText(by('mobile-weekly'),percent(health.weekly_remaining));setText(by('mobile-hourly'),percent(health.hourly_remaining));
  setText(by('mobile-auth'),String(health.auth_errors??'—'));
  const authError=health.auth_errors>0;
  if(by('mobile-auth').classList.contains('error')!==authError)by('mobile-auth').classList.toggle('error',authError);
  renderHeader();mount();
 }
 function renderList(){
  const list=by('collection'),wanted=new Set(),children=[],groups=new Map();
  for(const session of filteredSessions()){const name=sectionOf(session);if(!groups.has(name))groups.set(name,[]);groups.get(name).push(session);}
  for(const [section,sessions]of groups){
   let heading=headings.get(section);
   if(!heading){heading=document.createElement('div');heading.className='chat-list-heading';heading.textContent=section;headings.set(section,heading);}
   children.push(heading);
   for(const session of sessions){
    let row=rows.get(session.id);
    if(!row){
     row=document.createElement('button');row.type='button';row.dataset.session=session.id;
     const dot=document.createElement('i'),title=document.createElement('span'),meta=document.createElement('span');
     title.className='chat-list-title';meta.className='chat-list-meta';dot.setAttribute('aria-hidden','true');
     row.append(dot,title,meta);row.onclick=()=>choose(session.id);rows.set(session.id,row);
    }
    wanted.add(session.id);
    const state=stateOf(session),title=displayTitle(session.title),selected=session.id===selection;
    setClass(row,'chat-list-row '+state+(selected?' active':''));setAttribute(row,'aria-current',String(selected));
    setAttribute(row,'title',title+(session.cwd?'\n'+session.cwd:''));setText(row.children[1],title);
    setText(row.lastChild,state==='waiting'?'Cần trả lời':state==='running'?'Đang chạy':'');
    setClass(row.firstChild,'dot '+(state==='waiting'?'stopped':state));children.push(row);
   }
  }
  if(!children.length){
   if(!emptyNode){emptyNode=document.createElement('p');emptyNode.className='empty';}
   setText(emptyNode,settings.search?'Không tìm thấy hội thoại.':data?.loading_sessions?'Đang đọc danh sách hội thoại…':'Chưa có hội thoại.');children.push(emptyNode);
  }
  // Unchanged polls do not read geometry, assign attributes or detach nodes.
  const current=[...list.children],same=current.length===children.length&&current.every((node,index)=>node===children[index]);
  if(!same){const top=list.scrollTop;children.forEach((child,index)=>place(list,child,index));const keep=new Set(children);
   for(const child of current)if(!keep.has(child)&&!wheelProtected(child))child.remove();
   if(Math.abs(list.scrollTop-top)>.5)list.scrollTop=top;
  }
  for(const [id,row]of rows)if(!wanted.has(id)&&!row.isConnected)rows.delete(id);
  setHidden(by('session-count'),true);
 }
 function renderHeader(){
  const session=known.find(s=>s.id===selection);
  const title=activePage==='overview'?'Tất cả phiên':activePage==='accounts'?'Tài khoản':activePage==='stats'?'Thống kê':session?displayTitle(session.title):'Codex Cockpit';
  setText(by('shell-chat-title'),title);
  setText(by('shell-chat-model'),activePage==='tasks'&&session?(session.model||''):'');
  setAttribute(by('shell-chat-title'),'title',session?.title?displayTitle(session.title):title);
 }
 function decorateComposer(){
  const session=known.find(item=>item.id===selection);
  for(const form of document.querySelectorAll('#controlled-detail .control-composer,#readonly-detail .control-composer')){
   let context=form.querySelector('.shell-composer-context');
   if(!context){context=document.createElement('div');context.className='shell-composer-context';context.setAttribute('aria-label','Ngữ cảnh hội thoại');
    const folder=document.createElement('span'),model=document.createElement('span');folder.className='composer-folder';model.className='composer-model';
    context.append(folder,model);form.append(context);}
   const path=session?.cwd||'',folder=path.replace(/\\/g,'/').replace(/\/$/,'').split('/').at(-1)||'';
   setText(context.firstChild,folder);setAttribute(context.firstChild,'title',path);setHidden(context.firstChild,!folder);
   setText(context.lastChild,session?.model||'');setHidden(context.lastChild,!session?.model);
   setHidden(context,!folder&&!session?.model);
  }
 }
 function select(id){if(selection!==id){selection=id;try{localStorage.setItem('monitor-selected-chat',id);}catch{}}
  mount();renderList();renderHeader();}
 const readReceipts=new Set();
 function acknowledgeRead(id,revision,status){
  if(document.hidden||activePage!=='tasks'&&!overviewIsSplit()||id!==selection||!revision||!window.monitorControl?.markRead)return;
  const key=id+':'+revision+':'+status;if(readReceipts.has(key))return;readReceipts.add(key);
  if(readReceipts.size>300)readReceipts.delete(readReceipts.values().next().value);
  window.monitorControl.markRead(id,String(revision)).catch(()=>readReceipts.delete(key));
 }
 function acknowledgeControlled(){const thread=control.threads?.find(item=>item.id===selection),pending=control.pending?.find(item=>item.thread_id===selection&&item.state==='pending');if(thread)acknowledgeRead(thread.id,pending?.key||thread.messages?.at(-1)?.id,thread.status);}
 function detailRendered(session){mount();if(session)acknowledgeRead(session.id,String(session.entries_seen??''),session.status);}
 function mount(){
  if(activePage!=='tasks'&&!overviewIsSplit())return;
  const owned=!!window.monitorControl?.owns(selection),show=!!selection;
  setHidden(by('shell-welcome'),show);setHidden(by('detail'),!show||owned);
  setHidden(by('controlled-detail'),!show||!owned);setHidden(by('readonly-detail'),!show||owned);
  const host=owned?by('controlled-detail'):by('readonly-detail'),key=selection+':'+owned;
  if(show&&mounted!==key&&window.monitorControl){mounted=key;window.monitorControl.embed(host,selection);}
  decorateComposer();
 }
 const overviewButton=document.createElement('button');overviewButton.type='button';overviewButton.id='page-overview';overviewButton.className='nav-item';
 overviewButton.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg><span>Tất cả phiên</span>';
 document.querySelector('.sidebar-nav').prepend(overviewButton);
 const overview=document.createElement('section');overview.id='overview-workspace';overview.className='overview-workspace';overview.hidden=true;overview.setAttribute('aria-label','Tất cả phiên');
 const overviewHeading=document.createElement('div');overviewHeading.className='overview-heading';
 const overviewTitle=document.createElement('h2');overviewTitle.textContent='Tất cả phiên';
 const overviewCount=document.createElement('span');overviewCount.className='overview-count';overviewCount.setAttribute('role','status');overviewHeading.append(overviewTitle,overviewCount);
 const overviewCards=document.createElement('div');overviewCards.className='overview-collection';overviewCards.id='overview-collection';
 const overviewMore=document.createElement('button');overviewMore.type='button';overviewMore.className='overview-more';overviewMore.textContent='Xem thêm phiên';
 const overviewToolbar=document.createElement('div');overviewToolbar.className='overview-toolbar';overviewToolbar.setAttribute('aria-label','Tùy chọn hiển thị phiên');
 const overviewBody=document.createElement('div');overviewBody.className='overview-content';
 const overviewList=document.createElement('div');overviewList.className='overview-list';overviewList.append(overviewCards,overviewMore);overviewBody.append(overviewList);
 overview.append(overviewHeading,overviewToolbar,overviewBody);by('workspace').after(overview);
 const originalToolbar=document.querySelector('.toolbar'),searchLabel=by('search').closest('label');
 const overviewLabels=['status','group','sort','view','density','window','source'].map(id=>by(id).closest('label'));
 const displayPanel=by('display-panel');
 const overviewOptions=window.createViewOptions({host:overviewToolbar,title:'Tùy chọn hiển thị',view:by('view').closest('label'),sort:by('sort').closest('label'),density:by('density').closest('label'),filters:[]});
 let identityPanelOpen=false;
 let savedToolbar={};try{savedToolbar=JSON.parse(localStorage.getItem('codex-monitor-toolbar')||'{}');}catch{}
 if(!savedToolbar||typeof savedToolbar!=='object'||Array.isArray(savedToolbar))savedToolbar={};
 let overviewView=savedToolbar.view||'wall',overviewDensity=savedToolbar.density||'medium';
 try{overviewView=localStorage.getItem('monitor-overview-view')||overviewView;overviewDensity=localStorage.getItem('monitor-overview-density')||overviewDensity;}catch{}
 if(!['wall','rows','split'].includes(overviewView))overviewView='wall';
 if(!['compact','medium','full'].includes(overviewDensity))overviewDensity='medium';
 function overviewIsSplit(){return activePage==='overview'&&settings.view==='split';}
 function layoutOverview(){
  const shown=activePage==='overview',workspace=by('workspace'),split=overviewIsSplit();
  if(shown){
   if(searchLabel.parentElement!==overviewOptions.filterBody){
    overviewOptions.filterBody.prepend(searchLabel,...['status','group','window','source'].map(id=>by(id).closest('label')));
    overviewOptions.root.prepend(by('view').closest('label'),by('sort').closest('label'));
    const identity=document.getElementById('chat-identity-filters');identityPanelOpen=!!identity?.open;
   }
   const density=by('density').closest('label'),densityHost=mobile()?overviewOptions.displayBody:overviewOptions.root;
   if(density.parentElement!==densityHost){if(mobile())densityHost.append(density);else densityHost.insertBefore(density,overviewOptions.button);}
   setAttribute(by('search'),'placeholder','Tìm phiên, dự án, tài khoản…');
  }else if(searchLabel.parentElement===overviewOptions.filterBody){
   overviewOptions.close();
   originalToolbar.prepend(searchLabel);displayPanel.prepend(...overviewLabels);
  }
  window.chatFilters?.mount(shown?overviewOptions.filterBody:displayPanel);
  const identity=document.getElementById('chat-identity-filters');
  if(identity&&identity.open!==(shown||identityPanelOpen))identity.open=shown||identityPanelOpen;
  const filters=window.chatFilters?.getState()||{},extra=['status','group','window','source'].filter(key=>settings[key]!==({status:'all',group:'none',window:'2d',source:'cli'})[key]).length;
  overviewOptions.setFilterCount(Object.values(filters).filter(Boolean).length+extra);
  setClass(overviewBody,'overview-content '+(settings.view==='wall'?'wall':'rows')+(split?' split':''));
  setAttribute(overview,'data-view',settings.view);setAttribute(overview,'data-density',settings.density);
  if(split){if(workspace.parentElement!==overviewBody)overviewBody.append(workspace);setHidden(workspace,false);}
  else if(workspace.parentElement===overviewBody){overview.before(workspace);setHidden(workspace,activePage!=='tasks');}
 }
 function renderOverview(){
  if(activePage!=='overview'||!data)return;
  layoutOverview();
  renderCollection({...data,accounts:data.accounts||[],sessions:known},overviewCards);
  const count=filterSessions(known,settings,data.now).length,shown=settings.view==='wall'?Math.min(settings.wallLimit||60,count):count;
  setText(overviewCount,shown<count?shown+' / '+count+' phiên':count+' phiên');setHidden(overviewMore,shown>=count);
  if(overviewIsSplit())mount();
 }
 overviewMore.onclick=()=>{settings.wallLimit=(settings.wallLimit||60)+60;renderOverview();if(settings.density==='full')refresh();};
 if(window.IntersectionObserver){const observer=new IntersectionObserver(entries=>{if(activePage==='overview'&&!overviewMore.hidden&&entries.some(entry=>entry.isIntersecting))overviewMore.click();},{root:overview,rootMargin:'900px 0px'});observer.observe(overviewMore);}
 overviewButton.onclick=()=>{if(activePage==='overview')refresh();else setPage('overview');};
 const originalOpenTask=openTask;
 openTask=function(id,trigger){if(activePage==='overview'&&!overviewIsSplit()){choose(id);return;}return originalOpenTask(id,trigger);};
 const originalApplyPage=applyPage;
 applyPage=function(name){
  if(activePage==='overview'){overviewView=settings.view;overviewDensity=settings.density;}
  settings.view=name==='overview'?overviewView:'split';settings.density=name==='overview'?overviewDensity:'compact';
  by('view').value=settings.view;by('density').value=settings.density;applyView();
  originalApplyPage(name);setHidden(overview,name!=='overview');overviewButton.classList.toggle('active',name==='overview');
  if(name==='overview'){overviewButton.setAttribute('aria-current','page');renderOverview();epoch++;queueMicrotask(()=>refresh());}else overviewButton.removeAttribute('aria-current');
  app.classList.toggle('overview-page',name==='overview');setHidden(document.querySelector('.toolbar'),false);layoutOverview();
  setHidden(by('shell-chat-model'),name!=='tasks');setHidden(document.querySelector('.shell-footer'),name!=='tasks');
  if(name==='tasks')mount();renderHeader();closeMobileDrawer();};
 const newChat=()=>{closeMobileDrawer();window.monitorControl?.newChat();};
 by('shell-new').onclick=by('shell-new-mobile').onclick=by('shell-welcome-new').onclick=newChat;
 by('sidebar-open').onclick=()=>sidebar(mobile()?!drawerOpen():true);
 by('sidebar-close').onclick=()=>sidebar(false);by('sidebar-scrim').onclick=()=>sidebar(false);
 by('shell-search').onclick=()=>searchBox(searchRegion.hidden||document.activeElement!==by('search'));
 const filterAnchor=by('shell-filter').parentElement;filterAnchor.classList.add('display-control');filterAnchor.append(by('display-panel'));
 setAttribute(by('shell-filter'),'aria-controls','display-panel');setAttribute(by('shell-filter'),'aria-expanded','false');
 by('shell-filter').onclick=()=>{
  if(activePage==='overview'){closeMobileDrawer();overviewOptions.open();return;}
  const panel=by('display-panel'),open=panel.hidden;
  if(open){const bounds=filterAnchor.getBoundingClientRect();panel.style.maxHeight=Math.max(120,window.innerHeight-bounds.bottom-16)+'px';}
  toggleDisplay(open);
 };
 for(const key of ['view','density'])by(key).addEventListener('change',()=>{if(activePage==='overview'){
  overviewView=settings.view;overviewDensity=settings.density;
  try{localStorage.setItem('monitor-overview-view',overviewView);localStorage.setItem('monitor-overview-density',overviewDensity);}catch{}
  layoutOverview();renderOverview();
 }});
 by('shell-phone').onclick=()=>window.monitorControl?.pairPhone();
 by('shell-chat-info').onclick=()=>by('workspace').classList.toggle('show-chat-info');
 setAttribute(by('sidebar-open'),'aria-controls','app-sidebar');
 searchRegion.id='sidebar-search-region';setAttribute(by('shell-search'),'aria-controls',searchRegion.id);
 document.addEventListener('keydown',event=>{
  if(updatesDialog.open||document.querySelector('.view-options-panel[open]'))return;
  const editing=!!event.target.closest?.('input,textarea,select,[contenteditable]');
  if((event.key==='/'&&!event.ctrlKey&&!event.altKey&&!event.metaKey&&!editing)||
     event.key.toLowerCase()==='k'&&(event.ctrlKey||event.metaKey)){
   event.preventDefault();searchBox(true);return;
  }
  if(event.key==='Escape'&&!searchRegion.hidden&&by('display-panel').hidden&&!by('search').value){
   searchBox(false,false);by('shell-search').focus({preventScroll:true});event.preventDefault();event.stopPropagation();
  }
  if(event.key==='Escape'&&activePage==='overview'&&document.activeElement===by('search')&&!by('search').value){
   by('shell-search').focus({preventScroll:true});event.preventDefault();event.stopPropagation();
  }
 },true);
 document.addEventListener('keydown',event=>{
  if(updatesDialog.open||document.querySelector('.view-options-panel[open]'))return;
  if(!mobile()||!drawerOpen())return;
  if(event.key==='Escape'){sidebar(false);event.preventDefault();event.stopPropagation();return;}
  if(event.key==='Tab'){
   const nodes=[...rail.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),a[href]')]
    .filter(node=>!node.closest('[hidden]')&&getComputedStyle(node).display!=='none');
   const first=nodes[0],last=nodes.at(-1);
   if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}
   else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}
  }
 });
 window.addEventListener('monitor-control-state',event=>{control=event.detail;rebuildKnown();window.chatFilters?.update({accounts:data?.accounts||[],sessions:known});renderList();mount();renderOverview();renderHeader();queueMicrotask(()=>{if(document){decorateComposer();acknowledgeControlled();}});initialUpdates();});
 window.addEventListener('chat-filters-change',()=>{renderList();renderOverview();});
 window.addEventListener('monitor-control-select',event=>choose(event.detail.thread_id));
 function viewport(){
  if(!document||!document.documentElement)return;
  const height=Math.round(window.visualViewport?.height||window.innerHeight);
  if(height!==viewportHeight){viewportHeight=height;document.documentElement.style.setProperty('--app-height',height+'px');}
  const editing=!!document.activeElement?.closest('textarea,input:not([type=checkbox]):not([type=radio])');
  if(!editing)fullViewportHeight=Math.max(fullViewportHeight,window.innerHeight,height);
  const keyboard=mobile()&&editing&&height<fullViewportHeight*.8;
  if(document.documentElement.classList.contains('keyboard-open')!==keyboard)document.documentElement.classList.toggle('keyboard-open',keyboard);
  if(keyboard){const target=document.activeElement;if(target?.closest('.control-request,.control-login,.control-create'))requestAnimationFrame(()=>{if(document.activeElement===target&&target.isConnected)target.scrollIntoView?.({block:'center',behavior:'auto'});});}
 }
 function breakpoint(){app.classList.remove('sidebar-open');content.inert=false;
  if(mobile())sidebar(false,false);else{let collapsed=false;try{collapsed=localStorage.getItem('monitor-sidebar-collapsed')==='true';}catch{}sidebar(!collapsed,false);}viewport();}
 window.visualViewport?.addEventListener('resize',viewport);window.addEventListener('resize',viewport);
 document.addEventListener('focusin',viewport);document.addEventListener('focusout',()=>queueMicrotask(viewport));
 mobileQuery.addEventListener?.('change',breakpoint);
 settings.view='split';settings.density='compact';if(!Object.hasOwn(savedToolbar,'status'))settings.status='all';
 for(const key of ['view','group','status','density'])by(key).value=settings[key];
 window.chatShell={update,select,detailRendered,choose,selectedContext:()=>{const session=activePage==='tasks'?known.find(s=>s.id===selection):null;return session?.cwd?{cwd:session.cwd,project:session.project||''}:null;}};
 initializeBrand();
 searchBox(!!settings.search,false);
 if(window.monitorControl)control=window.monitorControl.getState();rebuildKnown();breakpoint();
 window.removeEventListener('hashchange',readHash);
 readHash=function(){const params=new URLSearchParams(location.hash.slice(1));if(params.get('settings')==='pet'){updatesButton.click();petSection.scrollIntoView?.({block:'start'});return;}const id=params.get('s')||params.get('control');if(id)choose(id);};
 window.addEventListener('hashchange',readHash);
 startMonitor();if(!selection)applyPage('overview');else mount();
})();

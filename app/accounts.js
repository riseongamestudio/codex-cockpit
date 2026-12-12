/* Account presentation preferences are independent of conversation settings. */
(() => {
 'use strict';
 const host=document.getElementById('accounts-table'),workspace=document.getElementById('accounts-workspace');
 if(!host||!workspace)return;
 // Per-quota tooltips already explain availability. A permanent paragraph is
 // redundant and can be clipped when the responsive cards grow.
 workspace.querySelector('.accounts-caption')?.remove();
 const storageKey='codex-monitor-accounts',emptyFilters={account:'',workspace:'',plan:'',auth:'',quota:''},defaults={view:window.matchMedia?.('(max-width:760px)').matches?'list':'table',density:'normal',sort:'name',direction:'asc'};
 let preferences={...defaults,filters:{...emptyFilters}},lastData=null,lastQuery='';
 try{const saved=JSON.parse(localStorage.getItem(storageKey)||'{}');for(const [key,allowed]of Object.entries({view:['table','list','cards'],density:['compact','normal','relaxed'],sort:['name','hourly','weekly','auth'],direction:['asc','desc']}))if(allowed.includes(saved?.[key]))preferences[key]=saved[key];for(const key of ['account','workspace','plan'])if(typeof saved?.filters?.[key]==='string'&&saved.filters[key].length<=1024)preferences.filters[key]=saved.filters[key];for(const[key,allowed]of Object.entries({auth:['','ok','error','unknown'],quota:['','available','hourly-empty','weekly-empty','unknown','stale']}))if(allowed.includes(saved?.filters?.[key]))preferences.filters[key]=saved.filters[key];}catch{}
 const rows=new Map(),cards=new Map(),collator=new Intl.Collator('vi',{numeric:true,sensitivity:'base'});
 const make=(tag,text,className)=>{const element=document.createElement(tag);if(text!==undefined)element.textContent=text;if(className)element.className=className;return element;};
 const text=(element,value)=>{if(element.textContent!==value)element.textContent=value;};
 const attr=(element,key,value)=>{if(element.getAttribute(key)!==value)element.setAttribute(key,value);};
 const hidden=(element,value)=>{if(element.hidden!==value)element.hidden=value;};
 const number=value=>Number.isFinite(value)?value.toLocaleString('vi-VN',{maximumFractionDigits:1}):'—';
 const quota=value=>Number.isFinite(value)&&value>=0&&value<=100?value:null;
 const time=value=>Number.isFinite(value)&&value>0?new Date(value*1000).toLocaleString('vi-VN'):'chưa rõ';
 const toolbar=make('div',undefined,'accounts-controls'),viewGroup=make('div',undefined,'accounts-view-options');
 viewGroup.setAttribute('role','group');viewGroup.setAttribute('aria-label','Bố cục tài khoản');
 const viewButtons=new Map();
 for(const [value,label]of [['table','Bảng'],['list','Danh sách'],['cards','Thẻ']]){const button=make('button',label);button.type='button';button.dataset.accountView=value;button.onclick=()=>change('view',value);viewGroup.append(button);viewButtons.set(value,button);}
 const selectControl=(label,options,key)=>{const wrapper=make('label',undefined,'accounts-option'),caption=make('span',label),select=make('select');select.setAttribute('aria-label',label);select.id='accounts-'+key;for(const [value,name]of options){const option=make('option',name);option.value=value;select.append(option);}select.value=preferences[key];select.onchange=()=>change(key,select.value);wrapper.append(caption,select);return{wrapper,select};};
 const sort=selectControl('Sắp xếp',[['name','Tên tài khoản'],['hourly','5h còn'],['weekly','Tuần còn'],['auth','Đăng nhập']],'sort');
 const density=selectControl('Mật độ',[['compact','Gọn'],['normal','Vừa'],['relaxed','Thoáng']],'density');
 const direction=make('button',undefined,'accounts-direction');direction.type='button';direction.onclick=()=>change('direction',preferences.direction==='asc'?'desc':'asc');
 toolbar.append(viewGroup,sort.wrapper,direction,density.wrapper);workspace.insertBefore(toolbar,host);
 const filters=make('details',undefined,'accounts-filters'),filterSummary=make('summary'),filterTitle=make('span','Bộ lọc'),filterCount=make('span',undefined,'accounts-filter-count'),resultCount=make('span',undefined,'accounts-result-count'),filterFields=make('div',undefined,'accounts-filter-fields'),filterSelects=new Map();
 resultCount.setAttribute('role','status');resultCount.setAttribute('aria-live','polite');filterSummary.append(filterTitle,filterCount);filters.append(filterSummary,filterFields);toolbar.after(filters);toolbar.append(resultCount);
 const filterDefinitions={account:['Tài khoản','Tất cả tài khoản'],workspace:['Workspace','Tất cả workspace'],plan:['Gói','Tất cả gói'],auth:['Đăng nhập','Mọi trạng thái'],quota:['Hạn mức','Mọi hạn mức']};
 for(const[key,[label]]of Object.entries(filterDefinitions)){const wrapper=make('label'),caption=make('span',label),select=make('select');select.id='accounts-filter-'+key;select.setAttribute('aria-label',label+' · lọc tài khoản');select.onchange=()=>{preferences.filters[key]=select.value;save();if(lastData)render(lastData,lastQuery);};wrapper.append(caption,select);filterFields.append(wrapper);filterSelects.set(key,select);}
 const clearFilters=make('button','Xóa bộ lọc','accounts-clear-filters');clearFilters.type='button';clearFilters.onclick=()=>{preferences.filters={...emptyFilters};save();if(lastData)render(lastData,lastQuery);};filterFields.append(clearFilters);
 let sharedOptions=null;
 if(window.createViewOptions){const accountView=selectControl('Hiển thị',[['table','Bảng'],['list','Danh sách'],['cards','Thẻ']],'view');sharedOptions=window.createViewOptions({host:toolbar,title:'Hiển thị và bộ lọc tài khoản',view:accountView.wrapper,sort:sort.wrapper,direction,density:density.wrapper,filters:[filterFields],count:resultCount});toolbar.className='accounts-options-host';viewGroup.remove();filters.remove();}
 const table=make('table'),head=make('thead'),headRow=make('tr'),body=make('tbody'),items=make('div',undefined,'accounts-items'),empty=make('div','Không có tài khoản khớp tìm kiếm.','empty');
 for(const label of ['TÀI KHOẢN','TUẦN CÒN','5H CÒN','TỐC ĐỘ','ĐĂNG NHẬP']){const cell=make('th',label);cell.scope='col';headRow.append(cell);}head.append(headRow);table.append(head,body);host.replaceChildren(table,items,empty);
 function save(){try{localStorage.setItem(storageKey,JSON.stringify(preferences));}catch{}}
 function change(key,value){if(preferences[key]===value)return;preferences[key]=value;save();updateControls();if(lastData)render(lastData,lastQuery);}
 function options(key,values){
  const select=filterSelects.get(key),selection=preferences.filters[key],entries=[['',filterDefinitions[key][1]],...values];
  if(selection&&!entries.some(([value])=>value===selection))entries.push([selection,'Đã chọn · không còn dữ liệu']);
  const signature=JSON.stringify(entries);if(select._optionsSignature!==signature){select._optionsSignature=signature;const current=new Map([...select.options].map(option=>[option.value,option])),children=[];for(const[value,label]of entries){let option=current.get(value);if(!option){option=make('option');option.value=value;}text(option,label);children.push(option);}order(select,children);}
  if(select.value!==selection)select.value=selection;
 }
 function updateFilters(accounts){
  options('account',accounts.map(value=>[value.key,value.name]).sort((a,b)=>collator.compare(a[1],b[1])));
  for(const key of ['workspace','plan']){const values=[...new Set(accounts.map(value=>value[key]))];options(key,values.sort(collator.compare).map(value=>[value?'value:'+value:'missing',value||(key==='workspace'?'Không rõ workspace':'Không rõ gói')]));}
  options('auth',[['ok','Đã đăng nhập'],['error','Cần đăng nhập'],['unknown','Chưa rõ']]);
  options('quota',[['available','Còn cả 5h và tuần'],['hourly-empty','Hết 5h'],['weekly-empty','Hết tuần'],['unknown','Chưa rõ hạn mức'],['stale','Dữ liệu hạn mức cũ']]);
  const count=Object.values(preferences.filters).filter(Boolean).length;text(filterCount,count?String(count):'');hidden(filterCount,!count);sharedOptions?.setFilterCount(count);if(clearFilters.disabled!==!count)clearFilters.disabled=!count;
 }
 function updateControls(){
  attr(host,'data-account-view',preferences.view);attr(host,'data-account-density',preferences.density);
  const accountView=document.getElementById('accounts-view');if(accountView&&accountView.value!==preferences.view)accountView.value=preferences.view;
  for(const [value,button]of viewButtons)attr(button,'aria-pressed',String(value===preferences.view));
  if(sort.select.value!==preferences.sort)sort.select.value=preferences.sort;if(density.select.value!==preferences.density)density.select.value=preferences.density;
  text(direction,preferences.direction==='asc'?'↑':'↓');attr(direction,'aria-label',preferences.direction==='asc'?'Tăng dần':'Giảm dần');attr(direction,'title',preferences.direction==='asc'?'Tăng dần':'Giảm dần');
  hidden(table,preferences.view!=='table');hidden(items,preferences.view==='table');
 }
 function projection(account,now,index){
  const known=!!account.auth_checked_at&&now-account.auth_checked_at<=1200&&typeof account.auth_error==='boolean';
  const weekly=account.weekly_window_present===false?null:quota(account.weekly_percentage),converted=account.hourly_window_present===false;
  return {key:String(account.key||account.account||account.header||'unknown-'+index),name:String(account.account||account.header||account.title||'Không rõ tài khoản'),
   title:String(account.title||account.header||account.account||''),workspace:String(account.workspace||''),plan:String(account.plan||''),stale:!!account.meta_stale,
   hourly:converted?(weekly==null?null:weekly*7):quota(account.hourly_percentage),weekly,converted,hourlyReset:time(account.hourly_reset_time),weeklyReset:time(account.weekly_reset_time),
   speed:Number.isFinite(account.speed_tps)?account.speed_tps:null,auth:known?(account.auth_error?'error':'ok'):'unknown',authTime:time(account.auth_checked_at)};
 }
 function createEntry(card){
  const root=make(card?'article':'tr',undefined,card?'account-item':''),identity=make(card?'div':'td',undefined,'account-identity'),name=make('div',undefined,'account-name'),plan=make('div',undefined,'account-secondary'),stale=make('div','Dữ liệu hạn mức cũ','account-secondary slow');identity.append(name,plan,stale);root.append(identity);
  const metrics={};
  for(const [key,label]of [['weekly','Tuần còn'],['hourly','5h còn']]){const cell=make(card?'div':'td',undefined,'account-'+key),caption=make('span',label,'account-field-label'),box=make('div',undefined,'account-quota'),value=make('span'),track=make('div',undefined,'quota-track'),fill=make('div',undefined,'quota-fill');track.append(fill);box.append(value,track);if(card)cell.append(caption);cell.append(box);root.append(cell);metrics[key]={cell,value,fill};}
  const speed=make(card?'div':'td',undefined,'account-speed'),speedCaption=make('span','Tốc độ','account-field-label'),speedValue=make('span');if(card)speed.append(speedCaption);speed.append(speedValue);root.append(speed);
  const auth=make(card?'div':'td',undefined,'account-auth'),authCaption=make('span','Đăng nhập','account-field-label'),pill=make('span',undefined,'auth-pill');if(card)auth.append(authCaption);auth.append(pill);root.append(auth);
  return{root,name,plan,stale,metrics,speedValue,pill,signature:''};
 }
 function updateEntry(entry,value){
  const signature=JSON.stringify(value);if(signature===entry.signature)return;entry.signature=signature;
  attr(entry.root,'data-account-key',value.key);text(entry.name,value.name);attr(entry.name,'title',value.title);text(entry.plan,[value.workspace,value.plan].filter(Boolean).join(' · ')||'Tài khoản pool');hidden(entry.stale,!value.stale);
  for(const key of ['weekly','hourly']){
   const field=entry.metrics[key],amount=value[key],hourly=key==='hourly';
   const converted=hourly&&value.converted;
   text(field.value,amount==null?'—':number(amount)+'%'+(converted?' quy đổi':''));
   // 100/7 percentage points of weekly allowance correspond to 100 of 5h.
   // The gradient stop is relative to the filled segment, not the full track.
   const usable=amount==null||value.weekly==null?null:Math.min(amount,value.weekly*7);
   const className='quota-fill'+(amount===0?' empty':'')+(hourly?' quota-hourly'+(value.weekly==null?' quota-unknown':'')+(converted?' quota-converted':''):'');
   if(field.fill.className!==className)field.fill.className=className;
   // An account without a 5h window can exceed 100% in equivalent units.
   // Its meter uses the 700% weekly-equivalent capacity, not a clipped 5h bar.
   for(const [name,width]of [['--quota',converted?(value.weekly??0):(amount??0)],['--usable-percent',amount>0&&usable!=null?100*usable/amount:0]])
    if(field.fill.style.getPropertyValue(name)!==String(width))field.fill.style.setProperty(name,String(width));
   const explanation=hourly&&amount!=null?(usable==null?' · Chưa có hạn mức tuần để quy đổi':
    ' · Quy đổi ước tính theo tỷ lệ 1% tuần = 7% 5h: '+number(usable)+'% xanh, '+number(Math.max(0,amount-usable))+'% vượt phần tuần còn lại'):'',
    title=(converted?'Không có cửa sổ 5h · '+(amount==null?'Chưa có hạn mức tuần để quy đổi':number(value.weekly)+'% tuần × 7 = '+number(amount)+'% 5h quy đổi')+' · Đặt lại tuần '+value.weeklyReset:'Đặt lại '+value[key+'Reset'])+explanation+(hourly&&value.weekly===0&&amount>0?' · chưa dùng được vì hết tuần':'');
   attr(field.cell,'title',title);attr(field.fill.parentNode,'aria-label',title);
  }
  text(entry.speedValue,value.speed==null?'—':number(value.speed)+' tok/s');const speedClass=value.speed!=null&&value.speed<15?'slow':'';if(entry.speedValue.className!==speedClass)entry.speedValue.className=speedClass;
  text(entry.pill,value.auth==='unknown'?'Chưa rõ':value.auth==='error'?'Cần đăng nhập':'Đã đăng nhập');const authClass='auth-pill'+(value.auth==='ok'?'':' '+value.auth);if(entry.pill.className!==authClass)entry.pill.className=authClass;attr(entry.pill,'title','Kiểm tra '+value.authTime);
 }
 function order(parent,children){
  const wanted=new Set(children);for(const child of [...parent.children])if(!wanted.has(child))child.remove();
  children.forEach((child,index)=>{if(parent.children[index]===child)return;if(parent.moveBefore&&child.isConnected&&parent.isConnected)parent.moveBefore(child,parent.children[index]||null);else parent.insertBefore(child,parent.children[index]||null);});
 }
 function render(data,query=''){
  lastData=data;lastQuery=query;const search=String(query||'').trim().toLocaleLowerCase('vi'),now=Number.isFinite(data.now)?data.now:Date.now()/1000;
  const accounts=(data.accounts||[]).filter(a=>a.registered).map((a,index)=>projection(a,now,index));updateFilters(accounts);
  const selected=preferences.filters,values=accounts.filter(value=>{
   if(search&&![value.name,value.title,value.workspace,value.plan].join(' ').toLocaleLowerCase('vi').includes(search))return false;
   if(selected.account&&value.key!==selected.account)return false;
   for(const key of ['workspace','plan'])if(selected[key]&&selected[key]!== (value[key]?'value:'+value[key]:'missing'))return false;
   if(selected.auth&&selected.auth!==value.auth)return false;
   switch(selected.quota){case 'available':return value.hourly>0&&value.weekly>0;case 'hourly-empty':return value.hourly===0;case 'weekly-empty':return value.weekly===0;case 'unknown':return value.hourly==null||value.weekly==null;case 'stale':return value.stale;default:return true;}
  });text(resultCount,values.length===accounts.length?number(accounts.length)+' tài khoản':number(values.length)+' / '+number(accounts.length)+' tài khoản');
  const factor=preferences.direction==='asc'?1:-1;
  values.sort((a,b)=>{let compared=0;if(preferences.sort==='name')compared=collator.compare(a.name,b.name);else if(preferences.sort==='auth')compared=({error:0,unknown:1,ok:2}[a.auth]-{error:0,unknown:1,ok:2}[b.auth]);else{const left=a[preferences.sort],right=b[preferences.sort];if(left==null||right==null){if(left!==right)return left==null?1:-1;}else compared=left-right;}return factor*compared||collator.compare(a.name,b.name)||collator.compare(a.key,b.key);});
  const cache=preferences.view==='table'?rows:cards,parent=preferences.view==='table'?body:items,wanted=new Set(values.map(value=>value.key)),children=[];
  for(const value of values){let entry=cache.get(value.key);if(!entry){entry=createEntry(cache===cards);cache.set(value.key,entry);}updateEntry(entry,value);children.push(entry.root);}order(parent,children);
  for(const cache of [rows,cards])for(const[key,entry]of cache)if(!wanted.has(key)){entry.root.remove();cache.delete(key);}
  hidden(empty,values.length!==0);updateControls();
 }
 updateControls();hidden(empty,true);
 window.monitorAccounts={render};
 window.renderAccounts=data=>render(data,document.getElementById('search')?.value||'');
})();

/* Chat identity filters share one UI across rail/overview, apart from account-page preferences. */
(()=>{'use strict';
 const storageKey='codex-monitor-chat-filters',empty={account:'',workspace:'',plan:'',project:''},missing='missing';
 let selected={...empty},accounts=new Map(),aliases=new Map(),sessions=[],signature='';
 try{const saved=JSON.parse(localStorage.getItem(storageKey)||'{}');for(const key of Object.keys(empty))if(typeof saved[key]==='string'&&saved[key].length<=4096)selected[key]=saved[key];}catch{}
 const collator=new Intl.Collator('vi',{numeric:true,sensitivity:'base'}),make=(tag,value,cls)=>{const node=document.createElement(tag);if(value!==undefined)node.textContent=value;if(cls)node.className=cls;return node;},setText=(node,value)=>{if(node.textContent!==value)node.textContent=value;};
 const root=make('details',undefined,'chat-filters'),summary=make('summary'),title=make('span','Bộ lọc hội thoại'),badge=make('span','','chat-filter-count'),fields=make('div',undefined,'chat-filter-fields'),controls=new Map();root.id='chat-identity-filters';summary.append(title,badge);root.append(summary,fields);
 const definitions={account:['Tài khoản đã dùng','Tất cả tài khoản'],workspace:['Workspace','Tất cả workspace'],plan:['Gói','Tất cả gói'],project:['Dự án','Tất cả dự án']};
 for(const[key,[label]]of Object.entries(definitions)){const row=make('label'),caption=make('span',label),select=make('select');select.id='chat-filter-'+key;select.setAttribute('aria-label',label+' · lọc hội thoại');select.onchange=()=>{if(selected[key]===select.value)return;selected[key]=select.value;save();render();window.dispatchEvent(new CustomEvent('chat-filters-change'));};row.append(caption,select);fields.append(row);controls.set(key,select);}
 const clear=make('button','Xóa bộ lọc hội thoại','chat-filter-clear');clear.type='button';clear.onclick=()=>{if(!Object.values(selected).some(Boolean))return;selected={...empty};save();render();window.dispatchEvent(new CustomEvent('chat-filters-change'));};fields.append(clear);
 function save(){try{localStorage.setItem(storageKey,JSON.stringify(selected));}catch{}}
 function normalize(value){return typeof value==='string'?value.trim():'';}
 function project(session){const cwd=normalize(session.cwd).replace(/^\\\\\?\\/,'').replace(/\\/g,'/').replace(/\/+$/,'');return cwd?{key:'value:'+(/^[a-z]:\//i.test(cwd)||cwd.startsWith('//')?cwd.toLocaleLowerCase('vi'):cwd),label:normalize(session.project)||cwd.split('/').at(-1)||cwd}:null;}
 function identities(session){
  const values=new Map(),historical=Array.isArray(session.account_keys)?session.account_keys:null,current=normalize(session.current_account_key);
  const add=key=>{if(key)values.set(key,accounts.get(key)||{key,name:key,workspace:'',plan:''});};
  if(historical)for(const key of historical)if(typeof key==='string')add(key);
  add(current);
  if(!historical){for(const value of [...(Array.isArray(session.accounts)?session.accounts:[]),session.current_account]){
   if(typeof value!=='string'||!value)continue;if(accounts.has(value)){add(value);continue;}
   const candidates=aliases.get(value)||[];
   if(candidates.length===1)add(candidates[0]);
   else if(![...values.values()].some(item=>item.name===value))values.set('label:'+value,{key:'label:'+value,name:value,workspace:'',plan:''});
  }}
  return [...values.values()];
 }
 function matches(session){
  const identitiesUsed=identities(session),accountFields=['account','workspace','plan'];
  // All account constraints must describe the same used account. A chat that
  // used A and B cannot match A's name combined with B's workspace/plan.
  if(accountFields.some(key=>selected[key])){
   const candidates=identitiesUsed.length?identitiesUsed:[{key:missing,workspace:'',plan:''}];
   if(!candidates.some(item=>accountFields.every(key=>{const wanted=selected[key];if(!wanted)return true;if(key==='account')return wanted===item.key;const actual=item[key]?'value:'+item[key]:missing;return wanted===actual;})))return false;
  }
  return !selected.project||selected.project===(project(session)?.key||missing);
 }
 function options(key,values){
  const select=controls.get(key),entries=[['',definitions[key][1]],...values];
  if(selected[key]&&!entries.some(([value])=>value===selected[key]))entries.push([selected[key],'Đã chọn · chưa có dữ liệu']);
  const next=JSON.stringify(entries);if(select._signature!==next){select._signature=next;const existing=new Map([...select.options].map(option=>[option.value,option])),children=[];
   for(const[value,label]of entries){let option=existing.get(value);if(!option){option=make('option');option.value=value;}setText(option,label);children.push(option);}
   const wanted=new Set(children);for(const child of [...select.children])if(!wanted.has(child))child.remove();children.forEach((child,index)=>{if(select.children[index]!==child)select.insertBefore(child,select.children[index]||null);});
  }
  if(select.value!==selected[key])select.value=selected[key];
 }
 function render(){
  const used=new Map(),projects=new Map();let unknown=false;
  for(const session of sessions){const values=identities(session);if(!values.length)unknown=true;for(const item of values)used.set(item.key,item);const location=project(session);projects.set(location?.key||missing,location?.label||'Không có dự án');}
  options('account',[...used.values()].sort((a,b)=>collator.compare(a.name,b.name)||collator.compare(a.key,b.key)).map(item=>[item.key,item.name+(item.workspace?' · '+item.workspace:'')]).concat(unknown?[[missing,'Chưa rõ tài khoản']]:[]));
  for(const key of ['workspace','plan']){const values=new Map();for(const item of used.values())values.set(item[key]?'value:'+item[key]:missing,item[key]||(key==='workspace'?'Không rõ workspace':'Không rõ gói'));if(unknown)values.set(missing,key==='workspace'?'Không rõ workspace':'Không rõ gói');options(key,[...values].sort((a,b)=>collator.compare(a[1],b[1])));}
  options('project',[...projects].sort((a,b)=>collator.compare(a[1],b[1])));
  const count=Object.values(selected).filter(Boolean).length;setText(badge,count?String(count):'');if(badge.hidden!==!count)badge.hidden=!count;if(clear.disabled!==!count)clear.disabled=!count;
 }
 function update(data){
  sessions=Array.isArray(data?.sessions)?data.sessions:[];
  const source=Array.isArray(data?.accounts)?data.accounts:Object.entries(data?.accounts?.bykey||{}).map(([key,value])=>({key,...value}));
  const next=JSON.stringify([source.map(item=>[item.key||item.account,item.account||item.header||item.title,item.workspace,item.plan||item.plan_type]),sessions.map(item=>[item.id,item.current_account_key,item.current_account,item.account_keys,item.accounts,item.cwd,item.project])]);
  if(next===signature)return;signature=next;accounts=new Map();aliases=new Map();
  for(const item of source){const key=normalize(item.key||item.account||item.header);if(!key)continue;const value={key,name:normalize(item.account||item.header||item.title)||key,workspace:normalize(item.workspace),plan:normalize(item.plan||item.plan_type)};accounts.set(key,value);for(const alias of new Set([item.account,item.header,item.title].filter(value=>typeof value==='string'&&value))){if(!aliases.has(alias))aliases.set(alias,[]);aliases.get(alias).push(key);}}
  render();
 }
 window.chatFilters={update,matches,apply:values=>values.filter(matches),mount:host=>{if(host&&root.parentNode!==host)host.append(root);},getState:()=>({...selected})};
 render();
})();

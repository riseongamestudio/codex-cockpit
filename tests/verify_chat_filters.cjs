const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(path.join(__dirname,'../app/chat-filters.js'),'utf8');
const dom=new JSDOM('<div id="rail" class="display-panel"></div><div id="overview" class="overview-toolbar"></div>',{url:'http://localhost/',runScripts:'outside-only'});
const w=dom.window,doc=w.document;
const accountPrefs=JSON.stringify({view:'cards',filters:{plan:'value:pro'}}),taskPrefs=JSON.stringify({status:'running',source:'all'});
w.localStorage.setItem('codex-monitor-accounts',accountPrefs);w.localStorage.setItem('monitor-ui',taskPrefs);
w.eval(code);const filters=w.chatFilters;filters.mount(doc.getElementById('rail'));
const accounts=[{key:'id:a',account:'a@example.test',workspace:'Studio',plan:'pro'},{key:'id:b',account:'b@example.test',workspace:'Personal',plan:'plus'},{key:'id:c',account:'same@example.test',workspace:'Third',plan:'team'},{key:'id:d',account:'same@example.test',workspace:'Other',plan:'pro'}];
const sessions=[{id:'switched',current_account_key:'id:b',current_account:'b@example.test',account_keys:['id:a','id:b'],accounts:['a@example.test','b@example.test'],cwd:'D:\\Unity\\ABook',project:'ABook',status:'running'},
 {id:'a',current_account_key:'id:a',accounts:['a@example.test'],cwd:'\\\\?\\D:\\Unity\\Other',project:'Other',status:'idle'},
 {id:'unknown',accounts:[],cwd:''},
 {id:'legacy',accounts:['a@example.test'],cwd:'/Work/Project'},
 {id:'ambiguous',accounts:['same@example.test'],cwd:'/work/project'}];
filters.update({accounts,sessions});
const select=key=>doc.getElementById('chat-filter-'+key),set=(key,value)=>{select(key).value=value;select(key).dispatchEvent(new w.Event('change'));},ids=()=>filters.apply(sessions).map(row=>row.id);
assert.deepEqual(ids(),sessions.map(row=>row.id));
set('account','id:a');assert.deepEqual(ids(),['switched','a','legacy'],'historical account keys and unique-label legacy fallback both match');
set('workspace','value:Personal');assert.deepEqual(ids(),[],'account A cannot borrow account B workspace from same switched chat');
set('workspace','value:Studio');assert.deepEqual(ids(),['switched','a','legacy']);
set('plan','value:plus');assert.deepEqual(ids(),[]);set('plan','value:pro');assert.deepEqual(ids(),['switched','a','legacy']);
set('project','value:d:/unity/abook');assert.deepEqual(ids(),['switched']);
const details=doc.getElementById('chat-identity-filters'),accountSelect=select('account');accountSelect.focus();
const observer=new w.MutationObserver(()=>{});observer.observe(details,{subtree:true,childList:true,attributes:true,characterData:true});
filters.update({accounts:accounts.map(row=>({...row,hourly_percentage:42})),sessions:sessions.map(row=>({...row,status:'done'}))});
assert.equal(observer.takeRecords().length,0,'quota/status polling does not mutate filter controls');assert.equal(doc.activeElement,accountSelect);
filters.mount(doc.getElementById('overview'));assert.equal(doc.getElementById('chat-filter-account'),accountSelect,'rail/overview share actual same controls');assert.equal(select('account').value,'id:a');
const clear=details.querySelector('button');clear.click();assert.deepEqual(ids(),sessions.map(row=>row.id));assert.equal(w.localStorage.getItem('codex-monitor-accounts'),accountPrefs);assert.equal(w.localStorage.getItem('monitor-ui'),taskPrefs,'clear only affects new chat filters');
assert(![...select('workspace').options].some(option=>option.value==='value:Third'),'ambiguous historic labels do not guess a workspace');
clear.click();set('workspace','missing');assert.deepEqual(ids(),['unknown','ambiguous']);
clear.click();set('project','value:/Work/Project');assert.deepEqual(ids(),['legacy'],'case-sensitive Unix projects stay distinct');
const saved=JSON.parse(w.localStorage.getItem('codex-monitor-chat-filters'));assert.equal(saved.project,'value:/Work/Project');
filters.update({accounts:{bykey:Object.fromEntries(accounts.map(row=>[row.key,row]))},sessions});assert.deepEqual(ids(),['legacy'],'bykey metadata source is supported');
const labels=Array.from(select('project').options).map(row=>row.value);assert(labels.includes('value:d:/unity/other'),'Windows device-prefix path normalized');
filters.update({accounts:[...accounts,{key:'bad',account:'<img onerror=alert(1)>',workspace:'<script>',plan:'pro'}],sessions:[...sessions,{id:'safe',current_account_key:'bad'}]});assert.equal(doc.querySelector('img,script'),null);
observer.disconnect();w.close();console.log('PASS: shared chat account/workspace/plan/project filters; historical identities, same-account conjunction, independent persistence, safe labels and zero unchanged DOM mutation');

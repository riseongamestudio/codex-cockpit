const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const root=path.join(__dirname,'../app/'),html=fs.readFileSync(root+'index.html','utf8'),shell=fs.readFileSync(root+'chat-shell.js','utf8');
const ids=['00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000003'];
const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
function detail(id,text,version='v1'){
 const entries=[{kind:'user',text:'Question '+id,sequence:1,timestamp:1},{kind:'assistant',text,sequence:2,timestamp:2}];
 return{session:{id,title:'Chat '+id,status:'done',model:'test',accounts:[],tokens:0,errors:0,requests:0},timeline:entries,history_entries:entries,history_before:0,history_version:version,entries_seen:2,tool_count:0,requests:[],offset:0,limit:20,request_total:0,has_more:false};
}
async function run(){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
 try{
  w.scrollTo=()=>{};w.matchMedia=()=>({matches:false,addEventListener(){}});
  w.monitorControl={owns:()=>false,getState:()=>({threads:[],pending:[]}),embed(){}};
  const calls=[],pending=[];
  w.fetch=(url,options={})=>{const query=new URL(url,w.location.href);calls.push({url:query,signal:options.signal});return new Promise(resolve=>pending.push({url:query,signal:options.signal,resolve:value=>resolve({ok:true,json:async()=>value})}));};
  w.eval('startMonitor=function(){applyView();readHash();};window.DetailTest={views,settings,getBusy:()=>busy};');
  w.eval(fs.readFileSync(root+'view-options.js','utf8'));w.eval(shell);await tick();
  assert(pending.some(p=>p.url.pathname==='/api/state'),'overview refresh has started');
  assert(w.DetailTest.getBusy(),'old state refresh remains pending');
  w.chatShell.choose(ids[0]);
  const first=pending.find(p=>p.url.pathname==='/api/session'&&p.url.searchParams.get('id')===ids[0]);
  assert(first,'selected chat immediately requests detail while global refresh is busy');
  assert.equal(first.url.searchParams.get('recent'),'60');assert.equal(first.url.searchParams.get('limit'),'20');
  w.chatShell.choose(ids[1]);
  const second=pending.find(p=>p.url.pathname==='/api/session'&&p.url.searchParams.get('id')===ids[1]);
  assert(second);assert(first.signal.aborted,'changing selection cancels stale detail transport');
  first.resolve(detail(ids[0],'Stale response'));await tick();
  assert(!w.document.getElementById('detail').textContent.includes('Stale response'),'late response cannot replace selected chat');
  second.resolve(detail(ids[1],'Second response'));await tick();
  assert(w.document.getElementById('detail').textContent.includes('Second response'));
  assert(w.DetailTest.getBusy(),'selected detail renders before old global refresh finishes');
  w.chatShell.choose(ids[2]);const third=pending.find(p=>p.url.pathname==='/api/session'&&p.url.searchParams.get('id')===ids[2]);
  third.resolve(detail(ids[2],'Third response'));await tick();
  w.chatShell.choose(ids[1]);
  assert(w.document.getElementById('detail').textContent.includes('Second response'),'visited chat appears from bounded LRU before network verification');
  const revisited=pending.filter(p=>p.url.pathname==='/api/session'&&p.url.searchParams.get('id')===ids[1]).at(-1);
  const reset=detail(ids[1],'Reset conversation','v2');reset.history_entries=[{kind:'assistant',text:'Reset conversation',sequence:1,timestamp:3}];reset.timeline=reset.history_entries;reset.entries_seen=1;
  revisited.resolve(reset);await tick();
  const text=w.document.getElementById('detail').textContent;
  assert(text.includes('Reset conversation')&&!text.includes('Second response'),'new history version invalidates cached history');
  assert.equal(calls.filter(c=>c.url.pathname==='/api/history').length,0,'opening recent chats never eagerly loads full history');
 }finally{dom.window.close();}
 console.log('PASS selected detail: independent slow overview; abort stale selection; bounded recent payload; immediate visited cache; history-version invalidation; no eager history.');
}
run().catch(error=>{console.error(error);process.exitCode=1;});

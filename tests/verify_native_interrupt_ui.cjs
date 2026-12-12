const fs=require('fs'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(require('path').join(__dirname,'../app/control.js'),'utf8');
const id='00000000-0000-0000-0000-000000000101',other='00000000-0000-0000-0000-000000000102';
const tick=()=>new Promise(resolve=>setTimeout(resolve,20));
async function run(capability,uncertain=false,completedBeforeAck=false){
 const dom=new JSDOM('<body><div class="topbar"></div><section id="readonly-detail"></section></body>',{url:'http://127.0.0.1:8765',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 try{
  w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=()=>{};
  const posts=[];let release;const wait=new Promise(resolve=>release=resolve);
  w.fetch=async(url,options={})=>{
   let data={version:1,threads:[],pending:[]},ok=true;
   if(url.endsWith('/status'))data={local:true,authenticated:true,csrf:'fixture'};
   else if(url.includes('/external/capabilities'))data={thread_id:id,transport:'desktop-native',can_send:true,can_interrupt:capability};
   else if(options.body){posts.push({url,body:JSON.parse(options.body)});await wait;if(uncertain){ok=false;data={error:'Synthetic native interrupt outcome uncertain'};}else data={accepted:true,turn_id:'original-turn'};}
   return{ok,status:ok?200:504,json:async()=>data};
  };
  w.eval(code);await tick();w.monitorControl.embed(w.document.getElementById('readonly-detail'),id);await tick();
  const button=w.document.querySelector('.control-stop');
  assert(button.hidden,'capability alone never implies active current turn');
  w.monitorControl.observeThreadState(other,'running');assert(button.hidden,'another chat cannot enable Stop');
  w.monitorControl.observeThreadState(id,'running');assert.equal(button.hidden,!capability);
  if(!capability){assert.equal(posts.length,0);return;}
  button.click();button.click();await tick();assert.equal(posts.length,1);assert(button.disabled);assert.equal(posts[0].url,'/api/control/external/action');assert.equal(posts[0].body.action,'interrupt');assert.equal(posts[0].body.transport,'desktop-native');assert.equal(posts[0].body.thread_id,id);assert(!('text' in posts[0].body));
  if(completedBeforeAck){w.monitorControl.observeThreadState(id,'idle');w.monitorControl.observeThreadState(id,'running');}
  release();await tick();await tick();if(completedBeforeAck){assert(!button.disabled,'late ACK/uncertainty for the completed turn must not disable Stop on its successor');return;}assert(button.disabled,'accepted or uncertain request cannot be replayed by repeat taps');button.click();await tick();assert.equal(posts.length,1);
  w.monitorControl.observeThreadState(id,'idle');assert(button.hidden);w.monitorControl.observeThreadState(id,'running');assert(!button.hidden&&!button.disabled,'a later observed turn can be stopped through a new explicit action');
 }finally{dom.window.close();}
}
(async()=>{await run(false);await run(true);await run(true,true);await run(true,false,true);await run(true,true,true);console.log('PASS native interrupt UI: current-detail running + capability gate, exact external route, no message injection, busy/uncertainty dedup and late-ACK/new-turn isolation');})().catch(error=>{console.error(error);process.exitCode=1;});

const fs=require('fs'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const source=fs.readFileSync(require('path').join(__dirname,'../app/control.js'),'utf8');
const tick=()=>new Promise(resolve=>setTimeout(resolve,20));
async function run(userAgent,legacy){
 const id='00000000-0000-0000-0000-000000000001';
 const dom=new JSDOM('<body><div class="topbar"></div><section id="controlled-detail"></section></body>',{url:'http://127.0.0.1:8765',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 try{
  Object.defineProperty(w.navigator,'userAgent',{value:userAgent});w.matchMedia=()=>({matches:true});w.HTMLElement.prototype.scrollIntoView=()=>{};
  const snapshot={version:1,threads:[{id,title:'Picker fixture',status:'idle',messages:[]}],pending:[]};
  w.fetch=async url=>({ok:true,json:async()=>url.endsWith('status')?{local:true,authenticated:true,csrf:'fixture'}:structuredClone(snapshot)});
  let settings=0,pickers=0;w.addEventListener('cockdex-update-required',()=>settings++);
  const original=w.HTMLInputElement.prototype.click;w.HTMLInputElement.prototype.click=function(){if(this.type==='file'){pickers++;return;}return original.call(this);};
  w.eval(source);await tick();w.monitorControl.embed(w.document.getElementById('controlled-detail'),id);await tick();
  for(const selector of ['.control-attach','.control-file-attach']){const button=w.document.querySelector(selector);assert(!button.disabled);button.click();}
  const note=w.document.querySelector('.control-attachment-update');
  if(legacy){assert.equal(pickers,0);assert.equal(settings,2);assert(!note.hidden);assert(note.textContent.includes('Cần cập nhật ứng dụng Android để chọn ảnh/tệp'));note.querySelector('button').click();assert.equal(settings,3);}
  else{assert.equal(pickers,2,'supported apps and ordinary browsers retain native file input');assert.equal(settings,0);assert(note.hidden);}
 }finally{dom.window.close();}
}
(async()=>{await run('Android CockdexAndroid/0.1.16',true);await run('Android CodexCockpitAndroid/0.1.16',true);await run('Android CockdexAndroid/0.1.19',false);await run('Android CockdexAndroid/0.1.16 CockdexAttachments/1',false);await run('Android Chrome/130',false);await run('Windows',false);console.log('PASS old native Android picker warning/action; supported apps, browser and desktop file inputs preserved');})().catch(error=>{console.error(error);process.exitCode=1;});

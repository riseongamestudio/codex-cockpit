const fs=require('fs'),path=require('path'),assert=require('assert/strict'),{JSDOM}=require('jsdom');
const app=path.join(__dirname,'../app/'),html=fs.readFileSync(app+'index.html','utf8'),control=fs.readFileSync(app+'control.js','utf8');
const id='00000000-0000-0000-0000-000000000811',image='data:image/jpeg;base64,/9j/ZHJhZnQtcHJldmlldw==',tick=()=>new Promise(resolve=>setTimeout(resolve,20));
(async()=>{
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
 try{
  w.scrollTo=()=>{};w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=()=>{};w.eval('startMonitor=function(){};');
  w.HTMLDialogElement.prototype.showModal=function(){this.setAttribute('open','');};w.HTMLDialogElement.prototype.close=function(){this.removeAttribute('open');this.dispatchEvent(new w.Event('close'));};
  w.FileReader=class{readAsDataURL(){this.result=image;this.onload();}};w.Image=class{naturalWidth=800;naturalHeight=600;set src(value){queueMicrotask(()=>this.onload());}};
  w.HTMLCanvasElement.prototype.getContext=()=>({drawImage(){}});w.HTMLCanvasElement.prototype.toDataURL=()=>image;
  const posts=[];let externalWindows=0;w.open=()=>{externalWindows++;};
  w.fetch=async(url,options={})=>{if(options.body)posts.push({url,body:JSON.parse(options.body)});return{ok:true,json:async()=>url.endsWith('/status')?{authenticated:true,local:false,csrf:'fixture'}:{version:1,threads:[{id,status:'idle',messages:[]}],pending:[]}};};
  w.eval(control);await tick();const d=w.document,host=d.getElementById('controlled-detail');host.hidden=false;w.monitorControl.embed(host,id);await tick();
  const form=host.querySelector('.control-composer'),input=form.querySelector('textarea'),picker=form.querySelector('input[aria-label="Chọn ảnh đính kèm"]');input.value='Keep the original draft';input.dispatchEvent(new w.Event('input'));input.focus();
  Object.defineProperty(picker,'files',{configurable:true,value:[{name:'draft.png',size:12,type:'image/png'}]});await picker.onchange();await tick();
  const preview=form.querySelector('.control-attachment-open'),remove=form.querySelector('.control-attachment-remove');assert.equal(preview.tagName,'BUTTON');assert.equal(preview.type,'button');assert.equal(preview.tabIndex,0);assert.equal(preview.getAttribute('aria-label'),'Xem ảnh đính kèm 1');assert.equal(preview.firstChild.src,image);assert.equal(preview.parentElement,remove.parentElement);assert(!preview.contains(remove),'Remove is a separate sibling button');
  let bubbled=0;preview.parentElement.addEventListener('click',()=>bubbled++);input.focus();const pointer=new w.MouseEvent('pointerdown',{button:0,bubbles:true,cancelable:true});preview.dispatchEvent(pointer);assert(pointer.defaultPrevented,'Thumbnail pointerdown preserves IME focus until click');assert.equal(d.activeElement,input);
  preview.click();const viewer=d.querySelector('.chat-image-viewer'),shown=viewer.querySelector('.chat-image-stage img');assert(viewer.open);assert.equal(shown.src,image,'Existing zoom viewer opens the exact encoded draft image');assert.equal(externalWindows,0);assert.equal(input.value,'Keep the original draft');assert.equal(form.querySelectorAll('.control-attachment img').length,1);assert.equal(posts.length,0);assert.equal(bubbled,0);
  Object.defineProperty(shown,'naturalWidth',{value:800});Object.defineProperty(shown,'naturalHeight',{value:600});shown.onload();viewer.querySelector('[aria-label="Phóng to"]').click();assert(shown.style.transform.includes('scale(1.4)'),'Existing viewer zoom controls are reused');
  const back=new Promise(resolve=>w.addEventListener('popstate',resolve,{once:true}));w.history.back();await back;await tick();assert(!viewer.open,'Native history Back closes the same image viewer');assert.equal(input.value,'Keep the original draft');assert.equal(preview.firstChild.src,image);assert.equal(posts.length,0);
  // Browsers generate detail=0 clicks for native keyboard button activation.
  preview.focus();const enter=new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});preview.dispatchEvent(enter);assert(!enter.defaultPrevented,'Native button keyboard handling is not intercepted');preview.dispatchEvent(new w.MouseEvent('click',{detail:0,bubbles:true,cancelable:true}));assert(viewer.open);assert.equal(shown.src,image);assert.equal(posts.length,0);
  const closeBack=new Promise(resolve=>w.addEventListener('popstate',resolve,{once:true}));viewer.querySelector('.chat-image-close').click();await closeBack;await tick();remove.click();assert(!viewer.open);assert.equal(form.querySelectorAll('.control-attachment img').length,0);assert.equal(input.value,'Keep the original draft');assert.equal(posts.length,0);assert.equal(bubbled,0);
  const css=fs.readFileSync(app+'chat-shell.css','utf8');assert(css.includes('.control-composer .control-attachment>button.control-attachment-open')&&css.includes('width:64px;height:64px;min-height:64px'),'Composer grid button styles cannot shrink the thumbnail');
  console.log('PASS draft image preview: accessible thumbnail, exact draft data URL in existing zoom/Back viewer, keyboard-style activation, IME pointer guard, independent remove, no sends/draft loss');
 }finally{dom.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

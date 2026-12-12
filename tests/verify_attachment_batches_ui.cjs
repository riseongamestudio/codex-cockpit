const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const code=fs.readFileSync(path.join(__dirname,'../app/control.js'),'utf8'),id='00000000-0000-0000-0000-000000000851',tick=()=>new Promise(resolve=>setTimeout(resolve,20));
async function setup(){
 const dom=new JSDOM('<body><section id="host"></section></body>',{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=()=>{};let imageNumber=0,uploadNumber=0;const posts=[],gates=[],decodes=[];
 w.FileReader=class{readAsDataURL(file){this.result='data:'+file.type+';base64,'+Buffer.from(file.name).toString('base64');this.onload();}};
 w.Image=class{naturalWidth=8;naturalHeight=8;set src(value){decodes.push(()=>this.onload());}};
 w.HTMLCanvasElement.prototype.getContext=()=>({drawImage(){}});w.HTMLCanvasElement.prototype.toDataURL=()=> 'data:image/jpeg;base64,/9j/'+Buffer.from('image-'+(++imageNumber)).toString('base64');
 let hold=false;
 w.fetch=async(url,options={})=>{let data={version:1,threads:[{id,status:'idle',messages:[]}],pending:[]};if(url.endsWith('/status'))data={authenticated:true,local:false,csrf:'fixture'};if(options.body){const body=JSON.parse(options.body);posts.push({url,body});if(url.endsWith('/upload')){const result={id:'00000000-0000-0000-0000-'+String(++uploadNumber).padStart(12,'0'),name:body.name,size:12};if(hold)await new Promise(resolve=>gates.push(resolve));data=result;}else data={accepted:true};}return{ok:true,json:async()=>data};};
 w.eval(code);await tick();w.monitorControl.embed(w.document.getElementById('host'),id);await tick();const form=w.document.querySelector('.control-composer'),input=form.querySelector('textarea'),send=form.querySelector('[type=submit]');input.value='Keep every selected attachment';input.dispatchEvent(new w.Event('input'));input.focus();
 return{dom,w,form,input,send,posts,decodes,gates,hold(value){hold=value;},pick(kind,files){const picker=form.querySelector('input[aria-label="'+(kind==='images'?'Chọn ảnh đính kèm':'Chọn tệp đính kèm')+'"]');Object.defineProperty(picker,'files',{configurable:true,value:files});return picker.onchange();}};
}
const images=count=>Array.from({length:count},(_,n)=>({name:'image-'+n+'.png',type:'image/png',size:4}));
const files=count=>Array.from({length:count},(_,n)=>({name:'file-'+n+'.txt',type:'text/plain',size:4}));
async function decodeAll(f,count){for(let n=0;n<count;n++){assert.equal(f.decodes.length,1);f.decodes.shift()();await tick();}}
(async()=>{
 let f=await setup();try{
  const imageWork=f.pick('images',images(6));await tick();assert(f.send.disabled);f.form.dispatchEvent(new f.w.Event('submit',{cancelable:true}));assert.equal(f.posts.filter(p=>p.body.action==='send').length,0);await decodeAll(f,6);await imageWork;
  const second=f.pick('images',images(2));await tick();await decodeAll(f,2);await second;
  assert.equal(f.form.querySelectorAll('.control-attachment img').length,8);await f.pick('files',files(12));assert.equal(f.form.querySelectorAll('.control-file-preview').length,12);
  const expected=[...f.form.querySelectorAll('.control-attachment img')].map(n=>n.src);assert.equal(new Set(expected).size,8);assert.equal(f.input.value,'Keep every selected attachment');assert(!f.send.disabled);
  f.form.dispatchEvent(new f.w.Event('submit',{cancelable:true}));await tick();const sends=f.posts.filter(p=>p.body.action==='send');assert.equal(sends.length,1);assert.deepEqual(sends[0].body.images,expected);assert.equal(sends[0].body.attachments.length,12);assert.equal(new Set(sends[0].body.attachments).size,12);assert.deepEqual(f.posts.filter(p=>p.url.endsWith('/upload')).map(p=>p.body.name),files(12).map(f=>f.name));
 }finally{f.dom.window.close();}
 f=await setup();try{
  // A mixed clipboard event starts both image and file work atomically. Starting
  // image decoding must not disable/drop the files from that same event.
  const batch=[...images(5),...files(10)],paste=new f.w.Event('paste',{bubbles:true,cancelable:true});Object.defineProperty(paste,'clipboardData',{value:{items:batch.map(file=>({kind:'file',getAsFile:()=>file})),getData:()=>''}});f.input.dispatchEvent(paste);await tick();assert(paste.defaultPrevented);assert(f.send.disabled);await decodeAll(f,5);await tick();assert.equal(f.form.querySelectorAll('.control-attachment img').length,5);assert.equal(f.form.querySelectorAll('.control-file-preview').length,10);assert(!f.send.disabled);assert.equal(f.posts.filter(p=>p.body.action==='send').length,0);
 }finally{f.dom.window.close();}
 f=await setup();try{
  f.hold(true);const first=f.pick('files',[files(1)[0]]);await tick();const second=f.pick('files',[{name:'second.txt',type:'text/plain',size:4}]);await tick();assert.equal(f.gates.length,2);f.gates.shift()();await first;assert(f.send.disabled,'Finishing one overlapping batch cannot release the other batch busy lock');f.gates.shift()();await second;assert(!f.send.disabled);assert.equal(f.form.querySelectorAll('.control-file-preview').length,2);
 }finally{f.dom.window.close();}
 f=await setup();try{
  const good=f.pick('images',images(1));await tick();await decodeAll(f,1);await good;const original=f.form.querySelector('.control-attachment img').src;
  const invalid=f.pick('images',[...images(1),{name:'too-large.png',type:'image/png',size:20971521}]);await tick();await decodeAll(f,1);await invalid;assert.equal(f.form.querySelectorAll('.control-attachment img').length,1);assert.equal(f.form.querySelector('.control-attachment img').src,original);assert(f.w.document.body.textContent.includes('Chưa thêm đợt ảnh mới'));assert.equal(f.input.value,'Keep every selected attachment');assert.equal(f.posts.filter(p=>p.body.action==='send').length,0);
 }finally{f.dom.window.close();}
 console.log('PASS attachment batches: >4 images/>8 files preserved in exact request, append batches, mixed paste, overlapping busy locks, explicit atomic byte-bound failure without draft loss');
})().catch(error=>{console.error(error);process.exitCode=1;});

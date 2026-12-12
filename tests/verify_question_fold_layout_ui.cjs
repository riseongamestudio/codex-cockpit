const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const source=fs.readFileSync(path.join(__dirname,'../app/control.js'),'utf8'),css=fs.readFileSync(path.join(__dirname,'../app/control.css'),'utf8');
const id='00000000-0000-0000-0000-000000000881',longPath='D:/Unity/Projects/FishSort/Docs/'+('VeryLongUnbrokenPathSegment'.repeat(30))+'.md',question='Giữ nguyên câu hỏi và đường dẫn '+longPath+' cùng https://example.com/'+('segment'.repeat(120));
const tick=()=>new Promise(resolve=>setTimeout(resolve,20));
(async()=>{
 const dom=new JSDOM('<body><section id="host"></section></body>',{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 try{
  w.matchMedia=()=>({matches:true});w.HTMLElement.prototype.scrollIntoView=()=>{};const posts=[];
  const request={key:'actual-native-question',thread_id:id,method:'item/tool/requestUserInput',state:'pending',params:{questions:[{id:'native-option-id',header:'Nền tảng',question,isOther:false,options:[{label:'Cho phép '+longPath,description:'Mô tả '+longPath},{label:'Hoãn lại'}]},{id:'native-free-id',question:'Ghi chú bổ sung?'}]}};
  w.fetch=async(url,options={})=>{if(options.body)posts.push(JSON.parse(options.body));return{ok:true,json:async()=>url.endsWith('/status')?{authenticated:true,local:false,csrf:'fixture'}:{version:1,threads:[{id,status:'idle',messages:[]}],pending:[request]}};};
  w.eval(source);await tick();w.monitorControl.embed(w.document.getElementById('host'),id);await tick();
  const root=w.document.querySelector('.control-request'),toggle=root.querySelector('.control-request-toggle'),preview=toggle.querySelector('.control-request-summary'),body=root.querySelector('.control-request-body'),radio=body.querySelector('input[type=radio]'),free=[...body.querySelectorAll('textarea')].find(n=>!n.hidden);
  assert(preview.hidden,'Expanded form does not repeat its question as a heading');assert.equal(toggle.getAttribute('aria-expanded'),'true');assert.equal(toggle.getAttribute('aria-label'),'Thu gọn yêu cầu');assert.equal(toggle.getAttribute('aria-controls'),body.id);assert(body.querySelector('legend').textContent.includes(question));assert(!root.querySelector('.control-question-other'),'Native isOther=false remains exact');
  radio.checked=true;radio.dispatchEvent(new w.Event('change'));free.value='Keep this free answer';toggle.click();assert(body.hidden&&!preview.hidden);assert.equal(preview.textContent,question);assert.equal(toggle.getAttribute('aria-expanded'),'false');assert(toggle.getAttribute('aria-label').includes(question));assert.equal(posts.length,0);
  toggle.click();assert(!body.hidden&&preview.hidden);assert.equal(body.querySelector('input[type=radio]'),radio);assert(radio.checked);assert.equal(free.value,'Keep this free answer');assert(body.textContent.includes(longPath),'Expanded content is never replaced with a clipped heading');
  body.querySelector('.control-actions .control-primary').click();await tick();assert.deepEqual(posts[0].response,{answers:{'native-option-id':{answers:['Cho phép '+longPath]},'native-free-id':{answers:['Keep this free answer']}}});
  assert(css.includes('.control-request legend{display:block;width:100%;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word}'));assert(css.includes('.control-request .control-option>span{flex:1;min-width:0;white-space:pre-wrap;overflow-wrap:anywhere'));
  console.log('PASS question fold: preview only collapsed, full long path/body/options retained, accessible toggle, exact native IDs/isOther, answer drafts and submit preserved');
 }finally{dom.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

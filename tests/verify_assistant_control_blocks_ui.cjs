const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const app=path.join(__dirname,'../app/'),html=fs.readFileSync(app+'index.html','utf8'),control=fs.readFileSync(app+'control.js','utf8'),id='00000000-0000-0000-0000-000000000891';
const head='<heartbeat><automation_id>'+id+'</automation_id><decision>NOTIFY</decision><message>',response=head+'Đã làm &amp; giữ nguyên nội dung. [Nguồn PyPI](https://pypi.org/project/example/)</message></heartbeat>',tick=()=>new Promise(resolve=>setTimeout(resolve,25));
(async()=>{
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'dangerously',pretendToBeVisual:true}),w=dom.window;
 try{
  w.scrollTo=()=>{};w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=()=>{};w.eval('startMonitor=function(){};');
  const human='Đã làm & giữ nguyên nội dung. [Nguồn PyPI](https://pypi.org/project/example/)';
  for(const [input,expected]of [[response,human],['Prose trước.\n'+response+'\nProse sau.','Prose trước.\n'+human+'\nProse sau.'],['Trước '+response+' sau','Trước '+human+' sau']])assert.equal(w.assistantDisplayText(input),expected);
  for(const literal of ['```xml\n```not-a-closing-fence\n'+response+'\n```','```xml\n'+response+'\n```','~~~xml\n'+response+'\n~~~','> '+response,'    '+response,'Ví dụ `'+response+'`','Ví dụ ``'+response+'``',response.replace('NOTIFY','DO_ANYTHING'),response.replace(id,'invalid-id')])assert.equal(w.assistantDisplayText(literal,true),literal,'Quoted/fenced/malformed literal is not protocol: '+literal.slice(0,30));
  for(const [chunk,visible]of [['<heartbeat>',''],['<heartbeat><automation_id>'+id.slice(0,14),''],['<heartbeat><automation_id>'+id+'</automation_id><decision>NO',''],[head+'Đang làm &amp; đọc.','Đang làm & đọc.'],[head+'Đang làm.</mess','Đang làm.'],[head+'Đang làm.</message></heart','Đang làm.']]){
   const actual=w.assistantDisplayText('Prose trước.\n'+chunk,true);assert.equal(actual,'Prose trước.\n'+visible);assert(!actual.includes(id)&&!actual.includes('<heartbeat>')&&!actual.includes('<decision>'));
  }
  const article=w.renderUnit({kind:'assistant',sequence:1,text:'Trước\n'+response+'\nSau'},id,'detail');assert(!article.textContent.includes(id)&&!article.textContent.includes('<heartbeat>'));assert.equal(article.querySelector('a').textContent,'Nguồn PyPI');assert.equal(article.querySelector('a').href,'https://pypi.org/project/example/');assert.equal(article.querySelector('a').rel,'noopener noreferrer');
  const lazy=w.renderUnit({kind:'assistant',sequence:99,text:'Prose trước.\n'+head+'Human lazy preview',text_more:true,history_version:'v1'},id,'detail');assert(lazy.textContent.includes('Human lazy preview')&&!lazy.textContent.includes(id)&&!lazy.textContent.includes('<heartbeat>'),'Lazy truncated history preview also hides native control prefix without eager fetch');
  const user=w.renderUnit({kind:'user',sequence:2,text:response},id,'detail');assert(user.textContent.includes(id),'User literal content is not reclassified');
  const markdown=w.renderMarkdown('**Nguồn: [PyPI](https://pypi.org/project/example/)**\n`[literal](https://example.com/)`\n[bad](javascript:alert) [file](file:///private.txt)');assert.equal(markdown.querySelectorAll('a').length,1);assert.equal(markdown.querySelector('strong a').textContent,'PyPI');assert(markdown.querySelector('code').textContent.includes('[literal]'));assert(!markdown.querySelector('script'));
  let state={version:1,threads:[{id,status:'running',messages:[{id:'stream',role:'assistant',text:'Prose trước.\n'+head+'Đang làm.'}]}],pending:[]};const posts=[];
  w.fetch=async(url,options={})=>{if(options.body)posts.push(url);return{ok:true,json:async()=>url.endsWith('/status')?{authenticated:true,local:false,csrf:'fixture'}:state};};
  w.eval(control);await tick();const host=w.document.getElementById('controlled-detail');host.hidden=false;w.monitorControl.embed(host,id);await tick();const row=host.querySelector('.control-message.assistant');assert.equal(row.textContent,'Prose trước.\nĐang làm.','Streaming raw path also projects control fields');assert(!row.textContent.includes(id));
  state={version:2,threads:[{id,status:'idle',messages:[{id:'stream',role:'assistant',text:response}]}],pending:[]};w.monitorControl.embed(host,id);await tick();assert(row.querySelector('a'));assert(!row.textContent.includes(id));assert.equal(posts.length,0);
  console.log('PASS assistant presentation: complete/prose/streaming heartbeat controls hidden, exact human message retained, quoted/fenced XML preserved, safe inline Markdown links, no actions');
 }finally{dom.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

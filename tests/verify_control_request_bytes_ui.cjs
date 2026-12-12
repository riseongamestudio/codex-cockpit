const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const source=fs.readFileSync(path.join(__dirname,'../app/control.js'),'utf8');
const constants=source.match(/^ const MESSAGE_BODY_BYTES=.*$/m)?.[0],request=source.match(/^ async function request\(path,body,readController\).*$/m)?.[0];
assert(constants&&request,'Exercise the actual production request helper, not a copied size check');
const dom=new JSDOM('',{url:'http://127.0.0.1:8765/',runScripts:'outside-only'}),w=dom.window,calls=[];
function bodyOfSize(bytes){const overhead=Buffer.byteLength(JSON.stringify({text:''})),count=bytes-overhead;assert(count>=0);const body={text:'é'.repeat(Math.floor(count/2))+(count%2?'x':'')};assert.equal(Buffer.byteLength(JSON.stringify(body)),bytes);return body;}
(async()=>{
 try{
  w.fetch=async(url,options)=>{calls.push({url,bytes:Buffer.byteLength(options.body)});return{ok:true,json:async()=>({accepted:true})};};
  w.eval("let csrf='fixture';\n"+constants+'\n'+request+'\nwindow.ByteRequest=request;');
  await w.ByteRequest('action',bodyOfSize(8*1024*1024));assert.equal(calls.at(-1).bytes,8*1024*1024,'Exact HTTP action bound is admitted');
  const before=calls.length;await assert.rejects(w.ByteRequest('external/action',bodyOfSize(8*1024*1024+1)),error=>error.status===413&&error.message.includes('8 MiB'));assert.equal(calls.length,before,'Oversized action is rejected atomically before fetch');
  await w.ByteRequest('upload',bodyOfSize(8*1024*1024+1));assert(calls.at(-1).url.endsWith('/upload'),'Uploads use their own larger actual HTTP bound');
  await w.ByteRequest('upload',bodyOfSize(28*1024*1024));assert.equal(calls.at(-1).bytes,28*1024*1024);
  const uploads=calls.length;await assert.rejects(w.ByteRequest('upload',bodyOfSize(28*1024*1024+1)),error=>error.status===413&&error.message.includes('28 MiB'));assert.equal(calls.length,uploads);
  console.log('PASS request bytes: actual UTF8 action8MiB/upload28MiB boundaries, equality admitted, larger whole payload rejected before network');
 }finally{dom.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

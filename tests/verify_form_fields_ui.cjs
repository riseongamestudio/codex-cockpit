const assert=require('assert/strict'),fs=require('fs'),path=require('path'),{JSDOM}=require('jsdom');
const source=fs.readFileSync(path.join(__dirname,'../app/form-fields.js'),'utf8');
function fixture(schema,options={}){
 const dom=new JSDOM('<body></body>',{runScripts:'outside-only'}),w=dom.window;let fetches=0;w.fetch=()=>{fetches++;throw Error('No schema network requests');};w.eval(source);
 const before=JSON.stringify(schema),form=w.CockdexFormFields.create({schema,...options});w.document.body.append(form.element);
 return {dom,w,form,before,fetches:()=>fetches,plain:()=>JSON.parse(JSON.stringify(form.getValue())),field(value){return [...form.element.querySelectorAll('.form-field'),form.element].filter(node=>node.dataset.path===value).at(-1);},finish(){assert.equal(JSON.stringify(schema),before,'source schema must not be mutated');dom.window.close();}};
}
function change(w,control,value){if(control.type==='checkbox')control.checked=value;else control.value=value;control.dispatchEvent(new w.Event('change',{bubbles:true}));control.dispatchEvent(new w.Event('input',{bubbles:true}));}
{
 const schema={$defs:{Address:{type:'object',required:['street','number'],properties:{street:{type:'string'},number:{type:'integer',minimum:0},unit:{type:['string','null'],default:null}},additionalProperties:false}},type:'object',required:['address','entries','enabled'],properties:{address:{$ref:'#/$defs/Address'},entries:{type:'array',minItems:1,maxItems:3,items:{type:'string'}},enabled:{type:'boolean'},optional:{type:'string'}},additionalProperties:false,default:{address:{street:'Road',number:0},entries:['one'],enabled:false}};
 const f=fixture(schema);try{
  assert.deepEqual(f.plain(),{address:{street:'Road',number:0,unit:null},entries:['one'],enabled:false});
  change(f.w,f.field('address.street').querySelector('textarea'),'Changed');
  const optional=[...f.form.element.querySelectorAll('input')].find(input=>input.getAttribute('aria-label')==='Gửi trường · optional');change(f.w,optional,true);
  assert.equal(f.plain().optional,'','optional explicit presence retains empty text');change(f.w,optional,false);assert(!Object.hasOwn(f.plain(),'optional'));
  assert.equal(f.plain().address.street,'Changed');assert.equal(f.fetches(),0);
 }finally{f.finish();}
}
{
 const f=fixture({allOf:[{type:'object',properties:{name:{type:'string'}},required:['name']},{type:'object',properties:{count:{allOf:[{type:'number',minimum:0},{type:'integer',maximum:2}]}},required:['count']}],default:{name:'Merged',count:1}});
 try{assert.deepEqual(f.plain(),{name:'Merged',count:1});const input=f.field('count').querySelector('input');assert.equal(input.step,'1');change(f.w,input,'3');assert.throws(()=>f.form.getValue(),/số|giới hạn|hợp lệ/i);}finally{f.finish();}
}
{
 const f=fixture({oneOf:[{title:'Details',type:'object',required:['text'],properties:{text:{type:'string'}},additionalProperties:false},{title:'Simple',type:'string'}]});
 try{const picker=f.form.element.querySelector(':scope > select');change(f.w,f.field('text').querySelector('textarea'),'Object draft');assert.deepEqual(f.plain(),{text:'Object draft'});change(f.w,picker,'1');change(f.w,f.field('').querySelector('textarea'),'String draft');assert.equal(f.plain(),'String draft');change(f.w,picker,'0');assert.deepEqual(f.plain(),{text:'Object draft'},'branch switch retains its DOM draft');change(f.w,picker,'1');assert.equal(f.plain(),'String draft');}finally{f.finish();}
}
{
 const f=fixture({type:'array',items:{type:'integer'},minItems:1,maxItems:2});
 try{
  const add=[...f.form.element.querySelectorAll('button')].find(button=>button.textContent==='Thêm phần tử');
  assert.throws(()=>f.form.getValue(),/số/i);change(f.w,f.field('[0]').querySelector('input'),'1');add.click();change(f.w,f.field('[1]').querySelector('input'),'2');assert.deepEqual(f.plain(),[1,2]);assert(add.disabled);
  [...f.form.element.querySelectorAll('button')].find(button=>button.textContent==='Xóa phần tử').click();assert.deepEqual(f.plain(),[2]);assert([...f.form.element.querySelectorAll('button')].filter(button=>button.textContent==='Xóa phần tử').every(button=>button.disabled));
 }finally{f.finish();}
}
{
 const f=fixture(true);
 try{
  const picker=f.form.element.querySelector(':scope > select');change(f.w,picker,'1');
  const name=f.form.element.querySelector('[aria-label="Tên trường mới"]');change(f.w,name,'__proto__');[...f.form.element.querySelectorAll('button')].find(button=>button.textContent==='Thêm trường').click();
  change(f.w,f.field('__proto__').querySelector('textarea'),'safe own value');assert.equal(f.plain().__proto__,'safe own value');assert.equal({}.polluted,undefined);
  change(f.w,picker,'2');[...f.form.element.querySelectorAll('button')].find(button=>button.textContent==='Thêm phần tử').click();change(f.w,f.field('[0]').querySelector('textarea'),'array');assert.deepEqual(f.plain(),['array']);
  change(f.w,picker,'1');assert.equal(f.plain().__proto__,'safe own value','generic JSON type picker retains object branch draft');
 }finally{f.finish();}
}
{
 const schema=JSON.parse('{"type":"object","required":["__proto__","constructor","prototype"],"properties":{"__proto__":{"type":"string","default":"own"},"constructor":{"type":"integer","default":0},"prototype":{"type":"boolean","default":false}},"additionalProperties":false}');
 const f=fixture(schema);try{const value=f.form.getValue();assert.equal(Object.getPrototypeOf(value),null);assert.deepEqual(f.plain(),JSON.parse('{"__proto__":"own","constructor":0,"prototype":false}'));assert.equal({}.own,undefined);}finally{f.finish();}
}
{
 const f=fixture({type:'object',properties:{known:{type:'string',default:'yes'}},patternProperties:{'^s_':{type:'string'}},additionalProperties:false});
 try{const name=f.form.element.querySelector('[aria-label="Tên trường mới"]');change(f.w,name,'s_extra');[...f.form.element.querySelectorAll('button')].find(button=>button.textContent==='Thêm trường').click();change(f.w,f.field('s_extra').querySelector('textarea'),'value');assert.deepEqual(f.plain(),{known:'yes',s_extra:'value'});assert(f.form.element.textContent.includes('quy tắc'));}finally{f.finish();}
}
{
 const f=fixture({$defs:{value:{$anchor:'Value',type:'string',default:'anchor'}},$ref:'#Value'});try{assert.equal(f.plain(),'anchor');}finally{f.finish();}
 const remote=fixture({$ref:'https://example.com/schema.json'});try{assert(remote.form.blocked);assert.throws(()=>remote.form.getValue(),/bên trong/i);assert.equal(remote.fetches(),0);}finally{remote.finish();}
 const never=fixture(false);try{assert(never.form.blocked);assert.throws(()=>never.form.getValue(),/Không có giá trị/);}finally{never.finish();}
}
{
 const defs=JSON.parse('{"/":{"type":"string","default":"slash-key"},"":{"":{"type":"string","default":"decoded-before-split"}},"a~b":{"type":"string","default":"tilde"},"tiếng":{"type":"string","default":"unicode"}}');
 for(const [ref,value]of [['#/$defs/~1','slash-key'],['#/$defs/%2F','decoded-before-split'],['#/$defs/a~0b','tilde'],['#/$defs/ti%E1%BA%BFng','unicode']]){
  const f=fixture({$defs:defs,$ref:ref});try{assert.equal(f.plain(),value,'URI fragment JSON Pointer: '+ref);}finally{f.finish();}
 }
 const fake=fixture({$defs:{actual:{$anchor:'Actual',type:'string',default:'real'}},examples:[{$anchor:'Actual',type:'number',default:9}],$ref:'#Actual'});
 try{assert.equal(fake.plain(),'real','literal examples cannot redefine a schema anchor');}finally{fake.finish();}
 const missing=fixture({examples:[{$anchor:'Fake',type:'string'}],$ref:'#Fake'});try{assert.throws(()=>missing.form.getValue(),/Không tìm thấy/);assert.equal(missing.fetches(),0);}finally{missing.finish();}
}
{
 const schema={$id:'https://schemas.example/root',type:'object',required:['embedded','absolute','rootAnchor'],properties:{embedded:{$ref:'./embedded'},absolute:{$ref:'https://schemas.example/embedded#/$defs/Local'},rootAnchor:{$ref:'#Name'}},additionalProperties:false,$defs:{RootName:{$anchor:'Name',type:'string',default:'root-name'},Embedded:{$id:'./embedded',type:'object',required:['local','anchor'],properties:{local:{$ref:'#/$defs/Local'},anchor:{$ref:'#Name'}},additionalProperties:false,$defs:{Local:{type:'string',default:'embedded-local'},EmbeddedName:{$anchor:'Name',type:'string',default:'embedded-name'}}}}};
 const f=fixture(schema);try{assert.deepEqual(f.plain(),{embedded:{local:'embedded-local',anchor:'embedded-name'},absolute:'embedded-local',rootAnchor:'root-name'});assert.equal(f.fetches(),0,'absolute references only resolve already supplied schema resources');}finally{f.finish();}
}
{
 const f=fixture({$defs:{Node:{type:'object',properties:{next:{$ref:'#/$defs/Node'}}}},$ref:'#/$defs/Node'},{maxDepth:3});
 try{
  assert.deepEqual(f.plain(),{});
  for(let index=0;index<4;index++){const checkbox=[...f.form.element.querySelectorAll('input')].find(input=>input.getAttribute('aria-label')==='Gửi trường · next'&&!input.checked);assert(checkbox);change(f.w,checkbox,true);}
  assert.throws(()=>f.form.getValue(),/giới hạn.*cấp/);assert(f.form.element.textContent.includes('giới hạn 3 cấp'));assert.equal(f.fetches(),0);
 }finally{f.finish();}
}
{
 const f=fixture({type:'object',properties:{a:{type:'string',default:'x'}},required:['a']});try{f.form.setReadonly();assert([...f.form.element.querySelectorAll('input,textarea,select,button')].every(control=>control.disabled));assert.equal(f.form.element.inert,true);}finally{f.finish();}
}
console.log('PASS structured generic forms: nested objects/arrays, optional presence, nullable/unions and branch drafts, allOf, refs/anchors/no network, limits and own-key pollution safety');

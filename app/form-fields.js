/* Structured controls for supplied JSON schemas. Validation remains on the original server schema. */
(()=>{'use strict';
 const own=(value,key)=>value!=null&&Object.hasOwn(value,key),object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
 const copy=value=>value===undefined?undefined:JSON.parse(JSON.stringify(value));
 const node=(tag,text,cls)=>{const element=document.createElement(tag);if(text!==undefined)element.textContent=String(text);if(cls)element.className=cls;return element;};
 const kind=value=>value===null?'null':Array.isArray(value)?'array':typeof value==='number'?(Number.isInteger(value)?'integer':'number'):typeof value==='object'?'object':typeof value;
 const titles={object:'Đối tượng',array:'Danh sách',string:'Văn bản',number:'Số',integer:'Số nguyên',boolean:'Đúng / Sai',null:'Trống (null)'};
 function create({schema,validateFormat=()=>true,maxDepth=12,maxItems=100,maxFields=300}={}){
  const documentSchema=schema,anchors=new Map(),resources=new Map(),origins=new WeakMap(),documentBase='https://cockdex.invalid/supplied-schema';let count=0;
  const error=(path,message)=>{const problem=new Error((path||'Biểu mẫu')+': '+message);problem.path=path;return problem;};
  const withoutFragment=value=>{const url=new URL(value);url.hash='';return url.href;};
  function scan(value,base=documentBase,resource=documentSchema,seen=new Set()){
   if(!object(value)||seen.has(value))return;if(seen.size>2000)throw error('Biểu mẫu','Đã đạt giới hạn 2000 nút lược đồ.');seen.add(value);
   if(typeof value.$id==='string'){try{base=new URL(value.$id,base).href;resource=value;resources.set(withoutFragment(base),value);}catch{throw error('Biểu mẫu','Mã định danh lược đồ không hợp lệ.');}}
   origins.set(value,{base,resource});
   for(const name of ['$anchor','$dynamicAnchor'])if(typeof value[name]==='string')anchors.set(new URL('#'+value[name],base).href,value);
   for(const name of ['$defs','definitions','properties','patternProperties','dependentSchemas'])if(object(value[name]))for(const child of Object.values(value[name]))scan(child,base,resource,seen);
   if(object(value.dependencies))for(const child of Object.values(value.dependencies))if(!Array.isArray(child))scan(child,base,resource,seen);
   for(const name of ['additionalProperties','additionalItems','unevaluatedProperties','unevaluatedItems','propertyNames','contains','not','if','then','else','contentSchema'])scan(value[name],base,resource,seen);
   for(const name of ['allOf','anyOf','oneOf','prefixItems'])if(Array.isArray(value[name]))for(const child of value[name])scan(child,base,resource,seen);
   if(Array.isArray(value.items))for(const child of value.items)scan(child,base,resource,seen);else scan(value.items,base,resource,seen);
  }
  resources.set(documentBase,documentSchema);let indexingError;
  try{scan(schema);}catch(problem){indexingError=problem;}
  function pointer(ref,base){
   if(typeof ref!=='string')throw error('Biểu mẫu','Tham chiếu không hợp lệ.');
   let url;try{url=new URL(ref,base);}catch{throw error('Biểu mẫu','Tham chiếu không hợp lệ.');}
   if(anchors.has(url.href))return {value:anchors.get(url.href),identity:url.href};
   const resource=resources.get(withoutFragment(url.href));if(resource===undefined)throw error('Biểu mẫu','Tham chiếu không có bên trong câu hỏi này: '+ref);
   let fragment;try{fragment=decodeURIComponent(url.hash.slice(1));}catch{throw error('Biểu mẫu','Mã hóa tham chiếu không hợp lệ.');}
   if(!fragment)return {value:resource,identity:url.href};
   if(!fragment.startsWith('/'))throw error('Biểu mẫu','Không tìm thấy tham chiếu '+ref);
   let value=resource;for(const part of fragment.slice(1).split('/')){if(/~(?:[^01]|$)/.test(part))throw error('Biểu mẫu','Tham chiếu JSON Pointer không hợp lệ.');const key=part.replace(/~1/g,'/').replace(/~0/g,'~');if(!own(value,key))throw error('Biểu mẫu','Không tìm thấy tham chiếu '+ref);value=value[key];}return {value,identity:url.href};
  }
  function merge(left,right){
   if(left===false||right===false)return false;if(left===true)return right;if(right===true)return left;
   if(!object(left)||!object(right))return right;
   const result=Object.assign(Object.create(null),left,right);
   origins.set(result,origins.get(left)||origins.get(right)||{base:documentBase,resource:documentSchema});
   if(left.properties||right.properties){result.properties=Object.assign(Object.create(null),left.properties||{});for(const [key,value]of Object.entries(right.properties||{}))result.properties[key]=own(result.properties,key)?{allOf:[result.properties[key],value]}:value;}
   if(left.required||right.required)result.required=[...new Set([...(left.required||[]),...(right.required||[])])];
   for(const name of ['minimum','minLength','minItems','minProperties'])if(left[name]!=null&&right[name]!=null)result[name]=Math.max(left[name],right[name]);
   for(const name of ['maximum','maxLength','maxItems','maxProperties'])if(left[name]!=null&&right[name]!=null)result[name]=Math.min(left[name],right[name]);
   if(left.type&&right.type){const a=Array.isArray(left.type)?left.type:[left.type],b=Array.isArray(right.type)?right.type:[right.type],types=[...new Set(a.flatMap(type=>b.includes(type)?[type]:type==='integer'&&b.includes('number')?['integer']:type==='number'&&b.includes('integer')?['integer']:[]))];result.type=types.length===1?types[0]:types;if(!types.length)return false;}
   if(left.enum&&right.enum)result.enum=left.enum.filter(value=>right.enum.some(other=>JSON.stringify(value)===JSON.stringify(other)));
   if(left.additionalProperties===false||right.additionalProperties===false)result.additionalProperties=false;
   return result;
  }
  function presentation(value,seen=new Set()){
   if(typeof value==='boolean')return value;if(!object(value))return true;
   let result=Object.assign(Object.create(null),value);
   origins.set(result,origins.get(value)||{base:documentBase,resource:documentSchema});
   if(own(result,'$ref')){const ref=pointer(result.$ref,origins.get(result).base);if(seen.has(ref.identity))throw error('Biểu mẫu','Tham chiếu lặp cần chọn một giá trị kết thúc.');const next=new Set(seen);next.add(ref.identity);delete result.$ref;result=merge(presentation(ref.value,next),result);}
   if(result!==false&&Array.isArray(result.allOf)){const branches=result.allOf;delete result.allOf;for(const branch of branches)result=merge(result,presentation(branch,seen));}
   return result;
  }
  const pathChild=(path,key)=>path?path+'.'+key:String(key||'(Tên trống)');
  function fail(path,message){const element=node('p',message,'control-error');return {element,read:()=>{throw error(path,message);},blocked:true};}
  function hints(target,value){
   if(value.description)target.append(node('p',value.description,'settings-note'));
   const parts=[];
   for(const [key,label]of [['minLength','Độ dài tối thiểu'],['maxLength','Độ dài tối đa'],['minimum','Nhỏ nhất'],['maximum','Lớn nhất'],['minItems','Số phần tử tối thiểu'],['maxItems','Số phần tử tối đa'],['minProperties','Số trường tối thiểu'],['maxProperties','Số trường tối đa']])if(value[key]!=null)parts.push(label+': '+value[key]);
   if(value.pattern)parts.push('Mẫu: '+value.pattern);if(value.format)parts.push('Định dạng: '+value.format);if(value.uniqueItems)parts.push('Các phần tử phải khác nhau');
   if(parts.length)target.append(node('p',parts.join(' · '),'settings-note'));
   const known=new Set(['type','properties','required','items','prefixItems','additionalItems','additionalProperties','patternProperties','propertyNames','minProperties','maxProperties','enum','enumNames','const','oneOf','anyOf','allOf','$ref','$defs','definitions','$schema','$id','$anchor','title','description','default','minLength','maxLength','minimum','maximum','minItems','maxItems','format','pattern','uniqueItems']);
   if(Object.keys(value).some(key=>!known.has(key)))target.append(node('p','Các điều kiện bổ sung được kiểm tra khi gửi.','settings-note'));
  }
  function matches(value,supplied){
   try{const s=presentation(supplied);if(s===false)return false;if(s===true)return true;if(own(s,'const'))return JSON.stringify(value)===JSON.stringify(s.const);if(Array.isArray(s.enum))return s.enum.some(option=>JSON.stringify(option)===JSON.stringify(value));const types=Array.isArray(s.type)?s.type:[s.type];return !s.type||types.includes(kind(value))||kind(value)==='integer'&&types.includes('number');}catch{return false;}
  }
  function build(supplied,seed,path='',depth=0){
   if(depth>maxDepth)return fail(path,'Đã đạt giới hạn '+maxDepth+' cấp. Chọn giá trị kết thúc hoặc bớt cấp lồng nhau.');
   if(++count>maxFields)return fail(path,'Biểu mẫu vượt giới hạn '+maxFields+' trường hiển thị.');
   let s;try{s=presentation(supplied);}catch(problem){return fail(path,problem.message);}
   if(s===false)return fail(path,'Không có giá trị nào hợp lệ cho trường này.');
   if(seed===undefined&&object(s)&&own(s,'default'))seed=copy(s.default);
   const root=node('section',undefined,'form-field');root.dataset.path=path;
   if(object(s))hints(root,s);
   const wrap=(element,read)=>{if(element.matches('input,select,textarea'))element.setAttribute('aria-label',s.title||path||'Giá trị');root.append(element);return {element:root,read};};
   const checkString=value=>{const length=Array.from(value).length;if(length<(s.minLength??0)||length>(s.maxLength??32000))throw error(path,'Độ dài văn bản chưa đúng giới hạn.');if(s.format&&!validateFormat(s.format,value))throw error(path,'Giá trị chưa đúng định dạng '+s.format+'.');return value;};
   if(object(s)&&own(s,'const')){root.append(node('p','Giá trị cố định'),node('code',JSON.stringify(s.const)));return {element:root,read:()=>copy(s.const)};}
   let options=object(s)&&Array.isArray(s.enum)?s.enum.map((value,index)=>({value,label:s.enumNames?.[index]??(typeof value==='string'?value:JSON.stringify(value))})):null;
   const union=object(s)&&(s.oneOf||s.anyOf);
   if(!options&&Array.isArray(union)&&union.length&&union.every(branch=>object(branch)&&own(branch,'const')))options=union.map(branch=>({value:branch.const,label:branch.title??JSON.stringify(branch.const)}));
   if(options){
    const select=node('select'),empty=node('option','Chọn…');empty.value='';select.append(empty);
    for(const [index,option]of options.entries()){const item=node('option',option.label);item.value=String(index);select.append(item);}
    const initial=options.findIndex(option=>JSON.stringify(option.value)===JSON.stringify(seed));if(initial>=0)select.value=String(initial);
    return wrap(select,()=>{if(select.value==='')throw error(path,'Chọn một giá trị.');const value=copy(options[Number(select.value)].value);if(typeof value==='string'&&object(s))checkString(value);return value;});
   }
   const types=object(s)?(Array.isArray(s.type)?s.type:s.type?[s.type]:s.properties?['object']:s.items||s.prefixItems?['array']:null):null;
   if(Array.isArray(union)||!types||types.length!==1){
    const branches=Array.isArray(union)?union:(types||['string','object','array','number','boolean','null']).map(type=>({type}));
    if(!branches.length)return fail(path,'Không có kiểu giá trị phù hợp.');
    const picker=node('select'),host=node('div',undefined,'form-branch'),built=new Map(),outer=object(s)?Object.assign(Object.create(null),s):{};
    delete outer.oneOf;delete outer.anyOf;delete outer.type;
    for(const [index,branch]of branches.entries()){const option=node('option',branch?.title||titles[branch?.type]||'Lựa chọn '+(index+1));option.value=String(index);picker.append(option);}
    let selected=Math.max(0,branches.findIndex(branch=>seed!==undefined&&matches(seed,branch)));
    function show(){selected=Number(picker.value);let child=built.get(selected);if(!child){const branch=merge(outer,branches[selected]);child=build(branch,seed,path,depth+1);built.set(selected,child);}host.replaceChildren(child.element);}
    picker.setAttribute('aria-label','Kiểu giá trị · '+(path||'Biểu mẫu'));picker.value=String(selected);picker.onchange=show;show();root.append(picker,host);
    return {element:root,read:()=>built.get(selected).read()};
   }
   const type=types[0];
   if(type==='null')return wrap(node('p','Trống (null)'),()=>null);
   if(type==='string'){
    const input=node('textarea');input.rows=s.format?1:3;input.value=typeof seed==='string'?seed:'';
    if(s.format==='email')input.inputMode='email';if(s.format==='uri')input.inputMode='url';if(s.format==='date')input.placeholder='YYYY-MM-DD';if(s.format==='date-time')input.placeholder='2026-12-12T10:00:00+07:00';
    const original=typeof seed==='string'?seed:undefined,display=input.value;let edited=false;input.oninput=()=>{edited=true;};
    return wrap(input,()=>checkString(!edited&&original!==undefined&&input.value===display?original:input.value));
   }
   if(type==='number'||type==='integer'){
    const input=node('input');input.type='number';input.step=type==='integer'?'1':'any';if(typeof seed==='number')input.value=String(seed);
    if(s.minimum!=null)input.min=s.minimum;if(s.maximum!=null)input.max=s.maximum;
    return wrap(input,()=>{const value=Number(input.value);if(input.value===''||!input.checkValidity()||!Number.isFinite(value)||type==='integer'&&!Number.isInteger(value))throw error(path,'Nhập số hợp lệ.');return value;});
   }
   if(type==='boolean'){
    const input=node('input');input.type='checkbox';input.checked=seed===true;const label=node('label');label.append(input,node('span','Có'));return wrap(label,()=>input.checked);
   }
   if(type==='array'){
    const list=node('div',undefined,'form-array'),add=node('button','Thêm phần tử'),status=node('p','','control-error'),rows=[];
    add.type='button';const limit=Math.min(maxItems,Number.isInteger(s.maxItems)?s.maxItems:maxItems),initial=Array.isArray(seed)?seed:[];
    const tuple=Array.isArray(s.prefixItems)?s.prefixItems:Array.isArray(s.items)?s.items:null;
    const itemSchema=index=>tuple?(index<tuple.length?tuple[index]:s.additionalItems??(Array.isArray(s.items)?true:s.items??true)):s.items??true;
    function controls(){add.disabled=rows.length>=limit||itemSchema(rows.length)===false;for(const row of rows)row.remove.disabled=rows.length<=(s.minItems??0);}
    function append(value){
     if(rows.length>=limit){status.textContent='Tối đa '+limit+' phần tử.';return;}
     const index=rows.length,group=node('fieldset'),legend=node('legend','Phần tử '+(index+1)),remove=node('button','Xóa phần tử'),child=build(itemSchema(index),value,path+'['+index+']',depth+1);remove.type='button';
     group.append(legend,child.element,remove);const row={group,legend,child,remove};rows.push(row);list.append(group);
     remove.onclick=()=>{const position=rows.indexOf(row);if(position<0)return;const values=rows.map(entry=>{try{return entry.child.read();}catch{return undefined;}});values.splice(position,1);for(const old of rows)count=Math.max(0,count-old.child.element.querySelectorAll('.form-field').length-(old.child.element.classList.contains('form-field')?1:0));rows.splice(0);list.replaceChildren();for(const item of values)append(item);controls();};controls();
    }
    add.onclick=()=>append(undefined);for(const value of initial.slice(0,limit))append(value);while(rows.length<Math.min(limit,s.minItems??0))append(undefined);
    if(initial.length>limit)status.textContent='Danh sách gốc vượt giới hạn '+limit+' phần tử; cần rút gọn trước khi gửi.';
    root.append(list,add,status);controls();
    return {element:root,read:()=>{if(initial.length>limit)throw error(path,'Danh sách gốc vượt giới hạn hiển thị '+limit+'.');if(rows.length<(s.minItems??0)||rows.length>(s.maxItems??maxItems))throw error(path,'Số phần tử chưa đúng giới hạn.');const values=rows.map(row=>row.child.read());if(s.uniqueItems&&new Set(values.map(value=>JSON.stringify(value))).size!==values.length)throw error(path,'Các phần tử phải khác nhau.');return values;}};
   }
   if(type==='object'){
    const fields=node('div',undefined,'form-object'),rows=new Map(),props=Object.assign(Object.create(null),s.properties||{}),required=new Set(s.required||[]),initial=object(seed)?seed:Object.create(null);
    // Conditional schemas may introduce fields; show those as optional choices.
    for(const branch of [s.then,s.else,...Object.values(s.dependentSchemas||{})])if(object(branch?.properties))for(const [key,value]of Object.entries(branch.properties))if(!own(props,key))props[key]=value;
    for(const key of required)if(!own(props,key))props[key]=object(s.additionalProperties)?s.additionalProperties:true;
    function schemaFor(key){if(own(props,key))return props[key];if(object(s.patternProperties)&&Object.keys(s.patternProperties).length)return true;return s.additionalProperties??true;}
    function append(key,value,extra=false){
     if(rows.has(key))throw error(pathChild(path,key),'Tên trường đã tồn tại.');
     if(rows.size>=Math.min(maxItems,s.maxProperties??maxItems))throw error(path,'Đã đạt giới hạn số trường hiển thị.');
     const supplied=schemaFor(key),group=node('fieldset'),legend=node('legend'),label=node('label'),present=node('input'),host=node('div');present.type='checkbox';
     const needed=required.has(key),defaultPresent=value!==undefined||object(supplied)&&own(supplied,'default');present.checked=needed||defaultPresent;present.disabled=needed;
     present.setAttribute('aria-label','Gửi trường · '+(key||'(Tên trống)'));label.append(present,node('span',(object(supplied)&&supplied.title)||key||'(Tên trống)'));legend.append(label);group.append(legend,host);
     let child;const show=()=>{host.hidden=!present.checked;if(present.checked&&!child){child=build(supplied,value,pathChild(path,key),depth+1);host.append(child.element);}};present.onchange=show;show();
     const row={present,read:()=>{if(!present.checked)return undefined;if(!child)show();return child.read();},group};rows.set(key,row);fields.append(group);
     if(extra&&!needed){const remove=node('button','Xóa trường');remove.type='button';remove.onclick=()=>{if(child)count=Math.max(0,count-child.element.querySelectorAll('.form-field').length-(child.element.classList.contains('form-field')?1:0));rows.delete(key);group.remove();};group.append(remove);}
    }
    for(const key of Object.keys(props))append(key,own(initial,key)?initial[key]:undefined);
    for(const key of Object.keys(initial))if(!rows.has(key))append(key,initial[key],true);
    root.append(fields);
    if(s.additionalProperties!==false||Object.keys(s.patternProperties||{}).length){
     const name=node('input'),add=node('button','Thêm trường'),status=node('p','','control-error');name.type='text';name.placeholder='Tên trường';name.maxLength=512;name.setAttribute('aria-label','Tên trường mới');add.type='button';
     add.onclick=()=>{try{append(name.value,undefined,true);const row=rows.get(name.value);row.present.checked=true;row.present.onchange();name.value='';status.textContent='';}catch(problem){status.textContent=problem.message;}};
     root.append(name,add,status);if(Object.keys(s.patternProperties||{}).length)root.append(node('p','Tên trường và giá trị được kiểm tra theo quy tắc của câu hỏi khi gửi.','settings-note'));
    }
    return {element:root,read:()=>{const result=Object.create(null);for(const [key,row]of rows)if(row.present.checked)result[key]=row.read();const size=Object.keys(result).length;if(size<(s.minProperties??0)||size>(s.maxProperties??maxItems))throw error(path,'Số trường chưa đúng giới hạn.');return result;}};
   }
   return fail(path,'Kiểu giá trị chưa được hỗ trợ: '+String(type));
  }
  let field;try{if(indexingError)throw indexingError;field=build(schema,undefined);}catch(problem){field=fail('',problem.message);}
  return {element:field.element,blocked:!!field.blocked,getValue:()=>field.read(),setReadonly(value=true){field.element.inert=value;for(const control of field.element.querySelectorAll('input,textarea,select,button'))control.disabled=value;}};
 }
 window.CockdexFormFields={create};
})();

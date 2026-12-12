"""Bounded oversized terminal metadata and targeted checkpoint invalidation."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import uuid

APP=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(APP))
spec=importlib.util.spec_from_file_location('oversized_terminal_fixture',APP/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
TS='2026-12-12T14:44:57.578Z'
def encode(payload,typ='response_item'):
    return (json.dumps({'timestamp':TS,'ordinal':3,'type':typ,'payload':payload},separators=(',',':'))+'\n').encode()
def call(identity='exact-call'):
    return encode({'type':'custom_tool_call','call_id':identity,'name':'exec','input':'fixture command'})
def output(identity='exact-call',subtype='custom_tool_call_output'):
    return encode({'type':subtype,'id':'fixture-output','call_id':identity,'output':[{'type':'input_text','text':'Script completed'},{'type':'input_image','image_url':'data:image/png;base64,'+'A'*(m.MAX_LINE+256)}]})
def session(path):
    s=m.Session(path,path.stat());s.read(path.stat());return s
def pending(s):return any(x['kind']=='tool_call' and not x.get('done') for x in s.timeline)
def rewrite_cache(cache,path,mutate):
    file=cache.path(path);blob=file.read_bytes();length=struct.unpack('<I',blob[40:44])[0]
    d=json.loads(blob[44:44+length]);mutate(d);meta=json.dumps(d,separators=(',',':')).encode();payload=struct.pack('<I',len(meta))+meta+blob[44+length:]
    file.write_bytes(cache.MAGIC+hashlib.sha256(payload).digest()+payload)

with tempfile.TemporaryDirectory(prefix='cockdex-oversized-terminal-') as directory:
    root=Path(directory);path=root/('rollout-'+str(uuid.uuid4())+'.jsonl')
    following=encode({'type':'message','role':'assistant','content':[{'type':'output_text','text':'next line parsed'}]})
    for subtype in ['custom_tool_call_output','function_call_output']:
        big=output(subtype=subtype);assert len(big)>m.MAX_LINE
        path.write_bytes(call()+big+following);s=session(path)
        assert not pending(s) and s.skipped==1 and s.offset==path.stat().st_size
        assert any(x['kind']=='tool_output' and 'bỏ qua' in x['text'] for x in s.timeline)
        assert any(x['kind']=='assistant' and x['text']=='next line parsed' for x in s.timeline)
        assert all(len(x.get('text',''))<1000 for x in s.timeline),'Image body materialized into transcript'
        replay,_,_=s.history();assert not pending(replay)
        assert any(x['kind']=='tool_output' and 'bỏ qua' in x['text'] for x in replay.timeline)
    for bad in [output('different-call'),
                encode({'type':'message','role':'assistant','content':[{'text':'call_id exact-call '+'A'*(m.MAX_LINE+256)}]}),
                b'{"timestamp":"'+TS.encode()+b'","type":"response_item","payload":{"type":"custom_tool_call_output","call_id":BROKEN,"output":"'+b'A'*(m.MAX_LINE+256)+b'"}}\n',
                encode({'type':'custom_tool_call_output','output':'A'*(m.MAX_LINE+256),'call_id':'exact-call'})]:
        path.write_bytes(call()+bad+following);s=session(path);assert pending(s) and s.skipped==1
    original=output()
    for invalid in [original[:-3]+b',"call_id":"different-call"}}\n',
                    original[:-3]+b',"unknown":true}}\n',
                    original[:-10]+b'\n',
                    original.replace(b'"data:image/png;base64,',b'"bad\x01data:image/png;base64,',1),
                    original.replace(b'"Script completed"',b'"broken\\qescape"',1),
                    original[:-1]+b'\xc2\xa0\n',
                    original[:-2]+b',"metadata":{"deep":'+b'['*1100+b'0'+b']'*1100+b'}}\n',
                    original.replace(b'[{"type":"input_text"',b'['*70+b'{"type":"input_text"',1)]:
        path.write_bytes(call()+invalid+following);s=session(path)
        assert pending(s) and s.skipped==1,'Malformed output/trailer falsely closed exact call'
    big=output();path.write_bytes(call()+big[:-1]);s=session(path)
    assert pending(s) and s.waiting_for_record_end and s.skipped==0
    with path.open('ab') as stream:stream.write(b'\n'+following)
    s.read(path.stat());assert not pending(s) and s.skipped==1 and not s.waiting_for_record_end
    # A bounded prefix may end inside a valid UTF8 body character. Its header
    # still proves the terminal ID; malformed header UTF8 remains rejected.
    unicode_output=(json.dumps({'timestamp':TS,'type':'response_item','payload':{
        'type':'custom_tool_call_output','call_id':'exact-call','output':'€'*(m.MAX_LINE//2)}},ensure_ascii=False,separators=(',',':'))+'\n').encode()
    while unicode_output[16383:16384] not in (b'\xe2',b'\x82'):
        unicode_output=unicode_output.replace(b'"output":"',b'"output":"A',1)
    path.write_bytes(call()+unicode_output+following);s=session(path);assert not pending(s) and s.skipped==1
    assert m.oversized_tool_output_header(b'{"timestamp":"\xff","type":"response_item","payload":{"type":"custom_tool_call_output","call_id":"exact-call","output":[') is None
    for prefix in [b'{"timestamp":"t","type":"response_item","payload":{"type":"custom_tool_call_output","call_id":"x","call_id":"exact-call","output":[',
                   b'{"timestamp":"t","type":"response_item","payload":{"type":"message","content":[{"text":"call_id exact-call output"}]}',
                   b'{"timestamp":"t","type":"response_item","payload":{"type":"custom_tool_call_output","call_id":"exact-call","other":null,"output":[']:
        assert m.oversized_tool_output_header(prefix) is None
    # Legacy vulnerable checkpoint alone is rejected; upgraded or unrelated
    # checkpoints keep their precise offsets and do not rescan all sessions.
    cache=m.SessionCache(root/'cache');path.write_bytes(call()+output('different-call'));s=session(path);cache.save(s,path.stat())
    assert cache.load(path,path.stat()) is not None
    rewrite_cache(cache,path,lambda d:d.pop('oversized_tool_output_metadata'))
    assert cache.load(path,path.stat()) is None
    s.cache_saved_offset=0;cache.save(s,path.stat())
    rewrite_cache(cache,path,lambda d:(d.pop('oversized_tool_output_metadata'),d['state'].update(skipped=0)))
    assert cache.load(path,path.stat()) is not None
    path.write_bytes(call()+output());s=session(path);cache.save(s,path.stat())
    restored=cache.load(path,path.stat());replay,_,_=restored.history();assert not pending(replay)
    monitor=m.Monitor();monitor.start=lambda:None;monitor.ensure_selected_session=lambda identity:None;monitor.files={path:restored}
    full=monitor.full_call(restored.id,'exact-call')
    assert full and full['call']['done'] and 'bỏ qua' in full['call']['output']
    rewrite_cache(cache,path,lambda d:d.pop('oversized_tool_output_metadata'))
    assert cache.load(path,path.stat()) is not None,'Old skipped cache without open calls must stay warm'
print('PASS oversized terminal: exact bounded JSON header closes matching call only, body/reordered/malformed IDs fail closed, incomplete EOF waits, next record survives, image body omitted, targeted legacy checkpoint rejection')

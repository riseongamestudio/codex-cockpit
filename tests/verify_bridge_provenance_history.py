"""Display claims across raw/cache/history projections; no live bridge source."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import uuid
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(APP))
from bridge_provenance import BridgeProvenance,VERSION
spec=importlib.util.spec_from_file_location('provenance_projection_fixture',APP/'server.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
hash_text=lambda text:hashlib.sha256(text.encode()).hexdigest()
target,carrier,author=(str(uuid.uuid4()) for _ in range(3));native='fco_history_fixture';body='Exact original body. '*400
with tempfile.TemporaryDirectory(prefix='cockdex-provenance-projection-') as temporary:
    root=Path(temporary);path=root/('rollout-'+target+'.jsonl');clock=[100.]
    row={'timestamp':'2026-12-12T15:00:00Z','type':'response_item','payload':{
        'type':'function_call_output','namespace':'codex_app','name':'send_message_to_thread','id':native,
        'output':'<codex_delegation><source_thread_id>'+carrier+'</source_thread_id><input>'+body+'</input></codex_delegation>'}}
    path.write_text(json.dumps(row)+'\n');session=m.Session(path,path.stat());session.read(path.stat())
    monitor=m.Monitor();monitor.start=lambda:None;monitor.ensure_selected_session=lambda _:None;monitor.files={path:session}
    monitor.bridge_provenance=BridgeProvenance(root/'public',clock=lambda:clock[0]);names={carrier:'Fish Sort carrier',author:'Actual Codex sender'}
    def catalog(*args):return {key:{'name':value} for key,value in names.items()}
    claim={'schema_version':1,'issuer':'bridge-claude-codex','issuer_version':VERSION,'evidence':'verified-delivery-and-native-item',
        'bridge_message_id':'original-bridge','recipient_thread_id':target,'native_message_id':native,'transport_thread_id':carrier,
        'native_text_sha256':hash_text(body.strip()),'message_sha256':hash_text(body),'sender_app':'claude','sender_id':author,'created_at':1797090000000}
    directory=root/'public'/target/hash_text(native);directory.mkdir(parents=True);record=directory/(hash_text(claim['bridge_message_id'])+'.json')
    with patch.object(m,'desktop_catalog',side_effect=catalog),patch.object(m.time,'monotonic',side_effect=lambda:clock[0]):
        negative=monitor.enrich_source_titles(list(session.timeline));assert 'author_app' not in negative[0]
        record.write_text(json.dumps(claim));clock[0]+=2
        projected=monitor.enrich_source_titles(list(session.timeline));assert projected[0]['author_app']=='claude'
        for method in [lambda:monitor.rendered_units(session),lambda:monitor.history_page(target)['entries'],
                       lambda:[monitor.chat_message(target,1,session.history_version)['message']]]:
            rows=method();assert rows[0]['author_app']=='claude' and rows[0]['source_title']=='Fish Sort carrier'
            assert rows[0]['source_thread_id']==carrier and rows[0]['author_id']==author
        assert all('author_app' not in row for row in session.timeline),'Projection mutated raw timeline'
        claim['sender_app']='codex';record.write_text(json.dumps(claim));clock[0]+=4
        projected=monitor.enrich_source_titles(list(session.timeline));assert projected[0]['author_title']=='Actual Codex sender'
        names[author]='Renamed verified sender';clock[0]+=4
        assert monitor.enrich_source_titles(list(session.timeline))[0]['author_title']=='Renamed verified sender'
        record.unlink();clock[0]+=2
        withdrawn=monitor.enrich_source_titles(projected);assert 'author_app' not in withdrawn[0] and 'author_title' not in withdrawn[0]
        assert withdrawn[0]['text']==projected[0]['text'],'Withdrawal changed original text'
    # Remove only new binding metadata from an old checkpoint. Restore upgrades
    # its bounded incoming tail using existing source offsets, not full replay.
    cache=m.SessionCache(root/'cache');cache.save(session,path.stat());cp=cache.path(path);blob=cp.read_bytes();size=struct.unpack('<I',blob[40:44])[0];data=json.loads(blob[44:44+size]);data.pop('bridge_provenance_bindings')
    for row in data['timeline']:
        row.pop('native_text_sha256',None);row.pop('recipient_thread_id',None)
    metadata=json.dumps(data).encode();payload=struct.pack('<I',len(metadata))+metadata+blob[44+size:];cp.write_bytes(cache.MAGIC+hashlib.sha256(payload).digest()+payload)
    restored=cache.load(path,path.stat());assert restored and restored.offset==session.offset and restored.entry_offsets==session.entry_offsets
    assert restored.timeline[0]['recipient_thread_id']==target and restored.timeline[0]['native_text_sha256']==hash_text(body.strip())
print('PASS provenance history: negative-cache publication, exact Claude/Codex+renamed title, raw/history/full parity, withdrawn claim strips stale author without text mutation, bounded legacy-tail binding upgrade')

"""Public display projection bindings only; no bridge tool/ledger/live files."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import uuid
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(APP))
from bridge_provenance import BridgeProvenance,VERSION,LEGACY_CONTEXT,verified_display_text
from desktop_messages import extract_incoming
target,carrier,author=(str(uuid.uuid4()) for _ in range(3));native='fco_fixture_provenance';text='Body with <script>quoted claim</script>'
digest=lambda value:hashlib.sha256(value.encode()).hexdigest()
entry={'kind':'collaborator','recipient_thread_id':target,'source_thread_id':carrier,'message_id':native,'native_text_sha256':digest(text),'text':text}

legacy = ('[From Claude Desktop session '+json.dumps(author)+'; bridge message "bridge-fixture"]\n'
          + LEGACY_CONTEXT+'\n\n'+text)
legacy_entry = {**entry,'text':legacy,'native_text_sha256':digest(legacy)}
verified = {'author_app':'claude','author_id':author,'bridge_message_id':'bridge-fixture',
            'author_provenance':'verified_bridge_projection_v1','bridge_message_sha256':digest(text)}
assert verified_display_text(legacy_entry,verified)==text
assert legacy_entry['text']==legacy,'Display projection rewrote the original item'
for bad_entry,bad_claim in [({**legacy_entry,'text_more':True},verified),
                           ({**legacy_entry,'kind':'user'},verified),
                           ({**legacy_entry,'native_text_sha256':digest('other')},verified),
                           (legacy_entry,{**verified,'bridge_message_sha256':digest(legacy)}),
                           (legacy_entry,{**verified,'author_provenance':None}),
                           (legacy_entry,{**verified,'author_id':str(uuid.uuid4())}),
                           (legacy_entry,{**verified,'bridge_message_id':'another'}),
                           (legacy_entry,{**verified,'author_app':'codex'}),
                           (entry,verified)]:
    assert verified_display_text(bad_entry,bad_claim) is None

with tempfile.TemporaryDirectory(prefix='cockdex-public-provenance-') as temporary:
    root=Path(temporary)/'v1';now=[0.0];reader=BridgeProvenance(root,clock=lambda:now[0])
    def write(**patches):
        row={'schema_version':1,'issuer':'bridge-claude-codex','issuer_version':VERSION,'evidence':'verified-delivery-and-native-item',
             'bridge_message_id':'bridge-fixture','recipient_thread_id':target,'native_message_id':native,'transport_thread_id':carrier,
             'native_text_sha256':digest(text),'message_sha256':digest(text),'sender_app':'claude','sender_id':author,'created_at':1797090000000}
        row.update(patches);directory=root/target/digest(native);directory.mkdir(parents=True,exist_ok=True)
        path=directory/(digest(row['bridge_message_id'])+'.json');path.write_text(json.dumps(row));return row,path
    assert reader.lookup(entry) is None
    row,path=write();now[0]+=2
    result=reader.lookup(entry);assert result['author_app']=='claude' and result['author_id']==author
    assert result['author_provenance']=='verified_bridge_projection_v1'
    result['author_app']='mutated';assert reader.lookup(entry)['author_app']=='claude'
    for changed in [{'recipient_thread_id':str(uuid.uuid4())},{'message_id':'different-item'},
                    {'source_thread_id':str(uuid.uuid4())},{'native_text_sha256':digest('different')},
                    {'kind':'user'},{'message_source':'cockdex_worker'}]:
        assert reader.lookup({**entry,**changed}) is None
    for changed in [{'issuer_version':'future'},{'schema_version':True},{'sender_app':'human'},
                    {'created_at':True},{'sender_id':author.upper()},{'message_sha256':'g'*64},
                    {'extra':'forbidden'},{'transport_thread_id':str(uuid.uuid4())},{'native_text_sha256':digest('wrong')}]:
        write(**changed);now[0]+=2;assert reader.lookup(entry) is None,changed
    row,path=write();path.write_text(path.read_text()[:-1]+',"sender_app":"claude"}');now[0]+=2;assert reader.lookup(entry) is None
    row,path=write();path.write_text(' '*4097);now[0]+=2;assert reader.lookup(entry) is None
    row,path=write();_,other=write(bridge_message_id='second-claim',sender_app='codex');now[0]+=2;assert reader.lookup(entry) is None
    other.unlink();now[0]+=2;assert reader.lookup(entry)
    # Reader never follows an item record link, even when linked JSON is valid.
    real=root.parent/'unrelated.json';real.write_bytes(path.read_bytes());path.unlink()
    try:
        path.symlink_to(real);now[0]+=2;assert reader.lookup(entry) is None;path.unlink()
    except OSError: pass  # Windows without symlink privilege; production guard remains.
    row,path=write();directory=path.parent
    for n in range(8):(directory/(digest('extra'+str(n))+'.json')).write_text(json.dumps(row))
    now[0]+=2;assert reader.lookup(entry) is None
    # Exact canonical input digest is computed before display truncation, using
    # existing unescape+trim semantics, not any body-supplied attribution.
    native_row={'type':'response_item','payload':{'type':'function_call_output','namespace':'codex_app','name':'send_message_to_thread','id':native,
        'output':'<codex_delegation><source_thread_id>'+carrier+'</source_thread_id><input>  '+text.replace('<','&lt;').replace('>','&gt;')+'  </input></codex_delegation>'}}
    extracted=extract_incoming(native_row);assert extracted['text']==text and extracted['native_text_sha256']==digest(text)
    assert reader.lookup({**entry,'text':'[From Claude...]'}) is None

# Actual parser and all transcript projections retain target/item/digest binding.
spec=importlib.util.spec_from_file_location('bridge_provenance_server_fixture',APP/'server.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='cockdex-provenance-history-') as temporary:
    path=Path(temporary)/('rollout-'+target+'.jsonl');native_row['timestamp']='2026-12-12T15:00:00Z'
    path.write_text(json.dumps(native_row)+'\n');session=m.Session(path,path.stat());session.read(path.stat())
    assert session.timeline[0]['recipient_thread_id']==target and session.timeline[0]['native_text_sha256']==digest(text)
    monitor=m.Monitor();monitor.files={path:session};monitor.start=lambda:None;monitor.ensure_selected_session=lambda _:None
    monitor.bridge_provenance=type('FixtureReader',(),{'lookup':lambda self,e:{'author_app':'claude','author_id':author,'author_provenance':'verified_bridge_projection_v1'} if e.get('native_text_sha256')==digest(text) else None})()
    with patch.object(m,'desktop_catalog',return_value={}):
        units=monitor.rendered_units(session);assert units[0]['author_app']=='claude' and units[0]['source_thread_id']==carrier
        history=monitor.history_page(target);assert history['entries'][0]['author_app']=='claude'
        full=monitor.chat_message(target,1,session.history_version);assert full['message']['author_app']=='claude'
    assert 'author_app' not in session.timeline[0],'Display projection mutated authoritative transcript'
print('PASS public bridge provenance: exact recipient/item/carrier/canonical digest, strict bounded records/version/IDs, conflicts/duplicates/oversize/symlinks, immutable cache, human/worker exclusion, parser/history/full-message projection without transcript mutation')

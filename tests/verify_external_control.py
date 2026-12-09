"""External gateway tests: fake adapters only; no installed Desktop/CLI contact."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import sys
import tempfile
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from external_control import ExternalControl
from external_desktop import DesktopError
from control import ControlError

DESKTOP, SHARED, QUEUE, MISSING = (str(uuid.uuid4()) for _ in range(4))
metadata = {DESKTOP: {'desktop': True}, SHARED: {'desktop': False}, QUEUE: {'desktop': False}}

class Desktop:
    def __init__(self): self.calls=[]; self.reads=[]; self.error=None
    def capabilities(self, tid):
        self.reads.append(tid)
        return {'thread_id':tid,'can_send':True,'can_respond':False,'can_interrupt':False,'reason':'Desktop text only'}
    def send(self, tid, text, operation):
        self.calls.append((tid,text,operation))
        if self.error: raise self.error
        return {'accepted':True,'thread_id':tid,'transport':'desktop'}

class Cli:
    def __init__(self): self.calls=[]; self.reads=[]; self.closed=0
    def capabilities(self, tid):
        self.reads.append(tid)
        return {'transport':'shared-cli-daemon' if tid==SHARED else 'cli-queue',
                'loaded':tid==SHARED,'send_text':True}
    def perform(self, body): self.calls.append(copy.deepcopy(body)); return {'accepted':True,'thread_id':body['thread_id']}
    def snapshot(self, **options): return {'threads':[{'id':SHARED,'status':'idle'}],'pending':[]}
    def close(self): self.closed+=1

def payload(tid=DESKTOP, action='send', transport='desktop', **extra):
    return {'thread_id':tid,'action':action,'transport':transport,'operation_id':str(uuid.uuid4()),
            **({'text':'  Exact Unicode tin nhắn\n<quoted>  '} if action=='send' else {}),**extra}

def rejected(fn, status=409):
    try: fn()
    except ControlError as error: assert error.status==status,(error.status,str(error))
    else: raise AssertionError('Unsupported command unexpectedly succeeded')

with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory); desktop=Desktop();cli=Cli()
    gateway=ExternalControl(folder,folder,'unused-fake.exe',metadata.get,desktop=desktop,cli=cli)
    assert not desktop.calls and not desktop.reads and not cli.calls and not cli.reads
    assert not list(folder.iterdir()),'Constructing the gateway must not create a command ledger or send anything'
    capabilities=gateway.capabilities(DESKTOP)
    assert capabilities['transport']=='desktop' and capabilities['can_send'] and not capabilities['can_respond']
    assert not desktop.calls and not cli.calls,'Capability reads are never writes'
    command=payload(); result=gateway.perform(command)
    assert desktop.calls==[(DESKTOP,command['text'],command['operation_id'])]
    assert not cli.calls
    assert gateway.perform(dict(reversed(list(command.items()))))==result
    assert len(desktop.calls)==1,'Same operation ID and exact payload must be replayed from the ledger'
    restarted=ExternalControl(folder,folder,'unused-fake.exe',metadata.get,desktop=desktop,cli=cli)
    assert restarted.perform(command)==result and len(desktop.calls)==1,'Deduplication must survive restart'
    rejected(lambda:restarted.perform({**command,'text':'different'}))
    rejected(lambda:restarted.perform({**command,'thread_id':SHARED}))
    assert len(desktop.calls)==1 and not cli.calls
    saved=json.loads((folder/'operations.json').read_text())
    assert saved[command['operation_id']]['state']=='complete'
    assert command['text'] not in json.dumps(saved),'The operation ledger stores a digest, not message text'
    for action in ('connect','respond','interrupt'):
        rejected(lambda action=action:gateway.perform(payload(action=action,response={'decision':'accept'})))
    rejected(lambda:gateway.perform(payload(transport='shared-cli-daemon')))
    rejected(lambda:gateway.perform(payload(MISSING)))
    assert not cli.calls and len(desktop.calls)==1,'Blocked Desktop requests must never fall back to CLI'
    shared=gateway.capabilities(SHARED)
    assert shared['can_respond'] and shared['can_interrupt'] and shared['transport']=='shared-cli-daemon'
    gateway.perform(payload(SHARED,'connect','shared-cli-daemon'))
    assert cli.calls[-1]['action']=='attach' and cli.calls[-1]['thread_id']==SHARED
    gateway.perform(payload(SHARED,'respond','shared-cli-daemon',request_key='request-exact',response={'answers':{'q':{'answers':['A']}}}))
    assert cli.calls[-1]['action']=='respond' and cli.calls[-1]['request_key']=='request-exact'
    gateway.perform(payload(QUEUE,transport='cli-queue'))
    assert cli.calls[-1]['action']=='queue' and cli.calls[-1]['thread_id']==QUEUE
    for action in ('connect','respond','interrupt'):
        before=len(cli.calls)
        rejected(lambda action=action:gateway.perform(payload(QUEUE,action,'cli-queue')))
        assert len(cli.calls)==before
    snapshot=gateway.snapshot()
    assert snapshot['threads'][0]['external'] is True and snapshot['threads'][0]['id']==SHARED
    gateway.close();assert cli.closed==1

for may_have_sent in (False,True):
    with tempfile.TemporaryDirectory() as directory:
        desktop=Desktop();cli=Cli();desktop.error=DesktopError('fake unavailable',may_have_sent=may_have_sent)
        gateway=ExternalControl(directory,directory,'unused.exe',metadata.get,desktop=desktop,cli=cli)
        command=payload()
        rejected(lambda:gateway.perform(command),504 if may_have_sent else 409)
        restarted=ExternalControl(directory,directory,'unused.exe',metadata.get,desktop=desktop,cli=cli)
        rejected(lambda:restarted.perform(command))
        assert len(desktop.calls)==1 and not cli.calls,'A failure or uncertain result cannot auto retry or change transports'

with tempfile.TemporaryDirectory() as directory:
    desktop=Desktop();cli=Cli();gateway=ExternalControl(directory,directory,'unused.exe',metadata.get,desktop=desktop,cli=cli)
    command=payload()
    with ThreadPoolExecutor(max_workers=6) as pool: results=list(pool.map(lambda _:gateway.perform(command),range(6)))
    assert all(result==results[0] for result in results) and len(desktop.calls)==1

print('PASS external gateway: no startup sends, durable operation replay/unknown guard, route pinning, blocked responses, shared attach/response, queue isolation, no fallback, concurrent deduplication')

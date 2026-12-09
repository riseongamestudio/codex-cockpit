"""Protocol fixture: emits genuine App Server wire shapes; executes no commands."""
import json
import sys
import uuid

thread_id = str(uuid.uuid4())
turn_id = None
pending = None

def emit(row):
    print(json.dumps({'jsonrpc': '2.0', **row}, ensure_ascii=True), flush=True)

def notify(method, params):
    emit({'method': method, 'params': {'threadId': thread_id, **params}})

for line in sys.stdin:
    row=json.loads(line)
    method=row.get('method')
    params=row.get('params', {})
    if not method:
        if pending:
            notify('serverRequest/resolved', {'requestId': pending})
            pending=None
            notify('item/completed', {'item': {'id':'answer', 'type':'agentMessage','text':'response='+json.dumps(row.get('result'))}, 'turnId':turn_id})
            notify('turn/completed', {'turn': {'id':turn_id,'status':'completed'}})
        continue
    if 'id' not in row:
        continue
    result={}
    if method == 'initialize': result={'userAgent':'fixture/1.0'}
    elif method in {'thread/start', 'thread/resume'}:
        if method == 'thread/resume': thread_id=params['threadId']
        result={'thread': {'id':thread_id, 'cwd':params.get('cwd','.'), 'turns':[]}}
    elif method == 'turn/start':
        turn_id=str(uuid.uuid4())
        result={'turn':{'id':turn_id,'status':'inProgress'}}
    elif method == 'turn/interrupt':
        notify('turn/completed', {'turn':{'id':turn_id,'status':'interrupted'}})
    emit({'id':row['id'],'result':result})
    if method == 'turn/start':
        value=params['input'][0]['text']
        notify('turn/started', {'turn':{'id':turn_id,'status':'inProgress'}})
        notify('item/completed', {'turnId':turn_id, 'item':{'id':str(uuid.uuid4()),'type':'userMessage','content':params['input']}})
        base={'threadId':thread_id,'turnId':turn_id,'itemId':'item-1','startedAtMs':1}
        if value=='question':
            name='item/tool/requestUserInput'
            base.update(isBlocking=True,questions=[{'id':'choice','question':'Chọn chế độ?','header':'Chế độ','options':[{'label':'A','description':'Đầu tiên'},{'label':'B','description':'Thứ hai'}]}, {'id':'free','question':'Ghi chú?','header':'Ghi chú','options':None}])
        elif value=='command':
            name='item/commandExecution/requestApproval'
            base.update(command='echo fixture only',cwd='C:\\fixture',reason='Test approval')
        elif value=='file':
            name='item/fileChange/requestApproval'
            notify('item/started', {'turnId':turn_id, 'item':{'id':'item-1','type':'fileChange','changes':[{'path':'fixture.txt','kind':{'type':'add'},'diff':'+test'}]}})
        elif value=='permissions':
            name='item/permissions/requestApproval'
            base.update(cwd='C:\\fixture',permissions={'network':{'enabled':True}, 'fileSystem':{'write':['C:\\fixture']}})
        elif value=='form':
            name='mcpServer/elicitation/request'
            base.update(serverName='fixture',mode='form',message='Test form',requestedSchema={'type':'object','properties':{'name':{'type':'string','minLength':1},'ok':{'type':'boolean'}},'required':['name']})
        elif value=='url':
            name='mcpServer/elicitation/request'
            base.update(serverName='fixture',mode='url',message='Test URL',url='https://example.com/verify')
        else:
            notify('item/agentMessage/delta',{'turnId':turn_id,'itemId':'answer','delta':'OK'})
            notify('turn/completed',{'turn':{'id':turn_id,'status':'completed'}})
            continue
        pending=str(uuid.uuid4())
        emit({'id':pending,'method':name,'params':base})

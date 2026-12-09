"""Send to existing Codex Desktop chats through its catalogued app-tools pipe.

No CLI agent, app restart, authentication-file access, hooks or private approval
emulation. App-tools is a version-sensitive local interface, capability checked
before every cached connection. Caller must authorize each actual send and keep
its durable operation ledger; this adapter never retries a submitted write.
"""
from collections import OrderedDict
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import threading
import time
import uuid

MAX_FRAME = 8 * 1024 * 1024


class DesktopError(Exception):
    def __init__(self, message, code='unavailable', may_have_sent=False):
        super().__init__(message)
        self.code, self.may_have_sent = code, may_have_sent


def _endpoint(value):
    if not isinstance(value, str) or len(value) > 4096 or any(c in value for c in '\r\n\0'):
        return None
    if re.fullmatch(r'\\\\\.\\pipe\\(?:LOCAL\\)?[^\\/]+', value, re.I) and not value.endswith(('.', ' ')):
        return value
    if os.name != 'nt' and value.startswith('/') and str(Path(value)) == value and len(os.fsencode(value)) <= 103:
        return value
    return None


def _thread(value):
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise DesktopError('Mã chat Desktop không hợp lệ', 'invalid_argument') from None


class _WindowsPipe:
    """Overlapped named-pipe IO: bounded wait, cancellation completes before free."""
    def __init__(self, path, deadline):
        from ctypes import wintypes as w
        self.w, self.deadline = w, deadline
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        class Overlapped(ctypes.Structure):
            _fields_ = [('internal', ctypes.c_size_t), ('high', ctypes.c_size_t),
                        ('offset', w.DWORD), ('offset_high', w.DWORD), ('event', w.HANDLE)]
        self.Overlapped = Overlapped
        signatures = {
            'CreateFileW': (w.HANDLE, [w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p,w.DWORD,w.DWORD,w.HANDLE]),
            'CreateEventW': (w.HANDLE,[ctypes.c_void_p,w.BOOL,w.BOOL,w.LPCWSTR]),
            'CloseHandle': (w.BOOL,[w.HANDLE]),
            'WaitForSingleObject': (w.DWORD,[w.HANDLE,w.DWORD]),
            'ReadFile': (w.BOOL,[w.HANDLE,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD),ctypes.POINTER(Overlapped)]),
            'WriteFile': (w.BOOL,[w.HANDLE,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD),ctypes.POINTER(Overlapped)]),
            'GetOverlappedResult': (w.BOOL,[w.HANDLE,ctypes.POINTER(Overlapped),ctypes.POINTER(w.DWORD),w.BOOL]),
            'CancelIoEx': (w.BOOL,[w.HANDLE,ctypes.POINTER(Overlapped)]),
        }
        for name,(result,arguments) in signatures.items():
            function=getattr(self.api,name);function.restype,function.argtypes=result,arguments
        self.handle=self.api.CreateFileW(path,0xC0000000,0,None,3,0x40000000,None)
        if self.handle == ctypes.c_void_p(-1).value:
            code=ctypes.get_last_error()
            raise DesktopError('Không kết nối được Codex Desktop', 'access_denied' if code==5 else 'unavailable')

    def io(self, data=None, size=0):
        event=self.api.CreateEventW(None,True,False,None)
        if not event:
            raise OSError('Could not allocate pipe event')
        request=self.Overlapped();request.event=event
        buffer=ctypes.create_string_buffer(data) if data is not None else ctypes.create_string_buffer(size)
        count=self.w.DWORD()
        try:
            function=self.api.WriteFile if data is not None else self.api.ReadFile
            ok=function(self.handle,buffer,len(data) if data is not None else size,ctypes.byref(count),ctypes.byref(request))
            if not ok:
                if ctypes.get_last_error()!=997:
                    raise OSError('Desktop pipe IO failed')
                remaining=max(1,int((self.deadline-time.monotonic())*1000))
                if self.api.WaitForSingleObject(event,remaining)!=0:
                    self.api.CancelIoEx(self.handle,ctypes.byref(request))
                    # Local Windows pipe IRPs complete cancellation before their
                    # OVERLAPPED/buffer can safely leave this scope.
                    self.api.GetOverlappedResult(self.handle,ctypes.byref(request),ctypes.byref(count),True)
                    raise TimeoutError('Desktop pipe timed out')
                if not self.api.GetOverlappedResult(self.handle,ctypes.byref(request),ctypes.byref(count),False):
                    raise OSError('Desktop pipe response failed')
            if count.value==0:
                raise EOFError('Desktop pipe closed')
            return count.value if data is not None else buffer.raw[:count.value]
        finally:
            self.api.CloseHandle(event)

    def sendall(self,data):
        offset=0
        while offset<len(data):
            offset+=self.io(data[offset:])

    def recv(self,size):
        return self.io(size=size)

    def close(self):
        self.api.CloseHandle(self.handle)


def pipe_rpc(endpoint, method, params, *, timeout=8, mutating=False):
    path=_endpoint(endpoint)
    if not path:
        raise DesktopError('Endpoint Desktop không hợp lệ', 'invalid_endpoint')
    request_id=str(uuid.uuid4())
    payload=json.dumps({'jsonrpc':'2.0','id':request_id,'method':method,'params':params},ensure_ascii=False,separators=(',',':')).encode()
    if len(payload)>MAX_FRAME:
        raise DesktopError('Yêu cầu Desktop quá lớn', 'invalid_argument')
    connection=None;submitted=False;deadline=time.monotonic()+timeout
    try:
        if path.startswith('\\\\'):
            if os.name!='nt':
                raise DesktopError('Named pipe yêu cầu Windows', 'unsupported_platform')
            connection=_WindowsPipe(path,deadline)
        else:
            connection=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);connection.settimeout(timeout);connection.connect(path)
        submitted=True
        connection.sendall(struct.pack('<I',len(payload))+payload)
        def read_exact(size):
            parts=[]
            while size:
                if time.monotonic()>=deadline:
                    raise TimeoutError()
                block=connection.recv(size)
                if not block:
                    raise EOFError()
                parts.append(block);size-=len(block)
            return b''.join(parts)
        while time.monotonic()<deadline:
            size=struct.unpack('<I',read_exact(4))[0]
            if not 0<size<=MAX_FRAME:
                raise ValueError('Invalid frame')
            reply=json.loads(read_exact(size))
            if not isinstance(reply,dict) or 'method' in reply or reply.get('id')!=request_id:
                continue
            if reply.get('jsonrpc')!='2.0' or ('result' in reply)==('error' in reply):
                raise ValueError('Invalid RPC response')
            if 'error' in reply:
                error=reply['error'];code=error.get('code') if isinstance(error,dict) else None
                refused=code in (-32601,-32602)
                raise DesktopError('Codex Desktop từ chối thao tác', 'request_rejected' if refused else 'desktop_error',mutating and not refused)
            return reply['result']
        raise TimeoutError()
    except DesktopError:
        raise
    except (OSError,ValueError,TypeError,EOFError,struct.error,RecursionError):
        raise DesktopError('Chưa xác định kết quả gửi; kiểm tra chat trước khi gửi lại' if mutating and submitted else 'Không đọc được kết nối Codex Desktop',
                           'delivery_unknown' if mutating and submitted else 'unavailable',mutating and submitted) from None
    finally:
        if connection is not None:
            connection.close()


class DesktopAdapter:
    def __init__(self, state_dir=None, *, env=None, rpc=pipe_rpc, clock=time.monotonic):
        source=os.environ if env is None else env
        self.env={key:source[key] for key in ('CODEX_APP_TOOLS_PIPE_PATH','CODEX_THREAD_ID',
                  'CLAUDE_CODEX_BRIDGE_STATE_DIR','CODEX_CLAUDE_BRIDGE_STATE_DIR') if key in source}
        chosen=state_dir or self.env.get('CLAUDE_CODEX_BRIDGE_STATE_DIR') or self.env.get('CODEX_CLAUDE_BRIDGE_STATE_DIR')
        self.state_dir=Path(chosen) if chosen else Path.home()/'.local/share/claude-codex-bridge'
        self.rpc,self.clock=rpc,clock
        self.lock=threading.RLock();self.catalogs={};self.operations=OrderedDict()

    def _hosts(self):
        rows=[]
        endpoint=_endpoint(self.env.get('CODEX_APP_TOOLS_PIPE_PATH'))
        if endpoint and self.env.get('CODEX_THREAD_ID'):
            rows.append({'pipePath':endpoint,'threadId':self.env['CODEX_THREAD_ID']})
        try:
            path=self.state_dir/'codex-host.json'
            if path.is_symlink() or path.stat().st_size>16384:
                raise ValueError()
            saved=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(saved,dict) or saved.get('schemaVersion')!=1:
                raise ValueError()
            rows.extend([saved,*saved.get('hosts',[])][:32])
        except (OSError,ValueError,TypeError):
            pass
        hosts=[];seen=set()
        for row in rows:
            if not isinstance(row,dict):
                continue
            pipe=_endpoint(row.get('pipePath'))
            try:context=_thread(row.get('threadId'))
            except DesktopError:continue
            if pipe and pipe not in seen:
                hosts.append({'pipePath':pipe,'threadId':context});seen.add(pipe)
        return hosts

    @staticmethod
    def _send_tool(catalog):
        for tool in catalog:
            if not isinstance(tool,dict) or tool.get('name')!='send_message_to_thread' or not isinstance(tool.get('namespace'),str):
                continue
            schema=tool.get('inputSchema')
            fields=schema.get('properties',{}) if isinstance(schema,dict) else {}
            if not isinstance(fields,dict) or not tool['namespace']:
                continue
            host=fields.get('hostId',{})
            if (all(isinstance(fields.get(key),dict) and fields[key].get('type')=='string' for key in ('threadId','prompt','hostId'))
                    and host.get('const','local')=='local'
                    and ('enum' not in host or isinstance(host['enum'],list) and 'local' in host['enum'])):
                return tool
        return None

    def _route(self):
        live=[]
        deadline=time.monotonic()+8
        hosts=self._hosts()
        if len(hosts)>4:
            raise DesktopError('Có nhiều endpoint Desktop; cần chọn đúng kết nối','ambiguous_endpoint')
        for host in hosts:
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise DesktopError('Chưa kiểm tra được hết kết nối Desktop','ambiguous_endpoint')
            pipe=host['pipePath'];cached=self.catalogs.get(pipe)
            if cached and self.clock()-cached[0]<30:
                catalog=cached[1]
            else:
                try:
                    reply=self.rpc(pipe,'tools/list',{'threadStartKind':'all'},timeout=min(4,remaining),mutating=False)
                    catalog=reply.get('tools') if isinstance(reply,dict) else None
                    if not isinstance(catalog,list) or len(catalog)>256:
                        continue
                    self.catalogs[pipe]=(self.clock(),catalog)
                    if len(self.catalogs)>16:
                        oldest=min(self.catalogs,key=lambda key:self.catalogs[key][0])
                        self.catalogs.pop(oldest,None)
                except DesktopError as error:
                    if error.code=='access_denied':
                        raise
                    continue
            tool=self._send_tool(catalog)
            if tool:live.append((host,tool))
        if len(live)>1:
            raise DesktopError('Có nhiều Codex Desktop đang mở; cần chọn đúng endpoint', 'ambiguous_endpoint')
        if not live:
            raise DesktopError('Chưa có kết nối gửi tin tới Codex Desktop', 'unavailable')
        return live[0]

    def capabilities(self, thread_id):
        target=_thread(thread_id)
        try:
            with self.lock:self._route()
            return {'thread_id':target,'source':'desktop','available':True,'can_send':True,'can_respond':False,
                    'reason':'Desktop hiện chỉ cung cấp gửi tin; chưa có API duyệt hoặc trả lời yêu cầu qua app-tools'}
        except DesktopError as error:
            return {'thread_id':target,'source':'desktop','available':False,'can_send':False,'can_respond':False,
                    'reason':str(error),'code':error.code}

    def send(self, thread_id, text, operation_id):
        target=_thread(thread_id);operation=_thread(operation_id)
        if not isinstance(text,str) or not text.strip() or len(text)>32000 or '\0' in text:
            raise DesktopError('Nội dung gửi trống hoặc quá dài', 'invalid_argument')
        try:fingerprint=hashlib.sha256((target+'\0'+text).encode()).hexdigest()
        except UnicodeError:raise DesktopError('Nội dung gửi không hợp lệ','invalid_argument') from None
        with self.lock:
            previous=self.operations.get(operation)
            if previous:
                if previous['fingerprint']!=fingerprint:
                    raise DesktopError('Mã thao tác đã dùng cho nội dung khác', 'operation_conflict')
                if previous.get('result'):
                    return dict(previous['result'])
                raise DesktopError('Thao tác này đã được gửi; kiểm tra chat trước khi gửi lại',previous['state'],previous['state']=='delivery_unknown')
            host,tool=self._route()
            if len(self.operations)>=512:
                completed=next((key for key,value in self.operations.items() if value['state']!='in_flight'),None)
                if completed is None:
                    raise DesktopError('Đang có nhiều lượt gửi chờ kết quả','busy')
                self.operations.pop(completed)
            self.operations[operation]={'fingerprint':fingerprint,'state':'in_flight'}
        try:
            reply=self.rpc(host['pipePath'],'tools/call',{
                'arguments':{'threadId':target,'hostId':'local','prompt':text},'callerSource':'codex',
                'callId':'cockpit-call-'+operation,'namespace':tool['namespace'],'threadId':host['threadId'],
                'tool':tool['name'],'turnId':'cockpit-turn-'+operation},timeout=30,mutating=True)
            if not isinstance(reply,dict) or reply.get('success') is not True or not isinstance(reply.get('contentItems'),list):
                raise DesktopError('Desktop chưa xác nhận đã tiếp nhận tin', 'delivery_unknown',True)
            result={'accepted':True,'thread_id':target,'operation_id':operation,'transport':'desktop'}
            with self.lock:self.operations[operation].update(state='accepted',result=result)
            return result
        except DesktopError as error:
            with self.lock:self.operations[operation]['state']='delivery_unknown' if error.may_have_sent else 'rejected'
            raise
        except Exception:
            with self.lock:self.operations[operation]['state']='delivery_unknown'
            raise DesktopError('Chưa xác định kết quả gửi; kiểm tra chat trước khi gửi lại','delivery_unknown',True) from None

    def respond(self, *args, **kwargs):
        raise DesktopError('Desktop chưa cung cấp API trả lời hoặc duyệt yêu cầu qua app-tools', 'unsupported')

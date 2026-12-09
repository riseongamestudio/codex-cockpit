"""Real local IPC framing against a fixture pipe; never connects to Desktop."""
import ctypes
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import struct
import sys
import threading
import time
import uuid
ROOT=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(ROOT))
from external_desktop import pipe_rpc,DesktopError
if os.name!='nt':
 print('SKIP Windows pipe fixture on non-Windows');raise SystemExit(0)
api=ctypes.WinDLL('kernel32',use_last_error=True)
for name,result,args in [
 ('CreateNamedPipeW',w.HANDLE,[w.LPCWSTR,w.DWORD,w.DWORD,w.DWORD,w.DWORD,w.DWORD,w.DWORD,ctypes.c_void_p]),
 ('ConnectNamedPipe',w.BOOL,[w.HANDLE,ctypes.c_void_p]),('CloseHandle',w.BOOL,[w.HANDLE]),
 ('ReadFile',w.BOOL,[w.HANDLE,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD),ctypes.c_void_p]),
 ('WriteFile',w.BOOL,[w.HANDLE,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD),ctypes.c_void_p])]:
 f=getattr(api,name);f.restype,f.argtypes=result,args

def fixture(mode):
 path=r'\\.\pipe\cockpit-rpc-fixture-'+str(uuid.uuid4())
 handle=api.CreateNamedPipeW(path,3,0,1,8192,8192,1000,None)
 assert handle!=ctypes.c_void_p(-1).value
 errors=[];received=[]
 def serve():
  try:
   connected=api.ConnectNamedPipe(handle,None)
   assert connected or ctypes.get_last_error()==535
   def read(size):
    parts=[]
    while size:
     data=ctypes.create_string_buffer(size);count=w.DWORD()
     assert api.ReadFile(handle,data,size,ctypes.byref(count),None) and count.value
     parts.append(data.raw[:count.value]);size-=count.value
    return b''.join(parts)
   request=json.loads(read(struct.unpack('<I',read(4))[0]));received.append(request)
   if mode=='close':return
   if mode=='timeout':time.sleep(.3);return
   def write(raw):
    count=w.DWORD();assert api.WriteFile(handle,raw,len(raw),ctypes.byref(count),None)
   if mode=='malformed':write(struct.pack('<I',0));return
   # A peer request with the same id is not the response to our call.
   events=[{'jsonrpc':'2.0','id':request['id'],'method':'fixture/question','params':{}},
           {'jsonrpc':'2.0','id':request['id'],'result':{'tools':[]}}]
   for event in events:
    raw=json.dumps(event).encode();frame=struct.pack('<I',len(raw))+raw
    for part in (frame[:1],frame[1:3],frame[3:]):write(part)
  except Exception as error:errors.append(type(error).__name__)
  finally:api.CloseHandle(handle)
 thread=threading.Thread(target=serve,daemon=True);thread.start()
 return path,thread,received,errors

path,thread,received,errors=fixture('ok')
assert pipe_rpc(path,'tools/list',{'threadStartKind':'all'},timeout=2)=={'tools':[]}
thread.join(2);assert not thread.is_alive() and not errors
assert received[0]['method']=='tools/list'
for mode in ('close','malformed','timeout'):
 path,thread,received,errors=fixture(mode);begin=time.monotonic()
 try:pipe_rpc(path,'tools/call',{'fixture':True},timeout=.1 if mode=='timeout' else 2,mutating=True)
 except DesktopError as error:assert error.may_have_sent and error.code=='delivery_unknown'
 else:raise AssertionError('Uncertain write was accepted')
 thread.join(2);assert not thread.is_alive() and not errors
 assert time.monotonic()-begin<2
print('PASS Desktop IPC fixture: fragmented frames, same-id peer request ignored, exact response, close/malformed/timeout classify uncertain; all handles/threads closed, no Desktop connection.')

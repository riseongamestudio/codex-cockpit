"""Bounded native attention/menu fixture; no backend, real chat, model or IPC."""
from pathlib import Path
import ctypes
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(ROOT))
from pet import NativePet,PetLibrary
OUTPUT=Path(__file__).resolve().parents[1]/'work/pet-attention-qa';OUTPUT.mkdir(parents=True,exist_ok=True)
report=OUTPUT/'report.json';temporary=tempfile.TemporaryDirectory(prefix='pet-attention-qa-')
pet=NativePet(PetLibrary(ROOT/'pets'),temporary.name)
pet.mutex_name='Local\\CodexCockpit.Pet.Fixture.'+str(os.getpid())
rows=[{'id':'fixture-question','title':'Chọn hướng âm nhạc cho bản preview','status':'needs_attention','unread':True,'marker':'question-1'},
      {'id':'fixture-build','title':'Đang dựng bản ABook mới','status':'running','unread':False,'marker':'work-1'}]
pet.state_supplier=lambda:{'pet_state':'needs_attention','activity':rows}
commands=[]
def command(action):
 commands.append(action)
 if action['action']=='open_thread' and len([item for item in commands if item['action']=='open_thread'])==1:
  raise RuntimeError('Không mở được hội thoại fixture. Hãy thử lại.')
 return {'accepted':True}
pet.command_supplier=command
def capture(name):
 from ctypes import wintypes
 a,b=wintypes.RECT(),wintypes.RECT();pet.api.user.GetWindowRect(pet.hwnd,ctypes.byref(a));pet.api.user.GetWindowRect(pet.panel,ctypes.byref(b))
 ImageGrab.grab(bbox=(min(a.left,b.left)-10,min(a.top,b.top)-10,max(a.right,b.right)+10,max(a.bottom,b.bottom)+10),all_screens=True).save(OUTPUT/(name+'.png'))
def sequence():
 try:
  time.sleep(3);capture('speech')
  pet.api.user.PostMessageW(pet.hwnd,0x205,0,0);time.sleep(.4);capture('dark-menu')
  pet.api.user.PostMessageW(pet.panel,0x111,101,0);time.sleep(.4)
  pet.api.user.SetWindowTextW(pet.controls['edit'],'Tạo một bản preview mới.');time.sleep(.3);capture('new-chat-context')
  pet.api.user.PostMessageW(pet.panel,0x111,102,0);time.sleep(.3)
  x,y=round(30*pet.panel_scale),round(60*pet.panel_scale);point=x|(y<<16)
  pet.api.user.PostMessageW(pet.panel,0x201,0,point);pet.api.user.PostMessageW(pet.panel,0x202,0,point)
  time.sleep(.6);capture('open-error')
  assert commands and commands[-1]=={'action':'open_thread','thread_id':'fixture-question'}
  pet.api.user.PostMessageW(pet.panel,0x201,0,point);pet.api.user.PostMessageW(pet.panel,0x202,0,point);time.sleep(.5)
  rows[0]['unread']=False;time.sleep(1.5);capture('read-cleared')
  assert pet._unread_count()==0 and not pet.last_error
  report.write_text(json.dumps({'status':'PASS','commands':commands,'error':pet.last_error,'unread_badge':pet._unread_count(),'cache_bytes':pet.cache.bytes},ensure_ascii=False,indent=2),encoding='utf-8')
 except Exception:report.write_text(json.dumps({'status':'error','error':traceback.format_exc()},indent=2))
 finally:
  if pet.hwnd:pet.api.user.PostMessageW(pet.hwnd,0x10,0,0)
threading.Thread(target=sequence,daemon=True).start()
watchdog=threading.Timer(25,lambda:pet.hwnd and pet.api.user.PostMessageW(pet.hwnd,0x10,0,0));watchdog.daemon=True;watchdog.start()
try:
 result=pet.run()
 if report.exists():
  data=json.loads(report.read_text(encoding='utf-8'));data.update(closed=True,rc=result);report.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
except Exception:report.write_text(json.dumps({'status':'error','error':traceback.format_exc()},indent=2))
finally:watchdog.cancel();temporary.cleanup()

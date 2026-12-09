"""Native attention/menu regressions without windows, actual tasks or user input."""
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]/'app';sys.path.insert(0,str(ROOT))
from pet import NativePet,PetLibrary,PetManager

with tempfile.TemporaryDirectory() as temporary:
 pet=NativePet(PetLibrary(ROOT/'pets'),temporary)
 pet.hwnd,pet.panel,pet.visible=1,2,True;pet.controls={'edit':3}
 timers=[];focus=[];commands=[]
 pet._position_panel=lambda:None
 pet.api=SimpleNamespace(user=SimpleNamespace(KillTimer=lambda *a:timers.append(('kill',a)),
  SetTimer=lambda *a:timers.append(('set',a)),ShowWindow=lambda *a:None,
  SetForegroundWindow=lambda *a:focus.append(a),SetFocus=lambda *a:None,
  InvalidateRect=lambda *a:None,PostMessageW=lambda *a:None,ReleaseCapture=lambda:None,
  SetCapture=lambda *a:None,DefWindowProcW=lambda *a:0))
 running=[{'id':'run-'+str(i),'title':'Working','status':'running','unread':True,'marker':'r'} for i in range(9)]
 pet._tray({'activity':running});assert pet.panel_mode=='bubble' and pet._unread_count()==0
 initial=len(timers);pet._tray({'activity':running});assert len(timers)==initial,'unchanged running cannot restart speech'
 pet._activate_panel('dismiss');assert pet.panel_mode==''
 question={'id':'question','title':'Choose direction','status':'needs_attention','unread':True,'marker':'q1'}
 pet._tray({'activity':[question,*running]});assert pet.bubble['id']=='question' and pet._unread_count()==1
 assert any(name=='set' and args[1]==pet.BUBBLE_TIMER and args[2]==6000 for name,args in timers)
 pet._panel_layout('chat');before=len(focus)
 blocked={'id':'blocked','title':'Inspect error','status':'blocked','unread':True,'marker':'b1'}
 pet._tray({'activity':[blocked,*running]});assert pet.panel_mode=='chat' and pet.pending_bubble['id']=='blocked' and len(focus)==before
 ready={'id':'ready','title':'Finished export','status':'ready','unread':True,'marker':'c1'}
 pet._tray({'activity':[ready,*running]});assert pet.pending_bubble['id']=='ready','one queued bubble keeps newest event'
 pet._panel_layout('');assert pet.panel_mode=='bubble' and pet.bubble['id']=='ready'
 pet._window_proc(1,0x113,pet.BUBBLE_TIMER,0);assert pet.panel_mode=='' and pet.bubble is None
 pet._tray({'activity':[ready,*running]});assert pet.panel_mode=='','same marker is announced once'
 pet._tray({'activity':[{**ready,'unread':False},*running]});assert pet._unread_count()==0
 pet._command=lambda action:commands.append(action)
 pet._panel_layout('tray')
 point=30|(60<<16);pet._panel_proc(2,0x201,0,point);pet._panel_proc(2,0x202,0,point)
 assert commands[-1]=={'action':'open_thread','thread_id':'ready'},'single click opens exact row'
 pet._panel_proc(2,0x201,0,point)
 pet.tray_rows[0]={'id':'different-row','title':'Reordered','status':'running'}
 pet._panel_proc(2,0x202,0,point)
 assert commands[-1]=={'action':'open_thread','thread_id':'ready'},'background reorder cannot retarget a pressed row'
 pet._menu();assert pet.panel_mode=='menu'
 pet._menu_action(0);assert commands[-1]=={'action':'open_settings','section':'pet'}
 assert pet._panel_dimensions()==(240,182)
 assert pet._panel_hit(30|(180<<16)) is None,'No redundant exit row below Hide pet'
 # Native command failure remains visible in the current tray, never clears a draft.
 pet.panel_mode='tray';pet.command_result=({'action':'open_thread'},{},'Fixture cannot open chat');pet.command_busy=True
 pet._window_proc(1,pet.COMMAND_READY,0,0);assert not pet.command_busy and pet.panel_status=='Fixture cannot open chat' and pet.panel_mode=='tray'
 pet.visible=False;timers.clear();pet._timer(pet.BUBBLE_TIMER,6000);assert all(name!='set' for name,args in timers)
 manager=PetManager(ROOT,Path(temporary)/'manager',lambda:{'activity':[question]});manager.secret='fixture-secret'
 row=manager.activity('fixture-secret')['activity'][0];assert row['unread'] is True and row['marker']=='q1'
 assert not pet.last_error
print('PASS native attention: dark menu routing, exact single click, unread-only badge, marker dedup, queued bubble, auto-dismiss, no hidden timers, visible open errors, metadata preservation.')

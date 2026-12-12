package com.riseon.cockdex;

import android.Manifest;
import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import android.view.View;
import android.webkit.ValueCallback;
import android.webkit.WebView;
import android.widget.GridLayout;
import android.widget.TextView;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

/** Actual external-camera fixture. Host performs all image/camera/Add taps.
 * Synthetic stale-binding checks are reported separately from real camera IO. */
final class CameraCaptureFixture {
    private final Instrumentation owner;
    private MainActivity activity;
    private WebView web;
    private final JSONObject report=new JSONObject();
    private final JSONArray stages=new JSONArray();
    private final ArrayList<Uri> owned=new ArrayList<>();
    private Uri realCapture;
    private String originalDraft;
    private int originalImages;
    CameraCaptureFixture(Instrumentation value){owner=value;}
    private Object field(Object target,String name)throws Exception{Field f=target.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(target);}
    private void set(Object target,String name,Object value)throws Exception{Field f=target.getClass().getDeclaredField(name);f.setAccessible(true);f.set(target,value);}
    private void call(String name)throws Exception{Method m=MainActivity.class.getDeclaredMethod(name);m.setAccessible(true);m.invoke(activity);}
    private void check(boolean value,String message){if(!value)throw new AssertionError(message);}
    private JSONObject eval(String source)throws Exception{
        CountDownLatch latch=new CountDownLatch(1);String[] value={"null"};
        owner.runOnMainSync(()->web.evaluateJavascript(source,result->{value[0]=result;latch.countDown();}));
        check(latch.await(5,TimeUnit.SECONDS),"Owned WebView evaluation timeout");return new JSONObject(value[0]);
    }
    private JSONObject composer()throws Exception{return eval("(()=>{const t=document.querySelector('.control-composer textarea'),b=document.querySelector('.control-attach'),r=b?.getBoundingClientRect();return{ready:!!t&&!t.disabled,images:document.querySelectorAll('.control-attachment-preview .control-attachment img').length,draft:t?.value||'',imageButton:r?{x:r.x+r.width/2,y:r.y+r.height/2}:null,dpr:devicePixelRatio}})()");}
    private JSONObject point(View view)throws Exception{Rect r=new Rect();view.getGlobalVisibleRect(r);return new JSONObject().put("x",r.centerX()).put("y",r.centerY()).put("w",r.width()).put("h",r.height());}
    private JSONObject gallery()throws Exception{
        JSONObject state=new JSONObject();owner.runOnMainSync(()->{try{
            InlineImageGallery gallery=(InlineImageGallery)field(activity,"imageGallery");
            boolean open=gallery!=null&&gallery.isOpen();state.put("open",open);
            state.put("photo_permission",hasPhotoPermission()).put("pending_capture",field(activity,"pendingCaptureUri")!=null);
            if(open){GridLayout grid=(GridLayout)field(gallery,"grid");View camera=(View)field(gallery,"cameraCell");
                state.put("grid_count",grid.getChildCount()).put("camera",point(camera)).put("camera_at_index_zero",grid.getChildAt(0)==camera);
                Set<?> selected=(Set<?>)field(gallery,"selected");state.put("selected_count",selected.size()).put("done",point((View)field(gallery,"done")));
                if(grid.getChildCount()>1){View cell=grid.getChildAt(1);TextView mark=(TextView)((android.widget.FrameLayout)cell).getChildAt(1);state.put("first_photo_selected",cell.isSelected()).put("first_photo_mark_visible",mark.getVisibility()==View.VISIBLE);}
            }
        }catch(Exception error){throw new RuntimeException(error);}});return state;
    }
    private boolean hasPhotoPermission(){
        if(Build.VERSION.SDK_INT>=33&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)==PackageManager.PERMISSION_GRANTED)return true;
        if(Build.VERSION.SDK_INT>=34&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)==PackageManager.PERMISSION_GRANTED)return true;
        return Build.VERSION.SDK_INT<=32&&activity.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)==PackageManager.PERMISSION_GRANTED;
    }
    private void record(String name,JSONObject state)throws Exception{
        state.remove("draft");String filename="cockdex-camera-"+name+".png";
        Bitmap bitmap=owner.getUiAutomation().takeScreenshot();if(bitmap!=null){try(FileOutputStream stream=new FileOutputStream(new File(owner.getTargetContext().getCacheDir(),filename))){bitmap.compress(Bitmap.CompressFormat.PNG,100,stream);}bitmap.recycle();}
        stages.put(new JSONObject().put("name",name).put("state",state).put("screenshot",filename));write();
    }
    private void write()throws Exception{report.put("stages",stages);Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-camera-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));}
    private Uri syntheticCapture()throws Exception{
        Uri uri=CaptureProvider.create(activity);owned.add(uri);
        try(ParcelFileDescriptor fd=activity.getContentResolver().openFileDescriptor(uri,"rwt");FileOutputStream stream=new FileOutputStream(fd.getFileDescriptor())){stream.write(new byte[]{(byte)255,(byte)216,(byte)255,1,2,3});}
        return uri;
    }
    private boolean exists(Uri uri){try(android.content.res.AssetFileDescriptor file=activity.getContentResolver().openAssetFileDescriptor(uri,"r")){return file!=null;}catch(Exception absent){return false;}}
    private void staleBindingChecks()throws Exception{
        Uri[] rejected={null,null};
        for(int n=0;n<2;n++){
            Uri uri=syntheticCapture();rejected[n]=uri;int mode=n;int request=0x7000+n;
            owner.runOnMainSync(()->{try{
                Object callback=field(activity,"imageCallback");
                set(activity,"pendingCaptureUri",uri);set(activity,"pendingCapturePage",web.getUrl());
                set(activity,"pendingCaptureCallback",mode==0?(ValueCallback<Uri[]>)(value)->{}:callback);
                set(activity,"pendingCaptureWeb",web);set(activity,"pendingCaptureNavigation",(Long)field(activity,"navigationGeneration")+(mode==1?1L:0L));
                set(activity,"pendingCaptureRequest",request);activity.onActivityResult(request,Activity.RESULT_OK,null);
            }catch(Exception error){throw new RuntimeException(error);}});
            check(!exists(uri),"Synthetic stale capture was not deleted");
            check(gallery().optInt("selected_count")==1,"Synthetic stale capture changed real selection");
        }
        report.put("synthetic_replaced_callback_rejected",true).put("synthetic_same_url_new_navigation_rejected",true).put("synthetic_checks_are_real_camera_evidence",false);
        Uri replacement=syntheticCapture();
        owner.runOnMainSync(()->{try{
            set(activity,"pendingCaptureUri",replacement);set(activity,"pendingCapturePage",web.getUrl());set(activity,"pendingCaptureCallback",field(activity,"imageCallback"));set(activity,"pendingCaptureWeb",web);set(activity,"pendingCaptureNavigation",field(activity,"navigationGeneration"));set(activity,"pendingCaptureRequest",0x7004);
            activity.onActivityResult(0x7003,Activity.RESULT_OK,null);
            check(replacement.equals(field(activity,"pendingCaptureUri")),"Old request consumed replacement capture");call("cancelPendingCapture");
        }catch(Exception error){throw new RuntimeException(error);}});
        check(!exists(replacement),"Replacement synthetic cleanup failed");report.put("synthetic_old_result_preserves_replacement",true);
    }
    private void cancelBindingCheck()throws Exception{
        Uri uri=syntheticCapture();boolean[] cancelled={false};
        owner.runOnMainSync(()->{try{
            ValueCallback<Uri[]> callback=value->cancelled[0]=value==null;
            set(activity,"imageCallback",callback);set(activity,"pendingCaptureUri",uri);set(activity,"pendingCapturePage",web.getUrl());set(activity,"pendingCaptureCallback",callback);set(activity,"pendingCaptureWeb",web);set(activity,"pendingCaptureNavigation",field(activity,"navigationGeneration"));set(activity,"pendingCaptureRequest",0x7002);call("cancelImagePicker");
        }catch(Exception error){throw new RuntimeException(error);}});
        check(cancelled[0]&&!exists(uri)&&field(activity,"pendingCaptureUri")==null,"Synthetic cancellation did not clear/delete binding");
        report.put("synthetic_cancelled_capture_deleted",true);
    }
    void run(){
        Instrumentation.ActivityMonitor monitor=owner.addMonitor(MainActivity.class.getName(),null,false);
        try{
            report.put("messages_sent",0).put("devtools_attached",false).put("permission_changes_by_fixture",false);
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            activity=(MainActivity)monitor.waitForActivityWithTimeout(15000);check(activity!=null,"Owned MainActivity unavailable");
            owner.runOnMainSync(()->{try{web=(WebView)field(activity,"web");}catch(Exception error){throw new RuntimeException(error);}});
            String paired=owner.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-camera-qa")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            Thread.sleep(3000);JSONObject state=composer();check(state.optBoolean("ready"),"Composer unavailable");
            originalImages=state.getInt("images");originalDraft=state.getString("draft");check(originalImages==0,"Existing image draft preserved; fixture requires empty image draft");
            report.put("original_draft_length",originalDraft.length()).put("initial_photo_permission",hasPhotoPermission());
            record("camera_ready_composer",state);
            for(int n=0;n<240&&!gallery().optBoolean("open");n++)Thread.sleep(150);
            state=gallery();check(state.optBoolean("open"),"Host did not open gallery");
            record("camera_ready_grid",state);
            for(int n=0;n<400;n++){Uri uri=(Uri)field(activity,"pendingCaptureUri");if(uri!=null){realCapture=uri;owned.add(uri);break;}Thread.sleep(150);}
            check(realCapture!=null,"Real camera intent not launched or camera unavailable");record("camera_launched",gallery());
            for(int n=0;n<600&&field(activity,"pendingCaptureUri")!=null;n++)Thread.sleep(150);
            state=gallery();check(state.optBoolean("open")&&state.optInt("selected_count")==1,"Actual camera did not return a selected photo");
            check(state.optBoolean("first_photo_selected")&&state.optBoolean("first_photo_mark_visible"),"Captured photo check mark unavailable");
            try(android.content.res.AssetFileDescriptor file=activity.getContentResolver().openAssetFileDescriptor(realCapture,"r")){check(file!=null&&file.getLength()>0,"Actual camera output empty");report.put("real_camera_output_bytes",file.getLength());}
            report.put("real_external_camera_returned_selected_photo",true).put("camera_available_without_photo_access",!state.optBoolean("photo_permission"));
            staleBindingChecks();record("photo_selected",gallery());
            for(int n=0;n<240&&composer().optInt("images")!=1;n++)Thread.sleep(150);
            check(composer().optInt("images")==1,"Host Add did not create image preview");record("camera_draft_preview",composer());
            report.put("real_camera_standard_file_callback_preview",true);
            eval("(()=>{const list=[...document.querySelectorAll('.control-attachment-preview .control-attachment img')];if(list.length===1)list[0].closest('.control-attachment').querySelector('.control-attachment-remove')?.click();return{images:document.querySelectorAll('.control-attachment-preview .control-attachment img').length}})()");
            check(composer().optInt("images")==originalImages,"Owned preview cleanup failed");check(originalDraft.equals(composer().getString("draft")),"Original text draft changed");
            cancelBindingCheck();report.put("completed",true);
        }catch(Throwable error){try{report.put("completed",false).put("error_class",error.getClass().getSimpleName()).put("error_message",String.valueOf(error.getMessage()));}catch(Exception ignored){}}
        finally{
            if(web!=null&&originalDraft!=null&&originalImages==0)try{
                JSONObject current=composer();
                if(current.optInt("images")==1&&originalDraft.equals(current.optString("draft")))eval("(()=>{document.querySelector('.control-attachment-preview .control-attachment-remove')?.click();return{cleaned:true}})()");
            }catch(Exception ignored){}
            if(activity!=null)owner.runOnMainSync(()->{try{call("cancelImagePicker");}catch(Exception ignored){}});
            for(Uri uri:owned)try{owner.getTargetContext().getContentResolver().delete(uri,null,null);}catch(Exception ignored){}
            owner.removeMonitor(monitor);try{write();}catch(Exception ignored){}Bundle result=new Bundle();result.putString("cockdex_camera_report",report.toString());owner.finish(0,result);
        }
    }
}

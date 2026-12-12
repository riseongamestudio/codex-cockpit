package com.riseon.cockdex;

import android.Manifest;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.Activity;
import android.app.Instrumentation;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.view.KeyEvent;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputContentInfo;
import android.webkit.WebView;
import android.widget.GridLayout;
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

/** Actual native attachment API/panel fixture with owned pixels; never sends a chat. */
final class NativeAttachmentsFixture {
    private final Instrumentation owner;
    private final boolean focusOnly;
    private Activity activity;
    private WebView web;
    private Uri image;
    private final JSONObject report=new JSONObject();
    private final JSONArray stages=new JSONArray();
    private int originalImages;
    private boolean grantedPhotos;
    private static final String CLIP_LABEL="Cockdex owned attachment QA";
    NativeAttachmentsFixture(Instrumentation value,boolean focused){owner=value;focusOnly=focused;}
    private Object field(Object object,String name)throws Exception{Field f=object.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(object);}
    private JSONObject eval(String expression)throws Exception{
        CountDownLatch latch=new CountDownLatch(1);String[] result={"null"};
        owner.runOnMainSync(()->web.evaluateJavascript(expression,value->{result[0]=value;latch.countDown();}));
        if(!latch.await(5,TimeUnit.SECONDS))throw new IllegalStateException("Owned evaluate timeout");return new JSONObject(result[0]);
    }
    private void check(boolean value,String message){if(!value)throw new AssertionError(message);}
    private JSONObject composer(boolean focus)throws Exception{
        return eval("(()=>{const input=document.querySelector('.control-composer textarea'),a=document.querySelector('.control-attach');if("+focus+"&&input)input.focus();const r=a?.getBoundingClientRect(),t=input?.getBoundingClientRect();return{ready:!!window.CockdexNativeAttachments,focused:document.activeElement===input,enabled:!!input&&!input.disabled,images:document.querySelectorAll('.control-attachment-preview .control-attachment img').length,imageButton:r?{x:r.x+r.width/2,y:r.y+r.height/2}:null,input:t?{x:t.x+t.width/2,y:t.y+t.height/2}:null,dpr:devicePixelRatio,viewport:{w:innerWidth,h:innerHeight}}})()");
    }
    private int images()throws Exception{return composer(false).optInt("images");}
    private void awaitImages(int expected)throws Exception{for(int n=0;n<30;n++){if(images()==expected)return;Thread.sleep(150);}throw new AssertionError("Actual attachment preview not updated");}
    private void removeOwnPreview()throws Exception{
        eval("(()=>{const images=[...document.querySelectorAll('.control-attachment-preview .control-attachment img')];if(images.length==="+(originalImages+1)+")images.at(-1).closest('.control-attachment').querySelector('.control-attachment-remove').click();return{images:document.querySelectorAll('.control-attachment-preview .control-attachment img').length};})()");awaitImages(originalImages);
    }
    private void record(String name,JSONObject value)throws Exception{
        String filename="cockdex-attachments-"+name+".png";Bitmap screen=owner.getUiAutomation().takeScreenshot();
        if(screen!=null){try(FileOutputStream output=new FileOutputStream(new File(owner.getTargetContext().getCacheDir(),filename))){screen.compress(Bitmap.CompressFormat.PNG,100,output);}screen.recycle();}
        stages.put(new JSONObject().put("name",name).put("state",value).put("screenshot",filename));write();
    }
    private void write()throws Exception{report.put("stages",stages);Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-attachments-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));}
    private JSONObject rectangle(View view)throws Exception{Rect r=new Rect();view.getGlobalVisibleRect(r);return new JSONObject().put("x",r.centerX()).put("y",r.centerY()).put("width",r.width()).put("height",r.height());}
    private JSONObject panelState()throws Exception{
        JSONObject panel=new JSONObject();owner.runOnMainSync(()->{try{Object gallery=field(activity,"imageGallery");GridLayout grid=(GridLayout)field(gallery,"grid");View done=(View)field(gallery,"done");View pane=(View)field(gallery,"panel");panel.put("inline",pane!=null).put("grid_count",grid==null?0:grid.getChildCount()).put("activity_is_main",activity instanceof MainActivity).put("remembered_keyboard_px",field(activity,"lastKeyboardHeight")).put("last_close_reason",field(gallery,"lastCloseReason")).put("callback_present",field(activity,"imageCallback")!=null);if(grid!=null&&grid.getChildCount()>1){View first=grid.getChildAt(1);panel.put("first_cell",rectangle(first));android.widget.ImageView thumbnail=(android.widget.ImageView)((android.widget.FrameLayout)first).getChildAt(0);if(thumbnail.getDrawable() instanceof android.graphics.drawable.BitmapDrawable){Bitmap b=((android.graphics.drawable.BitmapDrawable)thumbnail.getDrawable()).getBitmap();panel.put("first_bitmap_width",b.getWidth()).put("first_bitmap_height",b.getHeight());}android.widget.ScrollView scroll=(android.widget.ScrollView)grid.getParent();panel.put("grid_viewport_height",scroll.getHeight()).put("cell_height",first.getHeight());}if(done!=null)panel.put("done",rectangle(done));if(pane!=null)panel.put("panel",rectangle(pane));}catch(Exception error){throw new RuntimeException(error);}});return panel;
    }
    private void makeImage()throws Exception{
        ContentValues values=new ContentValues();values.put(MediaStore.Images.Media.DISPLAY_NAME,"Cockdex-native-owned.png");values.put(MediaStore.Images.Media.MIME_TYPE,"image/png");
        if(Build.VERSION.SDK_INT>=29){values.put(MediaStore.Images.Media.RELATIVE_PATH,"Pictures/CockdexQA");values.put(MediaStore.Images.Media.IS_PENDING,1);}
        image=owner.getTargetContext().getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI,values);check(image!=null,"Owned fixture image insert failed");
        Bitmap bitmap=Bitmap.createBitmap(768,768,Bitmap.Config.ARGB_8888);bitmap.eraseColor(Color.rgb(8,107,114));
        for(int y=0;y<768;y++)for(int x=0;x<768;x++)if((x/8+y/8)%2==0)bitmap.setPixel(x,y,Color.rgb(255,220,114));
        try(OutputStream output=owner.getTargetContext().getContentResolver().openOutputStream(image)){bitmap.compress(Bitmap.CompressFormat.PNG,100,output);}bitmap.recycle();
        if(Build.VERSION.SDK_INT>=29){values.clear();values.put(MediaStore.Images.Media.IS_PENDING,0);owner.getTargetContext().getContentResolver().update(image,values,null,null);}
    }
    void run(){
        Instrumentation.ActivityMonitor monitor=owner.addMonitor(MainActivity.class.getName(),null,false);
        try{
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));activity=monitor.waitForActivityWithTimeout(15000);check(activity!=null,"Owned Activity unavailable");
            owner.runOnMainSync(()->{try{web=(WebView)field(activity,"web");}catch(Exception error){throw new RuntimeException(error);}});
            if(Build.VERSION.SDK_INT>=33&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)!=PackageManager.PERMISSION_GRANTED){owner.getUiAutomation().grantRuntimePermission(activity.getPackageName(),Manifest.permission.READ_MEDIA_IMAGES);grantedPhotos=true;}
            String paired=owner.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-complete-attachmentsqa")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            Thread.sleep(1500);owner.runOnMainSync(()->web.reload());Thread.sleep(2500);
            JSONObject state=composer(true);check(state.optBoolean("ready")&&state.optBoolean("enabled")&&state.optBoolean("focused"),"Actual focused native receiver unavailable");originalImages=state.getInt("images");if("true".equals(((Bundle)field(owner,"arguments")).getString("cleanup_owned_gallery_preview"))&&originalImages==1){JSONObject clean=eval("(()=>{const t=document.querySelector('.control-composer textarea');if(t.value.length===0)document.querySelector('.control-attachment-remove')?.click();return{images:document.querySelectorAll('.control-attachment img').length}})()");check(clean.optInt("images")==0,"Owned failed-run preview cleanup guard failed");originalImages=0;report.put("prior_owned_preview_cleaned",true);}makeImage();
            eval("(()=>{window.__ownedAttachTap=[];const a=document.querySelector('.control-attach');for(const type of ['pointerdown','pointerup','click'])a.addEventListener(type,e=>window.__ownedAttachTap.push({type:e.type,trusted:e.isTrusted}));return{installed:true}})()");
            report.put("root_receiver_ready",true).put("original_draft_images",originalImages).put("messages_sent",0).put("devtools_attached",false);
            check(!NativeImagePaste.matches("image/png",new byte[]{1,2,3,4}),"Invalid image header accepted");check(!ClipboardWebView.contentUri(Uri.parse("file:///private.png")),"File URI accepted");
            if(!focusOnly){
            InputConnection[] connection={null};boolean[] committed={false};EditorInfo editor=new EditorInfo();
            owner.runOnMainSync(()->{web.requestFocus();connection[0]=web.onCreateInputConnection(editor);if(connection[0]!=null)committed[0]=connection[0].commitContent(new InputContentInfo(image,new android.content.ClipDescription(CLIP_LABEL,new String[]{"image/png"}),null),0,null);});
            check(committed[0],"Native InputConnection commit rejected");awaitImages(originalImages+1);record("ime-commit-preview",composer(false));report.put("input_connection_commit_verified",true).put("actual_ime_grant_flag_tested",false);removeOwnPreview();
            owner.runOnMainSync(()->((ClipboardManager)activity.getSystemService(Activity.CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newUri(activity.getContentResolver(),CLIP_LABEL,image)));
            composer(true);long now=SystemClock.uptimeMillis();owner.sendKeySync(new KeyEvent(now,now,KeyEvent.ACTION_DOWN,KeyEvent.KEYCODE_CTRL_LEFT,0));owner.sendKeySync(new KeyEvent(now,now,KeyEvent.ACTION_DOWN,KeyEvent.KEYCODE_V,0,KeyEvent.META_CTRL_ON));owner.sendKeySync(new KeyEvent(now,now,KeyEvent.ACTION_UP,KeyEvent.KEYCODE_V,0,KeyEvent.META_CTRL_ON));owner.sendKeySync(new KeyEvent(now,now,KeyEvent.ACTION_UP,KeyEvent.KEYCODE_CTRL_LEFT,0));
            awaitImages(originalImages+1);record("native-clipboard-key-preview",composer(false));report.put("native_ctrl_v_clipboard_uri_verified",true);removeOwnPreview();
            composer(true);Thread.sleep(300);record("native-context-ready",composer(false));Thread.sleep(3000);
            JSONObject menu=new JSONObject().put("visible",false);AccessibilityServiceInfo accessibility=owner.getUiAutomation().getServiceInfo();accessibility.flags|=AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS;owner.getUiAutomation().setServiceInfo(accessibility);
            for(android.view.accessibility.AccessibilityWindowInfo window:owner.getUiAutomation().getWindows()){
                AccessibilityNodeInfo tree=window.getRoot();if(tree==null)continue;
                for(String label:new String[]{"Dán ảnh","Paste","Dán"})for(AccessibilityNodeInfo node:tree.findAccessibilityNodeInfosByText(label)){
                    if(label.contentEquals(node.getText()==null?"":node.getText())||label.contentEquals(node.getContentDescription()==null?"":node.getContentDescription())){
                        Rect r=new Rect();node.getBoundsInScreen(r);if(r.width()>0&&r.height()>0&&r.centerY()<1050)menu.put("visible",true).put("label",label).put("x",r.centerX()).put("y",r.centerY());
                    }
                }
            }
            record("native-paste-menu",menu);check(menu.optBoolean("visible"),"Native image paste menu not observed");Thread.sleep(3000);awaitImages(originalImages+1);record("native-context-paste-preview",composer(false));report.put("native_floating_paste_menu_verified",true);removeOwnPreview();
            }
            composer(true);owner.runOnMainSync(()->{web.requestFocus();((android.view.inputmethod.InputMethodManager)activity.getSystemService(Activity.INPUT_METHOD_SERVICE)).showSoftInput(web,android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT);});Thread.sleep(700);record("gallery-ready-for-native-tap",composer(false));
            Thread.sleep(6000);
            JSONObject observed=panelState();observed.put("native_tap_events",eval("({events:window.__ownedAttachTap})"));record("gallery-open-for-native-selection",observed);
            Thread.sleep(10000);awaitImages(originalImages+1);record("inline-gallery-preview",composer(false));report.put("inline_gallery_standard_file_callback_verified",true);
            JSONObject draft=eval("(()=>{const b=[...document.querySelectorAll('.control-attachment-open')].at(-1),r=b.getBoundingClientRect();return{button:{x:r.x+r.width/2,y:r.y+r.height/2},dpr:devicePixelRatio}})()");record("draft-preview-ready",draft);Thread.sleep(2200);
            JSONObject viewer=eval("(()=>{const d=document.querySelector('.chat-image-viewer'),src=[...document.querySelectorAll('.control-attachment-open img')].at(-1)?.src,b=d?.querySelector('[aria-label=\"Phóng to\"]'),r=b?.getBoundingClientRect();return{open:!!d?.open,sameImage:d?.querySelector('.chat-image-stage img')?.src===src,zoomButton:r?{x:r.x+r.width/2,y:r.y+r.height/2}:null,dpr:devicePixelRatio}})()");check(viewer.optBoolean("open")&&viewer.optBoolean("sameImage"),"Draft viewer did not show exact attachment");record("draft-viewer-open",viewer);Thread.sleep(2000);
            JSONObject zoomed=eval("({zoomed:document.querySelector('.chat-image-stage img')?.style.transform.includes('scale(1.4)'),open:!!document.querySelector('.chat-image-viewer')?.open})");check(zoomed.optBoolean("zoomed"),"Draft zoom did not change scale");record("draft-viewer-zoomed",zoomed);Thread.sleep(1800);check(!eval("({open:!!document.querySelector('.chat-image-viewer')?.open})").optBoolean("open"),"Back did not close draft viewer");report.put("draft_preview_native_open_zoom_back_verified",true);removeOwnPreview();
            record("gallery-back-ready",composer(false));Thread.sleep(4000);record("gallery-back-open",panelState());Thread.sleep(1200);check(!panelState().optBoolean("inline"),"Hardware Back did not close only gallery");report.put("gallery_hardware_back_verified",true);
            record("gallery-typing-ready",composer(false));Thread.sleep(4000);JSONObject typing=panelState();typing.put("composer",composer(false));record("gallery-typing-open",typing);Thread.sleep(1500);check(!panelState().optBoolean("inline"),"Keyboard return left native gallery open");report.put("gallery_keyboard_return_closes_verified",true);report.put("completed",true);
        }catch(Throwable error){try{report.put("completed",false).put("error_class",error.getClass().getSimpleName()).put("error_message",String.valueOf(error.getMessage()));}catch(Exception ignored){}}
        finally{
            if(activity!=null)owner.runOnMainSync(()->{try{Object gallery=field(activity,"imageGallery");if(gallery instanceof InlineImageGallery)((InlineImageGallery)gallery).close(true);ClipboardManager clipboard=(ClipboardManager)activity.getSystemService(Activity.CLIPBOARD_SERVICE);ClipData clip=clipboard.getPrimaryClip();if(clip!=null&&CLIP_LABEL.contentEquals(clip.getDescription().getLabel()))clipboard.clearPrimaryClip();}catch(Exception ignored){}});
            if(image!=null)try{owner.getTargetContext().getContentResolver().delete(image,null,null);}catch(Exception ignored){}
            owner.removeMonitor(monitor);try{report.put("photos_permission_granted_by_fixture",grantedPhotos);write();}catch(Exception ignored){}Bundle result=new Bundle();result.putString("cockdex_native_attachments_report",report.toString());owner.finish(0,result);
        }
    }
}

package com.riseon.cockdex;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Bundle;
import android.view.WindowInsets;
import android.view.inputmethod.InputMethodManager;
import android.webkit.WebView;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/** One host-driven physical Send tap, with actual IME shown; no DevTools. */
final class SingleTapSendFixture {
    private final Instrumentation owner;
    private Activity activity;
    private WebView web;
    private final JSONObject report=new JSONObject();
    private final String marker="[Cockdex QA single tap Send after corrected reload] One physical Send tap with Android keyboard visible; continue current task. "+java.util.UUID.randomUUID();
    SingleTapSendFixture(Instrumentation value){owner=value;}
    private JSONObject eval(String expression)throws Exception{
        CountDownLatch done=new CountDownLatch(1);String[] value={"null"};
        owner.runOnMainSync(()->web.evaluateJavascript(expression,result->{value[0]=result;done.countDown();}));
        if(!done.await(5,TimeUnit.SECONDS))throw new IllegalStateException("Owned Java evaluation timeout");
        return new JSONObject(value[0]);
    }
    private void save()throws Exception{
        Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-single-tap-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));
    }
    private JSONObject state()throws Exception{
        JSONObject state=eval("(()=>{const t=document.querySelector('.control-composer textarea'),b=document.querySelector('.control-composer [type=submit]'),r=b?.getBoundingClientRect();return{hash:location.hash,posts:window.__singleTapQa?.posts||0,response:window.__singleTapQa?.response||null,echo:[...document.querySelectorAll('.chat-message')].filter(a=>a.textContent.includes("+JSONObject.quote(marker)+")).length,sendDisabled:!!b?.disabled,textareaEmpty:t?.value==='',button:r?{x:r.x+r.width/2,y:r.y+r.height/2}:null,dpr:devicePixelRatio,viewport:{w:innerWidth,h:innerHeight}}})()");
        owner.runOnMainSync(()->{try{WindowInsets insets=web.getRootWindowInsets();Rect frame=new Rect();web.getWindowVisibleDisplayFrame(frame);state.put("imeVisible",insets!=null&&insets.isVisible(WindowInsets.Type.ime()));}catch(Throwable ignored){}});
        return state;
    }
    void run(){
        Instrumentation.ActivityMonitor monitor=owner.addMonitor(MainActivity.class.getName(),null,false);
        try{
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));activity=monitor.waitForActivityWithTimeout(15000);
            if(activity==null)throw new IllegalStateException("Owned Activity unavailable");
            owner.runOnMainSync(()->{try{Field f=MainActivity.class.getDeclaredField("web");f.setAccessible(true);web=(WebView)f.get(activity);}catch(Exception e){throw new RuntimeException(e);}});
            String paired=owner.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-complete-nativeqa")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            Thread.sleep(3500);
            eval("(()=>{window.__singleTapCapabilityQa={pending:true};fetch('/api/control/external/capabilities?thread_id=01a25481-72e8-7611-b936-d44aebb42d0e',{credentials:'same-origin'}).then(async r=>{const c=await r.json();window.__singleTapCapabilityQa={pending:false,status:r.status,can_send:c.can_send===true,transport:c.transport||'',reason:String(c.reason||c.error||'').slice(0,300)};}).catch(()=>window.__singleTapCapabilityQa={pending:false,status:0,can_send:false,reason:'Preflight unavailable'});return{started:true};})()");
            JSONObject capability=new JSONObject();
            for(int n=0;n<50;n++){capability=eval("window.__singleTapCapabilityQa||{pending:true}");if(!capability.optBoolean("pending",true))break;Thread.sleep(100);}
            report.put("capability",capability);
            if(capability.optBoolean("pending",true)||capability.optInt("status")!=200||!capability.optBoolean("can_send"))throw new IllegalStateException("Actual root capability blocked; no Send tap allowed");
            JSONObject prepared=eval("(()=>{const t=document.querySelector('.control-composer textarea');if(!t||document.querySelectorAll('.control-attachment-preview .control-attachment').length)return{ready:false};window.__singleTapQa={draft:t.value,fetch:window.fetch,posts:0};const q=window.__singleTapQa;window.fetch=async function(...args){let observed=false;try{const v=JSON.parse(args[1]?.body||'{}');observed=v.action==='send'&&v.text==="+JSONObject.quote(marker)+";if(observed)q.posts++;}catch(e){}const r=await q.fetch.apply(this,args);if(observed){let error='',errorCode='';try{const data=await r.clone().json();error=typeof data.error==='string'?data.error:typeof data.error?.message==='string'?data.error.message:'';const code=String(data.code||data.error?.code||'');if(/^[A-Za-z0-9_-]{1,80}$/.test(code))errorCode=code;}catch(e){}if(/bearer|credential|api[_-]?key|password|token|secret/i.test(error))error='[Sensitive error omitted]';q.response={status:r.status,error:error.slice(0,300),errorCode};}return r;};t.focus();t.value="+JSONObject.quote(marker)+";t.dispatchEvent(new Event('input',{bubbles:true}));return{ready:true,originalDraftLength:q.draft.length};})()");
            report.put("prepared",prepared);
            if(!prepared.optBoolean("ready"))throw new IllegalStateException("Capability blocked, existing attachments or composer unavailable; preserved");
            owner.runOnMainSync(()->{web.requestFocus();((InputMethodManager)activity.getSystemService(Activity.INPUT_METHOD_SERVICE)).showSoftInput(web,InputMethodManager.SHOW_IMPLICIT);});
            Thread.sleep(1200);JSONObject before=state();report.put("ready",before);save();
            if(!before.optBoolean("imeVisible"))throw new IllegalStateException("Actual keyboard not visible");
            for(int n=0;n<100;n++){Thread.sleep(120);JSONObject after=state();if(after.optInt("posts")>0){report.put("immediate",after);save();Thread.sleep(1800);report.put("settled",state());break;}}
            Bitmap image=owner.getUiAutomation().takeScreenshot();try(FileOutputStream out=new FileOutputStream(new File(owner.getTargetContext().getCacheDir(),"cockdex-single-tap-native.png"))){image.compress(Bitmap.CompressFormat.PNG,100,out);}image.recycle();
            report.put("completed",report.has("settled")).put("devtools_attached",false).put("marker",marker);
        }catch(Throwable error){try{report.put("completed",false).put("error_class",error.getClass().getSimpleName()).put("error_message",error.getMessage());}catch(Exception ignored){}}
        finally{
            if(web!=null)try{report.put("restored",eval("(()=>{const q=window.__singleTapQa,t=document.querySelector('.control-composer textarea');if(!q)return{observer:false};window.fetch=q.fetch;if(t&&(t.value===''||t.value==="+JSONObject.quote(marker)+")){t.value=q.draft;t.dispatchEvent(new Event('input',{bubbles:true}));}delete window.__singleTapQa;return{observer:true};})()"));}catch(Exception ignored){}
            if(web!=null)try{eval("(()=>{delete window.__singleTapCapabilityQa;return{cleared:true};})()");}catch(Exception ignored){}
            owner.removeMonitor(monitor);try{save();}catch(Exception ignored){}Bundle result=new Bundle();result.putString("single_tap_report",report.toString());owner.finish(0,result);
        }
    }
}


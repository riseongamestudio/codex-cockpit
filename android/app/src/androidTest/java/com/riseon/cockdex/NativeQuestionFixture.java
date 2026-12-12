package com.riseon.cockdex;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.net.Uri;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.webkit.WebView;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/** Host taps one actual original async question; never creates or answers it in JS. */
final class NativeQuestionFixture {
    private final Instrumentation owner;
    private WebView web;
    private final JSONObject report=new JSONObject();
    private static final String MARKER="[Cockdex QA native reply after reload]";
    private static final String ANSWER="Đã trả lời từ máy ảo";
    NativeQuestionFixture(Instrumentation value){owner=value;}
    private JSONObject eval(String expression)throws Exception{
        CountDownLatch done=new CountDownLatch(1);String[] value={"null"};
        owner.runOnMainSync(()->web.evaluateJavascript(expression,result->{value[0]=result;done.countDown();}));
        if(!done.await(5,TimeUnit.SECONDS))throw new IllegalStateException("Owned evaluation timeout");
        return new JSONObject(value[0]);
    }
    private void save()throws Exception{
        Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-question-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));
    }
    private void screenshot(String stage)throws Exception{
        Bitmap bitmap=owner.getUiAutomation().takeScreenshot();if(bitmap==null)return;
        String name="cockdex-question023-"+stage+".png";
        try(FileOutputStream stream=new FileOutputStream(new File(owner.getTargetContext().getCacheDir(),name))){bitmap.compress(Bitmap.CompressFormat.PNG,100,stream);}bitmap.recycle();report.put(stage+"_screenshot",name);
    }
    private JSONObject state()throws Exception{
        return eval("(()=>{const matches=[...document.querySelectorAll('.control-request')].filter(n=>n.textContent.includes("+JSONObject.quote(MARKER)+"));const f=matches.length===1?matches[0]:null;const radio=f?[...f.querySelectorAll('input[type=radio]')].find(n=>n.value==="+JSONObject.quote(ANSWER)+"):null,b=f?[...f.querySelectorAll('button')].find(n=>n.textContent==='Gửi câu trả lời'):null;const point=n=>{const r=n?.getBoundingClientRect();return r?{x:r.x+r.width/2,y:r.y+r.height/2}:null},r=f?.getBoundingClientRect();return{matches:matches.length,key:f?.dataset.request||null,selected:!!radio?.checked,option:point(radio?.closest('label')||radio),send:point(b),busy:!!b?.disabled,status:f?.querySelector('.control-request-status')?.textContent||'',posts:window.__questionQa?.posts||[],dpr:devicePixelRatio,hash:location.hash,viewport:{w:innerWidth,h:innerHeight},requestBounds:r?{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom}:null,horizontalOverflow:f?f.scrollWidth>f.clientWidth+1:false,scrollContainers:f?[...function*(n){for(;n;n=n.parentElement)if(n.scrollHeight>n.clientHeight+1)yield{class:n.className,top:n.scrollTop,height:n.clientHeight,scrollHeight:n.scrollHeight};}(f)]:[]}})()");
    }
    void run(){
        Instrumentation.ActivityMonitor monitor=owner.addMonitor(MainActivity.class.getName(),null,false);
        try{
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            Activity activity=monitor.waitForActivityWithTimeout(15000);
            if(activity==null)throw new IllegalStateException("Owned Activity unavailable");
            owner.runOnMainSync(()->{try{Field f=MainActivity.class.getDeclaredField("web");f.setAccessible(true);web=(WebView)f.get(activity);}catch(Exception error){throw new RuntimeException(error);}});
            String paired=owner.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-complete-questionqa")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            JSONObject initial=null;
            for(int n=0;n<100;n++){Thread.sleep(150);try{initial=state();if(initial.optInt("matches")==1)break;}catch(Exception navigation){if(n>30)throw navigation;}}
            if(initial==null||initial.optInt("matches")!=1)throw new IllegalStateException("Exact original question unavailable");
            eval("(()=>{const f=[...document.querySelectorAll('.control-request')].find(n=>n.textContent.includes("+JSONObject.quote(MARKER)+"));f.scrollIntoView({block:'center'});const key=f.dataset.request;window.__questionQa={key,fetch:window.fetch,posts:[]};const q=window.__questionQa;window.fetch=async function(...args){const r=await q.fetch.apply(this,args);try{const b=JSON.parse(args[1]?.body||'{}');if(b.action==='respond'&&b.request_key===key){const d=await r.clone().json();q.posts.push({status:r.status,submitted:d.submitted===true,response:b.response});}}catch(e){}return r;};return{ready:true};})()");
            Thread.sleep(500);report.put("ready",state());screenshot("ready");save();
            for(int n=0;n<180;n++){Thread.sleep(120);JSONObject s=state();if(s.optBoolean("selected")){report.put("selected",s);screenshot("selected");save();break;}report.put("ready",s);save();}
            for(int n=0;n<200;n++){Thread.sleep(120);JSONObject s=state();if(s.optBoolean("selected")){report.put("selected",s);save();}if(s.optBoolean("busy")&&!report.has("busy")){report.put("busy",s);screenshot("busy");save();}if(s.optJSONArray("posts").length()>0&&s.optInt("matches")==0){report.put("settled",s);screenshot("settled");save();break;}}
            report.put("completed",report.has("settled")).put("physical_host_taps",true).put("devtools_attached",false);
        }catch(Throwable error){try{report.put("completed",false).put("error_class",error.getClass().getSimpleName()).put("error_message",error.getMessage());}catch(Exception ignored){}}
        finally{
            if(web!=null)try{eval("(()=>{if(window.__questionQa){window.fetch=window.__questionQa.fetch;delete window.__questionQa;}return{restored:true}})()");}catch(Exception ignored){}
            owner.removeMonitor(monitor);try{save();}catch(Exception ignored){}Bundle result=new Bundle();result.putString("native_question_report",report.toString());owner.finish(0,result);
        }
    }
}

package com.riseon.cockdex;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Bundle;
import android.os.Process;
import android.os.SystemClock;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.WebView;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

/** Bounded real WebView/native UI timings; no DevTools, message sends or data writes. */
final class UiuxPerfFixture {
    private final Instrumentation owner;
    private Activity activity;
    private WebView web;
    private final JSONObject report=new JSONObject();
    private final JSONArray stages=new JSONArray();
    UiuxPerfFixture(Instrumentation value){owner=value;}
    private Object field(Object object,String name)throws Exception{Field f=object.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(object);}
    private JSONObject eval(String script)throws Exception{CountDownLatch done=new CountDownLatch(1);String[] result={"null"};owner.runOnMainSync(()->web.evaluateJavascript(script,value->{result[0]=value;done.countDown();}));if(!done.await(5,TimeUnit.SECONDS))throw new AssertionError("Native evaluation timeout");return new JSONObject(result[0]);}
    private JSONObject state()throws Exception{
        JSONObject result=eval("(()=>{const t=document.querySelector('.control-composer textarea'),a=document.querySelector('.control-attach'),r=t?.getBoundingClientRect(),b=a?.getBoundingClientRect(),entries=performance.getEntriesByType('resource').filter(e=>e.name.includes('/api/'));const grouped={};for(const e of entries){const k=new URL(e.name).pathname,x=grouped[k]||={count:0,totalMs:0,maxMs:0,transfer:0};x.count++;x.totalMs+=e.duration;x.maxMs=Math.max(x.maxMs,e.duration);x.transfer+=e.transferSize||0;}return{documentReady:document.readyState,bootVisible:!!document.getElementById('boot-feedback'),composerReady:!!t&&!t.disabled,domNodes:document.getElementsByTagName('*').length,messages:document.querySelectorAll('.chat-message').length,resourceGroups:grouped,longTasks:window.__uiuxLong||[],dpr:devicePixelRatio,viewport:{w:innerWidth,h:innerHeight},input:r?{x:r.x+r.width/2,y:r.y+r.height/2}:null,imageButton:b?{x:b.x+b.width/2,y:b.y+b.height/2}:null,tapTime:window.__uiuxTap||null,documentEpoch:performance.timeOrigin,now:performance.now()}})()");
        owner.runOnMainSync(()->{try{
            View overlay=(View)field(activity,"loadingOverlay");InlineImageGallery gallery=(InlineImageGallery)field(activity,"imageGallery");WindowInsets insets=web.getRootWindowInsets();
            result.put("nativeLoadingVisible",overlay!=null&&overlay.getVisibility()==View.VISIBLE).put("galleryOpen",gallery!=null&&gallery.isOpen()).put("activityFocused",activity.hasWindowFocus()).put("imeVisible",insets!=null&&insets.isVisible(WindowInsets.Type.ime()));
            if(gallery!=null&&gallery.isOpen()){View panel=(View)field(gallery,"panel");Rect bounds=new Rect();panel.getGlobalVisibleRect(bounds);result.put("galleryBounds",new JSONObject().put("top",bounds.top).put("height",bounds.height()).put("width",bounds.width()));}
        }catch(Exception error){throw new RuntimeException(error);}});
        result.put("androidCpuMs",Process.getElapsedCpuTime()).put("androidUptimeMs",SystemClock.uptimeMillis());return result;
    }
    private void write()throws Exception{report.put("stages",stages);Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-uiux-perf-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));}
    private void record(String name,JSONObject state)throws Exception{String filename="cockdex-uiux-perf-"+name+".png";Bitmap bitmap=owner.getUiAutomation().takeScreenshot();if(bitmap!=null){try(FileOutputStream out=new FileOutputStream(new File(owner.getTargetContext().getCacheDir(),filename))){bitmap.compress(Bitmap.CompressFormat.PNG,100,out);}bitmap.recycle();}stages.put(new JSONObject().put("name",name).put("state",state).put("screenshot",filename));write();}
    private void observer()throws Exception{eval("(()=>{window.__uiuxLong=[];try{window.__uiuxObserver=new PerformanceObserver(list=>{for(const e of list.getEntries())window.__uiuxLong.push({start:e.startTime,duration:e.duration});});window.__uiuxObserver.observe({entryTypes:['longtask']});}catch(e){}document.addEventListener('pointerdown',window.__uiuxPointer=e=>{if(e.isTrusted)window.__uiuxTap={epoch:Date.now(),target:e.target.closest('.control-attach')?'image':e.target.closest('textarea')?'input':'other'};},{capture:true,passive:true});return{ready:true}})()");}
    void run(){
        Instrumentation.ActivityMonitor monitor=owner.addMonitor(MainActivity.class.getName(),null,false);
        try{
            report.put("messagesSent",0).put("devtoolsAttached",false).put("syntheticPush",false);
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));activity=monitor.waitForActivityWithTimeout(15000);if(activity==null)throw new AssertionError("Owned activity unavailable");
            owner.runOnMainSync(()->{try{web=(WebView)field(activity,"web");}catch(Exception error){throw new RuntimeException(error);}});
            String paired=owner.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-uiux-perf")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            int initialTransient=0;JSONObject current=null;for(int n=0;n<100;n++){try{current=state();if(current.optBoolean("composerReady")&&!current.optBoolean("nativeLoadingVisible"))break;}catch(Exception navigation){if(++initialTransient>4)throw navigation;}Thread.sleep(150);}
            report.put("initialTransientEvaluations",initialTransient);
            record("initial_content",current);observer();
            JSONObject before=state();Thread.sleep(8000);JSONObject after=state();report.put("foregroundIdle8s",new JSONObject().put("before",before).put("after",after));
            long began=SystemClock.uptimeMillis();owner.runOnMainSync(()->web.reload());Thread.sleep(100);record("reload_loading_100ms",new JSONObject().put("nativeReloadIssued",true));
            int transientEvaluations=0;
            for(int n=0;n<140;n++){try{current=state();if(current.optBoolean("composerReady")&&!current.optBoolean("nativeLoadingVisible")&&!current.optBoolean("bootVisible"))break;}catch(Exception navigation){if(++transientEvaluations>4)throw navigation;}Thread.sleep(100);}
            report.put("reloadTransientEvaluations",transientEvaluations);
            report.put("nativeReloadToReadyUpperMs",SystemClock.uptimeMillis()-began);record("reload_ready",current);observer();
            record("keyboard_ready",state());
            for(int n=0;n<200;n++){current=state();if(current.optBoolean("imeVisible"))break;Thread.sleep(100);}
            record("keyboard_visible",current);
            record("picker_ready",state());
            for(int n=0;n<200;n++){current=state();if(current.optBoolean("galleryOpen")&&current.optBoolean("activityFocused"))break;Thread.sleep(100);}
            record("picker_open",current);
            owner.runOnMainSync(()->{try{((InlineImageGallery)field(activity,"imageGallery")).close(true);}catch(Exception error){throw new RuntimeException(error);}});
            before=state();owner.getTargetContext().startActivity(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));Thread.sleep(8000);
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));Thread.sleep(500);after=state();
            report.put("backgroundHome8s",new JSONObject().put("before",before).put("afterResume500ms",after));record("resumed",after);report.put("completed",true);
        }catch(Throwable error){try{report.put("completed",false).put("errorClass",error.getClass().getSimpleName()).put("errorMessage",String.valueOf(error.getMessage()));}catch(Exception ignored){}}
        finally{
            if(web!=null)try{eval("(()=>{window.__uiuxObserver?.disconnect();if(window.__uiuxPointer)document.removeEventListener('pointerdown',window.__uiuxPointer,true);delete window.__uiuxPointer;delete window.__uiuxLong;delete window.__uiuxTap;return{cleaned:true}})()");}catch(Exception ignored){}
            if(activity!=null)owner.runOnMainSync(()->{try{InlineImageGallery gallery=(InlineImageGallery)field(activity,"imageGallery");if(gallery!=null)gallery.close(true);}catch(Exception ignored){}});
            owner.removeMonitor(monitor);try{write();}catch(Exception ignored){}Bundle result=new Bundle();result.putString("cockdex_uiux_perf_report",report.toString());owner.finish(0,result);
        }
    }
}

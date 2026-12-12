package com.riseon.cockdex;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

/** Actual existing message QA without DevTools, test redraws, layers or synthetic clicks. */
final class NativeMessageFixture {
    private final Instrumentation owner;
    private Activity activity;
    private WebView web;
    private final JSONObject report=new JSONObject();
    private final JSONArray stages=new JSONArray();
    private final String main="01a2687c-d9ac-7ce0-bfd0-59f0cdeb7548";
    NativeMessageFixture(Instrumentation value){owner=value;}
    private JSONObject eval(String expression)throws Exception{
        CountDownLatch done=new CountDownLatch(1);String[] value={"null"};
        owner.runOnMainSync(()->web.evaluateJavascript(expression,result->{value[0]=result;done.countDown();}));
        if(!done.await(5,TimeUnit.SECONDS))throw new IllegalStateException("Owned Java evaluation timeout");
        return new JSONObject(value[0]);
    }
    private JSONObject message(boolean scroll)throws Exception{
        return eval("(()=>{const rows=[...document.querySelectorAll('.chat-message.collaborator')].filter(a=>a.querySelector('.chat-collaborator-link')?.getAttribute('href')==='#s="+main+"');const a=window.__ownedNativeQaBody?rows.find(a=>a.querySelector('.chat-collaborator-body')?.textContent===window.__ownedNativeQaBody):rows.at(-1);if(!a){const s=document.querySelector('#controlled-detail .control-timeline,#detail .detail-scroll');if(s)s.scrollTop=0;return{found:false};}window.__ownedNativeQaBody=a.querySelector('.chat-collaborator-body')?.textContent;if("+scroll+")a.scrollIntoView({block:'center'});const b=a.querySelector('.more-button'),t=a.querySelector('.chat-collaborator-body'),r=b?.getBoundingClientRect(),ar=a.getBoundingClientRect();return{found:true,label:a.querySelector('.chat-collaborator-source')?.textContent,expanded:b?.getAttribute('aria-expanded'),textLength:t?.textContent.length,bodyHeight:t?.getBoundingClientRect().height,article:{x:ar.x,w:ar.width},button:r?{x:r.x+r.width/2,y:r.y+r.height/2}:null,dpr:devicePixelRatio,viewport:{w:innerWidth,h:innerHeight}}})()");
    }
    private void record(String name,JSONObject state)throws Exception{
        Bitmap image=owner.getUiAutomation().takeScreenshot();if(image==null)throw new IllegalStateException("Native screenshot unavailable");
        Set<Integer> colors=new HashSet<>();for(int y=70;y<image.getHeight()-70;y+=3)for(int x=0;x<image.getWidth();x+=3)colors.add(image.getPixel(x,y));
        String filename="cockdex-message-native-"+name+".png";
        try(FileOutputStream out=new FileOutputStream(new File(owner.getTargetContext().getCacheDir(),filename))){image.compress(Bitmap.CompressFormat.PNG,100,out);}image.recycle();
        stages.put(new JSONObject().put("name",name).put("native_sample_unique_colors",colors.size()).put("state",state).put("screenshot",filename));
        report.put("stages",stages);Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-message-native-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));
    }
    void run(){
        Instrumentation.ActivityMonitor monitor=owner.addMonitor(MainActivity.class.getName(),null,false);
        try{
            owner.getTargetContext().startActivity(new Intent(owner.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));activity=monitor.waitForActivityWithTimeout(15000);
            if(activity==null)throw new IllegalStateException("Owned Activity unavailable");
            owner.runOnMainSync(()->{try{Field f=MainActivity.class.getDeclaredField("web");f.setAccessible(true);web=(WebView)f.get(activity);}catch(Exception e){throw new RuntimeException(e);}});
            String paired=owner.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-complete-nativeqa")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            Thread.sleep(5000);record("cold-root",eval("({ready:document.readyState,hash:location.hash})"));
            JSONObject state=null;for(int n=0;n<12;n++){state=message(true);if(state.optBoolean("found"))break;Thread.sleep(500);}
            if(state==null||!state.optBoolean("found"))throw new IllegalStateException("Existing Main message outside loaded history");
            Thread.sleep(500);record("main-collapsed",message(false));
            // Only the host can perform the actual Android input tap. No DOM click.
            Thread.sleep(15000);record("main-after-native-tap",message(false));
            owner.runOnMainSync(()->web.reload());Thread.sleep(3000);record("native-reload",eval("({ready:document.readyState,hash:location.hash})"));
            report.put("completed",true).put("messages_sent",0).put("manual_native_invalidation",false).put("layer_changed",false).put("devtools_attached",false);
        }catch(Throwable error){try{report.put("completed",false).put("error_class",error.getClass().getSimpleName());}catch(Exception ignored){}}
        finally{owner.removeMonitor(monitor);try{report.put("stages",stages);Files.write(new File(owner.getTargetContext().getCacheDir(),"cockdex-message-native-report.json").toPath(),report.toString().getBytes(StandardCharsets.UTF_8));}catch(Exception ignored){}Bundle result=new Bundle();result.putString("cockdex_native_message_report",report.toString());owner.finish(0,result);}
    }
}

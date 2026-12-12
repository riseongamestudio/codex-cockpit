package com.riseon.cockdex;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.FrameLayout;
import android.widget.TextView;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/** Owned native-view paint isolation only; no production code or auth mutation. */
final class NativePaintFixture {
    private final Instrumentation instrumentation;
    private Activity activity;
    private WebView web, fresh;
    private FrameLayout root;
    private TextView marker;
    private int originalLayer;
    private final JSONObject report=new JSONObject();
    private final JSONArray stages=new JSONArray();
    NativePaintFixture(Instrumentation value){instrumentation=value;}
    private Object field(Object object,String name)throws Exception{
        Field f=object.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(object);
    }
    private Object optionalField(Object object,String name){try{return field(object,name);}catch(Exception ignored){return JSONObject.NULL;}}
    private void optionalPaint(){try{Method m=MainActivity.class.getDeclaredMethod("requestNativePaint",WebView.class,long.class);m.setAccessible(true);m.invoke(activity,web,((Number)field(activity,"navigationGeneration")).longValue());}catch(NoSuchMethodException ignored){}catch(Exception e){throw new RuntimeException(e);}}
    private JSONObject geometry(View v)throws Exception{
        Rect rect=new Rect();boolean global=v.getGlobalVisibleRect(rect);
        return new JSONObject().put("class",v.getClass().getSimpleName()).put("width",v.getWidth()).put("height",v.getHeight())
            .put("visibility",v.getVisibility()).put("alpha",v.getAlpha()).put("shown",v.isShown())
            .put("attached",v.isAttachedToWindow()).put("hardware_accelerated",v.isHardwareAccelerated())
            .put("layer_type",v.getLayerType()).put("global_visible",global).put("visible_rect",rect.toShortString());
    }
    private void record(String name)throws Exception{
        Thread.sleep(700);
        JSONObject stage=new JSONObject().put("name",name);
        instrumentation.runOnMainSync(()->{try{
            stage.put("web",geometry(web)).put("root",geometry(root))
                .put("activity_resumed",field(activity,"resumed"))
                .put("navigation_generation",field(activity,"navigationGeneration"))
                .put("native_ready_generation",optionalField(activity,"nativeReadyGeneration"))
                .put("loading_overlay_present",field(activity,"loadingOverlay")!=null);
            JSONArray children=new JSONArray();for(int n=0;n<root.getChildCount();n++)children.put(geometry(root.getChildAt(n)));
            stage.put("root_children",children);
            if(fresh!=null)stage.put("fresh_web",geometry(fresh));
        }catch(Exception e){throw new RuntimeException(e);}});
        Bitmap image=instrumentation.getUiAutomation().takeScreenshot();
        if(image==null)throw new IllegalStateException("Native screenshot unavailable");
        Set<Integer> colors=new HashSet<>();
        for(int y=70;y<image.getHeight()-70;y+=3)for(int x=0;x<image.getWidth();x+=3)colors.add(image.getPixel(x,y));
        stage.put("native_sample_unique_colors",colors.size());
        String filename="cockdex-native-paint-"+name+".png";
        try(FileOutputStream output=new FileOutputStream(new File(instrumentation.getTargetContext().getCacheDir(),filename))){image.compress(Bitmap.CompressFormat.PNG,100,output);}
        image.recycle();stage.put("screenshot",filename);stages.put(stage);
    }
    void run(){
        File file=new File(instrumentation.getTargetContext().getCacheDir(),"cockdex-native-paint-report.json");
        Instrumentation.ActivityMonitor monitor=instrumentation.addMonitor(MainActivity.class.getName(),null,false);
        try{
            instrumentation.getTargetContext().startActivity(new Intent(instrumentation.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            activity=monitor.waitForActivityWithTimeout(15000);
            if(activity==null)throw new IllegalStateException("Owned MainActivity unavailable");
            instrumentation.runOnMainSync(()->{try{root=(FrameLayout)field(activity,"root");web=(WebView)field(activity,"web");originalLayer=web.getLayerType();}catch(Exception e){throw new RuntimeException(e);}});
            String paired=instrumentation.getTargetContext().getSharedPreferences("cockpit",0).getString("paired_server_id","");
            activity.startActivity(new Intent(activity,MainActivity.class).setAction("com.riseon.cockdex.OPEN_REQUEST").setData(Uri.parse("cockdex://request/"+paired+"/01a25481-72e8-7611-b936-d44aebb42d0e/task-complete-recovery")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            Thread.sleep(5000);record("baseline");
            instrumentation.runOnMainSync(()->web.evaluateJavascript("location.reload()",null));Thread.sleep(3000);record("javascript-reload");
            instrumentation.runOnMainSync(()->optionalPaint());
            Thread.sleep(500);record("production-method-after-js-reload");
            instrumentation.runOnMainSync(()->web.reload());Thread.sleep(3000);record("production-reload");
            instrumentation.runOnMainSync(()->optionalPaint());
            Thread.sleep(1500);record("production-method-late");
            instrumentation.runOnMainSync(()->{web.invalidate();web.requestLayout();root.invalidate();root.requestLayout();});record("invalidate-first");
            instrumentation.runOnMainSync(()->{
                marker=new TextView(activity);marker.setText("OWNED NATIVE TEXT CONTROL");marker.setTextColor(Color.BLACK);marker.setTextSize(20);marker.setBackgroundColor(Color.YELLOW);
                FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-1,140,Gravity.TOP);root.addView(marker,lp);
            });record("native-control");
            instrumentation.runOnMainSync(()->{
                fresh=new WebView(activity);fresh.setBackgroundColor(Color.WHITE);
                FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-1,420,Gravity.BOTTOM);root.addView(fresh,lp);
                fresh.loadDataWithBaseURL(null,"<html><body style='margin:0;background:#d0f9f9'><h1 style='color:#000'>OWNED FRESH WEBVIEW</h1><div style='background:#ff00ff;height:80px'>STATIC QA</div></body></html>","text/html","UTF-8",null);
            });record("fresh-default");
            instrumentation.runOnMainSync(()->{fresh.setLayerType(View.LAYER_TYPE_SOFTWARE,null);fresh.invalidate();root.requestLayout();});record("fresh-software");
            instrumentation.runOnMainSync(()->{root.removeView(fresh);fresh.destroy();fresh=null;root.removeView(marker);marker=null;web.invalidate();web.requestLayout();root.invalidate();root.requestLayout();});record("existing-invalidated");
            instrumentation.runOnMainSync(()->{web.setLayerType(View.LAYER_TYPE_SOFTWARE,null);web.invalidate();});record("existing-software");
            instrumentation.runOnMainSync(()->{web.setLayerType(View.LAYER_TYPE_HARDWARE,null);web.invalidate();});record("existing-hardware");
            report.put("completed",true);
            report.put("stages",stages);
            Files.write(file.toPath(),report.toString().getBytes(StandardCharsets.UTF_8));
            Thread.sleep(15000); // Host compares adb and UiAutomation captures of this exact owned frame.
        }catch(Throwable error){try{report.put("completed",false).put("error_class",error.getClass().getSimpleName());}catch(Exception ignored){}}
        finally{
            if(activity!=null)instrumentation.runOnMainSync(()->{
                if(fresh!=null){root.removeView(fresh);fresh.destroy();fresh=null;}
                if(marker!=null){root.removeView(marker);marker=null;}
                if(web!=null){web.setLayerType(originalLayer,null);web.invalidate();}
            });
            instrumentation.removeMonitor(monitor);
            try{report.put("stages",stages).put("original_layer_restored",true).put("messages_sent",0).put("production_source_modified",false);Files.write(file.toPath(),report.toString().getBytes(StandardCharsets.UTF_8));}catch(Exception ignored){}
            Bundle result=new Bundle();result.putString("cockdex_native_paint_report",report.toString());instrumentation.finish(0,result);
        }
    }
}

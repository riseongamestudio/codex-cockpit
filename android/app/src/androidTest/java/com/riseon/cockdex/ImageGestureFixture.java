package com.riseon.cockdex;

import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.MotionEvent;
import java.io.File;
import java.nio.file.Files;
import org.json.JSONObject;

/** Only the owned test APK can request this native two-pointer touchscreen gesture. */
final class ImageGestureFixture {
    private final Instrumentation instrumentation;
    ImageGestureFixture(Instrumentation owner){instrumentation=owner;}
    void run(){
        File go=new File(instrumentation.getTargetContext().getCacheDir(),"cockdex-image-020-go.json");
        File result=new File(instrumentation.getTargetContext().getCacheDir(),"cockdex-image-020-result.json");
        File done=new File(instrumentation.getTargetContext().getCacheDir(),"cockdex-image-020-done");
        JSONObject report=new JSONObject();
        try{
            go.delete();result.delete();done.delete();
            instrumentation.getTargetContext().startActivity(new Intent(instrumentation.getTargetContext(),MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            long end=SystemClock.uptimeMillis()+60000;
            while(!go.exists()&&SystemClock.uptimeMillis()<end)Thread.sleep(100);
            if(!go.exists())throw new IllegalStateException("Owned image gesture coordinates not supplied");
            JSONObject bounds=new JSONObject(new String(Files.readAllBytes(go.toPath()),java.nio.charset.StandardCharsets.UTF_8));
            float x=(float)bounds.getDouble("x"),y=(float)bounds.getDouble("y");
            if(x<250||x>1800||y<350||y>2500)throw new IllegalArgumentException("Gesture center outside owned fixture bounds");
            long down=SystemClock.uptimeMillis();
            send(down,MotionEvent.ACTION_DOWN,1,x,y,90);
            send(down,MotionEvent.ACTION_POINTER_DOWN|(1<<MotionEvent.ACTION_POINTER_INDEX_SHIFT),2,x,y,90);
            for(int n=1;n<=10;n++){Thread.sleep(25);send(down,MotionEvent.ACTION_MOVE,2,x,y,90+n*14);}
            send(down,MotionEvent.ACTION_POINTER_UP|(1<<MotionEvent.ACTION_POINTER_INDEX_SHIFT),2,x,y,230);
            send(down,MotionEvent.ACTION_UP,1,x,y,230);
            report.put("native_two_pointer_events_injected",true);report.put("javascript_touch_events_synthesized",false);
            Files.write(result.toPath(),report.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));
            end=SystemClock.uptimeMillis()+30000;while(!done.exists()&&SystemClock.uptimeMillis()<end)Thread.sleep(100);
        }catch(Throwable error){try{report.put("error",error.getClass().getSimpleName()+": "+error.getMessage());Files.write(result.toPath(),report.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));}catch(Exception ignored){}}
        finally{go.delete();result.delete();done.delete();Bundle output=new Bundle();output.putString("cockdex_image_gesture",report.toString());instrumentation.finish(0,output);}
    }
    private void send(long down,int action,int count,float x,float y,float spread){
        MotionEvent.PointerProperties[] props=new MotionEvent.PointerProperties[count];
        MotionEvent.PointerCoords[] coords=new MotionEvent.PointerCoords[count];
        for(int n=0;n<count;n++){props[n]=new MotionEvent.PointerProperties();props[n].id=n;props[n].toolType=MotionEvent.TOOL_TYPE_FINGER;coords[n]=new MotionEvent.PointerCoords();coords[n].x=x+(n==0?-spread:spread);coords[n].y=y;coords[n].pressure=1;coords[n].size=.1f;}
        MotionEvent event=MotionEvent.obtain(down,SystemClock.uptimeMillis(),action,count,props,coords,0,0,1,1,0,0,InputDevice.SOURCE_TOUCHSCREEN,0);
        try{instrumentation.sendPointerSync(event);}finally{event.recycle();}
    }
}

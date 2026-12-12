package com.riseon.cockdex;

import android.content.ContentResolver;
import android.content.res.AssetFileDescriptor;
import android.database.Cursor;
import android.net.Uri;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.webkit.WebView;
import android.widget.Toast;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Future;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import org.json.JSONArray;
import org.json.JSONObject;

/** Outbound-only typed image chunks into the focused composer attachment pipeline. */
final class NativeImagePaste {
    static final int MAX_IMAGES=4,MAX_BYTES=20*1024*1024,RAW_CHUNK=48*1024;
    private final WebView web;
    private final BooleanSupplier allowed;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ThreadPoolExecutor io=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(1));
    private Session current;
    private String pendingCancel;
    private static final class Image{
        String name,type;byte[] bytes;
        Image(String n,String t,byte[] b){name=n;type=t;bytes=b;}
    }
    private static final class Session{
        final String nonce=UUID.randomUUID().toString();final long expires=SystemClock.uptimeMillis()+15000;
        final Runnable release;final CancellationSignal cancellation=new CancellationSignal();
        Future<?> worker;boolean released;List<Image> images;Runnable timeout;
        Session(Runnable value){release=value;}
        void release(){if(!released){released=true;release.run();}}
    }
    NativeImagePaste(WebView value,BooleanSupplier guard){web=value;allowed=guard;}
    void receive(List<Uri> images,Runnable release){
        if(!allowed.getAsBoolean()||!web.hasFocus()||images==null||images.isEmpty()||images.size()>MAX_IMAGES){release.run();return;}
        cancel();resume();Session session=new Session(release);current=session;
        session.timeout=()->{if(current==session)fail(session,"Dán ảnh quá lâu. Hãy thử lại.");};main.postDelayed(session.timeout,15000);
        invoke(session,"preparePaste",JSONObject.quote(session.nonce),()->read(session,new ArrayList<>(images)));
    }
    private boolean valid(Session value){return current==value&&SystemClock.uptimeMillis()<value.expires&&allowed.getAsBoolean()&&web.hasFocus();}
    private void invoke(Session value,String method,String arguments,Runnable next){
        if(!valid(value)){fail(value,null);return;}
        web.evaluateJavascript("Boolean(window.CockdexNativeAttachments&&window.CockdexNativeAttachments."+method+"("+arguments+"))",result->{
            if(!valid(value)){fail(value,null);return;}
            if(!"true".equals(result)){fail(value,"Chạm vào ô nhắn rồi dán ảnh lại.");return;}
            next.run();
        });
    }
    private void read(Session value,List<Uri> uris){
        io.getQueue().clear();
        try{
        value.worker=io.submit(()->{
            try{
                ContentResolver resolver=web.getContext().getContentResolver();List<Image> images=new ArrayList<>();int total=0;
                for(Uri uri:uris){
                    if(!ClipboardWebView.contentUri(uri))throw new IllegalArgumentException();
                    String type=resolver.getType(uri);
                    if(!Arrays.asList("image/png","image/jpeg","image/webp","image/gif").contains(type))throw new IllegalArgumentException();
                    String name="Ảnh đã dán."+(type.equals("image/jpeg")?"jpg":type.substring(6));
                    try(Cursor cursor=resolver.query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null,value.cancellation)){
                        if(cursor!=null&&cursor.moveToFirst()){String candidate=cursor.getString(0);if(candidate!=null&&!candidate.isEmpty())name=candidate.replaceAll("[\\p{Cntrl}/\\\\\\u2028\\u2029]","_");}
                    }
                    if(name.length()>120)name=name.substring(0,120);
                    ByteArrayOutputStream bytes=new ByteArrayOutputStream();
                    try(AssetFileDescriptor descriptor=resolver.openAssetFileDescriptor(uri,"r",value.cancellation)){
                        if(descriptor==null)throw new IllegalArgumentException();
                        try(InputStream input=descriptor.createInputStream()){
                            byte[] buffer=new byte[16384];int count;
                            while((count=input.read(buffer))!=-1){
                                if(Thread.currentThread().isInterrupted()||SystemClock.uptimeMillis()>=value.expires)throw new IllegalStateException();
                                if(count>MAX_BYTES-total)throw new IllegalArgumentException();total+=count;bytes.write(buffer,0,count);
                            }
                        }
                    }
                    byte[] raw=bytes.toByteArray();if(!matches(type,raw))throw new IllegalArgumentException();images.add(new Image(name,type,raw));
                }
                main.post(()->{if(!valid(value)){fail(value,null);return;}value.images=images;begin(value);});
            }catch(Exception failed){main.post(()->fail(value,"Không đọc được ảnh đã dán. Chỉ hỗ trợ PNG, JPG, WebP, GIF; tối đa 4 ảnh và 20 MiB."));}
        });
        }catch(java.util.concurrent.RejectedExecutionException busy){fail(value,"Ảnh trước đang dừng. Hãy thử dán lại.");}
    }
    static boolean matches(String type,byte[] b){
        if(b.length<4)return false;
        if(type.equals("image/jpeg"))return (b[0]&255)==255&&(b[1]&255)==216&&(b[2]&255)==255;
        if(type.equals("image/png"))return b.length>=8&&(b[0]&255)==137&&b[1]==80&&b[2]==78&&b[3]==71&&b[4]==13&&b[5]==10&&b[6]==26&&b[7]==10;
        if(type.equals("image/gif"))return b.length>=6&&b[0]==71&&b[1]==73&&b[2]==70&&b[3]==56&&(b[4]==55||b[4]==57)&&b[5]==97;
        return type.equals("image/webp")&&b.length>=12&&b[0]==82&&b[1]==73&&b[2]==70&&b[3]==70&&b[8]==87&&b[9]==69&&b[10]==66&&b[11]==80;
    }
    private void begin(Session value){
        try{JSONArray meta=new JSONArray();for(Image image:value.images)meta.put(new JSONObject().put("name",image.name).put("type",image.type).put("size",image.bytes.length));
            invoke(value,"beginPaste",JSONObject.quote(value.nonce)+","+meta,()->chunk(value,0,0));
        }catch(Exception failed){fail(value,"Không chuẩn bị được ảnh đã dán.");}
    }
    private void chunk(Session value,int index,int offset){
        if(index==value.images.size()){
            invoke(value,"finishPaste",JSONObject.quote(value.nonce),()->{current=null;main.removeCallbacks(value.timeout);value.release();value.images=null;});return;
        }
        byte[] bytes=value.images.get(index).bytes;
        if(offset==bytes.length){chunk(value,index+1,0);return;}
        int count=Math.min(RAW_CHUNK,bytes.length-offset);String encoded=Base64.encodeToString(bytes,offset,count,Base64.NO_WRAP);
        invoke(value,"appendPaste",JSONObject.quote(value.nonce)+","+index+","+JSONObject.quote(encoded),()->chunk(value,index,offset+count));
    }
    private void fail(Session value,String message){
        if(current!=value)return;current=null;main.removeCallbacks(value.timeout);value.cancellation.cancel();if(value.worker!=null)value.worker.cancel(true);io.getQueue().clear();value.release();value.images=null;
        pendingCancel=value.nonce;resume();
        if(message!=null)Toast.makeText(web.getContext(),message,Toast.LENGTH_LONG).show();
    }
    void cancel(){if(current!=null)fail(current,null);}
    void resume(){if(pendingCancel!=null&&allowed.getAsBoolean()){String nonce=pendingCancel;pendingCancel=null;web.evaluateJavascript("Boolean(window.CockdexNativeAttachments&&window.CockdexNativeAttachments.cancelPaste("+JSONObject.quote(nonce)+"))",null);}}
    void destroy(){cancel();io.shutdownNow();}
}

package com.riseon.cockdex;

import android.Manifest;
import android.app.Activity;
import android.content.ContentUris;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.CancellationSignal;
import android.provider.MediaStore;
import android.util.Size;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.InputMethodManager;
import android.webkit.WebView;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.GridLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/** In-app image panel. Only a user opening it can request photo access. */
final class InlineImageGallery {
    static final int REQUEST_PERMISSION=43;
    interface Result { void selected(Uri[] uris); }
    private final Activity activity;
    private final FrameLayout root;
    private final WebView web;
    private final ThreadPoolExecutor io=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new LinkedBlockingQueue<>(220),new ThreadPoolExecutor.DiscardPolicy());
    private final Set<Uri> selected=new LinkedHashSet<>();
    private LinearLayout panel;
    private GridLayout grid;
    private TextView status;
    private Button done;
    private Result callback;
    private volatile int generation;
    private int oldBottom;
    private CancellationSignal query;
    private android.window.OnBackInvokedCallback galleryBack;
    private String lastCloseReason="none";
    InlineImageGallery(Activity a,FrameLayout parent,WebView page){activity=a;root=parent;web=page;}
    boolean isOpen(){return panel!=null;}
    private int dp(int value){return Math.round(value*activity.getResources().getDisplayMetrics().density);}
    private Button button(String text,Runnable action){Button b=new Button(activity);b.setText(text);b.setAllCaps(false);b.setTextColor(Color.WHITE);b.setOnClickListener(v->action.run());return b;}
    void show(int keyboardHeight,Result result){
        close(false);callback=result;selected.clear();
        InputMethodManager input=(InputMethodManager)activity.getSystemService(Activity.INPUT_METHOD_SERVICE);
        input.hideSoftInputFromWindow(web.getWindowToken(),0);
        int height=Math.min(Math.max(keyboardHeight,dp(240)),Math.max(dp(240),root.getHeight()/2));
        panel=new LinearLayout(activity);panel.setOrientation(LinearLayout.VERTICAL);panel.setBackgroundColor(Color.rgb(32,32,32));
        panel.setFocusableInTouchMode(true);
        panel.setOnKeyListener((view,key,event)->{if(key==android.view.KeyEvent.KEYCODE_BACK){if(event.getAction()==android.view.KeyEvent.ACTION_UP)close(true);return true;}return false;});
        lastCloseReason="open";
        LinearLayout bar=new LinearLayout(activity);bar.setGravity(Gravity.CENTER_VERTICAL);
        TextView title=new TextView(activity);title.setText("Ảnh");title.setTextSize(18);title.setTextColor(Color.WHITE);bar.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        done=button("Thêm",()->finish());done.setEnabled(false);bar.addView(done);
        bar.addView(button("Đóng",()->close(true)));panel.addView(bar,new LinearLayout.LayoutParams(-1,dp(52)));
        status=new TextView(activity);status.setTextColor(Color.LTGRAY);status.setPadding(dp(12),dp(4),dp(12),dp(4));panel.addView(status);
        LinearLayout permissions=new LinearLayout(activity);permissions.addView(button("Cho phép / chọn thêm ảnh",()->requestAccess()));panel.addView(permissions);
        ScrollView scroll=new ScrollView(activity);grid=new GridLayout(activity);grid.setColumnCount(3);scroll.addView(grid);panel.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        FrameLayout.LayoutParams webLayout=(FrameLayout.LayoutParams)web.getLayoutParams();oldBottom=webLayout.bottomMargin;webLayout.bottomMargin=height;web.setLayoutParams(webLayout);
        root.addView(panel,new FrameLayout.LayoutParams(-1,height,Gravity.BOTTOM));
        panel.requestFocus();
        if(Build.VERSION.SDK_INT>=33){galleryBack=()->close(true);activity.getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_OVERLAY,galleryBack);}
        if(hasAccess())refresh();else requestAccess();
    }
    private boolean hasAccess(){
        if(Build.VERSION.SDK_INT>=33&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)==PackageManager.PERMISSION_GRANTED)return true;
        if(Build.VERSION.SDK_INT>=34&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)==PackageManager.PERMISSION_GRANTED)return true;
        return Build.VERSION.SDK_INT<=32&&activity.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)==PackageManager.PERMISSION_GRANTED;
    }
    private void requestAccess(){
        if(!isOpen())return;
        status.setText("Chọn quyền truy cập ảnh. Bạn có thể chỉ cho phép một số ảnh.");
        if(Build.VERSION.SDK_INT>=34)activity.requestPermissions(new String[]{Manifest.permission.READ_MEDIA_IMAGES,Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED},REQUEST_PERMISSION);
        else if(Build.VERSION.SDK_INT>=33)activity.requestPermissions(new String[]{Manifest.permission.READ_MEDIA_IMAGES},REQUEST_PERMISSION);
        else activity.requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE},REQUEST_PERMISSION);
    }
    void permissionsReturned(){if(isOpen()){if(hasAccess())refresh();else status.setText("Chưa được phép xem ảnh. Bấm Cho phép / chọn thêm ảnh để thử lại.");}}
    void refresh(){
        if(!isOpen())return;int token=++generation;if(query!=null)query.cancel();io.getQueue().clear();query=new CancellationSignal();CancellationSignal cancellation=query;
        status.setText("Đang tải ảnh…");grid.removeAllViews();selected.clear();done.setEnabled(false);
        io.submit(()->{
            ArrayList<Uri> photos=new ArrayList<>();
            try{
                Uri collection=Build.VERSION.SDK_INT>=29?MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL):MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
                try(Cursor cursor=activity.getContentResolver().query(collection,new String[]{MediaStore.Images.Media._ID,MediaStore.Images.Media.MIME_TYPE},null,null,MediaStore.Images.Media.DATE_ADDED+" DESC",cancellation)){
                    if(cursor!=null)while(cursor.moveToNext()&&photos.size()<200){if(Arrays.asList("image/png","image/jpeg","image/webp","image/gif").contains(cursor.getString(1)))photos.add(ContentUris.withAppendedId(collection,cursor.getLong(0)));}
                }
                activity.runOnUiThread(()->{if(!current(token))return;status.setText(photos.isEmpty()?"Chưa có ảnh trong phạm vi được phép.":"Chọn tối đa 4 ảnh");for(Uri uri:photos)addPhoto(uri,token);});
            }catch(Exception denied){activity.runOnUiThread(()->{if(current(token))status.setText("Không đọc được thư viện. Kiểm tra quyền ảnh rồi thử lại.");});}
        });
    }
    private boolean current(int token){return isOpen()&&generation==token&&!activity.isDestroyed();}
    private void addPhoto(Uri uri,int token){
        CancellationSignal cancellation=query;
        FrameLayout cell=new FrameLayout(activity);int width=Math.max(dp(70),(root.getWidth()-dp(8))/3);
        GridLayout.LayoutParams layout=new GridLayout.LayoutParams();layout.width=width;layout.height=width;layout.setMargins(dp(1),dp(1),dp(1),dp(1));
        ImageView image=new ImageView(activity);image.setScaleType(ImageView.ScaleType.CENTER_CROP);image.setBackgroundColor(Color.rgb(55,55,55));cell.addView(image,new FrameLayout.LayoutParams(-1,-1));
        TextView mark=new TextView(activity);mark.setText("✓");mark.setTextColor(Color.WHITE);mark.setTextSize(24);mark.setBackgroundColor(Color.rgb(8,107,114));mark.setGravity(Gravity.CENTER);mark.setVisibility(View.GONE);cell.addView(mark,new FrameLayout.LayoutParams(dp(32),dp(32),Gravity.TOP|Gravity.RIGHT));
        cell.setContentDescription("Chọn ảnh");cell.setOnClickListener(v->{
            if(selected.contains(uri)){selected.remove(uri);mark.setVisibility(View.GONE);}else if(selected.size()<4){selected.add(uri);mark.setVisibility(View.VISIBLE);}else Toast.makeText(activity,"Chọn tối đa 4 ảnh.",Toast.LENGTH_SHORT).show();
            done.setEnabled(!selected.isEmpty());done.setText(selected.isEmpty()?"Thêm":"Thêm ("+selected.size()+")");
        });grid.addView(cell,layout);
        io.submit(()->{
            if(token!=generation||cancellation==null||cancellation.isCanceled())return;
            Bitmap bitmap=null;
            try{if(Build.VERSION.SDK_INT>=29)bitmap=activity.getContentResolver().loadThumbnail(uri,new Size(180,180),cancellation);
                else{BitmapFactory.Options options=new BitmapFactory.Options();options.inJustDecodeBounds=true;try(InputStream stream=activity.getContentResolver().openInputStream(uri)){BitmapFactory.decodeStream(stream,null,options);}options.inSampleSize=Math.max(1,Math.max(options.outWidth,options.outHeight)/180);options.inJustDecodeBounds=false;try(InputStream stream=activity.getContentResolver().openInputStream(uri)){bitmap=BitmapFactory.decodeStream(stream,null,options);}}}
            catch(Exception ignored){}Bitmap thumb=bitmap;activity.runOnUiThread(()->{if(current(token)){if(thumb!=null)image.setImageBitmap(thumb);}else if(thumb!=null)thumb.recycle();});
        });
    }
    private void finish(){Result result=callback;Uri[] images=selected.toArray(new Uri[0]);close(false);if(result!=null)result.selected(images);}
    void close(boolean cancel){
        closeWithReason(cancel,cancel?"cancelled":"completed-or-replaced");
    }
    private void closeWithReason(boolean cancel,String reason){
        generation++;if(query!=null){query.cancel();query=null;}io.getQueue().clear();Result result=callback;callback=null;
        if(panel!=null){lastCloseReason=reason;if(Build.VERSION.SDK_INT>=33&&galleryBack!=null){activity.getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(galleryBack);galleryBack=null;}root.removeView(panel);panel=null;FrameLayout.LayoutParams layout=(FrameLayout.LayoutParams)web.getLayoutParams();layout.bottomMargin=oldBottom;web.setLayoutParams(layout);web.requestFocus();}
        selected.clear();grid=null;status=null;done=null;if(cancel&&result!=null)result.selected(null);
    }
    void destroy(){close(false);io.shutdownNow();}
}

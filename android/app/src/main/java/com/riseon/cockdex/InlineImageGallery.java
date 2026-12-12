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
    private final ThreadPoolExecutor metadataIo=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new LinkedBlockingQueue<>(1),new ThreadPoolExecutor.AbortPolicy());
    private static final int PAGE_SIZE=60;
    private final Set<Uri> selected=new LinkedHashSet<>();
    private LinearLayout panel;
    private GridLayout grid;
    private TextView status;
    private Button done;
    private FrameLayout cameraCell;
    private final Runnable takePhoto;
    private ScrollView photoScroll;
    private final ArrayList<Photo> photos=new ArrayList<>();
    private final Set<Uri> knownPhotos=new LinkedHashSet<>();
    private boolean loadingPage,morePages;
    private long lastDate,lastId;
    private int requestedKeyboardHeight;
    private final View.OnLayoutChangeListener layoutChanged=(v,l,t,r,b,ol,ot,or,ob)->{if(isOpen()){resizePanel();resizeCells();loadVisiblePhotos();}};
    private Result callback;
    private volatile int generation;
    private int oldBottom;
    private CancellationSignal query;
    private android.window.OnBackInvokedCallback galleryBack;
    private String lastCloseReason="none";
    private static final class Photo {
        final Uri uri;final FrameLayout cell;final ImageView image;final TextView mark;int pixels;
        volatile boolean wanted;boolean loading,loaded;
        Photo(Uri u,FrameLayout c,ImageView i,TextView m,int p){uri=u;cell=c;image=i;mark=m;pixels=p;}
    }
    InlineImageGallery(Activity a,FrameLayout parent,WebView page,Runnable capture){activity=a;root=parent;web=page;takePhoto=capture;}
    boolean isOpen(){return panel!=null;}
    private int dp(int value){return Math.round(value*activity.getResources().getDisplayMetrics().density);}
    private Button button(String text,Runnable action){Button b=new Button(activity);b.setText(text);b.setAllCaps(false);b.setTextColor(Color.WHITE);b.setOnClickListener(v->action.run());return b;}
    void show(int keyboardHeight,Result result){
        close(false);callback=result;selected.clear();
        InputMethodManager input=(InputMethodManager)activity.getSystemService(Activity.INPUT_METHOD_SERVICE);
        input.hideSoftInputFromWindow(web.getWindowToken(),0);
        requestedKeyboardHeight=keyboardHeight;
        int height=panelHeight();
        panel=new LinearLayout(activity);panel.setOrientation(LinearLayout.VERTICAL);panel.setBackgroundColor(Color.rgb(32,32,32));
        panel.setFocusableInTouchMode(true);
        panel.setOnKeyListener((view,key,event)->{if(key==android.view.KeyEvent.KEYCODE_BACK){if(event.getAction()==android.view.KeyEvent.ACTION_UP)close(true);return true;}return false;});
        lastCloseReason="open";
        LinearLayout bar=new LinearLayout(activity);bar.setGravity(Gravity.CENTER_VERTICAL);
        TextView title=new TextView(activity);title.setText("Ảnh");title.setTextSize(18);title.setTextColor(Color.WHITE);bar.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        done=button("Thêm",()->finish());done.setEnabled(false);bar.addView(done);
        Button access=button("⋯",()->{});access.setContentDescription("Tùy chọn ảnh");access.setOnClickListener(v->{android.widget.PopupMenu menu=new android.widget.PopupMenu(activity,access);menu.getMenu().add("Quyền truy cập ảnh");menu.setOnMenuItemClickListener(item->{requestAccess();return true;});menu.show();});bar.addView(access);
        bar.addView(button("×",()->close(true)));panel.addView(bar,new LinearLayout.LayoutParams(-1,dp(48)));
        status=new TextView(activity);status.setTextColor(Color.LTGRAY);status.setPadding(dp(12),dp(4),dp(12),dp(4));panel.addView(status);
        photoScroll=new ScrollView(activity);grid=new GridLayout(activity);grid.setColumnCount(3);photoScroll.addView(grid);panel.addView(photoScroll,new LinearLayout.LayoutParams(-1,0,1));
        grid.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->loadVisiblePhotos());
        photoScroll.setOnScrollChangeListener((v,x,y,oldX,oldY)->loadVisiblePhotos());
        FrameLayout.LayoutParams webLayout=(FrameLayout.LayoutParams)web.getLayoutParams();oldBottom=webLayout.bottomMargin;webLayout.bottomMargin=height;web.setLayoutParams(webLayout);
        root.addView(panel,new FrameLayout.LayoutParams(-1,height,Gravity.BOTTOM));
        root.addOnLayoutChangeListener(layoutChanged);root.post(()->{if(isOpen())resizePanel();});
        panel.requestFocus();
        if(Build.VERSION.SDK_INT>=33){galleryBack=()->close(true);activity.getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_OVERLAY,galleryBack);}
        addCameraCell(); // Camera capture does not require library read access.
        if(hasAccess())refresh();else requestAccess();
    }
    private int panelHeight(){
        int available;
        if(Build.VERSION.SDK_INT>=30){
            android.view.WindowMetrics metrics=activity.getWindowManager().getCurrentWindowMetrics();
            android.graphics.Insets bars=metrics.getWindowInsets().getInsetsIgnoringVisibility(android.view.WindowInsets.Type.systemBars());
            available=metrics.getBounds().height()-bars.top-bars.bottom;
        }else available=Math.max(root.getHeight(),activity.getResources().getDisplayMetrics().heightPixels-root.getPaddingTop());
        available=Math.max(1,available);int maximum=Math.min(available,Math.max(dp(160),available-Math.min(dp(120),available/3)));
        return Math.min(maximum,Math.max(requestedKeyboardHeight,Math.max(dp(360),Math.round(available*.48f))));
    }
    private void resizePanel(){
        if(!isOpen())return;int height=panelHeight();
        FrameLayout.LayoutParams panelLayout=(FrameLayout.LayoutParams)panel.getLayoutParams();
        if(panelLayout.height!=height){panelLayout.height=height;panel.setLayoutParams(panelLayout);}
        FrameLayout.LayoutParams webLayout=(FrameLayout.LayoutParams)web.getLayoutParams();
        if(webLayout.bottomMargin!=height){webLayout.bottomMargin=height;web.setLayoutParams(webLayout);}
    }
    private boolean hasAccess(){
        if(Build.VERSION.SDK_INT>=33&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)==PackageManager.PERMISSION_GRANTED)return true;
        if(Build.VERSION.SDK_INT>=34&&activity.checkSelfPermission(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)==PackageManager.PERMISSION_GRANTED)return true;
        return Build.VERSION.SDK_INT<=32&&activity.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)==PackageManager.PERMISSION_GRANTED;
    }
    private void requestAccess(){
        if(!isOpen())return;
        status.setVisibility(View.VISIBLE);status.setText("Chọn quyền truy cập ảnh. Bạn có thể chỉ cho phép một số ảnh.");
        if(Build.VERSION.SDK_INT>=34)activity.requestPermissions(new String[]{Manifest.permission.READ_MEDIA_IMAGES,Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED},REQUEST_PERMISSION);
        else if(Build.VERSION.SDK_INT>=33)activity.requestPermissions(new String[]{Manifest.permission.READ_MEDIA_IMAGES},REQUEST_PERMISSION);
        else activity.requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE},REQUEST_PERMISSION);
    }
    void permissionsReturned(){if(isOpen()){if(hasAccess())refresh();else {status.setVisibility(View.VISIBLE);status.setText("Chưa được phép xem ảnh. Mở menu ⋯ để cấp quyền ảnh.");}}}
    void refresh(){
        if(!isOpen())return;++generation;if(query!=null)query.cancel();io.getQueue().clear();metadataIo.getQueue().clear();query=new CancellationSignal();
        status.setVisibility(View.VISIBLE);status.setText("Đang tải ảnh…");photos.clear();knownPhotos.clear();grid.removeAllViews();addCameraCell();selected.clear();done.setEnabled(false);
        loadingPage=false;morePages=true;lastDate=Long.MAX_VALUE;lastId=Long.MAX_VALUE;loadNextPage();
    }
    private void loadNextPage(){
        if(!isOpen()||loadingPage||!morePages||query==null)return;
        loadingPage=true;int token=generation;long afterDate=lastDate,afterId=lastId;CancellationSignal cancellation=query;
        try{metadataIo.submit(()->{
            ArrayList<Uri> page=new ArrayList<>();long[] tail={afterDate,afterId};boolean[] more={false};
            try{
                Uri collection=Build.VERSION.SDK_INT>=29?MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL):MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
                String date=MediaStore.Images.Media.DATE_ADDED,id=MediaStore.Images.Media._ID;
                String selection=MediaStore.Images.Media.MIME_TYPE+" IN (?,?,?,?)";
                ArrayList<String> args=new ArrayList<>(Arrays.asList("image/png","image/jpeg","image/webp","image/gif"));
                if(afterDate!=Long.MAX_VALUE){selection+=" AND ("+date+" < ? OR ("+date+" = ? AND "+id+" < ?))";args.add(Long.toString(afterDate));args.add(Long.toString(afterDate));args.add(Long.toString(afterId));}
                String order=date+" DESC, "+id+" DESC";Cursor result;
                if(Build.VERSION.SDK_INT>=26){android.os.Bundle options=new android.os.Bundle();options.putString(android.content.ContentResolver.QUERY_ARG_SQL_SELECTION,selection);options.putStringArray(android.content.ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS,args.toArray(new String[0]));options.putString(android.content.ContentResolver.QUERY_ARG_SQL_SORT_ORDER,order);options.putInt(android.content.ContentResolver.QUERY_ARG_LIMIT,PAGE_SIZE+1);result=activity.getContentResolver().query(collection,new String[]{id,date},options,cancellation);}
                else result=activity.getContentResolver().query(collection,new String[]{id,date},selection,args.toArray(new String[0]),order,cancellation);
                try(Cursor cursor=result){
                    if(cursor!=null)while(cursor.moveToNext()){if(cancellation.isCanceled())return;if(page.size()==PAGE_SIZE){more[0]=true;break;}long photoId=cursor.getLong(0);page.add(ContentUris.withAppendedId(collection,photoId));tail[0]=cursor.getLong(1);tail[1]=photoId;}
                }
                activity.runOnUiThread(()->{if(!current(token))return;loadingPage=false;morePages=more[0];lastDate=tail[0];lastId=tail[1];for(Uri uri:page)if(knownPhotos.add(uri))addPhoto(uri,token);status.setText(photos.isEmpty()?"Chưa có ảnh trong phạm vi được phép.":"");status.setVisibility(photos.isEmpty()?View.VISIBLE:View.GONE);grid.post(()->{if(current(token))loadVisiblePhotos();});});
            }catch(Exception denied){activity.runOnUiThread(()->{if(current(token)){loadingPage=false;status.setVisibility(View.VISIBLE);status.setText("Không đọc được thư viện. Kiểm tra quyền ảnh rồi thử lại.");}});}
        });}catch(java.util.concurrent.RejectedExecutionException closed){loadingPage=false;if(current(token)){status.setVisibility(View.VISIBLE);status.setText("Chưa tải được ảnh. Mở lại bộ chọn để thử lại.");}}
    }
    private boolean current(int token){return isOpen()&&generation==token&&!activity.isDestroyed();}
    private int cellWidth(){return Math.max(1,(root.getWidth()-root.getPaddingLeft()-root.getPaddingRight()-dp(8))/3);}
    private void resizeCells(){int width=cellWidth();if(cameraCell!=null){GridLayout.LayoutParams c=(GridLayout.LayoutParams)cameraCell.getLayoutParams();if(c.width!=width){c.width=c.height=width;cameraCell.setLayoutParams(c);}}for(Photo photo:photos){GridLayout.LayoutParams layout=(GridLayout.LayoutParams)photo.cell.getLayoutParams();if(layout.width!=width){layout.width=layout.height=width;photo.cell.setLayoutParams(layout);photo.pixels=Math.min(768,width);photo.image.setImageDrawable(null);photo.loaded=false;}}}
    private void addCameraCell(){
        cameraCell=new FrameLayout(activity);cameraCell.setBackgroundColor(Color.rgb(48,48,48));int width=cellWidth();GridLayout.LayoutParams layout=new GridLayout.LayoutParams();layout.width=layout.height=width;layout.setMargins(dp(1),dp(1),dp(1),dp(1));
        ImageView icon=new ImageView(activity);icon.setImageResource(android.R.drawable.ic_menu_camera);icon.setColorFilter(Color.LTGRAY);FrameLayout.LayoutParams imageLayout=new FrameLayout.LayoutParams(dp(44),dp(44),Gravity.CENTER);imageLayout.bottomMargin=dp(15);cameraCell.addView(icon,imageLayout);
        TextView label=new TextView(activity);label.setText("Chụp ảnh");label.setTextColor(Color.WHITE);label.setGravity(Gravity.CENTER);FrameLayout.LayoutParams textLayout=new FrameLayout.LayoutParams(-1,dp(30),Gravity.BOTTOM);textLayout.bottomMargin=dp(12);cameraCell.addView(label,textLayout);
        cameraCell.setContentDescription("Chụp ảnh");cameraCell.setFocusable(true);cameraCell.setOnClickListener(v->takePhoto.run());grid.addView(cameraCell,0,layout);
    }
    void addCaptured(Uri uri){if(!isOpen()||!knownPhotos.add(uri))return;addPhoto(uri,generation);Photo photo=photos.remove(photos.size()-1);grid.removeView(photo.cell);grid.addView(photo.cell,Math.min(1,grid.getChildCount()));photos.add(0,photo);selected.add(uri);photo.mark.setVisibility(View.VISIBLE);photo.cell.setSelected(true);done.setEnabled(true);done.setText("Thêm ("+selected.size()+")");status.setVisibility(View.GONE);grid.post(this::loadVisiblePhotos);}
    private void addPhoto(Uri uri,int token){
        FrameLayout cell=new FrameLayout(activity);int width=cellWidth();
        GridLayout.LayoutParams layout=new GridLayout.LayoutParams();layout.width=width;layout.height=width;layout.setMargins(dp(1),dp(1),dp(1),dp(1));
        ImageView image=new ImageView(activity);image.setScaleType(ImageView.ScaleType.CENTER_CROP);image.setBackgroundColor(Color.rgb(55,55,55));cell.addView(image,new FrameLayout.LayoutParams(-1,-1));
        TextView mark=new TextView(activity);mark.setText("✓");mark.setTextColor(Color.WHITE);mark.setTextSize(24);mark.setBackgroundColor(Color.rgb(8,107,114));mark.setGravity(Gravity.CENTER);mark.setVisibility(View.GONE);cell.addView(mark,new FrameLayout.LayoutParams(dp(32),dp(32),Gravity.TOP|Gravity.RIGHT));
        cell.setContentDescription("Chọn ảnh");cell.setOnClickListener(v->{
            if(selected.contains(uri)){selected.remove(uri);mark.setVisibility(View.GONE);cell.setSelected(false);}else{selected.add(uri);mark.setVisibility(View.VISIBLE);cell.setSelected(true);}
            done.setEnabled(!selected.isEmpty());done.setText(selected.isEmpty()?"Thêm":"Thêm ("+selected.size()+")");
        });grid.addView(cell,layout);photos.add(new Photo(uri,cell,image,mark,Math.min(768,width)));
    }
    private void loadVisiblePhotos(){
        if(!isOpen()||photoScroll==null||photoScroll.getHeight()==0)return;
        int top=photoScroll.getScrollY(),bottom=top+photoScroll.getHeight();
        for(Photo photo:photos){
            int margin=photo.cell.getHeight();photo.wanted=photo.cell.getBottom()>top-margin&&photo.cell.getTop()<bottom+margin;
            if(!photo.wanted){if(photo.loaded){photo.image.setImageDrawable(null);photo.loaded=false;}continue;}
            if(!photo.loading&&!photo.loaded){photo.loading=true;loadPhoto(photo,generation,query);}
        }
        if(morePages&&!loadingPage&&grid.getHeight()-bottom<photoScroll.getHeight())loadNextPage();
    }
    private void loadPhoto(Photo photo,int token,CancellationSignal cancellation){
        int pixels=photo.pixels;
        io.submit(()->{
            if(token!=generation||!photo.wanted||cancellation==null||cancellation.isCanceled()){activity.runOnUiThread(()->{photo.loading=false;if(current(token)&&photo.wanted)loadVisiblePhotos();});return;}
            Bitmap bitmap=null;
            try{if(Build.VERSION.SDK_INT>=29)bitmap=activity.getContentResolver().loadThumbnail(photo.uri,new Size(pixels,pixels),cancellation);
                else{BitmapFactory.Options options=new BitmapFactory.Options();options.inJustDecodeBounds=true;try(InputStream stream=activity.getContentResolver().openInputStream(photo.uri)){BitmapFactory.decodeStream(stream,null,options);}int sample=1;while(Math.min(options.outWidth,options.outHeight)/(sample*2)>=pixels)sample*=2;while((long)(options.outWidth/sample)*(options.outHeight/sample)>3*1024*1024)sample*=2;options.inSampleSize=sample;options.inJustDecodeBounds=false;try(InputStream stream=activity.getContentResolver().openInputStream(photo.uri)){bitmap=BitmapFactory.decodeStream(stream,null,options);}}}
            catch(Exception ignored){}Bitmap thumb=bitmap;activity.runOnUiThread(()->{photo.loading=false;if(current(token)&&photo.wanted&&photo.pixels==pixels){if(thumb!=null){photo.image.setImageBitmap(thumb);photo.loaded=true;}}else {if(thumb!=null)thumb.recycle();if(current(token)&&photo.wanted)loadVisiblePhotos();}});
        });
    }
    private void finish(){Result result=callback;Uri[] images=selected.toArray(new Uri[0]);close(false);if(result!=null)result.selected(images);}
    void close(boolean cancel){
        closeWithReason(cancel,cancel?"cancelled":"completed-or-replaced");
    }
    private void closeWithReason(boolean cancel,String reason){
        generation++;if(query!=null){query.cancel();query=null;}io.getQueue().clear();metadataIo.getQueue().clear();loadingPage=false;morePages=false;Result result=callback;callback=null;
        if(panel!=null){root.removeOnLayoutChangeListener(layoutChanged);lastCloseReason=reason;if(Build.VERSION.SDK_INT>=33&&galleryBack!=null){activity.getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(galleryBack);galleryBack=null;}root.removeView(panel);panel=null;FrameLayout.LayoutParams layout=(FrameLayout.LayoutParams)web.getLayoutParams();layout.bottomMargin=oldBottom;web.setLayoutParams(layout);web.requestFocus();}
        selected.clear();photos.clear();knownPhotos.clear();cameraCell=null;photoScroll=null;grid=null;status=null;done=null;if(cancel&&result!=null)result.selected(null);
    }
    void destroy(){close(false);io.shutdownNow();metadataIo.shutdownNow();}
}

package com.riseon.cockdex;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.graphics.Rect;
import android.os.Bundle;
import android.view.ActionMode;
import android.view.KeyEvent;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputConnectionWrapper;
import android.view.inputmethod.InputContentInfo;
import android.webkit.WebView;
import android.net.Uri;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

/** Explicit paste/IME rich-content gestures only. No clipboard observer or JS interface. */
final class ClipboardWebView extends WebView {
    interface Receiver { void receive(List<Uri> images, Runnable releasePermission); }
    private final Receiver receiver;
    ClipboardWebView(Context context,Receiver value){super(context);receiver=value;}

    @Override public InputConnection onCreateInputConnection(EditorInfo attributes){
        InputConnection original=super.onCreateInputConnection(attributes);
        if(original==null)return null;
        attributes.contentMimeTypes=new String[]{"image/png","image/jpeg","image/webp","image/gif"};
        return new InputConnectionWrapper(original,false){
            @Override public boolean commitContent(InputContentInfo content,int flags,Bundle options){
                if(content==null||content.getDescription()==null||!content.getDescription().hasMimeType("image/*")
                        ||!contentUri(content.getContentUri())||!isFocused()||!hasWindowFocus())return false;
                boolean granted=(flags&InputConnection.INPUT_CONTENT_GRANT_READ_URI_PERMISSION)!=0;
                try{if(granted)content.requestPermission();}catch(RuntimeException denied){return false;}
                AtomicBoolean released=new AtomicBoolean();
                Runnable release=()->{if(granted&&released.compareAndSet(false,true))try{content.releasePermission();}catch(RuntimeException ignored){}};
                ArrayList<Uri> images=new ArrayList<>();images.add(content.getContentUri());
                boolean queued=post(()->receiver.receive(images,release));if(!queued)release.run();return queued;
            }
            @Override public boolean performContextMenuAction(int id){
                return id==android.R.id.paste&&pasteImage()||super.performContextMenuAction(id);
            }
        };
    }
    static boolean contentUri(Uri uri){return uri!=null&&"content".equals(uri.getScheme())&&uri.getAuthority()!=null&&!uri.getAuthority().isEmpty();}
    private boolean pasteImage(){
        if(!isFocused()||!hasWindowFocus())return false;
        // This read occurs only while handling the user's actual Paste action.
        ClipboardManager clipboard=(ClipboardManager)getContext().getSystemService(Context.CLIPBOARD_SERVICE);
        ClipData clip;
        try{clip=clipboard.getPrimaryClip();}catch(RuntimeException denied){return false;}
        if(clip==null||clip.getDescription()==null||!clip.getDescription().hasMimeType("image/*"))return false;
        ArrayList<Uri> images=new ArrayList<>();
        for(int n=0;n<clip.getItemCount()&&images.size()<4;n++){Uri uri=clip.getItemAt(n).getUri();if(contentUri(uri))images.add(uri);}
        if(images.isEmpty())return false;
        return post(()->receiver.receive(images,()->{}));
    }
    private boolean hasImageClipboard(){
        // Description only, while the user explicitly opens the native edit menu.
        try{ClipboardManager clipboard=(ClipboardManager)getContext().getSystemService(Context.CLIPBOARD_SERVICE);
            return isFocused()&&hasWindowFocus()&&clipboard.getPrimaryClipDescription()!=null&&clipboard.getPrimaryClipDescription().hasMimeType("image/*");}
        catch(RuntimeException denied){return false;}
    }
    @Override public boolean dispatchKeyEvent(KeyEvent event){
        if(event.getAction()==KeyEvent.ACTION_DOWN&&event.getKeyCode()==KeyEvent.KEYCODE_V&&event.isCtrlPressed()&&pasteImage())return true;
        return super.dispatchKeyEvent(event);
    }
    @Override public ActionMode startActionMode(ActionMode.Callback callback){return super.startActionMode(wrap(callback));}
    @Override public ActionMode startActionMode(ActionMode.Callback callback,int type){return super.startActionMode(wrap(callback),type);}
    private ActionMode.Callback wrap(ActionMode.Callback callback){return callback instanceof PasteActions?callback:new PasteActions(callback);}
    private boolean pasteItem(MenuItem item){
        if(item.getItemId()==android.R.id.paste)return true;
        CharSequence title=item.getTitle();if(title==null)return false;
        String value=title.toString();return value.equalsIgnoreCase(getContext().getString(android.R.string.paste))||value.equalsIgnoreCase("Paste")||value.equalsIgnoreCase("Dán")||value.equalsIgnoreCase("Dán ảnh");
    }
    private final class PasteActions extends ActionMode.Callback2{
        private final ActionMode.Callback delegate;
        PasteActions(ActionMode.Callback value){delegate=value;}
        public boolean onCreateActionMode(ActionMode mode,Menu menu){
            boolean created=delegate.onCreateActionMode(mode,menu);
            boolean paste=false;for(int n=0;n<menu.size();n++)paste|=pasteItem(menu.getItem(n));
            if(!paste&&hasImageClipboard()){
                menu.add(Menu.NONE,android.R.id.paste,Menu.NONE,"Dán ảnh").setShowAsAction(MenuItem.SHOW_AS_ACTION_IF_ROOM);
                return true;
            }
            return created;
        }
        public boolean onPrepareActionMode(ActionMode mode,Menu menu){return delegate.onPrepareActionMode(mode,menu);}
        public boolean onActionItemClicked(ActionMode mode,MenuItem item){
            if(pasteItem(item)&&pasteImage()){mode.finish();return true;}
            return delegate.onActionItemClicked(mode,item);
        }
        public void onDestroyActionMode(ActionMode mode){delegate.onDestroyActionMode(mode);}
        public void onGetContentRect(ActionMode mode,View view,Rect rect){
            if(delegate instanceof ActionMode.Callback2)((ActionMode.Callback2)delegate).onGetContentRect(mode,view,rect);else super.onGetContentRect(mode,view,rect);
        }
    }
}

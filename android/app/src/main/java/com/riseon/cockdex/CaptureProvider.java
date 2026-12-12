package com.riseon.cockdex;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.UUID;

/** Private camera outputs, shared only through explicit temporary URI grants. */
public final class CaptureProvider extends ContentProvider {
    static Uri create(Context context)throws IOException{
        File directory=new File(context.getCacheDir(),"camera-captures");
        if(!directory.isDirectory()&&!directory.mkdirs())throw new IOException("Capture directory unavailable");
        String name=UUID.randomUUID()+".jpg";File output=new File(directory,name);
        if(!output.createNewFile())throw new IOException("Capture output unavailable");
        return new Uri.Builder().scheme("content").authority(context.getPackageName()+".captures").appendPath("capture").appendPath(name).build();
    }
    private File resolve(Uri uri)throws FileNotFoundException{
        if(uri==null||!"content".equals(uri.getScheme())||!getContext().getPackageName().concat(".captures").equals(uri.getAuthority())
                ||uri.getQuery()!=null||uri.getFragment()!=null||uri.getPathSegments().size()!=2||!"capture".equals(uri.getPathSegments().get(0))
                ||!uri.getLastPathSegment().matches("[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\\.jpg"))throw new FileNotFoundException("Unknown capture");
        try{
            File directory=new File(getContext().getCacheDir(),"camera-captures").getCanonicalFile();
            File output=new File(directory,uri.getLastPathSegment());
            if(!output.getCanonicalFile().getParentFile().equals(directory)||!output.isFile())throw new FileNotFoundException("Unknown capture");
            return output;
        }catch(IOException invalid){throw new FileNotFoundException("Unknown capture");}
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri uri){try{resolve(uri);return "image/jpeg";}catch(FileNotFoundException invalid){return null;}}
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode)throws FileNotFoundException{
        int flags;if("r".equals(mode))flags=ParcelFileDescriptor.MODE_READ_ONLY;
        else if("w".equals(mode)||"wt".equals(mode))flags=ParcelFileDescriptor.MODE_WRITE_ONLY|ParcelFileDescriptor.MODE_TRUNCATE;
        else if("rw".equals(mode))flags=ParcelFileDescriptor.MODE_READ_WRITE;
        else if("rwt".equals(mode))flags=ParcelFileDescriptor.MODE_READ_WRITE|ParcelFileDescriptor.MODE_TRUNCATE;
        else throw new FileNotFoundException("Unsupported capture access");
        return ParcelFileDescriptor.open(resolve(uri),flags);
    }
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] arguments,String order){
        try{File file=resolve(uri);String[] columns=projection==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:projection;
            MatrixCursor cursor=new MatrixCursor(columns);Object[] row=new Object[columns.length];
            for(int i=0;i<columns.length;i++)row[i]=OpenableColumns.DISPLAY_NAME.equals(columns[i])?"Ảnh đã chụp.jpg":OpenableColumns.SIZE.equals(columns[i])?file.length():null;
            cursor.addRow(row);return cursor;
        }catch(FileNotFoundException invalid){return null;}
    }
    @Override public int delete(Uri uri,String selection,String[] arguments){try{return resolve(uri).delete()?1:0;}catch(FileNotFoundException invalid){return 0;}}
    @Override public Uri insert(Uri uri,ContentValues values){throw new UnsupportedOperationException();}
    @Override public int update(Uri uri,ContentValues values,String selection,String[] arguments){throw new UnsupportedOperationException();}
}

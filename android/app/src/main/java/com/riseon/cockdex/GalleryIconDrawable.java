package com.riseon.cockdex;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.drawable.Drawable;

/** Crisp, owned 24-unit glyphs; no bitmap scaling or font-dependent symbols. */
final class GalleryIconDrawable extends Drawable {
    enum Kind { CAMERA, CLOSE, MORE, CHECK }
    private final Kind kind;
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    GalleryIconDrawable(Kind value,int color){kind=value;paint.setColor(color);paint.setStrokeWidth(1.7f);paint.setStrokeCap(Paint.Cap.ROUND);paint.setStrokeJoin(Paint.Join.ROUND);}
    @Override public void draw(Canvas canvas){
        int saved=canvas.save();android.graphics.Rect bounds=getBounds();canvas.translate(bounds.left,bounds.top);canvas.scale(bounds.width()/24f,bounds.height()/24f);paint.setStyle(Paint.Style.STROKE);Path path=new Path();
        if(kind==Kind.CAMERA){path.moveTo(7,7);path.lineTo(9,4);path.lineTo(15,4);path.lineTo(17,7);path.lineTo(20,7);path.quadTo(22,7,22,9);path.lineTo(22,19);path.quadTo(22,21,20,21);path.lineTo(4,21);path.quadTo(2,21,2,19);path.lineTo(2,9);path.quadTo(2,7,4,7);path.close();canvas.drawPath(path,paint);canvas.drawCircle(12,13.5f,3.6f,paint);}
        else if(kind==Kind.CLOSE){path.moveTo(6,6);path.lineTo(18,18);path.moveTo(18,6);path.lineTo(6,18);canvas.drawPath(path,paint);}
        else if(kind==Kind.CHECK){path.moveTo(5,12);path.lineTo(10,17);path.lineTo(19,7);canvas.drawPath(path,paint);}
        else{paint.setStyle(Paint.Style.FILL);for(int x:new int[]{5,12,19})canvas.drawCircle(x,12,1.4f,paint);}
        canvas.restoreToCount(saved);
    }
    @Override public void setAlpha(int value){paint.setAlpha(value);invalidateSelf();}
    @Override public void setColorFilter(ColorFilter filter){paint.setColorFilter(filter);invalidateSelf();}
    @Override public int getOpacity(){return PixelFormat.TRANSLUCENT;}
}

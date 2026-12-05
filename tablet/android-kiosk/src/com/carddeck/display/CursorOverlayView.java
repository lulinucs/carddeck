package com.carddeck.display;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.MotionEvent;
import android.view.View;

/**
 * Lightweight in-app native cursor overlay for CardDeck Mouse Bridge (API 17+).
 * - Zero SYSTEM_ALERT_WINDOW permission (child of MainActivity's FrameLayout).
 * - Uses dirty-rect invalidation so the WebView is NOT redrawn on cursor moves.
 * - Completely hidden (GONE) when Mouse Bridge is inactive.
 * - Passes all physical touchscreen events straight through to the WebView.
 */
public final class CursorOverlayView extends View {
    private static final int DIRTY_PAD = 36;

    private final Paint fillPaint;
    private final Paint strokePaint;
    private final Paint clickPaint;
    private final Path arrowPath;

    private float cursorX = -100f;
    private float cursorY = -100f;
    private boolean cursorVisible = false;
    private boolean pressed = false;

    public CursorOverlayView(Context context) {
        super(context);
        setClickable(false);
        setFocusable(false);
        setVisibility(View.GONE);

        fillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        fillPaint.setStyle(Paint.Style.FILL);
        fillPaint.setColor(Color.parseColor("#38ff80"));

        strokePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        strokePaint.setStyle(Paint.Style.STROKE);
        strokePaint.setStrokeWidth(2.5f);
        strokePaint.setStrokeJoin(Paint.Join.ROUND);
        strokePaint.setColor(Color.parseColor("#050806"));

        clickPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        clickPaint.setStyle(Paint.Style.STROKE);
        clickPaint.setStrokeWidth(3.0f);
        clickPaint.setColor(Color.parseColor("#ffb81c"));

        // Classic crisp arrow pointer with hotspot at (0, 0)
        arrowPath = new Path();
        arrowPath.moveTo(0f, 0f);
        arrowPath.lineTo(0f, 26f);
        arrowPath.lineTo(7f, 20f);
        arrowPath.lineTo(13f, 28f);
        arrowPath.lineTo(17f, 25f);
        arrowPath.lineTo(11f, 17f);
        arrowPath.lineTo(19f, 17f);
        arrowPath.close();
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        // Never intercept real touchscreen taps
        return false;
    }

    public void showCursor(float x, float y) {
        float oldX = cursorX;
        float oldY = cursorY;
        boolean wasVisible = cursorVisible;

        cursorX = x;
        cursorY = y;
        cursorVisible = true;
        if (getVisibility() != View.VISIBLE) {
            setVisibility(View.VISIBLE);
        }
        if (wasVisible) {
            invalidateCursorRegions(oldX, oldY, x, y);
        } else {
            invalidate((int) (x - DIRTY_PAD), (int) (y - DIRTY_PAD),
                    (int) (x + DIRTY_PAD), (int) (y + DIRTY_PAD));
        }
    }

    public void setPressedState(boolean isPressed, float x, float y) {
        float oldX = cursorX;
        float oldY = cursorY;
        cursorX = x;
        cursorY = y;
        pressed = isPressed;
        cursorVisible = true;
        if (getVisibility() != View.VISIBLE) {
            setVisibility(View.VISIBLE);
        }
        invalidateCursorRegions(oldX, oldY, x, y);
    }

    public void hideCursor() {
        cursorVisible = false;
        pressed = false;
        if (getVisibility() != View.GONE) {
            setVisibility(View.GONE);
        }
    }

    private void invalidateCursorRegions(float x1, float y1, float x2, float y2) {
        int left = (int) Math.min(x1, x2) - DIRTY_PAD;
        int top = (int) Math.min(y1, y2) - DIRTY_PAD;
        int right = (int) Math.max(x1, x2) + DIRTY_PAD;
        int bottom = (int) Math.max(y1, y2) + DIRTY_PAD;
        invalidate(left, top, right, bottom);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        if (!cursorVisible) {
            return;
        }
        canvas.save();
        canvas.translate(cursorX, cursorY);
        if (pressed) {
            canvas.drawCircle(0f, 0f, 14f, clickPaint);
        }
        canvas.drawPath(arrowPath, fillPaint);
        canvas.drawPath(arrowPath, strokePaint);
        canvas.restore();
    }
}

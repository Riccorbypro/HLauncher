// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.app.Presentation;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Point;
import android.os.Bundle;
import android.view.Display;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;

/** A real Presentation test, not another DeX Activity window and not an AA renderer. */
final class NativeHdmiTest extends Presentation {
    private static NativeHdmiTest current;
    static volatile long touches;
    private NativeHdmiTest(Context context, Display display) {
        super(context, display, android.R.style.Theme_Material_NoActionBar);
    }
    static void toggle(Context context) {
        if (current != null) { close(); return; }
        Display display = HeadunitDisplay.selected();
        if (display == null || !display.isValid()) { RadioService.record("Connect HDMI before opening the native grid."); return; }
        NativeHdmiTest test = new NativeHdmiTest(context.getApplicationContext(), display);
        test.setOnDismissListener(dialog -> { if (current == test) current = null; });
        try { test.show(); current = test; RadioService.record("Native HDMI grid opened; use the same button to close it."); }
        catch (RuntimeException error) { RadioService.record("Native HDMI grid failed: " + error.getMessage()); }
    }
    static boolean visible() { return current != null && current.isShowing(); }
    static void close() { if (current != null) { NativeHdmiTest old = current; current = null; old.dismiss(); } }
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                        | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
                WindowManager.LayoutParams.FLAG_FULLSCREEN | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                        | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE);
        getWindow().setLayout(-1, -1);
        getWindow().setDecorFitsSystemWindows(false);
        getWindow().getDecorView().setSystemUiVisibility(5894);
        getWindow().getDecorView().setOnApplyWindowInsetsListener((view, insets) -> {
            if (getWindow().getInsetsController() != null) getWindow().getInsetsController().hide(
                    android.view.WindowInsets.Type.systemBars());
            return insets;
        });
        setContentView(new Grid(getContext()));
    }
    private final class Grid extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private float lastX = -1, lastY = -1;
        Grid(Context context) { super(context); }
        @Override protected void onSizeChanged(int w, int h, int oldw, int oldh) {
            Point logical = new Point(); getDisplay().getRealSize(logical);
            Display.Mode mode = getDisplay().getMode();
            RadioService.record("Native grid canvas " + w + "×" + h + "; Android logical " + logical.x + "×" + logical.y
                    + "; reported mode " + mode.getPhysicalWidth() + "×" + mode.getPhysicalHeight());
        }
        @Override protected void onDraw(Canvas canvas) {
            int w = getWidth(), h = getHeight();
            canvas.drawColor(0xff183548);
            paint.setColor(Color.RED); canvas.drawRect(0, 0, w, h * .06f, paint);
            paint.setColor(Color.BLUE); canvas.drawRect(0, h * .94f, w, h, paint);
            paint.setColor(Color.GREEN); canvas.drawRect(0, 0, w * .035f, h, paint);
            paint.setColor(Color.YELLOW); canvas.drawRect(w * .965f, 0, w, h, paint);
            paint.setColor(Color.WHITE); paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(2);
            for (int i = 1; i < 8; i++) {
                canvas.drawLine(w * i / 8f, 0, w * i / 8f, h, paint);
                canvas.drawLine(0, h * i / 8f, w, h * i / 8f, paint);
            }
            paint.setStyle(Paint.Style.FILL); paint.setTextAlign(Paint.Align.CENTER); paint.setTextSize(Math.max(16, h / 24f));
            canvas.drawText("Native HDMI grid — " + w + " × " + h, w / 2f, h * .45f, paint);
            canvas.drawText("Red top / blue bottom / green left / yellow right", w / 2f, h * .55f, paint);
            canvas.drawText("Close from the companion. Tap here to test alignment.", w / 2f, h * .65f, paint);
            if (lastX >= 0) { paint.setColor(Color.MAGENTA); canvas.drawCircle(lastX, lastY, 12, paint); }
        }
        @Override public boolean onTouchEvent(MotionEvent event) {
            if (event.getActionMasked() == MotionEvent.ACTION_UP) {
                lastX = event.getX(); lastY = event.getY(); touches++; invalidate();
                RadioService.record("Native grid touch " + Math.round(lastX) + "," + Math.round(lastY)
                        + " on " + getWidth() + "×" + getHeight());
            }
            return true;
        }
    }
}

// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.hdmibars;

import android.app.Activity;
import android.app.ActivityOptions;
import android.app.Presentation;
import android.content.Context;
import android.content.ClipData;
import android.net.Uri;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.graphics.Bitmap;
import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.SurfaceTexture;
import android.hardware.display.DisplayManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.TextureView;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.TextView;

/** Standalone external-display test. No radio, network, decoder, or audio code. */
public final class MainActivity extends Activity implements DisplayManager.DisplayListener {
    private DisplayManager manager;
    private BarsPresentation bars;
    private TextView status;
    private int width, height, modeId;
    private int requestedWidth = 720, requestedHeight = 480;
    private final Handler modeHandler = new Handler(Looper.getMainLooper());
    private int requestGeneration;
    private File pendingSave;
    private static final int SAVE_REPORT = 1;
    private String renderState() { return bars == null ? "No active presentation" : bars.state(); }
    private void exportReport(boolean save) {
        Diagnostics.event("User requested " + (save ? "save" : "share") + " diagnostic file");
        String snapshot = Diagnostics.snapshot(this, renderState());
        new Thread(() -> {
            try {
                File report = Diagnostics.export(this, snapshot);
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    try {
                        if (save) {
                            pendingSave = report;
                            startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT)
                                .addCategory(Intent.CATEGORY_OPENABLE).setType("text/plain")
                                .putExtra(Intent.EXTRA_TITLE, report.getName()), SAVE_REPORT);
                        } else {
                            Uri uri = Uri.parse("content://dev.hlauncher.hdmibars.reports/" + report.getName());
                            Intent send = new Intent(Intent.ACTION_SEND).setType("text/plain")
                                .putExtra(Intent.EXTRA_STREAM, uri)
                                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                            send.setClipData(ClipData.newRawUri("HDMI display report", uri));
                            startActivity(Intent.createChooser(send, "Share HDMI diagnostic file"));
                        }
                    } catch (RuntimeException e) { Diagnostics.error("Export chooser failed", e); status.append("\nExport failed: " + e); }
                });
            } catch (Exception e) {
                Diagnostics.error("Report export failed", e);
                runOnUiThread(() -> status.append("\nExport failed: " + e));
            }
        }, "HDMI report export").start();
    }
    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != SAVE_REPORT || result != RESULT_OK || data == null || data.getData() == null || pendingSave == null) return;
        File source = pendingSave; pendingSave = null; Uri uri = data.getData();
        new Thread(() -> {
            try (InputStream in = new java.io.FileInputStream(source);
                 OutputStream out = getContentResolver().openOutputStream(uri)) {
                if (out == null) throw new java.io.IOException("Document provider returned no stream");
                byte[] b = new byte[8192]; int n; while ((n = in.read(b)) != -1) out.write(b, 0, n);
                Diagnostics.event("Saved diagnostic file through Android document picker");
                runOnUiThread(() -> android.widget.Toast.makeText(this, "Diagnostic file saved", android.widget.Toast.LENGTH_LONG).show());
            } catch (Exception e) { Diagnostics.error("Save failed", e); runOnUiThread(() -> status.append("\nSave failed: " + e)); }
        }, "HDMI report save").start();
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Diagnostics.init(this);
        if (state != null) {
            requestedWidth = state.getInt("requestedWidth", 720);
            requestedHeight = state.getInt("requestedHeight", 480);
        }
        Diagnostics.event("HDMI Color Bars 0.3 opened on display " + (getDisplay() == null ? "null" : getDisplay().getDisplayId()));
        if (getDisplay() != null && getDisplay().getDisplayId() != Display.DEFAULT_DISPLAY) {
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_MULTIPLE_TASK),
                    ActivityOptions.makeBasic().setLaunchDisplayId(Display.DEFAULT_DISPLAY).toBundle());
            finish();
            return;
        }
        status = new TextView(this);
        status.setTextColor(Color.WHITE);
        status.setBackgroundColor(Color.BLACK);
        status.setTextSize(18);
        status.setPadding(32, 100, 32, 32);
        LinearLayout column = new LinearLayout(this); column.setOrientation(LinearLayout.VERTICAL);
        Button share = new Button(this); share.setText("Share diagnostic file"); share.setOnClickListener(v -> exportReport(false)); column.addView(share);
        Button save = new Button(this); save.setText("Save diagnostic file"); save.setOnClickListener(v -> exportReport(true)); column.addView(save);
        int[][] choices = {{1280,720},{640,480},{720,480},{0,0}};
        for (int[] choice : choices) {
            Button button = new Button(this);
            button.setText(choice[0] == 0 ? "Use display default (Auto)" : "Try " + choice[0] + "x" + choice[1] + " at ~60 Hz");
            button.setOnClickListener(v -> requestMode(choice[0], choice[1]));
            column.addView(button);
        }
        column.addView(status);
        ScrollView scroll = new ScrollView(this); scroll.addView(column); setContentView(scroll);
        scroll.setOnApplyWindowInsetsListener((v, insets) -> {
            android.graphics.Insets safe = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            v.setPadding(safe.left, safe.top, safe.right, safe.bottom); return insets;
        });
        manager = getSystemService(DisplayManager.class);
        Diagnostics.event("Startup display snapshot:" + Diagnostics.displays(this));
        manager.registerDisplayListener(this, new Handler(Looper.getMainLooper()));
        refresh();
    }

    private void refresh() {
        Display selected = null;
        int count = 0;
        for (Display d : manager.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION)) {
            if (d.getDisplayId() != Display.DEFAULT_DISPLAY && (d.getFlags() & Display.FLAG_PRIVATE) == 0) {
                selected = d; count++;
            }
        }
        if (count != 1) {
            close();
            status.setText(count == 0 ? "HDMI Color Bars\n\nConnect HDMI. On Samsung, select Screen mirroring.\n\nNo permissions or Bluetooth setup needed."
                    : "Connect only one external display.");
            return;
        }
        DisplayMetrics metrics = new DisplayMetrics();
        selected.getRealMetrics(metrics);
        Display.Mode mode = selected.getMode();
        if (bars != null && bars.isShowing() && bars.getDisplay().getDisplayId() == selected.getDisplayId()) {
            width = metrics.widthPixels; height = metrics.heightPixels; modeId = mode.getModeId();
            updateStatus(selected); return;
        }
        close();
        width = metrics.widthPixels; height = metrics.heightPixels; modeId = mode.getModeId();
        updateStatus(selected);
        try {
            bars = new BarsPresentation(this, selected, requestedWidth, requestedHeight);
            bars.show();
            Diagnostics.event("Presentation shown: " + renderState());
        } catch (RuntimeException error) {
            Diagnostics.error("Presentation show failed", error); close(); status.append("\n\nDisplay error: " + error.getMessage());
        }
    }
    private void updateStatus(Display display) {
        Display.Mode actual = display.getMode();
        String requested = requestedWidth == 0 ? "Auto/default" : requestedWidth + "x" + requestedHeight + " at ~60 Hz";
        boolean matches = requestedWidth == 0 || (actual.getPhysicalWidth() == requestedWidth && actual.getPhysicalHeight() == requestedHeight
            && Math.abs(actual.getRefreshRate() - 60f) < 1f);
        status.setText("HDMI Color Bars 0.3\n\nDisplay " + display.getDisplayId() + " — " + display.getName()
            + "\nApp canvas: " + width + "x" + height
            + "\nRequested: " + requested
            + "\nActual Android-reported mode: " + actual.getPhysicalWidth() + "x" + actual.getPhysicalHeight() + " @ " + actual.getRefreshRate() + " Hz"
            + "\n" + (requestedWidth == 0 ? "Using system default preference" : matches ? "Reported mode matches request" : "Not applied / waiting — Android may ignore this request")
            + "\n\nPattern: 720x480 scaled to the current canvas.\nThe radio should show only color bars."
            + "\n\nTry 1280x720 first. Wait a few seconds after each change, then share the diagnostic file."
            + "\n\nThis requests a mode, not a privileged Samsung override or a measurement of HDMI wire timing.");
    }
    private void requestMode(int w, int h) {
        if (bars == null || !bars.isShowing()) {
            android.widget.Toast.makeText(this, "Connect one external display first", android.widget.Toast.LENGTH_LONG).show(); return;
        }
        if (w != 0 && chooseMode(bars.getDisplay(), w, h) == null) {
            Diagnostics.event("Mode request rejected locally: " + w + "x" + h + " is not advertised by display " + bars.getDisplay().getDisplayId());
            android.widget.Toast.makeText(this, "This display does not advertise that resolution", android.widget.Toast.LENGTH_LONG).show(); return;
        }
        requestedWidth = w; requestedHeight = h;
        bars.applyMode(w, h);
        refresh();
        int generation = ++requestGeneration;
        modeHandler.postDelayed(() -> {
            if (isDestroyed() || generation != requestGeneration || bars == null) return;
            refresh();
            Diagnostics.event("Mode result after 3 seconds: requested=" + requestedWidth + "x" + requestedHeight
                + "; actual=" + bars.getDisplay().getMode() + "; " + renderState());
        }, 3000);
    }
    private static Display.Mode chooseMode(Display display, int w, int h) {
        Display.Mode best = null;
        for (Display.Mode mode : display.getSupportedModes()) {
            if (mode.getPhysicalWidth() == w && mode.getPhysicalHeight() == h
                    && (best == null || Math.abs(mode.getRefreshRate()-60f) < Math.abs(best.getRefreshRate()-60f))) best = mode;
        }
        return best;
    }
    @Override protected void onSaveInstanceState(Bundle state) {
        state.putInt("requestedWidth", requestedWidth); state.putInt("requestedHeight", requestedHeight);
        super.onSaveInstanceState(state);
    }
    private void close() { if (bars != null) {
        Diagnostics.event("Closing presentation: " + bars.state()); bars.dismiss(); bars = null;
    } }
    @Override public void onDisplayAdded(int id) { Diagnostics.event("Display added " + id + Diagnostics.displays(this)); refresh(); }
    @Override public void onDisplayRemoved(int id) { Diagnostics.event("Display removed " + id + "; " + renderState()); refresh(); }
    @Override public void onDisplayChanged(int id) { Diagnostics.event("Display changed " + id + Diagnostics.displays(this)); refresh(); }
    @Override protected void onResume() { super.onResume(); Diagnostics.event("Activity resumed"); }
    @Override protected void onPause() { Diagnostics.event("Activity paused; " + renderState()); super.onPause(); }
    @Override protected void onStop() { Diagnostics.event("Activity stopped; " + renderState()); super.onStop(); }
    @Override protected void onDestroy() {
        if (manager != null) manager.unregisterDisplayListener(this);
        modeHandler.removeCallbacksAndMessages(null);
        close(); super.onDestroy();
    }

    private static final class BarsPresentation extends Presentation implements TextureView.SurfaceTextureListener {
        private TextureView texture;
        private int desiredWidth, desiredHeight;
        private int posted, updated;
        private boolean sampled;
        String state() {
            return "requested=" + desiredWidth + "x" + desiredHeight + " display=" + getDisplay().getDisplayId() + " showing=" + isShowing()
                + " texture=" + (texture == null ? "null" : texture.getWidth() + "x" + texture.getHeight() + " available=" + texture.isAvailable())
                + " posted=" + posted + " updated=" + updated
                + " window=" + (getWindow() == null ? "null" : getWindow().getAttributes().toString());
        }
        private final Paint paint = new Paint();
        private final int[] colors = {Color.WHITE, Color.YELLOW, Color.CYAN, Color.GREEN, Color.MAGENTA, Color.RED, Color.BLUE, Color.BLACK};
        BarsPresentation(Context context, Display display, int w, int h) {
            super(context, display, android.R.style.Theme_Material_NoActionBar);
            desiredWidth = w; desiredHeight = h;
        }
        void applyMode(int w, int h) {
            desiredWidth = w; desiredHeight = h;
            WindowManager.LayoutParams attrs = getWindow().getAttributes();
            Display.Mode chosen = w == 0 ? null : chooseMode(getDisplay(), w, h);
            attrs.preferredDisplayModeId = chosen == null ? 0 : chosen.getModeId();
            Diagnostics.event("Mode requested " + w + "x" + h + "; selected=" + chosen
                + "; preferenceId=" + attrs.preferredDisplayModeId + "; before=" + getDisplay().getMode()
                + (w != 0 && chosen == null ? "; resolution unavailable, system default retained" : ""));
            getWindow().setAttributes(attrs);
        }
        @Override protected void onCreate(Bundle state) {
            super.onCreate(state);
            Window window = getWindow();
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON | WindowManager.LayoutParams.FLAG_FULLSCREEN);
            window.setDecorFitsSystemWindows(false);
            applyMode(desiredWidth, desiredHeight);
            texture = new TextureView(getContext());
            texture.setOpaque(true);
            texture.setSurfaceTextureListener(this);
            setContentView(texture);
            window.setLayout(-1, -1);
            window.getDecorView().setOnApplyWindowInsetsListener((view, insets) -> {
                if (window.getInsetsController() != null) window.getInsetsController().hide(WindowInsets.Type.systemBars());
                return insets;
            });
            if (window.getInsetsController() != null) window.getInsetsController().hide(WindowInsets.Type.systemBars());
        }
        private void drawBars() {
            Canvas canvas = null;
            try {
                canvas = texture.lockCanvas();
                if (canvas == null) { Diagnostics.event("ERROR: TextureView lockCanvas returned null; " + state()); return; }
                Diagnostics.event("Drawing bars canvas=" + canvas.getWidth() + "x" + canvas.getHeight() + " hardware=" + canvas.isHardwareAccelerated());
                canvas.scale(canvas.getWidth() / 720f, canvas.getHeight() / 480f);
                for (int i = 0; i < colors.length; i++) {
                    paint.setColor(colors[i]); canvas.drawRect(i * 90, 0, (i + 1) * 90, 480, paint);
                }
            } catch (RuntimeException e) { Diagnostics.error("Bar rendering failed", e); }
            finally {
                if (canvas != null) try { texture.unlockCanvasAndPost(canvas); posted++; Diagnostics.event("Frame posted; " + state()); }
                catch (RuntimeException e) { Diagnostics.error("Frame post failed", e); }
            }
        }
        @Override public void onSurfaceTextureAvailable(SurfaceTexture surface, int w, int h) {
            Diagnostics.event("Texture available " + w + "x" + h + " buffer request=720x480");
            surface.setDefaultBufferSize(720, 480); drawBars();
        }
        @Override public void onSurfaceTextureSizeChanged(SurfaceTexture surface, int w, int h) {
            Diagnostics.event("Texture resized " + w + "x" + h); drawBars();
        }
        @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture surface) { Diagnostics.event("Texture destroyed; " + state()); return true; }
        @Override public void onSurfaceTextureUpdated(SurfaceTexture surface) {
            updated++;
            if (sampled) return;
            sampled = true;
            Diagnostics.event("First TextureView update; " + state());
            texture.post(() -> {
                try {
                    Bitmap bitmap = texture.getBitmap(80, 48);
                    if (bitmap == null) { Diagnostics.event("Texture readback returned null"); return; }
                    StringBuilder values = new StringBuilder(); boolean matches = true;
                    for (int i = 0; i < colors.length; i++) {
                        int pixel = bitmap.getPixel(i * 10 + 5, 24);
                        values.append(String.format(java.util.Locale.ROOT, " #%08x", pixel));
                        matches &= (pixel & 0x00ffffff) == (colors[i] & 0x00ffffff);
                    }
                    bitmap.recycle();
                    Diagnostics.event("Texture center samples ARGB:" + values + "; expectedBars=" + matches
                        + "; local texture readback only, not HDMI receiver confirmation");
                } catch (RuntimeException e) { Diagnostics.error("Texture readback failed", e); }
            });
        }
    }
}

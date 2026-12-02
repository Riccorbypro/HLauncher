// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.hdmibars;

import android.content.Context;
import android.graphics.Point;
import android.hardware.display.DisplayManager;
import android.os.Build;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Display;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Arrays;

final class Diagnostics {
    private static File log;
    private static boolean crashHandlerInstalled;
    static synchronized void init(Context context) {
        log = new File(context.getFilesDir(), "display-events.txt");
        if (!crashHandlerInstalled) {
            crashHandlerInstalled = true;
            Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
            Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
                error("Uncaught error in " + thread.getName(), error);
                if (previous != null) previous.uncaughtException(thread, error);
            });
        }
    }
    static synchronized void event(String text) {
        Log.i("HDMIColorBars", text);
        if (log == null) return;
        try {
            if (log.length() > 2 * 1024 * 1024) {
                File previous = new File(log.getParentFile(), "display-events-previous.txt");
                if ((!previous.exists() || previous.delete()) && log.renameTo(previous)) {
                    // Retain the previous segment rather than silently losing reconnect history.
                }
            }
            try (FileOutputStream out = new FileOutputStream(log, true)) {
                out.write((Instant.now() + " uptimeMs=" + SystemClock.elapsedRealtime() + " " + text + "\n").getBytes(StandardCharsets.UTF_8));
            }
        } catch (IOException e) { Log.e("HDMIColorBars", "Diagnostic write failed", e); }
    }
    static void error(String label, Throwable error) {
        StringWriter s = new StringWriter(); error.printStackTrace(new PrintWriter(s));
        event(label + "\n" + s);
    }
    static String displays(Context context) {
        StringBuilder s = new StringBuilder();
        DisplayManager manager = context.getSystemService(DisplayManager.class);
        for (Display d : manager.getDisplays()) {
            try {
                s.append("\nDISPLAY ").append(d.getDisplayId()).append(" name=").append(d.getName())
                 .append(" valid=").append(d.isValid()).append(" state=").append(d.getState())
                 .append(" flags=0x").append(Integer.toHexString(d.getFlags())).append(" rotation=").append(d.getRotation()).append('\n');
                DisplayMetrics real = new DisplayMetrics(), app = new DisplayMetrics();
                d.getRealMetrics(real); d.getMetrics(app);
                s.append("Real/logical metrics: ").append(real).append("\nApp metrics: ").append(app).append('\n');
                Point size = new Point(); d.getRealSize(size); s.append("Real size: ").append(size).append('\n');
                s.append("Current reported mode: ").append(d.getMode()).append("\nDisplay refresh Hz: ").append(d.getRefreshRate())
                 .append("\nPresentation deadline ns: ").append(d.getPresentationDeadlineNanos())
                 .append("\nApp vsync offset ns: ").append(d.getAppVsyncOffsetNanos()).append('\n');
                for (Display.Mode mode : d.getSupportedModes()) {
                    s.append("Supported mode: ").append(mode);
                    if (Build.VERSION.SDK_INT >= 31) s.append(" alternativeHz=").append(Arrays.toString(mode.getAlternativeRefreshRates()));
                    s.append('\n');
                }
                s.append("Wide color gamut: ").append(d.isWideColorGamut()).append("\nHDR display: ").append(d.isHdr())
                 .append("\nPreferred wide color space: ").append(d.getPreferredWideGamutColorSpace()).append('\n');
                Display.HdrCapabilities hdr = d.getHdrCapabilities();
                if (hdr != null) s.append("HDR types: ").append(Arrays.toString(hdr.getSupportedHdrTypes()))
                    .append(" luminance min/avg/max: ").append(hdr.getDesiredMinLuminance()).append('/')
                    .append(hdr.getDesiredMaxAverageLuminance()).append('/').append(hdr.getDesiredMaxLuminance()).append('\n');
                if (Build.VERSION.SDK_INT >= 31) s.append("Reported product info: ").append(d.getDeviceProductInfo()).append('\n');
                s.append("Android display description: ").append(d).append('\n');
            } catch (RuntimeException e) { s.append("Display query error: ").append(Log.getStackTraceString(e)).append('\n'); }
        }
        s.append("\nPresentation display IDs: ");
        for (Display d : manager.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION)) s.append(d.getDisplayId()).append(' ');
        return s.toString();
    }
    static String snapshot(Context context, String renderState) {
        return "HDMI Color Bars 0.3 diagnostic report\nCaptured: " + Instant.now()
            + "\nManufacturer/model: " + Build.MANUFACTURER + "/" + Build.MODEL
            + "\nDevice/product: " + Build.DEVICE + "/" + Build.PRODUCT
            + "\nAndroid: " + Build.VERSION.RELEASE + " SDK " + Build.VERSION.SDK_INT
            + "\nSecurity patch: " + Build.VERSION.SECURITY_PATCH + "\nBuild: " + Build.DISPLAY
            + "\nFingerprint: " + Build.FINGERPRINT + "\nABIs: " + Arrays.toString(Build.SUPPORTED_ABIS)
            + "\nPattern: 720x480; selected output preference is listed under Rendering state and mode request events"
            + "\nRendering state: " + renderState
            + "\n\nLIMITS: This report contains Android-reported data and this app's events/errors only."
            + " It cannot read the radio's rejection reason, raw HDMI wire timings, pixel clock, sync polarity,"
            + " interlace, HDMI infoframes, actual wire color encoding/depth, HDCP link status, raw EDID,"
            + " system compositor/driver logs, or Samsung's private display policy. HDR capability is not proof of active HDR."
            + " A posted/updated TextureView frame is not proof of signal reception by the radio."
            + " No Bluetooth or Android Auto is used. Mode dimensions do not uniquely describe HDMI timing.\n"
            + displays(context);
    }
    static synchronized File export(Context context, String snapshot) throws IOException {
        File dir = new File(context.getCacheDir(), "reports");
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Cannot create reports directory");
        File file = new File(dir, "HDMI-display-report-" + System.currentTimeMillis() + ".txt");
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(snapshot.getBytes(StandardCharsets.UTF_8));
            for (String name : new String[]{"display-events-previous.txt", "display-events.txt"}) {
                File source = new File(context.getFilesDir(), name);
                if (!source.exists()) continue;
                out.write(("\n\nEVENT HISTORY: " + name + "\n").getBytes(StandardCharsets.UTF_8));
                try (InputStream in = new FileInputStream(source)) {
                    byte[] b = new byte[8192]; int n; while ((n = in.read(b)) != -1) out.write(b, 0, n);
                }
            }
        }
        return file;
    }
}

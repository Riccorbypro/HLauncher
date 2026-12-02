// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Path;
import android.graphics.Point;
import android.graphics.PointF;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Display;
import android.view.KeyEvent;
import android.view.ViewConfiguration;
import android.view.accessibility.AccessibilityEvent;

public final class TouchService extends AccessibilityService {
    interface Calibration { void sample(PointF point); }
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static TouchService instance;
    static Calibration calibrator;
    static long completedGestures, deliveredGestures, deliveredPinches;
    private final RadioGesture input = new RadioGesture();
    private ExternalDisplayState output;
    private final Runnable timeout = this::clear;
    private int gestureDisplay = -1;
    private long gestureGeneration;
    private boolean busy;

    static boolean enabled() { return instance != null; }
    static boolean outputReady() { return instance != null && instance.output != null && instance.output.ready(); }
    static String outputStatus() { return instance == null || instance.output == null
            ? "HDMI touch requires Accessibility." : instance.output.status(); }
    static void updateOutput() { if (instance != null && instance.output != null) instance.output.update(); }
    static boolean launchExternal(Intent intent, Bundle options) {
        if (instance == null) return false;
        instance.startActivity(intent, options); return true;
    }
    static void receive(byte[] payload) {
        MAIN.post(() -> {
            if (!RadioService.running) return;
            if (instance != null) instance.consume(payload);
            else if (RadioGesture.valid(payload) && (payload.length == 4 || payload[4] == (byte)255 || payload[9] == (byte)255)) {
                completedGestures++;
                if (completedGestures == 1) RadioService.record("Radio touch received. Enable HLauncher Radio Touch in Accessibility.");
            }
        });
    }
    static void cancelRadioTouch() {
        if (Looper.myLooper() == Looper.getMainLooper()) { if (instance != null) instance.clear(); }
        else MAIN.post(TouchService::cancelRadioTouch);
    }
    @Override protected void onServiceConnected() {
        instance = this; output = new ExternalDisplayState(); output.update();
        HeadunitDisplay.retry(); RadioService.record("HDMI touch: two-contact replay enabled; native Bluetooth controls unchanged");
    }
    @Override public void onDestroy() { clear(); if (instance == this) instance = null; super.onDestroy(); }
    @Override public void onAccessibilityEvent(AccessibilityEvent event) { }
    @Override public void onInterrupt() { clear(); }
    private void consume(byte[] payload) {
        if (!RadioGesture.valid(payload) || output == null) return;
        output.update();
        if (input.idle()) { gestureDisplay = output.displayId(); gestureGeneration = output.generation(); }
        RadioGesture.Result result = input.feed(payload, SystemClock.uptimeMillis());
        MAIN.removeCallbacks(timeout);
        if (result == null) { if (!input.idle()) MAIN.postDelayed(timeout, 4000); return; }
        completedGestures++;
        if (completedGestures == 1) RadioService.record("First radio touch received");
        if (calibrator != null) {
            if (result.contacts.size() == 1 && !result.contacts.get(0).points.isEmpty()) {
                RadioGesture.Point point = result.contacts.get(0).points.get(0);
                calibrator.sample(new PointF(point.x, point.y));
            }
            return;
        }
        if (busy) { RadioService.record("Radio gesture skipped while previous replay is active"); return; }
        output.update();
        if (!ProjectionPolicy.sameDisplayTarget(gestureDisplay, gestureGeneration, output.displayId(), output.generation())) {
            RadioService.record("Radio gesture skipped: HDMI disconnected or resized"); return;
        }
        Point screen = screenSize(this);
        SharedPreferences prefs = getSharedPreferences("mirror", MODE_PRIVATE);
        String key = calibrationKey(screen);
        float x = prefs.getFloat(key + ".x", 0), y = prefs.getFloat(key + ".y", 0);
        float w = prefs.getFloat(key + ".w", 1), h = prefs.getFloat(key + ".h", 1);
        if (!Float.isFinite(x) || !Float.isFinite(y) || !Float.isFinite(w) || !Float.isFinite(h)
                || w <= 0 || h <= 0 || screen.x < 2 || screen.y < 2) return;
        try {
            GestureDescription.Builder builder = new GestureDescription.Builder().setDisplayId(gestureDisplay);
            boolean pinch = result.contacts.size() == 2;
            double timeScale = result.duration > 800 ? 800.0 / result.duration : 1;
            for (RadioGesture.Contact contact : result.contacts) {
                if (contact.points.isEmpty()) return;
                RadioGesture.Point first = contact.points.get(0);
                if (first.x < x || first.x > x + w || first.y < y || first.y > y + h) return;
                float sx = ProjectionPolicy.map(first.x, x, w, screen.x), sy = ProjectionPolicy.map(first.y, y, h, screen.y);
                Path path = new Path(); path.moveTo(sx, sy);
                boolean moved = false;
                int slop = ViewConfiguration.get(this).getScaledTouchSlop();
                for (RadioGesture.Point point : contact.points) {
                    float px = ProjectionPolicy.map(point.x, x, w, screen.x), py = ProjectionPolicy.map(point.y, y, h, screen.y);
                    moved |= Math.hypot(px - sx, py - sy) > slop; path.lineTo(px, py);
                }
                long start = Math.round(contact.start * timeScale);
                long duration = Math.max(35, Math.round((contact.end - contact.start) * timeScale));
                if (!pinch && !moved) {
                    path.reset(); path.moveTo(sx, sy);
                    duration = result.duration >= ViewConfiguration.getLongPressTimeout()
                            ? ViewConfiguration.getLongPressTimeout() + 50L : 35;
                }
                builder.addStroke(new GestureDescription.StrokeDescription(path, start, duration));
            }
            busy = dispatchGesture(builder.build(), new GestureResultCallback() {
                @Override public void onCompleted(GestureDescription description) {
                    busy = false; deliveredGestures++;
                    if (pinch) { deliveredPinches++; RadioService.record("Two-contact gesture delivered to HDMI"); }
                    else if (deliveredGestures == 1) RadioService.record("First Android gesture delivered");
                }
                @Override public void onCancelled(GestureDescription description) { busy = false; RadioService.record("Android cancelled the gesture"); }
            }, MAIN);
            if (!busy) RadioService.record("Android declined the gesture");
        } catch (RuntimeException error) { busy = false; RadioService.record("Gesture rejected: " + error.getMessage()); }
    }
    private void clear() { MAIN.removeCallbacks(timeout); input.clear(); }
    @SuppressWarnings("deprecation") static Point screenSize(Context context) {
        Point size = new Point(); Display display = HeadunitDisplay.selected();
        if (display != null && display.isValid()) display.getRealSize(size); return size;
    }
    static String calibrationKey(Point size) {
        Display display = HeadunitDisplay.selected();
        return "hdmi.full-display.v2." + (display == null ? "none" : HeadunitDisplay.key(display)) + "." + size.x + "x" + size.y;
    }
}

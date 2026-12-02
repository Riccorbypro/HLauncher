// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.app.ActivityManager;
import android.app.ActivityOptions;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.BroadcastReceiver;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.graphics.Point;
import android.graphics.Rect;
import android.hardware.display.DisplayManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.view.Display;

/** Owned by RadioService, never by the phone activity's onPause/onStop lifecycle. */
final class HeadunitDisplay implements DisplayManager.DisplayListener {
    private static HeadunitDisplay instance;
    private final Context context;
    private final DisplayManager manager;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private Display display;
    private boolean requested;
    private boolean ownsSession;
    private OpenHeadunit headunit;
    private int epoch;
    private String status = "Waiting for a separate HDMI display. Enable Samsung DeX.";

    HeadunitDisplay(Context context) {
        this.context = context;
        manager = context.getSystemService(DisplayManager.class);
        instance = this;
        manager.registerDisplayListener(this, handler);
        refresh();
    }

    static Display selected() { return instance == null ? null : instance.display; }
    static String key(Display display) {
        return display.getName() + "." + display.getMode().getPhysicalWidth() + "x" + display.getMode().getPhysicalHeight();
    }
    static String status() { return instance == null ? "Start the HondaLink listener to enable HDMI." : instance.status; }
    static void retry() {
        NativeHdmiTest.close();
        if (instance != null) {
            instance.requested = false;
            instance.refresh();
        }
    }
    static void resume() { if (instance != null) instance.refresh(); }
    static void reconnect() {
        if (instance == null) return;
        HeadunitDisplay owner = instance;
        try {
            OpenHeadunit ohu = owner.headunit == null ? OpenHeadunit.find(owner.context) : owner.headunit;
            owner.context.sendBroadcast(ohu.command("ACTION_DISCONNECT"));
            owner.ownsSession = false;
            int version = ++owner.epoch;
            owner.handler.postDelayed(() -> {
                if (instance != owner || owner.epoch != version) return;
                owner.requested = false; owner.refresh();
            }, 750);
        } catch (RuntimeException error) { launchFailed(error.getMessage()); }
    }
    static String displayInfo() {
        Display selected = selected();
        if (selected == null) return "No separate HDMI display.";
        Point logical = new Point(); selected.getRealSize(logical);
        StringBuilder text = new StringBuilder("Android external display ").append(selected.getName())
                .append("; logical/app size ").append(logical.x).append("×").append(logical.y)
                .append("; reported physical mode ")
                .append(selected.getMode().getPhysicalWidth()).append("×").append(selected.getMode().getPhysicalHeight())
                .append(" @ ").append(selected.getMode().getRefreshRate()).append(" Hz; advertised modes:");
        for (Display.Mode mode : selected.getSupportedModes()) text.append("\n").append(mode.getPhysicalWidth())
                .append("×").append(mode.getPhysicalHeight()).append(" @ ").append(mode.getRefreshRate()).append(" Hz");
        return text.toString();
    }
    static void launchFailed(String reason) {
        if (instance != null) {
            instance.requested = false;
            instance.status = "Android Auto launch failed: " + reason;
            RadioService.record(instance.status);
        }
    }
    static void projectionLaunched() {
        if (instance == null || instance.headunit == null || instance.display == null) return;
        HeadunitDisplay owner = instance;
        final int generation = ++owner.epoch;
        owner.handler.postDelayed(() -> {
            if (instance != owner || owner.display == null || generation != owner.epoch) return;
            owner.context.sendOrderedBroadcast(owner.headunit.command("ACTION_QUERY_STATE"), null,
                    new BroadcastReceiver() {
                        @Override public void onReceive(Context context, Intent intent) {
                            if (instance != owner || owner.display == null || generation != owner.epoch) return;
                            boolean connected = false;
                            try { connected = new org.json.JSONObject(getResultData()).optBoolean("connected"); }
                            catch (org.json.JSONException | NullPointerException ignored) { }
                            if (connected) {
                                RadioService.record("Reusing the active Open Headunit Android Auto session");
                            } else {
                                owner.context.sendBroadcast(owner.headunit.command("ACTION_START_SELF_MODE").putExtra("no_ui", true));
                                owner.ownsSession = true;
                                RadioService.record("Requested Open Headunit self-mode without phone UI");
                            }
                        }
                    }, owner.handler, 0, null, null);
        }, 400);
    }

    private void refresh() {
        Display next = null;
        Display[] displays = manager.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION);
        String preferred = context.getSharedPreferences("mirror", Context.MODE_PRIVATE).getString("display", "");
        int candidates = 0;
        int matches = 0;
        for (Display candidate : displays) {
            if (candidate.getDisplayId() == Display.DEFAULT_DISPLAY
                    || (candidate.getFlags() & Display.FLAG_PRIVATE) != 0) continue;
            candidates++;
            if (preferred.equals(key(candidate))) { next = candidate; matches++; }
            else if (next == null) next = candidate;
        }
        if (candidates > 1 && matches != 1) next = null;
        if (display != null && (next == null || display.getDisplayId() != next.getDisplayId())) {
            stopOwnedSession();
            requested = false;
            epoch++;
        }
        display = next;
        if (Build.VERSION.SDK_INT < 30) {
            status = "Separate-display radio touch requires Android 11 or later.";
            display = null;
        }
        TouchService.updateOutput();
        if (display == null) {
            status = candidates > 1 ? "Select the HDMI display on the phone."
                    : "Waiting for a separate HDMI display. Enable Samsung DeX; mirroring shares the phone screen.";
            return;
        }
        if (!TouchService.enabled()) {
            status = "HDMI found. Enable HLauncher Radio Touch in Accessibility.";
            return;
        }
        if (!requested) launch();
    }

    private void launch() {
        try {
            headunit = OpenHeadunit.find(context);
            Intent projection = headunit.projectionIntent();
            if (!context.getSystemService(ActivityManager.class).isActivityStartAllowedOnDisplay(
                    context, display.getDisplayId(), projection)) {
                throw new IllegalStateException("Android refused an app on this display; enable DeX");
            }
            RadioService.record("Found Open Headunit " + headunit.version + ": " + headunit.projection.flattenToShortString());
            launchExternal(new Intent(context, ProjectionLaunchActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            requested = true;
            status = "Open Headunit requested on " + display.getName() + ". Waiting for its projection window.";
            RadioService.record(status);
        } catch (RuntimeException e) {
            String nextStatus = "HDMI launch blocked: " + e.getMessage();
            if (!nextStatus.equals(status)) RadioService.record(nextStatus);
            status = nextStatus;
        }
    }

    static boolean calibrate() {
        if (instance == null || instance.display == null || !TouchService.enabled()) return false;
        try {
            instance.launchExternal(new Intent(instance.context, CalibrationActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return true;
        } catch (RuntimeException e) {
            RadioService.record("Could not open HDMI calibration: " + e.getMessage());
            return false;
        }
    }

    static ActivityOptions fullscreenOptions(int displayId) {
        // Samsung DeX's documented fullscreen request. Non-empty bounds select freeform sizing.
        return ActivityOptions.makeBasic().setLaunchDisplayId(displayId).setLaunchBounds(new Rect());
    }

    private void launchExternal(Intent intent) {
        ActivityOptions options = fullscreenOptions(display.getDisplayId());
        if (!TouchService.launchExternal(intent, options.toBundle()))
            throw new IllegalStateException("Accessibility service is disconnected");
    }

    private void stopOwnedSession() {
        if (ownsSession && headunit != null) context.sendBroadcast(headunit.command("ACTION_DISCONNECT"));
        ownsSession = false;
    }

    void close() {
        NativeHdmiTest.close();
        manager.unregisterDisplayListener(this);
        handler.removeCallbacksAndMessages(null);
        stopOwnedSession();
        if (instance == this) instance = null;
        TouchService.updateOutput();
    }

    @Override public void onDisplayAdded(int id) { refresh(); }
    @Override public void onDisplayRemoved(int id) { refresh(); }
    @Override public void onDisplayChanged(int id) { refresh(); }
}

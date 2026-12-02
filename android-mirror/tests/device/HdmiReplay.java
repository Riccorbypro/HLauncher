package dev.hlauncher.mirror;

import android.app.ActivityOptions;
import android.app.Activity;
import android.app.Instrumentation;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.SystemClock;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

public final class HdmiReplay extends Instrumentation {
    private HeadunitDisplay output;
    private void check(boolean result, String message) { if (!result) throw new AssertionError(message); }
    @Override public void onCreate(Bundle args) { super.onCreate(args); start(); }
    private void pause() { SystemClock.sleep(1500); }
    private void shell(String command) throws Exception {
        try (java.io.InputStream input = new android.os.ParcelFileDescriptor.AutoCloseInputStream(
                getUiAutomation(android.app.UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES).executeShellCommand(command))) {
            while (input.read() != -1) { }
        }
    }
    private String query() throws Exception {
        return query("ACTION_QUERY_STATE");
    }
    private String query(String action) throws Exception {
        ArrayBlockingQueue<String> result = new ArrayBlockingQueue<>(1);
        getTargetContext().sendOrderedBroadcast(OpenHeadunit.find(getTargetContext()).command(action),
            null, new BroadcastReceiver() {
                @Override public void onReceive(Context c, Intent i) { result.offer(getResultData()); }
            }, null, 0, "missing", null);
        String value = result.poll(5, TimeUnit.SECONDS);
        check(value != null && !value.equals("missing"), "fixture query failed");
        return value;
    }
    private void tap() {
        tap(.5f);
    }
    private void tap(float x) {
        // Honda's normalized centre point in the first slot, followed by release.
        int raw = Math.round(x * 32767);
        TouchService.receive(new byte[]{0, 0, 0, 1, 1, (byte)(raw >> 8), (byte)raw, 0x40, 0, 0, 0, 0, 0, 0});
        SystemClock.sleep(70);
        TouchService.receive(new byte[]{0, 0, 0, 0});
        pause();
    }
    private byte[] pair(int a, int x, int b, int y) {
        return HondaSession.bytes(0,0,0,2,a,x>>8,x,0x40,0,b,y>>8,y,0x40,0);
    }
    private void pinch() {
        TouchService.receive(pair(1,10000,1,22000)); SystemClock.sleep(100);
        TouchService.receive(pair(2,6000,2,27000)); SystemClock.sleep(100);
        TouchService.receive(pair(255,0,2,28000)); SystemClock.sleep(100);
        TouchService.receive(new byte[]{0,0,0,0}); pause();
    }
    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            // am instrument force-stops its target. Rebind after that stop, without suppressing
            // the real accessibility service as UiAutomation normally would.
            shell("settings put secure enabled_accessibility_services null");
            shell("settings put secure enabled_accessibility_services dev.hlauncher.mirror/.TouchService");
            shell("settings put secure accessibility_enabled 1");
            shell("pm grant dev.hlauncher.mirror android.permission.BLUETOOTH_CONNECT");
            shell("pm grant dev.hlauncher.mirror android.permission.POST_NOTIFICATIONS");
            for (int i = 0; i < 50 && !TouchService.enabled(); i++) SystemClock.sleep(100);
            check(TouchService.enabled(), "Accessibility did not bind");
            check(OpenHeadunit.find(getTargetContext()).projection.getPackageName().equals("com.andrerinas.headunitrevived"),
                    "Wrong installed applicationId");
            getTargetContext().startActivity(new Intent(getTargetContext(), MainActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), ActivityOptions.makeBasic().setLaunchDisplayId(0).toBundle());
            pause(); pause();
            for (int i = 0; i < 50 && !TouchService.outputStatus().contains("enabled"); i++) SystemClock.sleep(200);
            check(HeadunitDisplay.selected() != null, "No secondary display");
            check(RadioService.running, "Opening the companion did not start the session");
            int id = HeadunitDisplay.selected().getDisplayId();
            check(id != 0 && TouchService.outputReady(), "HDMI touch target is unavailable");
            check(HeadunitDisplay.fullscreenOptions(id).getLaunchBounds().isEmpty(), "DeX fullscreen request has freeform bounds");
            check(TouchService.outputStatus().contains("enabled"), "Projection not recognized: " + TouchService.outputStatus());
            String startup = "";
            for (int i = 0; i < 50; i++) {
                startup = query();
                if (startup.startsWith("true,true,")) break;
                SystemClock.sleep(200);
            }
            check(startup.startsWith("true,true,"), "Projection not resumed or no_ui missing: " + startup);
            tap();
            check(query().endsWith(",1," + id), "Radio touch did not arrive on HDMI: " + query());

            // A different foreground app on the PHONE must leave HDMI resumed and touchable.
            getTargetContext().startActivity(new Intent(android.provider.Settings.ACTION_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), ActivityOptions.makeBasic().setLaunchDisplayId(0).toBundle());
            pause();
            check(query().startsWith("true,true,"), "Phone app covered external projection: " + query());
            tap();
            check(query().endsWith(",2," + id), "Background radio touch failed: " + query());
            pinch();
            check(TouchService.deliveredPinches == 1, "Two-stroke Android gesture was not completed");
            check(query("ACTION_TEST_DETAILS").startsWith("2,"), "OHU fixture did not receive two simultaneous pointers");
            runOnMainSync(() -> RadioControls.send(getTargetContext(), 87, "Honda iAP test"));
            pause();
            check(query("ACTION_TEST_DETAILS").endsWith(",87"), "iAP media command did not reach OHU raw-key receiver");
            org.json.JSONObject profile = new org.json.JSONObject(HeadunitProfile.json()).getJSONObject("settings");
            check(profile.getInt("fullscreen-mode") == 3 && profile.getInt("video-fit-mode") == 0
                    && profile.getInt("media-audio-stream") == 3, "Wrong OHU display/audio profile");

            // Replacing the EXTERNAL app must leave radio touch active across the full display.
            ArrayBlockingQueue<Intent> touches = new ArrayBlockingQueue<>(8);
            BroadcastReceiver receiver = new BroadcastReceiver() {
                @Override public void onReceive(Context context, Intent intent) { touches.offer(intent); }
            };
            getTargetContext().registerReceiver(receiver, new android.content.IntentFilter(
                    "dev.hlauncher.mirror.TEST_EXTERNAL_TOUCH"), Context.RECEIVER_EXPORTED);
            getTargetContext().startActivity(new Intent().setComponent(new ComponentName(
                    "dev.hlauncher.mirror.test", "dev.hlauncher.mirror.test.ExternalActivity"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), HeadunitDisplay.fullscreenOptions(id).toBundle());
            pause();
            check(TouchService.outputStatus().contains("enabled"), "Touch paused when external app changed");
            long delivered = TouchService.deliveredGestures;
            tap();
            Intent other = touches.poll(3, TimeUnit.SECONDS);
            check(other != null && other.getIntExtra("display", -1) == id, "Touch did not reach the other external app");
            tap(.02f);
            Intent edge = touches.poll(3, TimeUnit.SECONDS);
            check(edge != null && edge.getFloatExtra("x", 9999) < 50, "Left edge of HDMI display was blocked");
            check(TouchService.deliveredGestures == delivered + 2, "Display-wide gestures not completed");
            getTargetContext().unregisterReceiver(receiver);
            runOnMainSync(() -> NativeHdmiTest.toggle(getTargetContext()));
            pause();
            check(NativeHdmiTest.visible(), "Native Presentation did not open");
            long nativeTouches = NativeHdmiTest.touches;
            tap();
            check(NativeHdmiTest.touches == nativeTouches + 1, "Radio touch did not reach native Presentation");
            runOnMainSync(NativeHdmiTest::close);
            check(!NativeHdmiTest.visible(), "Native Presentation did not close");
            getTargetContext().stopService(new Intent(getTargetContext(), RadioService.class));
            pause();
            check(HeadunitDisplay.selected() == null && !TouchService.outputReady(), "Stop left HDMI routing active");
            result.putString("stream", "PASS: startup, fullscreen request, no_ui, background phone app, two-pointer replay, OHU media keys, profile values, external/edge touch, native Presentation input and cleanup\n");
            finish(Activity.RESULT_OK, result);
        } catch (Throwable e) {
            result.putString("stream", "FAIL: " + e + "\n" + RadioService.diagnostics());
            finish(Activity.RESULT_CANCELED, result);
        }
    }
}

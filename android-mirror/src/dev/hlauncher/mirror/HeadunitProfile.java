// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import android.os.Looper;
import org.json.JSONObject;

/** Uses OHU's supported configuration interface; respects its external-configuration opt-in. */
final class HeadunitProfile {
    static String json() {
        try {
            JSONObject settings = new JSONObject().put("fullscreen-mode", 3).put("video-fit-mode", 0)
                    .put("inset-left", 0).put("inset-top", 0).put("inset-right", 0).put("inset-bottom", 0)
                    .put("enable-floating-button", false).put("enable-audio-sink", true)
                    .put("separate-audio-streams", false).put("media-audio-stream", 3)
                    .put("guidance-audio-stream", 3).put("system-audio-stream", 3);
            return new JSONObject().put("format", "open-headunit-settings").put("version", 1)
                    .put("settings", settings).toString();
        } catch (org.json.JSONException impossible) { throw new IllegalStateException(impossible); }
    }
    static void apply(Context context) {
        try {
            OpenHeadunit ohu = OpenHeadunit.find(context);
            context.sendOrderedBroadcast(ohu.command("ACTION_SET_SETTINGS").putExtra("json", json()), null,
                    new BroadcastReceiver() {
                        @Override public void onReceive(Context receivedContext, Intent intent) {
                            try {
                                JSONObject reply = new JSONObject(getResultData());
                                if (!reply.optBoolean("ok") || reply.optInt("imported", 0) < 1) {
                                    String reason = reply.optString("error", reply.optString("reason", "No settings were confirmed"));
                                    RadioService.record("OHU profile not applied: " + reason
                                            + ". Enable Allow external configuration in Open Headunit, then retry.");
                                    return;
                                }
                                RadioService.record("OHU profile: " + reply.optInt("imported") + " settings applied, "
                                        + reply.optInt("skipped") + " skipped. Immersive / Fill / media audio requested; reconnecting AA.");
                                HeadunitDisplay.reconnect();
                            } catch (Exception error) {
                                RadioService.record("OHU did not confirm profile application. Check its Allow external configuration setting.");
                            }
                        }
                    }, new Handler(Looper.getMainLooper()), 0, null, null);
        } catch (RuntimeException error) { RadioService.record("OHU profile unavailable: " + error.getMessage()); }
    }
}

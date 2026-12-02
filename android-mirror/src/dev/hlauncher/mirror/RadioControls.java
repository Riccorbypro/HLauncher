// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import android.view.KeyEvent;
import java.util.HashMap;

/** HLauncher sdk/buttons.py key mapping and 180 ms cross-source duplicate bound. */
final class RadioControls {
    private static final HashMap<Integer, Long> LAST = new HashMap<>();
    static long received;
    static int key(String name) {
        switch (name) {
            case "previous": return 88;
            case "next": return 87;
            case "play_pause": return 85;
            case "play": return 126;
            case "pause": return 127;
            case "stop": return 86;
            case "voice_assistant": return 84;
            case "answer": return 5;
            case "hang_up": return 6;
            default: return -1;
        }
    }
    static boolean supported(int key) {
        return key == 88 || key == 87 || key == 85 || key == 126 || key == 127 || key == 86 || key == 84
                || key == 231 || key == 5 || key == 6;
    }
    static void send(Context context, int key, String source) {
        if (!supported(key) || !RadioService.running) return;
        if (key == 231) key = 84;
        long now = SystemClock.uptimeMillis();
        Long previous = LAST.get(key);
        if (previous != null && now - previous < 180) return;
        LAST.put(key, now);
        received++;
        try {
            OpenHeadunit ohu = OpenHeadunit.find(context);
            context.sendBroadcast(new Intent("com.android.music.musicservicecommand")
                    .setComponent(new ComponentName(ohu.projection.getPackageName(),
                            ProjectionPolicy.NAMESPACE + ".app.RemoteControlReceiver")).putExtra("keycode", key));
            RadioService.record("Radio control " + source + ": key " + key + " sent to Android Auto");
        } catch (RuntimeException e) { RadioService.record("Radio control could not be sent: " + e.getMessage()); }
    }
}

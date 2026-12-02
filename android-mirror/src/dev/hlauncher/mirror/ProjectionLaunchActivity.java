// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.app.Activity;
import android.app.ActivityOptions;
import android.graphics.Color;
import android.graphics.Point;
import android.graphics.Rect;
import android.os.Bundle;
import android.os.Handler;
import android.view.Display;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.TextView;

/** Starts the projection with Samsung's documented fullscreen launch bounds. */
public final class ProjectionLaunchActivity extends Activity {
    private final Handler handler = new Handler();
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Display display = getWindowManager().getDefaultDisplay();
        if (HeadunitDisplay.selected() == null || display.getDisplayId() != HeadunitDisplay.selected().getDisplayId()) {
            RadioService.record("Refused projection launchpad on the phone screen"); finish(); return;
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(5894);
        TextView message = new TextView(this);
        message.setGravity(Gravity.CENTER); message.setTextColor(Color.WHITE); message.setBackgroundColor(Color.BLACK);
        message.setText("Starting Android Auto…"); setContentView(message);
        // DeX can reject low physical timings even when the sink advertises them.
        // Leave its negotiated HDMI mode intact and request fullscreen app placement instead.
        handler.postDelayed(() -> {
            if (isFinishing() || HeadunitDisplay.selected() == null
                    || display.getDisplayId() != HeadunitDisplay.selected().getDisplayId()) { finish(); return; }
            try {
                OpenHeadunit ohu = OpenHeadunit.find(this);
                Point size = new Point(); display.getRealSize(size);
                // Samsung documents Rect(0,0,0,0) as fullscreen in DeX. A display-sized
                // or aspect-fitted non-empty rectangle requests an ordinary freeform window.
                startActivity(ohu.projectionIntent(), HeadunitDisplay.fullscreenOptions(display.getDisplayId()).toBundle());
                HeadunitDisplay.projectionLaunched();
                RadioService.record("Android external display reports " + size.x + "x" + size.y
                        + "; requested DeX fullscreen. HDMI wire timing is not measured by this app.");
                finish();
            } catch (RuntimeException e) {
                message.setText("Android Auto could not start.\n" + e.getMessage());
                HeadunitDisplay.launchFailed(e.getMessage());
            }
        }, 350);
    }
    @Override protected void onDestroy() { handler.removeCallbacksAndMessages(null); super.onDestroy(); }
}

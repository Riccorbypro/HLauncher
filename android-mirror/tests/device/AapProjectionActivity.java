package com.andrerinas.openheadunit.aap;

import android.app.Activity;
import android.os.Bundle;
import android.view.MotionEvent;
import android.view.View;
import android.widget.TextView;

/** Test double only. Does not implement or claim to test Android Auto. */
public final class AapProjectionActivity extends Activity {
    private TextView content;
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().getDecorView().setSystemUiVisibility(5894);
        content = new TextView(this);
        content.setText("Projection fixture");
        content.setBackgroundColor(0xff206040);
        content.setTextColor(-1);
        setContentView(content);
    }
    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        android.content.SharedPreferences state = getSharedPreferences("test", 0);
        state.edit().putInt("maxPointers", Math.max(event.getPointerCount(), state.getInt("maxPointers", 0))).commit();
        if (event.getActionMasked() == MotionEvent.ACTION_UP) {
            android.content.SharedPreferences p = getSharedPreferences("test", 0);
            p.edit().putInt("touches", p.getInt("touches", 0) + 1)
                    .putInt("touchDisplay", getDisplay().getDisplayId()).commit();
        }
        return true;
    }
    @Override public void onResume() {
        super.onResume(); getSharedPreferences("test", 0).edit().putBoolean("resumed", true).commit();
        // Real OHU sends widget window-state events after the activity event. These must not
        // replace its activity identity and leave the output black.
        content.postDelayed(() -> content.sendAccessibilityEvent(
                android.view.accessibility.AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED), 400);
    }
    @Override public void onPause() {
        getSharedPreferences("test", 0).edit().putBoolean("resumed", false).commit(); super.onPause();
    }
}

package dev.hlauncher.mirror.test;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.MotionEvent;
import android.widget.TextView;

/** A separate application, proving touch does not depend on Open Headunit identity. */
public final class ExternalActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().getDecorView().setSystemUiVisibility(5894);
        TextView content = new TextView(this);
        content.setText("External app touch target"); content.setBackgroundColor(0xff304050);
        setContentView(content);
    }
    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_UP)
            sendBroadcast(new Intent("dev.hlauncher.mirror.TEST_EXTERNAL_TOUCH").setPackage("dev.hlauncher.mirror")
                    .putExtra("display", getDisplay().getDisplayId()).putExtra("x", event.getX()).putExtra("y", event.getY()));
        return true;
    }
}

// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.app.Activity;
import android.content.res.Configuration;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Point;
import android.graphics.PointF;
import android.os.Bundle;
import android.view.View;
import android.widget.Toast;

public final class CalibrationActivity extends Activity implements TouchService.Calibration {
    private PointF first;
    private PointF firstTarget;
    private Target view;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (HeadunitDisplay.selected() == null || getWindowManager().getDefaultDisplay().getDisplayId()
                != HeadunitDisplay.selected().getDisplayId()) { finish(); return; }
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        view = new Target();
        setContentView(view);
    }

    @Override protected void onResume() {
        super.onResume();
        if (view == null) return;
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        TouchService.calibrator = this;
        TouchService.updateOutput();
    }

    @Override protected void onPause() {
        if (TouchService.calibrator == this) TouchService.calibrator = null;
        TouchService.cancelRadioTouch();
        super.onPause();
    }

    @Override protected void onDestroy() {
        super.onDestroy();
        if (isFinishing() && RadioService.running) HeadunitDisplay.retry();
    }

    @Override public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        first = firstTarget = null;
        view.invalidate();
    }

    @Override public void sample(PointF point) {
        if (view.getWidth() == 0 || view.getHeight() == 0) return;
        Point size = TouchService.screenSize(this);
        int[] location = new int[2];
        view.getLocationOnScreen(location);
        float fraction = first == null ? 0.2f : 0.8f;
        PointF target = new PointF((location[0] + view.getWidth() * fraction) / (size.x - 1),
                (location[1] + view.getHeight() * fraction) / (size.y - 1));
        if (first == null) {
            first = point;
            firstTarget = target;
            view.invalidate();
            return;
        }
        float w = (point.x - first.x) / (target.x - firstTarget.x);
        float h = (point.y - first.y) / (target.y - firstTarget.y);
        float x = first.x - w * firstTarget.x;
        float y = first.y - h * firstTarget.y;
        if (w < 0.12f || h < 0.12f || x < -0.12f || y < -0.12f || x + w > 1.12f || y + h > 1.12f) {
            first = firstTarget = null;
            Toast.makeText(this, "Try again. Tap the centre of each target on the radio.", Toast.LENGTH_LONG).show();
            view.invalidate();
            return;
        }
        String key = TouchService.calibrationKey(size);
        getSharedPreferences("mirror", MODE_PRIVATE).edit().putFloat(key + ".x", x)
                .putFloat(key + ".y", y).putFloat(key + ".w", w).putFloat(key + ".h", h).apply();
        RadioService.record("Saved " + key + " touch calibration");
        finish();
    }

    private final class Target extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        Target() {
            super(CalibrationActivity.this);
            setBackgroundColor(0xff102840);
        }

        @Override protected void onDraw(Canvas canvas) {
            float fraction = first == null ? 0.2f : 0.8f;
            float x = getWidth() * fraction;
            float y = getHeight() * fraction;
            float density = getResources().getDisplayMetrics().density;
            paint.setColor(0xff65d6ff);
            paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(3 * density);
            canvas.drawRect(2 * density, 2 * density, getWidth() - 2 * density, getHeight() - 2 * density, paint);
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0xff65d6ff);
            canvas.drawCircle(x, y, 18 * density, paint);
            paint.setColor(Color.BLACK);
            canvas.drawCircle(x, y, 3 * density, paint);
            paint.setColor(Color.WHITE);
            paint.setTextSize(16 * density);
            paint.setTextAlign(Paint.Align.CENTER);
            canvas.drawText(first == null ? "Tap the dot on the radio (1 of 2)" : "Tap the dot on the radio (2 of 2)",
                    getWidth() / 2f, getHeight() / 2f, paint);
        }
    }
}

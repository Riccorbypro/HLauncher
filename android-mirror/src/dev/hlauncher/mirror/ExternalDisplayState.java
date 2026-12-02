// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.graphics.Point;
import android.view.Display;

/** Tracks only the selected HDMI display and its geometry. Never gates on app/window identity. */
final class ExternalDisplayState {
    private int displayId = -1;
    private final Point size = new Point();
    private long generation;

    int displayId() { return displayId; }
    long generation() { return generation; }
    boolean ready() { return displayId > 0 && size.x > 1 && size.y > 1; }
    String status() {
        return ready() ? "Radio touch enabled across HDMI display " + displayId + " (" + size.x + "×" + size.y
                + "), regardless of app." : "Radio touch waiting for a separate HDMI display.";
    }

    void update() {
        Display display = HeadunitDisplay.selected();
        Point next = new Point();
        int id = -1;
        if (display != null && display.isValid() && display.getDisplayId() != Display.DEFAULT_DISPLAY) {
            id = display.getDisplayId();
            display.getRealSize(next);
        }
        if (id != displayId || !size.equals(next)) {
            displayId = id;
            size.set(next.x, next.y);
            generation++;
            TouchService.cancelRadioTouch();
        }
    }
}

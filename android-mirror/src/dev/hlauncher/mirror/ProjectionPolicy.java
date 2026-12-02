// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

/** Component discovery and display-only gesture routing rules. */
final class ProjectionPolicy {
    // Installed applicationId differs from the Java/Kotlin namespace in upstream releases.
    static final String PACKAGE = "com.andrerinas.headunitrevived";
    static final String NAMESPACE = "com.andrerinas.openheadunit";
    static final String ACTIVITY = NAMESPACE + ".aap.AapProjectionActivity";

    static boolean isProjection(String packageName, String className) {
        return (PACKAGE.equals(packageName) || NAMESPACE.equals(packageName))
                && (ACTIVITY.equals(className) || (PACKAGE + ".aap.AapProjectionActivity").equals(className));
    }

    static boolean sameDisplayTarget(int display, long generation, int currentDisplay, long currentGeneration) {
        return display > 0 && display == currentDisplay && generation == currentGeneration;
    }
    static float[] panelFit(int signalWidth, int signalHeight, boolean fit) {
        if (!fit || signalWidth < 2 || signalHeight < 2) return new float[]{0, 0, 1, 1};
        float signalRatio = (float)signalWidth / signalHeight;
        float panelRatio = 720f / 480f;
        if (signalRatio >= panelRatio) {
            float h = panelRatio / signalRatio;
            return new float[]{0, (1 - h) / 2, 1, h};
        }
        float w = signalRatio / panelRatio;
        return new float[]{(1 - w) / 2, 0, w, 1};
    }

    static float map(float raw, float offset, float extent, int pixels) {
        if (!Float.isFinite(raw) || !Float.isFinite(offset) || !Float.isFinite(extent)
                || extent <= 0 || pixels < 2) return Float.NaN;
        return Math.max(0, Math.min(1, (raw - offset) / extent)) * (pixels - 1);
    }
}

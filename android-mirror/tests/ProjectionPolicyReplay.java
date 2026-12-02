package dev.hlauncher.mirror;

public final class ProjectionPolicyReplay {
    private static void check(boolean result, String message) {
        if (!result) throw new AssertionError(message);
    }
    public static void main(String[] args) {
        check(ProjectionPolicy.isProjection(ProjectionPolicy.PACKAGE, ProjectionPolicy.ACTIVITY), "projection rejected");
        check(!ProjectionPolicy.isProjection(ProjectionPolicy.PACKAGE, ProjectionPolicy.PACKAGE + ".main.MainActivity"), "OHU launcher accepted");
        check(!ProjectionPolicy.isProjection("other.app", ProjectionPolicy.ACTIVITY), "other package accepted");
        check(!ProjectionPolicy.isProjection(ProjectionPolicy.PACKAGE, null), "unidentified window accepted");
        check(ProjectionPolicy.sameDisplayTarget(2, 8, 2, 8), "stable external display rejected");
        check(!ProjectionPolicy.sameDisplayTarget(0, 8, 0, 8), "phone display accepted");
        check(!ProjectionPolicy.sameDisplayTarget(-1, 8, -1, 8), "missing display accepted");
        check(!ProjectionPolicy.sameDisplayTarget(2, 8, 3, 8), "gesture survived HDMI replacement");
        check(!ProjectionPolicy.sameDisplayTarget(2, 8, 2, 9), "gesture survived HDMI resize");
        check(Math.abs(ProjectionPolicy.map(.5f, .1f, .8f, 1281) - 640) < .01, "calibrated midpoint");
        check(ProjectionPolicy.map(0, .1f, .8f, 1281) == 0, "lower clamp");
        check(ProjectionPolicy.map(1, .1f, .8f, 1281) == 1280, "upper clamp");
        check(Float.isNaN(ProjectionPolicy.map(.5f, 0, 0, 1280)), "zero calibration extent accepted");
        check(Float.isNaN(ProjectionPolicy.map(Float.NaN, 0, 1, 1280)), "nonfinite packet accepted");
        float[] fit = ProjectionPolicy.panelFit(1600, 900, true);
        check(Math.abs(fit[1] - .078125f) < .00001 && Math.abs(fit[3] - .84375f) < .00001, "Honda letterbox preset");
        check(ProjectionPolicy.panelFit(720, 480, true)[3] == 1, "native panel changed");
        System.out.println("PASS: component identity, external-display routing, resize/disconnect rejection and calibration mapping");
    }
}

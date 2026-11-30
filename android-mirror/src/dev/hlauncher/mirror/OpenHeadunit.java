// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;

final class OpenHeadunit {
    final ComponentName projection;
    final ComponentName receiver;
    final String version;

    private OpenHeadunit(ComponentName projection, ComponentName receiver, String version) {
        this.projection = projection; this.receiver = receiver; this.version = version;
    }

    static OpenHeadunit find(Context context) throws IllegalStateException {
        boolean installed = false;
        String problem = "";
        for (String pkg : new String[]{ProjectionPolicy.PACKAGE, ProjectionPolicy.NAMESPACE}) {
            try {
                PackageInfo info = context.getPackageManager().getPackageInfo(pkg,
                        PackageManager.GET_ACTIVITIES | PackageManager.GET_RECEIVERS);
                installed = true;
                ComponentName activity = null, receiver = null;
                if (info.activities != null) for (ActivityInfo item : info.activities) {
                    if (item.enabled && item.exported && ProjectionPolicy.isProjection(pkg, item.name))
                        activity = new ComponentName(pkg, item.name);
                }
                if (info.receivers != null) for (ActivityInfo item : info.receivers) {
                    if (item.enabled && item.exported && item.name.endsWith(".automation.AutomationReceiver"))
                        receiver = new ComponentName(pkg, item.name);
                }
                if (activity != null && receiver != null) return new OpenHeadunit(activity, receiver, info.versionName);
                problem = pkg + " " + info.versionName + " lacks an exported "
                        + (activity == null ? "projection activity" : "automation receiver");
            } catch (PackageManager.NameNotFoundException ignored) { }
        }
        throw new IllegalStateException(installed ? problem + ". Update Open Headunit."
                : "Open Headunit is not installed or visible to Android. Expected com.andrerinas.headunitrevived.");
    }

    Intent projectionIntent() {
        return new Intent().setComponent(projection).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT).putExtra("expect_session", true);
    }

    Intent command(String action) {
        // Actions use the namespace, even though components use the installed applicationId.
        return new Intent(ProjectionPolicy.NAMESPACE + "." + action).setComponent(receiver);
    }
}

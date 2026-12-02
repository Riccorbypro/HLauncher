package com.andrerinas.openheadunit.automation;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class AutomationReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        android.content.SharedPreferences p = context.getSharedPreferences("test", 0);
        if (intent.getAction().endsWith("ACTION_TEST_DETAILS")) {
            setResultData(p.getInt("maxPointers", 0) + "," + p.getInt("lastKey", -1));
            return;
        }
        if (intent.getAction().endsWith("ACTION_START_SELF_MODE"))
            p.edit().putBoolean("no_ui", intent.getBooleanExtra("no_ui", false)).commit();
        setResultData(p.getBoolean("resumed", false) + "," + p.getBoolean("no_ui", false)
                + "," + p.getInt("touches", 0) + "," + p.getInt("touchDisplay", -1));
    }
}

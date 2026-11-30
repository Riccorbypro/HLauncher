package com.andrerinas.openheadunit.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class RemoteControlReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        int key = intent.getIntExtra("keycode", -1);
        context.getSharedPreferences("test", 0).edit().putInt("lastKey", key).commit();
    }
}

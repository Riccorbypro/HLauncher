package dev.hlauncher.hdmibars.test;
import android.app.*;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import java.io.*;
import java.lang.reflect.*;

public class ReportSmoke extends Instrumentation {
    @Override public void onCreate(Bundle args) { super.onCreate(args); start(); }
    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            Context context = getTargetContext();
            Intent intent = new Intent().setClassName(context, "dev.hlauncher.hdmibars.MainActivity").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            Activity activity = startActivitySync(intent, ActivityOptions.makeBasic().setLaunchDisplayId(0).toBundle());
            Thread.sleep(2000);
            runOnMainSync(() -> {
                try {
                    Field field = activity.getClass().getDeclaredField("bars"); field.setAccessible(true);
                    Object original = field.get(activity);
                    if (original == null) throw new AssertionError("Missing presentation");
                    Method request = activity.getClass().getDeclaredMethod("requestMode", int.class, int.class); request.setAccessible(true);
                    Presentation presentation = (Presentation) original;
                    for (int[] dimensions : new int[][]{{1280,720},{640,480},{720,480}}) {
                        request.invoke(activity, dimensions[0], dimensions[1]);
                        int id = presentation.getWindow().getAttributes().preferredDisplayModeId;
                        boolean found = false;
                        for (android.view.Display.Mode mode : presentation.getDisplay().getSupportedModes()) {
                            if (mode.getModeId() == id && mode.getPhysicalWidth() == dimensions[0] && mode.getPhysicalHeight() == dimensions[1]) found = true;
                        }
                        if (!found) throw new AssertionError("Wrong mode preference " + dimensions[0] + "x" + dimensions[1]);
                        if (original != field.get(activity)) throw new AssertionError("Presentation recreated on mode request");
                    }
                    int saved = presentation.getWindow().getAttributes().preferredDisplayModeId;
                    request.invoke(activity, 1920, 1080);
                    if (saved != presentation.getWindow().getAttributes().preferredDisplayModeId) throw new AssertionError("Unsupported mode changed preference");
                    request.invoke(activity,0,0);
                    if (presentation.getWindow().getAttributes().preferredDisplayModeId != 0) throw new AssertionError("Auto failed");
                    request.invoke(activity,720,480);
                } catch (Exception e) { throw new RuntimeException(e); }
            });
            Thread.sleep(3500);
            final String[] snapshot = new String[1];
            Class<?> diagnostics = context.getClassLoader().loadClass("dev.hlauncher.hdmibars.Diagnostics");
            Method capture = diagnostics.getDeclaredMethod("snapshot", Context.class, String.class); capture.setAccessible(true);
            Method export = diagnostics.getDeclaredMethod("export", Context.class, String.class); export.setAccessible(true);
            Method event = diagnostics.getDeclaredMethod("event", String.class); event.setAccessible(true);
            event.invoke(null, "EXPORT_SMOKE_MARKER");
            runOnMainSync(() -> {
                try {
                    Method state = activity.getClass().getDeclaredMethod("renderState"); state.setAccessible(true);
                    snapshot[0] = (String) capture.invoke(null, activity, state.invoke(activity));
                } catch (Exception e) { throw new RuntimeException(e); }
            });
            File file = (File) export.invoke(null, context, snapshot[0]);
            Uri uri = Uri.parse("content://dev.hlauncher.hdmibars.reports/" + file.getName());
            String text;
            try (InputStream in = context.getContentResolver().openInputStream(uri)) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream(); byte[] b = new byte[8192]; int n;
                while ((n = in.read(b)) != -1) bytes.write(b,0,n);
                text = bytes.toString("UTF-8");
            }
            for (String required : new String[]{"HDMI Color Bars 0.3", "Supported mode:", "720", "EXPORT_SMOKE_MARKER", "expectedBars=true", "LIMITS:", "Frame posted", "First TextureView update"}) {
                if (!text.contains(required)) throw new AssertionError("Missing " + required + "\n" + text);
            }
            try (Cursor cursor = context.getContentResolver().query(uri,null,null,null,null)) {
                if (cursor == null || !cursor.moveToFirst()) throw new AssertionError("Missing provider metadata");
                if (!cursor.getString(0).equals(file.getName()) || cursor.getLong(1) != file.length()) throw new AssertionError("Wrong provider metadata");
            }
            try { context.getContentResolver().openOutputStream(uri); throw new AssertionError("Provider allowed write"); }
            catch (FileNotFoundException expected) {}
            result.putString("stream", "PASS: 720p/640x480/480p/Auto preferences, unsupported-mode rejection, stable presentation, bars readback and diagnostic export\n" + snapshot[0]);
            finish(Activity.RESULT_OK,result);
        } catch (Throwable error) {
            result.putString("stream", android.util.Log.getStackTraceString(error)); finish(Activity.RESULT_CANCELED,result);
        }
    }
}

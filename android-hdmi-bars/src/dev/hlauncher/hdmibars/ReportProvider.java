// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.hdmibars;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;

/** Non-exported read-only provider; Android grants access only to the chosen share target. */
public final class ReportProvider extends ContentProvider {
    @Override public boolean onCreate() { return true; }
    private File report(Uri uri) throws FileNotFoundException {
        String name = uri.getLastPathSegment();
        if (!"dev.hlauncher.hdmibars.reports".equals(uri.getAuthority()) || name == null
                || !name.matches("HDMI-display-report-[0-9]+\\.txt") || uri.getPathSegments().size() != 1)
            throw new FileNotFoundException("Invalid report URI");
        File result = new File(new File(getContext().getCacheDir(), "reports"), name);
        if (!result.isFile()) throw new FileNotFoundException(name);
        return result;
    }
    @Override public String getType(Uri uri) { return "text/plain"; }
    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException("Read only");
        return ParcelFileDescriptor.open(report(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }
    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) {
        try {
            File file = report(uri);
            String[] columns = projection == null ? new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : projection;
            MatrixCursor cursor = new MatrixCursor(columns); Object[] values = new Object[columns.length];
            for (int i = 0; i < columns.length; i++) {
                if (OpenableColumns.DISPLAY_NAME.equals(columns[i])) values[i] = file.getName();
                if (OpenableColumns.SIZE.equals(columns[i])) values[i] = file.length();
            }
            cursor.addRow(values); return cursor;
        } catch (FileNotFoundException e) { return null; }
    }
    @Override public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri u, String s, String[] a) { throw new UnsupportedOperationException(); }
}

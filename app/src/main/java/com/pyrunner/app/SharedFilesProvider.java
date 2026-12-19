package com.pyrunner.app;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;

import java.io.File;
import java.io.FileNotFoundException;

/** يسمح بمشاركة ملفات المخرجات مع تطبيقات أخرى (VLC، تيليجرام…) بلا أذونات تخزين. */
public class SharedFilesProvider extends ContentProvider {

    public static final String AUTHORITY = "com.pyrunner.app.files";

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        String path = uri.getPath();
        if (path == null) {
            throw new FileNotFoundException("مسار فارغ");
        }
        while (path.startsWith("/")) {
            path = path.substring(1);
        }
        File base = getContext() == null ? null : getContext().getFilesDir();
        if (base == null) {
            throw new FileNotFoundException("لا يوجد مجلد تطبيق");
        }
        File file = new File(base, path);
        try {
            if (!file.getCanonicalPath().startsWith(base.getCanonicalPath())) {
                throw new FileNotFoundException("مسار غير مسموح");
            }
        } catch (java.io.IOException e) {
            throw new FileNotFoundException("مسار غير صالح");
        }
        if (!file.isFile()) {
            throw new FileNotFoundException("الملف غير موجود: " + path);
        }
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection,
                        String[] selectionArgs, String sortOrder) {
        return null;
    }

    @Override
    public String getType(Uri uri) {
        return "application/octet-stream";
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        return 0;
    }
}

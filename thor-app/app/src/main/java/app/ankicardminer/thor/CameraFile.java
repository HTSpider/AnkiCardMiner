package app.ankicardminer.thor;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;

import java.io.File;
import java.io.FileNotFoundException;

/** The one file the camera app writes a photo of a page into (cache/camera/shot.jpg), and nothing else. */
public final class CameraFile extends ContentProvider {
    static final String AUTHORITY = "app.ankicardminer.thor.camera";
    static final Uri SHOT = Uri.parse("content://" + AUTHORITY + "/shot.jpg");

    static File shot(android.content.Context context) {
        File folder = new File(context.getCacheDir(), "camera");
        folder.mkdirs();
        return new File(folder, "shot.jpg");
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"shot.jpg".equals(uri.getLastPathSegment())) throw new FileNotFoundException();
        int how = mode.contains("w") ? ParcelFileDescriptor.MODE_READ_WRITE | ParcelFileDescriptor.MODE_CREATE | ParcelFileDescriptor.MODE_TRUNCATE
                : ParcelFileDescriptor.MODE_READ_ONLY;
        return ParcelFileDescriptor.open(shot(getContext()), how);
    }

    @Override
    public String getType(Uri uri) {
        return "image/jpeg";
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] args, String sort) {
        return null;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] args) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] args) {
        return 0;
    }
}

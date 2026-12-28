package app.ankicardminer.thor;

import android.graphics.Bitmap;
import android.util.Base64;

import java.io.ByteArrayOutputStream;

/** The newest picture of the top screen. Pictures are never changed after they're put here. */
final class Screen {
    private Bitmap latest;
    private long number;
    private long at;

    synchronized void put(Bitmap picture) {
        latest = picture;
        number++;
        at = System.currentTimeMillis();
        notifyAll();
    }

    synchronized Bitmap get() {
        return latest;
    }

    synchronized long number() {
        return number;
    }

    synchronized long at() {
        return at;
    }

    /** Waits up to `ms` for a picture newer than picture number `after`; null if none came. */
    synchronized Bitmap waitNewer(long after, long ms) {
        long end = System.currentTimeMillis() + ms;
        while (number <= after) {
            long left = end - System.currentTimeMillis();
            if (left <= 0) return null;
            try {
                wait(left);
            } catch (InterruptedException e) {
                return null;
            }
        }
        return latest;
    }

    static byte[] jpeg(Bitmap picture, int maxWidth, int quality) {
        Bitmap scaled = picture;
        if (picture.getWidth() > maxWidth) {
            int height = Math.round(picture.getHeight() * (maxWidth / (float) picture.getWidth()));
            scaled = Bitmap.createScaledBitmap(picture, maxWidth, height, true);
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        scaled.compress(Bitmap.CompressFormat.JPEG, quality, out);
        return out.toByteArray();
    }

    static String base64(byte[] data) {
        return Base64.encodeToString(data, Base64.NO_WRAP);
    }
}

package app.ankicardminer.thor;

import android.content.Context;
import android.content.SharedPreferences;

/** The Thor app's own settings. They save the moment they change. */
final class Settings {
    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("settings", Context.MODE_PRIVATE);
    }

    static float[] area(Context context) {
        SharedPreferences p = prefs(context);
        return new float[]{p.getFloat("areaLeft", 0f), p.getFloat("areaTop", 0f), p.getFloat("areaRight", 1f), p.getFloat("areaBottom", 1f)};
    }

    static void setArea(Context context, float left, float top, float right, float bottom) {
        prefs(context).edit().putFloat("areaLeft", left).putFloat("areaTop", top)
                .putFloat("areaRight", right).putFloat("areaBottom", bottom).apply();
    }

    /** Reading the top screen by itself, as lines appear. */
    static boolean live(Context context) {
        return prefs(context).getBoolean("live", true);
    }

    static void setLive(Context context, boolean on) {
        prefs(context).edit().putBoolean("live", on).apply();
    }
}

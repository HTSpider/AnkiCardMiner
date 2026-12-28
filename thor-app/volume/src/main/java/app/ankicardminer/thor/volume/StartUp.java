package app.ankicardminer.thor.volume;

import android.annotation.SuppressLint;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.provider.Settings;
import android.util.Log;

/** Runs Thor Hub's script once each time the Thor starts, the way AYN's "Run script as Root" does.
 *  It uses a copy only adb can change, as anything able to write to shared storage could change the one in ThorSound. */
final class StartUp {
    private static final String SCRIPT = "/data/local/tmp/thorhub/start.sh";
    private static final long SETTLE = 15_000;

    private StartUp() { }

    @SuppressLint("ApplySharedPref")
    static void run(Context context) {
        SharedPreferences saved = context.getSharedPreferences("startup", Context.MODE_PRIVATE);
        int start = Settings.Global.getInt(context.getContentResolver(), Settings.Global.BOOT_COUNT, -1);
        if (start < 0 || saved.getInt("start", -1) == start) return;
        // If the last one never finished, this start is left alone.
        boolean unfinished = saved.getBoolean("running", false);
        saved.edit().putInt("start", start).putBoolean("running", !unfinished).commit();
        if (unfinished) { Log.w(VolumeService.TAG, "script skipped: the last one didn't finish"); return; }
        new Handler(Looper.getMainLooper()).postDelayed(() -> new Thread(() -> {
            try {
                asRoot("sh " + SCRIPT);
                Log.i(VolumeService.TAG, "script finished");
            } catch (Exception e) {
                Log.w(VolumeService.TAG, "script didn't run", e);
            }
            saved.edit().putBoolean("running", false).commit();
        }, "startup").start(), SETTLE);
    }

    @SuppressLint({"PrivateApi", "DiscouragedPrivateApi"})
    private static void asRoot(String command) throws Exception {
        IBinder ayn = (IBinder) Class.forName("android.os.ServiceManager").getMethod("getService", String.class).invoke(null, "PServerBinder");
        if (ayn == null) throw new IllegalStateException("AYN's service isn't there");
        Parcel ask = Parcel.obtain(), answer = Parcel.obtain();
        try {
            ask.writeStringArray(new String[]{command, "1"});
            if (!ayn.transact(0, ask, answer, 0)) throw new IllegalStateException("AYN's service said no");
        } finally {
            ask.recycle();
            answer.recycle();
        }
    }
}

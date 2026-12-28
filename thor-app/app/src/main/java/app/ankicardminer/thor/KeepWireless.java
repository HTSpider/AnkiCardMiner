package app.ankicardminer.thor;

import android.Manifest;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.provider.Settings;

/** Keeps Android's Wireless debugging on, so Thor Hub and the PC's updates reach the Thor without the cable, even after
 *  a restart (Android switches it off then). Only works once Set up AYN Thor.bat has granted WRITE_SECURE_SETTINGS
 *  over USB; without it this does nothing. */
public class KeepWireless extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        switchOn(context);
    }

    static void switchOn(Context context) {
        if (context.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        try {
            if (Settings.Global.getInt(context.getContentResolver(), "adb_wifi_enabled", 0) != 1) {
                Settings.Global.putInt(context.getContentResolver(), "adb_wifi_enabled", 1);
            }
        } catch (RuntimeException ignored) {
            // A future Android may refuse: the Thor then just needs the cable or a pairing code again.
        }
    }
}

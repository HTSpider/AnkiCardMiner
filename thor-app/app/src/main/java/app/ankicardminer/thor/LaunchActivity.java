package app.ankicardminer.thor;

import android.app.Activity;
import android.app.ActivityOptions;
import android.content.Context;
import android.content.Intent;
import android.hardware.display.DisplayManager;
import android.os.Bundle;
import android.view.Display;

/**
 * What the app icon opens. It shows nothing: it opens the app on the bottom screen and closes.
 * Naming the screen every time matters: otherwise Android pulls an open app over to the screen it was tapped on.
 */
public final class LaunchActivity extends Activity {
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        KeepWireless.switchOn(this);
        pickIcon(this);
        open(this);
        finish();
    }

    /** The app's name on this device: what it's called on screen and in recent apps. */
    static String name(Context context) {
        return isPhone(context) ? "Manga Scanner" : "Anki Card Miner";
    }

    /** Shows the icon with this device's name (Manga Scanner on a phone, Anki Card Miner on the Thor), and hides the other. */
    static void pickIcon(Context context) {
        boolean phone = isPhone(context);
        android.content.pm.PackageManager pm = context.getPackageManager();
        String[][] icons = {{".MangaScannerIcon", phone ? "on" : "off"}, {".CardMinerIcon", phone ? "off" : "on"}};
        for (String[] icon : icons) {  // the one to show first, so there's never a moment with no icon
            android.content.ComponentName c = new android.content.ComponentName(context, context.getPackageName() + icon[0]);
            int want = icon[1].equals("on") ? android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_ENABLED
                    : android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_DISABLED;
            try {
                int now = pm.getComponentEnabledSetting(c);
                boolean on = now == android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_ENABLED
                        || (now == android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_DEFAULT && icon[0].equals(".CardMinerIcon"));
                if (on != icon[1].equals("on")) pm.setComponentEnabledSetting(c, want, android.content.pm.PackageManager.DONT_KILL_APP);
            } catch (RuntimeException ignored) {
            }
        }
    }

    static void open(Context context) {
        MainActivity open = MainActivity.running;
        if (open != null && open.floats()) {  // already reading: just float the panel back, the game stays in front
            open.runOnUiThread(open::showPanel);
            return;
        }
        Intent intent = new Intent(context, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        Display bottom = isPhone(context) ? null : bottomScreen(context);
        Bundle options = bottom == null ? null : ActivityOptions.makeBasic().setLaunchDisplayId(bottom.getDisplayId()).toBundle();
        try {
            context.startActivity(intent, options);
        } catch (RuntimeException e) {
            context.startActivity(intent);  // that screen won't take apps; open on this one
        }
    }

    /**
     * True on a phone (one screen): it has book pages only, no game reading. Test builds can pretend to be a phone with
     * `adb shell setprop debug.ankicardminer.kind phone`.
     */
    static boolean isPhone(Context context) {
        String pretend = System.getProperty("debug.ankicardminer.kind");
        try {
            pretend = (String) Class.forName("android.os.SystemProperties").getMethod("get", String.class).invoke(null, "debug.ankicardminer.kind");
        } catch (Exception ignored) {
        }
        if ("phone".equals(pretend)) return true;
        if ("thor".equals(pretend)) return false;
        return bottomScreen(context) == null;
    }

    /** The biggest screen other than the main (top) one; recordings and casting make smaller private ones. */
    static Display bottomScreen(Context context) {
        Display best = null;
        long bestSize = 0;
        for (Display other : context.getSystemService(DisplayManager.class).getDisplays()) {
            if (other.getDisplayId() == Display.DEFAULT_DISPLAY || other.getState() == Display.STATE_OFF) continue;
            if ((other.getFlags() & Display.FLAG_PRIVATE) != 0 || "top screen".equals(other.getName())) continue;
            Display.Mode mode = other.getMode();
            long size = (long) mode.getPhysicalWidth() * mode.getPhysicalHeight();
            if (size > bestSize) {
                best = other;
                bestSize = size;
            }
        }
        return best;
    }
}

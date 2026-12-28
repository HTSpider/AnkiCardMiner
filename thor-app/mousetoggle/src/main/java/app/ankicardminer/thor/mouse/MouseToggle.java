package app.ankicardminer.thor.mouse;

import android.accessibilityservice.AccessibilityService;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.provider.Settings;
import android.util.Log;
import android.view.KeyEvent;
import android.view.accessibility.AccessibilityEvent;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** Pressing Select + Start together switches the Thor's Virtual Mouse on or off at once, instead of AYN's 1-second
 *  hold. The Thor's firmware watches the system setting below and shows "Virtual Mouse enabled/disabled" itself.
 *  Switched on from the PC over adb (an accessibility service), like the other Thor setup. Lives in its own small app
 *  because Android refuses this setting to the main app (see mousetoggle/build.gradle).
 *
 *  Android can't hold a button back and send it later, so whichever of the two is pressed first would reach the app.
 *  Outside games Select does nothing useful, so there it's kept from apps altogether and the combo is clean. In games
 *  Select works as normal (and a quick tap of it gets through with the combo). */
public final class MouseToggle extends AccessibilityService {
    private static final String MOUSE_MODE = "global_gamepad_to_mouse_mode";

    /** Apps that aren't games, on top of every built-in system app. The emulators and ports don't mark themselves as
     *  games, so anything not listed here counts as one. */
    private static final Set<String> NOT_GAMES = new HashSet<>(Arrays.asList(
            "rip.moth.cocoonshell", "com.droiddeck.launcher", "com.dualscreen.launcher",
            "app.ankicardminer.thor", "app.ankicardminer.thor.mouse", "com.ichi2.anki",
            "com.discord", "com.rarlab.rar", "dev.imranr.obtainium", "moe.shizuku.privileged.api",
            "com.pittvandewitt.wavelet", "com.jazibkhan.equalizer", "me.timschneeberger.rootlessjamesdsp",
            "com.google.android.leanback.ime", "com.med.sleepmanager"));

    private boolean selectDown;
    private boolean startDown;
    private boolean flipped;  // already switched for this press of both buttons
    private int held = 0;     // the button that completed the pair: kept from the app until it's let go
    private boolean inGame;   // the app in front is a game
    private boolean selectKept;  // this press of Select is being kept from the app, so its release is too

    @Override
    protected boolean onKeyEvent(KeyEvent event) {
        int code = event.getKeyCode();
        if (code != KeyEvent.KEYCODE_BUTTON_SELECT && code != KeyEvent.KEYCODE_BUTTON_START) return false;
        boolean down = event.getAction() == KeyEvent.ACTION_DOWN;
        if (code == KeyEvent.KEYCODE_BUTTON_SELECT) selectDown = down;
        else startDown = down;

        boolean keep = code == held;
        if (code == KeyEvent.KEYCODE_BUTTON_SELECT) {
            if (down && event.getRepeatCount() == 0) selectKept = !inGame;
            if (selectKept) keep = true;
        }
        if (selectDown && startDown && !flipped) {
            flipped = true;
            held = code;
            keep = true;
            flip();
        }
        if (!down && code == held) held = 0;
        if (!selectDown && !startDown) flipped = false;
        return keep;
    }

    private void flip() {
        try {
            int on = Settings.System.getInt(getContentResolver(), MOUSE_MODE, 0);
            Settings.System.putInt(getContentResolver(), MOUSE_MODE, on == 1 ? 0 : 1);
        } catch (RuntimeException e) {
            Log.w("MouseToggle", "Could not switch the Virtual Mouse", e);
        }
    }

    /** Notes whether the app now in front is a game. */
    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        if (event.getEventType() != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED || event.getPackageName() == null) return;
        inGame = isGame(event.getPackageName().toString());
    }

    private boolean isGame(String pkg) {
        if (NOT_GAMES.contains(pkg)) return false;
        try {
            ApplicationInfo info = getPackageManager().getApplicationInfo(pkg, 0);
            return (info.flags & ApplicationInfo.FLAG_SYSTEM) == 0;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    @Override
    public void onInterrupt() {
    }
}

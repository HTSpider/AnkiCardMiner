package app.ankicardminer.thor.volume;

import android.accessibilityservice.AccessibilityService;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.database.ContentObserver;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.media.AudioAttributes;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.util.Log;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** The Thor's volume buttons show one slider in Cocoon's look instead of Android's panel. The home page and games each
 *  keep their own volume: opening a game brings its volume back, and closing it brings back the home page's. They are
 *  kept separately for the speakers, headphones, Bluetooth and Thor Hub's Sound on PC.
 *
 *  An accessibility service, switched on over adb like MouseToggle: Android starts it with the Thor and restarts it,
 *  and it has no icon and isn't among the open apps. */
public final class VolumeService extends AccessibilityService implements SliderView.Listener {
    static final String TAG = "ThorVolume", COCOON = "rip.moth.cocoonshell";
    private static final String VOLUME_CHANGED = "android.media.VOLUME_CHANGED_ACTION";
    /** AYN gives the apps on the bottom screen a volume of their own, 0 to 15, and Cocoon is one of them whenever it is
     *  there: Android's volume then does nothing to its music. Both are kept the same, so the slider is all there is. */
    private static final String[] BOTTOM_SCREEN = {"secondary_screen_volume_level", "secondary_screen_volume_level_for_headphones"};

    /** Apps that aren't games, on top of every built-in one (see also MouseToggle). They leave the volume as it is. */
    private static final Set<String> NOT_GAMES = new HashSet<>(Arrays.asList(
            "com.droiddeck.launcher", "com.dualscreen.launcher", "app.ankicardminer.thor", "app.ankicardminer.thor.mouse",
            "app.ankicardminer.thor.volume", "com.ichi2.anki", "com.discord", "com.rarlab.rar", "dev.imranr.obtainium",
            "moe.shizuku.privileged.api", "com.pittvandewitt.wavelet", "com.jazibkhan.equalizer", "com.aure.clustertune",
            "me.timschneeberger.rootlessjamesdsp", "com.google.android.leanback.ime", "com.med.sleepmanager",
            "com.stormpanda.betterdualscreenassistant", "com.google.android.contactkeys",
            "com.google.android.safetycore", "com.google.android.verifier"));

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Set<String> open = new HashSet<>();  // the screens in front now, on either display
    private AudioManager audio;
    private UsageStatsManager usage;
    private PowerManager power;
    private WindowManager windows;
    private SharedPreferences saved;
    private long readTo;          // open is up to date to this moment
    private String place;         // "home" or "game", null until known
    private int output = -1;      // what is playing the sound: speakers, headphones...
    private SliderView slider;
    private boolean touching;
    private int held;             // the volume button being held down

    private final Runnable look = this::lookAtApps;
    private final Runnable match = this::matchBottomScreen;
    private final Runnable settle = this::bringBack;
    private final Runnable hide = this::hideSlider;
    private final Runnable again = new Runnable() {
        @Override public void run() { step(held); handler.postDelayed(this, 70); }
    };
    private final AudioManager.AudioPlaybackCallback playing = new AudioManager.AudioPlaybackCallback() {
        @Override public void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> configs) { lookSoon(); }
    };
    private final AudioDeviceCallback outputs = new AudioDeviceCallback() {
        @Override public void onAudioDevicesAdded(AudioDeviceInfo[] added) { lookAtApps(); lookSoon(); }
        @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] removed) { lookAtApps(); lookSoon(); }
    };
    /** Anything else moving the bottom screen's volume by itself is put right. */
    private final ContentObserver bottomMoved = new ContentObserver(handler) {
        @Override public void onChange(boolean self) {
            handler.removeCallbacks(match);
            handler.postDelayed(match, 300);
        }
    };
    private final BroadcastReceiver changed = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (Intent.ACTION_SCREEN_ON.equals(intent.getAction())) lookSoon();
            else {
                matchBottomScreen();
                if (slider != null && !touching) refresh(true);
            }
        }
    };

    @Override
    protected void onServiceConnected() {
        audio = getSystemService(AudioManager.class);
        usage = getSystemService(UsageStatsManager.class);
        power = getSystemService(PowerManager.class);
        windows = getSystemService(WindowManager.class);
        saved = getSharedPreferences("volumes", MODE_PRIVATE);
        readTo = System.currentTimeMillis() - 24 * 3600_000L;
        audio.registerAudioPlaybackCallback(playing, handler);
        audio.registerAudioDeviceCallback(outputs, handler);
        IntentFilter news = new IntentFilter(VOLUME_CHANGED);
        news.addAction(Intent.ACTION_SCREEN_ON);
        for (String name : BOTTOM_SCREEN)
            getContentResolver().registerContentObserver(Settings.System.getUriFor(name), false, bottomMoved);
        registerReceiver(changed, news, RECEIVER_EXPORTED);
        lookSoon();
        StartUp.run(this);
    }

    @Override
    public boolean onUnbind(Intent intent) {
        handler.removeCallbacksAndMessages(null);
        if (slider != null) { windows.removeViewImmediate(slider); slider = null; }
        audio.unregisterAudioPlaybackCallback(playing);
        audio.unregisterAudioDeviceCallback(outputs);
        getContentResolver().unregisterContentObserver(bottomMoved);
        unregisterReceiver(changed);
        return super.onUnbind(intent);
    }

    // The buttons

    @Override
    protected boolean onKeyEvent(KeyEvent event) {
        int code = event.getKeyCode();
        if (code != KeyEvent.KEYCODE_VOLUME_UP && code != KeyEvent.KEYCODE_VOLUME_DOWN) return false;
        if (event.getAction() == KeyEvent.ACTION_DOWN) {
            if (event.getRepeatCount() > 0) return true;
            held = code;
            step(code);
            handler.removeCallbacks(again);
            handler.postDelayed(again, 400);
        } else if (code == held) {
            held = 0;
            handler.removeCallbacks(again);
        }
        return true;
    }

    private void step(int code) {
        setLevel(audio.getStreamVolume(stream()) + (code == KeyEvent.KEYCODE_VOLUME_UP ? 1 : -1));
        showSlider();
    }

    @Override
    public void onDrag(int level) { setLevel(level); refresh(false); }

    @Override
    public void onTouch(boolean down) {
        touching = down;
        handler.removeCallbacks(hide);
        if (!down) handler.postDelayed(hide, 2000);
    }

    // The volume

    /** Calls have a volume of their own; everything else is one. */
    private int stream() {
        int mode = audio.getMode();
        return mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION
                ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC;
    }

    private void setLevel(int level) {
        int stream = stream(), before = audio.getStreamVolume(stream);
        int to = Math.max(audio.getStreamMinVolume(stream), Math.min(audio.getStreamMaxVolume(stream), level));
        handler.removeCallbacks(settle);
        if (to == before) return;
        try {
            audio.setStreamVolume(stream, to, 0);
            // Android asks first before going loud on headphones: only its own panel can show that question.
            if (to > before && audio.getStreamVolume(stream) == before) audio.setStreamVolume(stream, to, AudioManager.FLAG_SHOW_UI);
        } catch (RuntimeException e) {
            Log.w(TAG, "Could not change the volume", e);
        }
        if (stream == AudioManager.STREAM_MUSIC) {
            matchBottomScreen();
            if (keep()) handler.postDelayed(settle, 700);  // AYN's settings app sends the volume back after that
        }
    }

    /** Remembers the volume for where I am, and what is playing it. */
    private boolean keep() {
        if (place == null || output != playingOn() || output < 0) return false;
        saved.edit().putInt(place + output, audio.getStreamVolume(AudioManager.STREAM_MUSIC)).apply();
        return true;
    }

    private void bringBack() {
        int level = output > 0 ? saved.getInt(place + output, -1) : -1;
        if (level >= 0 && level != audio.getStreamVolume(AudioManager.STREAM_MUSIC)) {
            try {
                audio.setStreamVolume(AudioManager.STREAM_MUSIC, level, 0);
            } catch (RuntimeException e) {
                Log.w(TAG, "Could not bring the volume back", e);
            }
        }
        matchBottomScreen();
    }

    private void matchBottomScreen() {
        int level = audio.getStreamVolume(AudioManager.STREAM_MUSIC);
        try {
            for (String name : BOTTOM_SCREEN)
                if (Settings.System.getInt(getContentResolver(), name, -1) != level)
                    Settings.System.putInt(getContentResolver(), name, level);
        } catch (RuntimeException e) {
            Log.w(TAG, "Could not change the bottom screen's volume", e);
        }
    }

    /** Sound sent to the PC by Thor Hub counts as an output too, so it keeps a volume of its own. */
    private int playingOn() {
        List<AudioDeviceInfo> found = audio.getAudioDevicesForAttributes(
                new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build());
        return found.isEmpty() ? -1 : found.get(0).getType();
    }

    // Home page or game

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) { lookSoon(); }

    /** Twice: Android can note the change a moment after it happens. */
    private void lookSoon() {
        handler.removeCallbacks(look);
        handler.postDelayed(look, 120);
        handler.postDelayed(look, 1000);
    }

    private void lookAtApps() {
        if (!power.isInteractive()) return;  // going to sleep in a game isn't leaving it
        String now = whereAmI();
        int on = playingOn();
        if (now.equals(place) && on == output) {
            matchBottomScreen();
            return;
        }
        if (!now.equals(place)) keep();
        place = now;
        output = on;
        bringBack();
        handler.removeCallbacks(settle);
        handler.postDelayed(settle, 700);  // AYN's Game Assistant sets the volume too when apps change
        Log.i(TAG, place + " on output " + output + ", volume " + audio.getStreamVolume(AudioManager.STREAM_MUSIC));
        if (slider != null) refresh(true);
    }

    /** A game in front on either screen counts as a game. With neither a game nor Cocoon in front, nothing changes. */
    private String whereAmI() {
        long until = System.currentTimeMillis();
        if (until < readTo) readTo = until - 60_000;  // the clock was put back
        UsageEvents events = usage.queryEvents(readTo, until + 1);
        UsageEvents.Event event = new UsageEvents.Event();
        while (events != null && events.getNextEvent(event)) {
            if (event.getTimeStamp() < readTo) continue;
            String screen = event.getPackageName() + "/" + event.getClassName();
            switch (event.getEventType()) {
                case UsageEvents.Event.ACTIVITY_RESUMED: open.add(screen); break;
                case UsageEvents.Event.ACTIVITY_PAUSED:
                case UsageEvents.Event.ACTIVITY_STOPPED: open.remove(screen); break;
                case UsageEvents.Event.DEVICE_SHUTDOWN:
                case UsageEvents.Event.DEVICE_STARTUP: open.clear(); break;
            }
            readTo = event.getTimeStamp() + 1;
        }
        boolean cocoon = false;
        for (String screen : open) {
            String app = screen.substring(0, screen.indexOf('/'));
            if (app.equals(COCOON)) cocoon = true;
            else if (isGame(app)) return "game";
        }
        return cocoon || place == null ? "home" : place;
    }

    private boolean isGame(String app) {
        if (NOT_GAMES.contains(app)) return false;
        try {
            return (getPackageManager().getApplicationInfo(app, 0).flags & ApplicationInfo.FLAG_SYSTEM) == 0;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    // On screen only while it is being used

    private void showSlider() {
        handler.removeCallbacks(hide);
        if (!touching) handler.postDelayed(hide, 2000);
        if (slider != null) {
            slider.animate().cancel();
            slider.animate().alpha(1).translationX(0).setDuration(140).withEndAction(null);
            refresh(true);
            return;
        }
        Rect screen = windows.getMaximumWindowMetrics().getBounds();
        float scale = Math.min(screen.width(), screen.height()) / 1080f;
        WindowManager.LayoutParams at = new WindowManager.LayoutParams(
                Math.round(SliderView.WIDTH * scale), Math.round(SliderView.HEIGHT * scale),
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                        | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                PixelFormat.TRANSLUCENT);
        at.gravity = Gravity.END | Gravity.CENTER_VERTICAL;
        at.x = Math.round(8 * scale);
        at.setTitle("Thor volume");
        SliderView view = new SliderView(this, scale, this);
        try {
            windows.addView(view, at);
        } catch (RuntimeException e) {
            Log.w(TAG, "Could not show the slider", e);
            return;
        }
        slider = view;
        refresh(false);
        view.setAlpha(0);
        view.setTranslationX(40 * scale);
        view.animate().alpha(1).translationX(0).setDuration(140);
    }

    private void refresh(boolean glide) {
        if (slider == null) return;
        int stream = stream();
        slider.show(audio.getStreamVolume(stream), audio.getStreamMaxVolume(stream), "game".equals(place), glide);
    }

    private void hideSlider() {
        SliderView view = slider;
        if (view == null) return;
        view.animate().alpha(0).translationX(view.getWidth() / 4f).setDuration(180).withEndAction(() -> {
            if (slider != view) return;
            slider = null;
            windows.removeViewImmediate(view);
        });
    }

    @Override
    public void onInterrupt() { }
}

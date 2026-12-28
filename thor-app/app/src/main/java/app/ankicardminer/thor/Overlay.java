package app.ankicardminer.thor;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Outline;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.GradientDrawable;
import android.hardware.display.DisplayManager;
import android.view.Display;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewOutlineProvider;
import android.view.WindowManager;
import android.view.animation.DecelerateInterpolator;
import android.view.inputmethod.InputMethodManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * On the Thor the app floats over whatever is on a screen instead of taking the bottom screen over, so the game (and
 * whatever was on the bottom screen) keeps running underneath. Drag it by its bar, change its size, or move it to the
 * other screen. It never takes the controller: it only takes key presses while you're typing in it.
 */
final class Overlay {
    // Share of the screen (width, height): large, a full-width strip that leaves the top half free, and all of it.
    // Narrower than about 85% cuts off the page's top row.
    private static final float[][] SIZES = {{0.86f, 0.86f}, {1f, 0.55f}, {1f, 1f}};

    private final MainActivity activity;
    private final View content;
    private final SharedPreferences prefs;

    private Context screen;  // the screen it's on, for its size and density
    private WindowManager windows;
    private FrameLayout root;
    private WindowManager.LayoutParams params;
    private boolean shown;
    private boolean typing;

    Overlay(MainActivity activity, View content) {
        this.activity = activity;
        this.content = content;
        this.prefs = activity.getSharedPreferences("panel", Context.MODE_PRIVATE);
    }

    /** Android's "Display over other apps", granted by Set up AYN Thor.bat (or in the app's settings). */
    static boolean allowed(Context context) {
        return android.provider.Settings.canDrawOverlays(context);
    }

    boolean shown() {
        return shown;
    }

    void show() {
        if (shown) return;
        if (root == null) build(display(prefs.getBoolean("top", false)));
        root.animate().cancel();  // shown again while still fading out: it's still there, so just bring it back
        if (!root.isAttachedToWindow()) {
            try {
                windows.addView(root, params);
            } catch (WindowManager.BadTokenException | WindowManager.InvalidDisplayException e) {  // that screen went away
                build(display(!prefs.getBoolean("top", false)));
                windows.addView(root, params);
            }
            root.setAlpha(0f);
            root.setScaleX(0.96f);
            root.setScaleY(0.96f);
        }
        shown = true;
        root.animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(180).setInterpolator(new DecelerateInterpolator()).start();
    }

    void hide() {
        if (!shown) return;
        shown = false;
        setTyping(false);
        final FrameLayout leaving = root;
        leaving.animate().alpha(0f).scaleX(0.96f).scaleY(0.96f).setDuration(140).withEndAction(() -> {
            if (!shown || root != leaving) removeQuietly(leaving);
        }).start();
    }

    void remove() {
        shown = false;
        if (root != null) removeQuietly(root);
    }

    /** Takes key presses (and shows the keyboard) only while a text box in the page is being typed in. */
    void setTyping(boolean on) {
        if (typing == on || params == null) return;
        typing = on;
        if (on) params.flags &= ~WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        else params.flags |= WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        if (shown) windows.updateViewLayout(root, params);
        InputMethodManager keyboard = activity.getSystemService(InputMethodManager.class);
        if (on) {
            content.requestFocus();
            content.postDelayed(() -> keyboard.showSoftInput(content, 0), 120);
        } else {
            keyboard.hideSoftInputFromWindow(content.getWindowToken(), 0);
        }
    }

    private Display display(boolean top) {
        Display bottom = LaunchActivity.bottomScreen(activity);
        if (top || bottom == null) return activity.getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
        return bottom;
    }

    private boolean onTop() {
        return screen.getDisplay() != null && screen.getDisplay().getDisplayId() == Display.DEFAULT_DISPLAY;
    }

    private void build(Display display) {
        if (root != null) removeQuietly(root);
        if (content.getParent() != null) ((ViewGroup) content.getParent()).removeView(content);
        screen = activity.createWindowContext(display, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, null);
        windows = screen.getSystemService(WindowManager.class);
        float dp = screen.getResources().getDisplayMetrics().density;

        root = new FrameLayout(screen) {
            @Override
            public boolean dispatchKeyEvent(KeyEvent event) {
                if (event.getKeyCode() == KeyEvent.KEYCODE_BACK && typing) {  // Back closes the keyboard, not the app
                    if (event.getAction() == KeyEvent.ACTION_UP) {
                        content.clearFocus();
                        setTyping(false);
                    }
                    return true;
                }
                return super.dispatchKeyEvent(event);
            }
        };
        LinearLayout panel = new LinearLayout(screen);
        panel.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable look = new GradientDrawable();
        look.setColor(0xFF0D0F14);
        look.setCornerRadius(14 * dp);
        look.setStroke(Math.max(1, Math.round(dp)), 0x33FFFFFF);
        panel.setBackground(look);
        panel.setClipToOutline(true);
        panel.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View view, Outline outline) {
                outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), 14 * dp);
            }
        });
        panel.setElevation(12 * dp);

        LinearLayout bar = new LinearLayout(screen);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackgroundColor(0xFF151821);
        bar.setPadding(Math.round(14 * dp), 0, Math.round(4 * dp), 0);
        TextView grip = new TextView(screen);
        grip.setText("⠿  Card Miner");
        grip.setTextColor(0xFF8A93A3);
        grip.setTextSize(13);
        bar.addView(grip, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f));
        grip.setGravity(Gravity.CENTER_VERTICAL);
        bar.addView(button(onTop() ? "⇩" : "⇧", onTop() ? "Move to the bottom screen" : "Move to the top screen", v -> moveScreen(), dp));
        bar.addView(button("⤢", "Change size", v -> nextSize(), dp));
        bar.addView(button("✕", "Hide", v -> activity.hide(), dp));
        dragWith(bar);
        dragWith(grip);

        panel.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Math.round(40 * dp)));
        panel.addView(content, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        root.addView(panel, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        params = new WindowManager.LayoutParams(1, 1, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                        | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                PixelFormat.TRANSLUCENT);
        // Over the game, the panel is left out of screen recording, so the top screen's reader sees the game, not the panel.
        if (onTop()) params.flags |= WindowManager.LayoutParams.FLAG_SECURE;
        params.gravity = Gravity.TOP | Gravity.START;
        params.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE;
        params.setTitle("Card Miner");
        typing = false;
        applySize(false);
    }

    private TextView button(String label, String description, View.OnClickListener click, float dp) {
        TextView b = new TextView(screen);
        b.setText(label);
        b.setContentDescription(description);
        b.setTextColor(0xFFC9D1DD);
        b.setTextSize(17);
        b.setGravity(Gravity.CENTER);
        b.setOnClickListener(click);
        android.util.TypedValue ripple = new android.util.TypedValue();
        screen.getTheme().resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, ripple, true);
        if (ripple.resourceId != 0) b.setBackgroundResource(ripple.resourceId);
        b.setLayoutParams(new LinearLayout.LayoutParams(Math.round(46 * dp), ViewGroup.LayoutParams.MATCH_PARENT));
        return b;
    }

    private Rect bounds() {
        return windows.getCurrentWindowMetrics().getBounds();
    }

    /** Sets the size from the chosen preset; `keepPlace` keeps it where it was dragged, otherwise it goes back to the middle. */
    private void applySize(boolean keepPlace) {
        Rect area = bounds();
        float[] size = SIZES[Math.floorMod(prefs.getInt("size", 0), SIZES.length)];
        params.width = Math.round(area.width() * size[0]);
        params.height = Math.round(area.height() * size[1]);
        String key = onTop() ? "top" : "bottom";
        int x = keepPlace ? params.x : prefs.getInt(key + "X", Integer.MIN_VALUE);
        int y = keepPlace ? params.y : prefs.getInt(key + "Y", Integer.MIN_VALUE);
        if (x == Integer.MIN_VALUE) x = (area.width() - params.width) / 2;
        if (y == Integer.MIN_VALUE) y = (area.height() - params.height) / 2;
        params.x = clamp(x, 0, area.width() - params.width);
        params.y = clamp(y, 0, area.height() - params.height);
        if (shown) windows.updateViewLayout(root, params);
    }

    private void nextSize() {
        prefs.edit().putInt("size", prefs.getInt("size", 0) + 1).apply();
        applySize(true);
    }

    private void moveScreen() {
        boolean toTop = !onTop();
        if (LaunchActivity.bottomScreen(activity) == null) return;
        prefs.edit().putBoolean("top", toTop).apply();
        boolean was = shown;
        shown = false;
        build(display(toTop));
        if (was) show();
    }

    /** The panel follows the finger from where it was grabbed, and stays on the screen. */
    private void dragWith(View handle) {
        final float[] start = new float[4];
        handle.setOnTouchListener((v, e) -> {
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    start[0] = e.getRawX();
                    start[1] = e.getRawY();
                    start[2] = params.x;
                    start[3] = params.y;
                    return true;
                case MotionEvent.ACTION_MOVE:
                    Rect area = bounds();
                    params.x = clamp(Math.round(start[2] + e.getRawX() - start[0]), 0, area.width() - params.width);
                    params.y = clamp(Math.round(start[3] + e.getRawY() - start[1]), 0, area.height() - params.height);
                    windows.updateViewLayout(root, params);
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    String key = onTop() ? "top" : "bottom";
                    prefs.edit().putInt(key + "X", params.x).putInt(key + "Y", params.y).apply();
                    return true;
            }
            return false;
        });
    }

    private void removeQuietly(View view) {
        try {
            if (view.isAttachedToWindow()) windows.removeViewImmediate(view);
        } catch (RuntimeException ignored) {
        }
    }

    private static int clamp(int value, int low, int high) {
        return Math.max(low, Math.min(value, Math.max(low, high)));
    }
}

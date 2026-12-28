package app.ankicardminer.thor.volume;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Shader;
import android.graphics.drawable.Drawable;
import android.view.MotionEvent;
import android.view.View;
import android.view.animation.DecelerateInterpolator;

/** The slider itself, in the look of Cocoon's status bars. Its colours are those of the Iisu interpreted theme
 *  (theme.json) and its font is Cocoon's own. Sizes are for a screen 1080 high. */
final class SliderView extends View {
    interface Listener { void onDrag(int level); void onTouch(boolean down); }

    static final int WIDTH = 170, HEIGHT = 640;  // the panel plus room for its shadow
    private static final float PAD = 30, RADIUS = 34, TRACK = 18, KNOB = 20, TOP = 122, BOTTOM = 494;

    private final Listener listener;
    private final float scale;
    private final Drawable music, game;
    private final Paint panel = new Paint(Paint.ANTI_ALIAS_FLAG), edge = new Paint(Paint.ANTI_ALIAS_FLAG),
            track = new Paint(Paint.ANTI_ALIAS_FLAG), fill = new Paint(Paint.ANTI_ALIAS_FLAG),
            knob = new Paint(Paint.ANTI_ALIAS_FLAG), text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Shader blueToGreen = new LinearGradient(0, 0, 0, -1, 0xFF008BB5, 0xFF00A865, Shader.TileMode.CLAMP);
    private final Matrix stretch = new Matrix();
    private ValueAnimator glide;
    private float shown;  // where the knob is, 0 to 1
    private int level, max = 15;
    private boolean inGame, dragging;
    private float grab;

    SliderView(Context context, float scale, Listener listener) {
        super(context);
        this.scale = scale;
        this.listener = listener;
        music = context.getDrawable(R.drawable.music);
        game = context.getDrawable(R.drawable.game);
        for (Drawable icon : new Drawable[]{music, game}) icon.setBounds(54, 54, 116, 116);
        panel.setShader(new LinearGradient(0, PAD, 0, HEIGHT - PAD, 0xFF1C1C1E, 0xFF0C0C0E, Shader.TileMode.CLAMP));
        panel.setShadowLayer(22, 0, 6, 0x80000000);
        edge.setStyle(Paint.Style.STROKE);
        edge.setStrokeWidth(1.5f);
        edge.setShader(new LinearGradient(0, PAD, 0, PAD + RADIUS, 0x14FFFFFF, 0x00FFFFFF, Shader.TileMode.CLAMP));
        track.setColor(0xFF2C2C2E);
        fill.setShader(blueToGreen);
        knob.setColor(0xFFFAFAFA);
        knob.setShadowLayer(8, 0, 2, 0x80000000);
        text.setColor(0xFFFAFAFA);
        text.setTextSize(38);
        text.setTextAlign(Paint.Align.CENTER);
        text.setTypeface(context.getResources().getFont(R.font.nunito_extrabold));
    }

    void show(int level, int max, boolean inGame, boolean glideThere) {
        this.level = level;
        this.max = Math.max(1, max);
        this.inGame = inGame;
        float to = level / (float) this.max;
        if (!dragging) {
            if (glide != null) glide.cancel();
            if (glideThere && ValueAnimator.areAnimatorsEnabled()) {
                glide = ValueAnimator.ofFloat(shown, to).setDuration(120);
                glide.setInterpolator(new DecelerateInterpolator());
                glide.addUpdateListener(a -> { shown = (float) a.getAnimatedValue(); invalidate(); });
                glide.start();
            } else shown = to;
        }
        setContentDescription("Volume " + level + " of " + this.max);
        invalidate();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        canvas.scale(scale, scale);
        canvas.drawRoundRect(PAD, PAD, WIDTH - PAD, HEIGHT - PAD, RADIUS, RADIUS, panel);
        canvas.drawRoundRect(PAD + 1, PAD + 1, WIDTH - PAD - 1, HEIGHT - PAD - 1, RADIUS - 1, RADIUS - 1, edge);
        (inGame ? game : music).draw(canvas);
        float x = WIDTH / 2f, half = TRACK / 2, y = BOTTOM - shown * (BOTTOM - TOP - 2 * KNOB) - KNOB;
        stretch.setScale(1, BOTTOM - y);
        stretch.postTranslate(0, BOTTOM);
        blueToGreen.setLocalMatrix(stretch);  // blue at the bottom, green at the knob
        fill.setShader(blueToGreen);
        canvas.drawRoundRect(x - half, TOP, x + half, BOTTOM, half, half, track);
        if (shown > 0) canvas.drawRoundRect(x - half, y, x + half, BOTTOM, half, half, fill);
        canvas.drawCircle(x, y, KNOB, knob);
        canvas.drawText(String.valueOf(level), x, 566, text);
    }

    /** The knob follows the finger; a touch on the bar jumps there. */
    @Override
    public boolean onTouchEvent(MotionEvent event) {
        float y = event.getY() / scale, span = BOTTOM - TOP - 2 * KNOB, at = BOTTOM - KNOB - shown * span;
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                if (glide != null) glide.cancel();
                dragging = true;
                grab = Math.abs(y - at) < 2 * KNOB ? y - at : 0;
                listener.onTouch(true);
                if (y < TOP - KNOB || y > BOTTOM + KNOB) { dragging = false; return true; }
                break;
            case MotionEvent.ACTION_MOVE:
                break;
            default:
                boolean was = dragging;
                dragging = false;
                if (was) show(level, max, inGame, true);
                listener.onTouch(false);
                return true;
        }
        if (!dragging) return true;
        shown = Math.max(0, Math.min(1, (BOTTOM - KNOB - (y - grab)) / span));
        int to = Math.round(shown * max);
        if (to != level) listener.onDrag(to);
        invalidate();
        return true;
    }
}

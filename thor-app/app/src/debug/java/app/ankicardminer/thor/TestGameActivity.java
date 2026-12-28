package app.ankicardminer.thor;

import android.app.Activity;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;

/** A pretend game: a dialogue box whose lines type out letter by letter, each with a short "voice". */
public final class TestGameActivity extends Activity {
    private static final String[][] LINES = {
            {"ゆうしゃ", "まおうを たおすのだ。"},
            {"村人", "この先の森には魔物がいるぞ。"},
            {"王様", "よくぞ来た！ 勇者よ。"},
    };

    private final Handler handler = new Handler(Looper.getMainLooper());
    private int line = -1;
    private int letters;
    private Box box;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        box = new Box(this);
        setContentView(box);
        line = getIntent().getIntExtra("line", 0) - 1;  // which line to start on
        nextLine();
    }

    private void nextLine() {
        line = (line + 1) % LINES.length;
        letters = 0;
        voice();
        typeOn();
        handler.postDelayed(this::nextLine, getIntent().getIntExtra("seconds", 9) * 1000L);
    }

    private void typeOn() {
        if (letters >= LINES[line][1].length()) return;
        letters++;
        box.invalidate();
        handler.postDelayed(this::typeOn, 60);
    }

    /** A rising tone, played as game sound so the app can record it. */
    private void voice() {
        new Thread(() -> {
            int rate = 24000;
            short[] samples = new short[rate];
            for (int i = 0; i < samples.length; i++) {
                double hz = 300 + 200.0 * i / samples.length;
                samples[i] = (short) (6000 * Math.sin(2 * Math.PI * hz * i / rate));
            }
            AudioTrack track = new AudioTrack.Builder()
                    .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME).build())
                    .setAudioFormat(new AudioFormat.Builder().setSampleRate(rate).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setBufferSizeInBytes(samples.length * 2)
                    .setTransferMode(AudioTrack.MODE_STATIC)
                    .build();
            track.write(samples, 0, samples.length);
            track.play();
            try {
                Thread.sleep(1200);
            } catch (InterruptedException ignored) {
            }
            track.release();
        }).start();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }

    private final class Box extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        Box(Context context) {
            super(context);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            int w = getWidth(), h = getHeight();
            canvas.drawColor(Color.rgb(46, 110, 60));  // a field
            paint.setColor(Color.rgb(90, 160, 220));
            canvas.drawRect(0, 0, w, h * 0.35f, paint);  // the sky
            paint.setColor(Color.WHITE);
            paint.setTextSize(h * 0.04f);
            canvas.drawText("HP 120  MP 30  G 1500", w * 0.04f, h * 0.08f, paint);
            RectF frame = new RectF(w * 0.05f, h * 0.62f, w * 0.95f, h * 0.95f);
            paint.setColor(Color.rgb(14, 18, 70));
            canvas.drawRoundRect(frame, 24, 24, paint);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(6);
            paint.setColor(Color.WHITE);
            canvas.drawRoundRect(frame, 24, 24, paint);
            paint.setStyle(Paint.Style.FILL);
            paint.setTextSize(h * 0.065f);
            canvas.drawText(LINES[line][0], frame.left + 40, frame.top + h * 0.1f, paint);
            canvas.drawText(LINES[line][1].substring(0, letters), frame.left + 40, frame.top + h * 0.22f, paint);
        }
    }
}

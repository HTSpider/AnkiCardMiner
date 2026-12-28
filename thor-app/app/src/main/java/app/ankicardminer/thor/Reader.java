package app.ankicardminer.thor;

import android.graphics.Bitmap;
import android.graphics.Rect;

import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.Text;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.japanese.JapaneseTextRecognizerOptions;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/** Reads the Japanese on the top screen, and notices when a new line has finished appearing. */
final class Reader {
    static final Pattern JAPANESE = Pattern.compile("[\\u3040-\\u30ff\\u4e00-\\u9fff]");
    private static final float FURIGANA = 0.6f;  // lines smaller than this share of the biggest are readings above kanji
    private static final int READ_WIDTH = 1600;  // bigger pictures are made this wide first; reading is quicker and no worse

    /** One line of text that has finished appearing, with the picture of the screen it was on. */
    static final class Line {
        final String id;
        final String text;
        final long appearedAt;  // when it started appearing, so its sound can be cut from there
        final Bitmap picture;

        Line(String id, String text, long appearedAt, Bitmap picture) {
            this.id = id;
            this.text = text;
            this.appearedAt = appearedAt;
            this.picture = picture;
        }
    }

    interface Listener {
        void onLine(Line line);
    }

    private final TextRecognizer recognizer =
            TextRecognition.getClient(new JapaneseTextRecognizerOptions.Builder().build());
    private final Listener listener;
    private volatile float[] area = {0f, 0f, 1f, 1f};  // left, top, right, bottom as shares of the screen
    private volatile Line current;
    private String pending;
    private Bitmap pendingPicture;
    private long pendingSince;

    Reader(Listener listener) {
        this.listener = listener;
    }

    void setArea(float left, float top, float right, float bottom) {
        if (right - left < 0.03f || bottom - top < 0.03f) {
            area = new float[]{0f, 0f, 1f, 1f};
        } else {
            area = new float[]{clamp(left), clamp(top), clamp(right), clamp(bottom)};
        }
    }

    float[] area() {
        return area.clone();
    }

    Line current() {
        return current;
    }

    /** Reads one picture. Call again and again; a line counts once it reads the same twice in a row. */
    void look(Bitmap picture, long takenAt) {
        String text = read(picture);
        if (text.isEmpty()) {
            pending = null;  // the line on the bottom screen stays until there's a new one
            return;
        }
        Line shown = current;
        if (shown != null && text.equals(shown.text)) {
            pending = null;
            return;
        }
        if (!text.equals(pending)) {
            // Text that's still growing letter by letter keeps the time it started.
            boolean growing = pending != null && text.length() > pending.length() && text.startsWith(pending.substring(0, Math.min(pending.length(), 2)));
            if (!growing) pendingSince = takenAt;
            pending = text;
            pendingPicture = picture;
            return;
        }
        finish(picture);
    }

    /** The screen hasn't changed since the last read, so a line that was still appearing has finished. */
    void settle() {
        if (pending != null) finish(pendingPicture);
    }

    private void finish(Bitmap picture) {
        String text = pending;
        Line line = new Line("t" + pendingSince + "-" + Integer.toHexString(text.hashCode()), text, pendingSince, picture);
        current = line;
        pending = null;
        pendingPicture = null;
        listener.onLine(line);
    }

    /** Just the reading area of a picture of the screen. */
    Bitmap area(Bitmap picture) {
        float[] a = area;
        int left = Math.round(a[0] * picture.getWidth()), top = Math.round(a[1] * picture.getHeight());
        int width = Math.max(1, Math.round((a[2] - a[0]) * picture.getWidth()));
        int height = Math.max(1, Math.round((a[3] - a[1]) * picture.getHeight()));
        width = Math.min(width, picture.getWidth() - left);
        height = Math.min(height, picture.getHeight() - top);
        return Bitmap.createBitmap(picture, left, top, width, height);
    }

    /** The Japanese in the reading area, top to bottom, without readings printed above kanji. */
    String read(Bitmap picture) {
        Bitmap crop = area(picture);
        if (crop.getWidth() > READ_WIDTH) {
            crop = Bitmap.createScaledBitmap(crop, READ_WIDTH, Math.round(crop.getHeight() * (READ_WIDTH / (float) crop.getWidth())), true);
        }
        Text result;
        try {
            result = Tasks.await(recognizer.process(InputImage.fromBitmap(crop, 0)));
        } catch (Exception e) {
            return "";
        }
        List<Text.Line> lines = new ArrayList<>();
        int tallest = 0;
        for (Text.TextBlock block : result.getTextBlocks()) {
            for (Text.Line line : block.getLines()) {
                Rect box = line.getBoundingBox();
                if (box == null || !mostlyJapanese(line.getText())) continue;
                lines.add(line);
                tallest = Math.max(tallest, letterSize(line));
            }
        }
        List<Text.Line> kept = new ArrayList<>();
        for (Text.Line line : lines) {
            if (letterSize(line) >= tallest * FURIGANA) kept.add(line);
        }
        // Top to bottom; lines on the same row left to right.
        kept.sort((x, y) -> {
            Rect p = x.getBoundingBox(), q = y.getBoundingBox();
            int gap = Math.min(p.height(), q.height()) / 2;
            if (Math.abs(p.centerY() - q.centerY()) <= gap) return Integer.compare(p.left, q.left);
            return Integer.compare(p.top, q.top);
        });
        StringBuilder text = new StringBuilder();
        for (Text.Line line : kept) {
            if (text.length() > 0) text.append('\n');
            text.append(line.getText().trim());
        }
        return text.toString();
    }

    /** Status bars like "HP 120 MP 30" are sometimes misread with a stray kanji, so a line must be mostly Japanese. */
    static boolean mostlyJapanese(String text) {
        int japanese = 0, other = 0;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (Character.isWhitespace(c)) continue;
            if (JAPANESE.matcher(String.valueOf(c)).matches() || "。、！？「」『』…ー〜・".indexOf(c) >= 0) japanese++;
            else other++;
        }
        return japanese > 0 && japanese >= other;
    }

    /** How big the letters are: the line's height, or its width for text written top to bottom. */
    private static int letterSize(Text.Line line) {
        Rect box = line.getBoundingBox();
        int length = Math.max(1, line.getText().length());
        boolean upright = box.height() > box.width() && length > 1;
        return upright ? box.width() : box.height();
    }

    private static float clamp(float value) {
        return Math.max(0f, Math.min(1f, value));
    }
}

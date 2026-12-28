package app.ankicardminer.thor;

import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.common.model.DownloadConditions;
import com.google.mlkit.common.model.RemoteModelManager;
import com.google.mlkit.vision.digitalink.recognition.DigitalInkRecognition;
import com.google.mlkit.vision.digitalink.recognition.DigitalInkRecognitionModel;
import com.google.mlkit.vision.digitalink.recognition.DigitalInkRecognitionModelIdentifier;
import com.google.mlkit.vision.digitalink.recognition.DigitalInkRecognizer;
import com.google.mlkit.vision.digitalink.recognition.DigitalInkRecognizerOptions;
import com.google.mlkit.vision.digitalink.recognition.Ink;
import com.google.mlkit.vision.digitalink.common.RecognitionCandidate;
import com.google.mlkit.vision.digitalink.recognition.RecognitionContext;
import com.google.mlkit.vision.digitalink.common.RecognitionResult;
import com.google.mlkit.vision.digitalink.recognition.WritingArea;

import org.json.JSONArray;
import org.json.JSONException;

/**
 * Kanji drawn with a finger, read by ML Kit's Japanese handwriting model. The model is downloaded once (about 20 MB),
 * as soon as the app starts, so it's ready the first time it's needed; after that it works offline.
 */
final class InkReader {
    private static DigitalInkRecognitionModel model;
    private static DigitalInkRecognizer recognizer;
    private static volatile String state = "not started";  // not started, downloading, ready, failed

    static synchronized void prepare() {
        if (state.equals("ready") || state.equals("downloading")) return;
        try {
            if (model == null) {
                DigitalInkRecognitionModelIdentifier id = DigitalInkRecognitionModelIdentifier.fromLanguageTag("ja");
                if (id == null) { state = "failed"; return; }
                model = DigitalInkRecognitionModel.builder(id).build();
            }
        } catch (Exception e) {
            state = "failed";
            return;
        }
        state = "downloading";
        RemoteModelManager.getInstance().download(model, new DownloadConditions.Builder().build())
                .addOnSuccessListener(done -> {
                    synchronized (InkReader.class) {
                        recognizer = DigitalInkRecognition.getClient(DigitalInkRecognizerOptions.builder(model).build());
                        state = "ready";
                    }
                })
                .addOnFailureListener(e -> state = "failed");
    }

    static String state() {
        if (state.equals("failed") || state.equals("not started")) prepare();  // tries again, e.g. once Wi-Fi is back
        return state;
    }

    /**
     * strokes: [[[x, y, t], ...], ...] in the pad's pixels. before: the text just before, which helps it guess.
     * Returns the best guesses, most likely first.
     */
    static JSONArray read(JSONArray strokes, String before, float width, float height) throws Exception {
        DigitalInkRecognizer reader;
        synchronized (InkReader.class) { reader = recognizer; }
        if (reader == null) throw new IllegalStateException(state);
        Ink.Builder ink = Ink.builder();
        for (int s = 0; s < strokes.length(); s++) {
            JSONArray points = strokes.getJSONArray(s);
            Ink.Stroke.Builder stroke = Ink.Stroke.builder();
            for (int p = 0; p < points.length(); p++) {
                JSONArray point = points.getJSONArray(p);
                stroke.addPoint(Ink.Point.create((float) point.getDouble(0), (float) point.getDouble(1), point.getLong(2)));
            }
            ink.addStroke(stroke.build());
        }
        RecognitionContext context = RecognitionContext.builder()
                .setPreContext(before.length() > 20 ? before.substring(before.length() - 20) : before)
                .setWritingArea(new WritingArea(width, height)).build();
        RecognitionResult result = Tasks.await(reader.recognize(ink.build(), context));
        JSONArray out = new JSONArray();
        for (RecognitionCandidate candidate : result.getCandidates()) {
            if (out.length() >= 10) break;
            out.put(candidate.getText());
        }
        return out;
    }

    private InkReader() {
    }
}

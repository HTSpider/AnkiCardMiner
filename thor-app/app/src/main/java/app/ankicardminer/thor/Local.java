package app.ankicardminer.thor;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.MediaMuxer;

import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.Text;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.japanese.JapaneseTextRecognizerOptions;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Everything the bottom screen asks for, answered on the Thor: words, translation, saving lines and adding cards to
 * AnkiDroid. The PC isn't needed; when it turns up, saved lines go to Anki Card Miner and it shares its setup.
 */
final class Local {
    private static final int MAX_OPTIONS = 12;
    private static final int PICTURE_WIDTH = 960;

    /** The note type, decks, fields and card sound, as chosen in Anki Card Miner's Settings (the PC's defaults until linked). */
    static final class Setup {
        String noteType = "Japaneese", deck = "Words ive found", grammarDeck = "Grammer", cardAudio = "line";
        final Map<String, String> fields = new HashMap<>();

        Setup() {
            fields.put("word", "Vocab (Front)");
            fields.put("meaning", "Meaning (Back)");
            fields.put("reading", "Reading");
            fields.put("sentence", "Source Sentence");
            fields.put("translation", "Translation");
            fields.put("image", "Image");
            fields.put("audio", "Audio");
        }

        String field(String key) {
            String name = fields.get(key);
            return name == null ? "" : name;
        }
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("local", Context.MODE_PRIVATE);
    }

    static Setup setup(Context context) {
        Setup setup = new Setup();
        try {
            JSONObject saved = new JSONObject(prefs(context).getString("setup", "{}"));
            setup.noteType = saved.optString("noteType", setup.noteType);
            setup.deck = saved.optString("deck", setup.deck);
            setup.grammarDeck = saved.optString("grammarDeck", setup.grammarDeck);
            setup.cardAudio = saved.optString("cardAudio", setup.cardAudio);
            JSONObject fields = saved.optJSONObject("fields");
            if (fields != null) for (Iterator<String> k = fields.keys(); k.hasNext(); ) {
                String key = k.next();
                setup.fields.put(key, fields.optString(key));
            }
        } catch (JSONException ignored) {
        }
        return setup;
    }

    /** The PC's choices, sent with every hello. */
    static void saveSetup(Context context, JSONObject setup, JSONArray names) {
        SharedPreferences.Editor edit = prefs(context).edit();
        boolean changed = !setup.toString().equals(prefs(context).getString("setup", ""));
        edit.putString("setup", setup.toString());
        if (names != null) edit.putString("names", names.toString());
        edit.apply();
        if (names != null) {
            try {
                Words words = Words.get(context);
                for (int i = 0; i < names.length(); i++) words.names.add(names.optString(i));
            } catch (IOException ignored) {
            }
        }
        if (changed) Anki.get(context).refresh();
    }

    /** Names of people and places from the game (the PC's glossary), so they stay whole and aren't looked up as words. */
    static Set<String> names(Context context) {
        Set<String> result = new HashSet<>();
        try {
            JSONArray list = new JSONArray(prefs(context).getString("names", "[]"));
            for (int i = 0; i < list.length(); i++) result.add(list.optString(i));
        } catch (JSONException ignored) {
        }
        return result;
    }

    // ----- Requests from the page -----

    private final Context context;
    private final Map<String, String> translations = new HashMap<>();

    Local(Context context) {
        this.context = context.getApplicationContext();
    }

    /** The answer, or null for a request only the PC can answer. */
    JSONObject handle(String path, JSONObject body) throws JSONException {
        switch (path) {
            case "/thor/lookup":
                return lookup(tidy(body.optString("text")));
            case "/thor/translation": {
                String text = body.optString("text").replace("\n", "").trim();
                return new JSONObject().put("translation", text.isEmpty() ? JSONObject.NULL : orNull(translation(text)));
            }
            case "/thor/add":
                return add(body.optString("file"), body.optJSONObject("option"), body.optJSONObject("point"));
            case "/thor/undo":
                return new JSONObject().put("undone", Anki.get(context).remove(body.optLong("note")));
            case "/thor/grammar":
                return grammar(body.optString("file"));
            case "/thor/ask":
                return askClaude(body);
            default:
                return null;
        }
    }

    private static Object orNull(Object value) {
        return value == null ? JSONObject.NULL : value;
    }

    /**
     * Ask, about a bubble: Claude answers on the PC (like Grammar), which keeps the conversation for each bubble.
     * body: {sentence, book, question} (an empty question gives the conversation so far), or {sentence, again: true}.
     */
    private JSONObject askClaude(JSONObject body) throws JSONException {
        PcLink link = PcLink.get(context);
        String away = "Claude answers through Anki Card Miner on your PC. Open it there to ask.";
        if (!link.linked()) return new JSONObject().put("error", away).put("away", true);
        try {
            JSONObject reply = link.post("/thor/ask", body, 180000);
            if (!reply.has("chat") && !reply.has("error")) return new JSONObject().put("error", "Update Anki Card Miner on your PC to ask questions.");
            return reply;
        } catch (IOException e) {
            return new JSONObject().put("error", away).put("away", true);
        }
    }

    /** The Thor's reader gives half-width ! and ?, which the word splitter doesn't know. */
    static String tidy(String text) {
        StringBuilder out = new StringBuilder();
        for (String line : text.replace('!', '！').replace('?', '？').strip().split("\n")) {
            if (line.strip().isEmpty()) continue;
            if (out.length() > 0) out.append('\n');
            out.append(line.strip());
        }
        return out.toString();
    }

    private JSONObject lookup(String text) throws JSONException {
        JSONArray rows = new JSONArray();
        Words words;
        try {
            words = Words.get(context);
        } catch (IOException e) {
            return new JSONObject().put("error", "The dictionary couldn't be opened.");
        }
        Anki anki = Anki.get(context);
        for (Words.Word word : words.analyse(text)) {
            if (word.kind.equals("punctuation")) continue;
            JSONArray options = new JSONArray();
            for (int i = 0; i < Math.min(word.entries.size(), MAX_OPTIONS); i++) options.put(option(word.entries.get(i), word.text, anki));
            rows.put(new JSONObject().put("text", word.text).put("kind", word.kind).put("options", options).put("note", ""));
        }
        return new JSONObject().put("rows", rows).put("deck", setup(context).deck);
    }

    private static JSONObject option(Words.Hit hit, String surface, Anki anki) throws JSONException {
        Words.Entry entry = hit.entry;
        boolean normallyKana = entry.grammar || entry.firstSenseHas("uk");
        // Keep the form the game used: あったかい stays あったかい, not あたたかい.
        String reading = entry.kana.contains(hit.matched) ? hit.matched : entry.kana.get(0);
        String word = !entry.kanji.isEmpty() && !normallyKana ? entry.kanji.get(0) : reading;
        JSONArray senses = new JSONArray();
        for (int s = 0; s < Math.min(entry.senses.length(), 6); s++) {
            JSONObject sense = entry.senses.getJSONObject(s);
            senses.put(new JSONObject().put("pos", sense.optJSONArray("pos")).put("gloss", sense.optJSONArray("gloss")));
        }
        String deck = anki.deckOf(entry.kanji, entry.kana, normallyKana);
        return new JSONObject().put("word", word).put("reading", reading)
                .put("kanji", new JSONArray(entry.kanji.subList(0, Math.min(3, entry.kanji.size()))))
                .put("surface", surface).put("grammar", entry.grammar).put("senses", senses)
                .put("deck", deck == null ? JSONObject.NULL : new JSONObject().put("deck", deck)).put("known", false)
                .put("casual", hit.casual == null ? JSONObject.NULL : hit.casual);
    }

    /** Full-sentence translation (Google, then MyMemory), the same as the PC. Null with no internet. */
    String translation(String text) {
        synchronized (translations) {
            if (translations.containsKey(text)) return translations.get(text);
        }
        String result = null;
        try {
            JSONArray parts = new JSONArray(get("https://translate.googleapis.com/translate_a/single?client=gtx&sl=ja&tl=en&dt=t&q="
                    + URLEncoder.encode(text, "UTF-8"))).getJSONArray(0);
            StringBuilder english = new StringBuilder();
            for (int i = 0; i < parts.length(); i++) {
                Object part = parts.getJSONArray(i).opt(0);
                if (part instanceof String) english.append(part);
            }
            if (english.length() > 0) result = english.toString();
        } catch (IOException | JSONException ignored) {
        }
        if (result == null) {
            try {
                result = new JSONObject(get("https://api.mymemory.translated.net/get?langpair=ja|en&q=" + URLEncoder.encode(text, "UTF-8")))
                        .getJSONObject("responseData").getString("translatedText");
            } catch (IOException | JSONException ignored) {
            }
        }
        if (result != null) synchronized (translations) {
            translations.put(text, result);
        }
        return result;
    }

    private static String get(String address) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(address).openConnection();
        connection.setConnectTimeout(5000);
        connection.setReadTimeout(10000);
        try (InputStream in = connection.getInputStream()) {
            return PcLink.readAll(in);
        } finally {
            connection.disconnect();
        }
    }

    // ----- Saved lines -----

    private File lines() {
        File folder = new File(context.getFilesDir(), "lines");
        folder.mkdirs();
        return folder;
    }

    private JSONObject line(String file) {
        if (file == null || !file.matches("[0-9_]+")) return null;
        try {
            return new JSONObject(new String(Files.readAllBytes(new File(lines(), file + ".json").toPath()), StandardCharsets.UTF_8));
        } catch (IOException | JSONException e) {
            return null;
        }
    }

    /** Keeps the line on the Thor (picture, the game's sound around it, the text) and passes it on to the PC. */
    JSONObject saveLine(Reader.Line shown, String fixed, CaptureService capture) throws JSONException {
        String text = tidy(fixed == null || fixed.trim().isEmpty() ? shown.text : fixed);
        if (!text.matches("(?s).*[\\u3040-\\u30ff\\u4e00-\\u9fff].*")) return new JSONObject().put("error", "No Japanese was read on the top screen.");
        File[] old = lines().listFiles((dir, name) -> name.endsWith(".json"));
        if (old != null) for (File f : old) {
            JSONObject item = line(f.getName().replace(".json", ""));
            if (item != null && shown.id.equals(item.optString("lineId")) && text.equals(item.optString("text"))) {
                return new JSONObject().put("file", item.getString("file")).put("sentence", item.getString("sentence")).put("again", true);
            }
        }
        long now = System.currentTimeMillis();
        String file = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(now) + String.format(Locale.US, "_%03d", now % 1000);
        try {
            try (FileOutputStream out = new FileOutputStream(new File(lines(), file + ".png"))) {
                out.write(png(shown.picture));
            }
            byte[] wav = capture.sound.wav(shown.appearedAt - CaptureService.SOUND_BEFORE, Math.min(now, shown.appearedAt + CaptureService.SOUND_LONGEST));
            String audio = null;
            if (wav != null) {
                byte[] m4a = m4a(wav);
                audio = file + (m4a != null ? ".m4a" : ".wav");
                try (FileOutputStream out = new FileOutputStream(new File(lines(), audio))) {
                    out.write(m4a != null ? m4a : wav);
                }
            }
            String[] split = speaker(text);
            String game = PcLink.get(context).game;
            JSONObject item = new JSONObject().put("file", file).put("text", text).put("sentence", split[1])
                    .put("speaker", orNull(split[0])).put("game", orNull(game)).put("lineId", shown.id).put("savedAt", now)
                    .put("audio", orNull(audio));
            try (FileOutputStream out = new FileOutputStream(new File(lines(), file + ".json"))) {
                out.write(item.toString().getBytes(StandardCharsets.UTF_8));
            }
            // Anki Card Miner gets it now if the PC is on, or the next time it's found.
            JSONObject forPc = capture.lineToSave(shown, text);
            PcLink.get(context).share(forPc);
            return new JSONObject().put("file", file).put("sentence", split[1]).put("audio", audio != null);
        } catch (IOException e) {
            return new JSONObject().put("error", "Couldn't keep the line on the Thor.");
        }
    }

    /** {speaker or null, sentence}: many games put the name alone on a short first line (the PC's thor_speaker). */
    static String[] speaker(String text) {
        List<String> lines = new ArrayList<>();
        for (String line : text.split("\n")) if (!line.strip().isEmpty()) lines.add(line.strip());
        if (lines.size() >= 2 && lines.get(1).startsWith("「") && !lines.get(0).startsWith("「")) {
            return new String[]{lines.get(0), String.join("", lines.subList(1, lines.size()))};
        }
        if (lines.size() >= 2 && lines.get(0).length() <= 6 && !lines.get(0).matches(".*[。、！？!?「」『』…～〜0-9０-９].*")) {
            return new String[]{lines.get(0), String.join("", lines.subList(1, lines.size()))};
        }
        return new String[]{null, text.replace("\n", "")};
    }

    private static byte[] png(Bitmap picture) {
        Bitmap scaled = picture;
        if (picture.getWidth() > PICTURE_WIDTH || picture.getHeight() > PICTURE_WIDTH) {
            float by = PICTURE_WIDTH / (float) Math.max(picture.getWidth(), picture.getHeight());
            scaled = Bitmap.createScaledBitmap(picture, Math.round(picture.getWidth() * by), Math.round(picture.getHeight() * by), true);
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        scaled.compress(Bitmap.CompressFormat.PNG, 100, out);
        return out.toByteArray();
    }

    /** The game's sound as AAC (about a tenth of the size of WAV). Null if the Thor can't encode it. */
    byte[] m4a(byte[] wav) {
        File out = null;
        MediaCodec codec = null;
        MediaMuxer muxer = null;
        try {
            out = File.createTempFile("line", ".m4a", context.getCacheDir());
            MediaFormat format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, SoundKeeper.RATE, 1);
            format.setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC);
            format.setInteger(MediaFormat.KEY_BIT_RATE, 64000);
            format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16384);
            codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC);
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            codec.start();
            muxer = new MediaMuxer(out.getPath(), MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            int track = -1, at = 44;
            boolean inputDone = false;
            long started = System.currentTimeMillis();
            while (System.currentTimeMillis() - started < 20000) {
                if (!inputDone) {
                    int i = codec.dequeueInputBuffer(10000);
                    if (i >= 0) {
                        ByteBuffer buffer = codec.getInputBuffer(i);
                        buffer.clear();
                        int n = Math.min(buffer.remaining(), wav.length - at);
                        n -= n % 2;
                        buffer.put(wav, at, n);
                        long time = (at - 44) / 2 * 1_000_000L / SoundKeeper.RATE;
                        at += n;
                        inputDone = at >= wav.length;
                        codec.queueInputBuffer(i, 0, n, time, inputDone ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                    }
                }
                int o = codec.dequeueOutputBuffer(info, 10000);
                if (o == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    track = muxer.addTrack(codec.getOutputFormat());
                    muxer.start();
                } else if (o >= 0) {
                    ByteBuffer buffer = codec.getOutputBuffer(o);
                    if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) info.size = 0;
                    if (info.size > 0 && track >= 0) {
                        buffer.position(info.offset);
                        buffer.limit(info.offset + info.size);
                        muxer.writeSampleData(track, buffer, info);
                    }
                    codec.releaseOutputBuffer(o, false);
                    if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) break;
                }
            }
            codec.stop();
            muxer.stop();
            return track >= 0 ? Files.readAllBytes(out.toPath()) : null;
        } catch (Exception e) {
            return null;
        } finally {
            if (codec != null) codec.release();
            if (muxer != null) try {
                muxer.release();
            } catch (RuntimeException ignored) {
            }
            if (out != null) out.delete();
        }
    }

    // ----- Cards -----

    private JSONObject add(String file, JSONObject option, JSONObject point) throws JSONException {
        JSONObject item = line(file);
        if (item == null) return new JSONObject().put("error", "That line is gone.");
        Setup setup = setup(context);
        boolean grammar = point != null;
        if (grammar) {
            JSONArray senses = new JSONArray()
                    .put(new JSONObject().put("gloss", new JSONArray().put(point.optString("meaning"))))
                    .put(new JSONObject().put("gloss", new JSONArray().put("In this line: " + point.optString("explanation"))))
                    .put(new JSONObject().put("gloss", new JSONArray().put("Example: " + point.optString("example_japanese") + " (" + point.optString("example_english") + ")")));
            option = new JSONObject().put("word", point.optString("pattern")).put("reading", point.optString("pattern"))
                    .put("kanji", new JSONArray()).put("surface", point.optString("in_line")).put("senses", senses);
        }
        if (option == null) return new JSONObject().put("error", "Choose a word first.");
        Anki.Card card = new Anki.Card();
        card.deck = grammar ? setup.grammarDeck : setup.deck;
        card.word = option.optString("word");
        card.reading = option.optString("reading");
        card.senses = option.optJSONArray("senses") == null ? new JSONArray() : option.getJSONArray("senses");
        card.sentence = item.optString("sentence");
        card.surface = option.optString("surface");
        try {
            card.picture = Files.readAllBytes(new File(lines(), file + ".png").toPath());
        } catch (IOException e) {
            return new JSONObject().put("error", "That line's picture is gone.");
        }
        String audio = item.isNull("audio") ? null : item.optString("audio", null);
        boolean hasLineAudio = audio != null && new File(lines(), audio).exists();
        if (hasLineAudio && (setup.cardAudio.equals("line") || setup.cardAudio.equals("both"))) {
            try {
                card.lineAudio = Files.readAllBytes(new File(lines(), audio).toPath());
                card.audioType = audio.endsWith(".wav") ? "wav" : "m4a";
            } catch (IOException ignored) {
            }
        }
        boolean withWord = !grammar && (!hasLineAudio || setup.cardAudio.equals("word") || setup.cardAudio.equals("both"));
        if (withWord) {
            List<String> kanji = new ArrayList<>();
            JSONArray list = option.optJSONArray("kanji");
            for (int i = 0; list != null && i < list.length(); i++) kanji.add(list.optString(i));
            card.audio = Anki.get(context).wordAudio(card.word, card.reading, kanji);
        }
        String english = translation(card.sentence);
        card.translation = english == null ? "" : english;
        String book = item.isNull("book") ? "" : item.optString("book");
        if (item.has("book")) {  // a bubble from a book page: tagged like the PC's manga cards
            card.tags.add("manga");
            card.tags.add(Anki.mangaTag(book));
        } else {
            card.tags.add(Anki.gameTag(item.isNull("game") ? null : item.optString("game")));
        }
        try {
            long note = Anki.get(context).add(card);
            return new JSONObject().put("note", note).put("word", card.word).put("deck", card.deck);
        } catch (Exception e) {
            return new JSONObject().put("error", e.getMessage() == null ? "AnkiDroid didn't take the card." : e.getMessage());
        }
    }

    // ----- Book pages -----

    private TextRecognizer recognizer;

    /**
     * Turns a new photo the right way up. Phones can't tell which way is up when pointed down at a book on a table, so
     * the photo often comes out sideways: the page is read all four ways round, and the way with the most Japanese wins.
     * Returns the degrees it was turned (0 when it was already right).
     */
    int autoTurn(String pageId) {
        Books books = Books.get(context);
        Bitmap photo = books.photo(pageId);
        if (photo == null) return 0;
        Bitmap small = Books.scaleDown(photo, 1400);
        int asIs = japaneseIn(small);
        if (asIs >= 25 && small.getHeight() >= small.getWidth()) return 0;  // plenty read, and upright: it's right
        int best = 0, bestScore = asIs;
        for (int degrees : new int[]{90, 270, 180}) {
            android.graphics.Matrix m = new android.graphics.Matrix();
            m.postRotate(degrees);
            int score = japaneseIn(Bitmap.createBitmap(small, 0, 0, small.getWidth(), small.getHeight(), m, true));
            if (score > bestScore) { best = degrees; bestScore = score; }
        }
        // Only when another way reads clearly better: a page with hardly any text stays as it was taken.
        if (best == 0 || bestScore < 8 || bestScore < asIs * 1.5f) return 0;
        try {
            books.turnPage(pageId, best);
            return best;
        } catch (JSONException | IOException e) {
            return 0;
        }
    }

    /** How many Japanese letters this device's reader finds in a picture. */
    private int japaneseIn(Bitmap picture) {
        synchronized (this) {
            if (recognizer == null) recognizer = TextRecognition.getClient(new JapaneseTextRecognizerOptions.Builder().build());
        }
        try {
            Text found = Tasks.await(recognizer.process(InputImage.fromBitmap(picture, 0)));
            int count = 0;
            java.util.regex.Matcher m = Reader.JAPANESE.matcher(found.getText());
            while (m.find()) count++;
            return count;
        } catch (Exception e) {
            return 0;
        }
    }

    /**
     * Finds the speech bubbles on a page by themselves, so they can just be tapped: this device's reader finds where the
     * Japanese is, and each patch of text grows to the bubble around it (the same as a tap would). Kept with the page.
     */
    JSONObject findSpots(String pageId) throws JSONException {
        Books books = Books.get(context);
        JSONObject page = books.page(pageId);
        if (page == null) return new JSONObject().put("error", "That page is gone.");
        // Found before with the current way of finding them: kept. Older ones are found again.
        if (page.has("spots") && page.optInt("spotsVersion") >= Books.SPOTS_VERSION) return new JSONObject().put("spots", page.getJSONArray("spots"));
        Bitmap photo = books.photo(pageId);
        if (photo == null) return new JSONObject().put("spots", new JSONArray());
        synchronized (this) {
            if (recognizer == null) recognizer = TextRecognition.getClient(new JapaneseTextRecognizerOptions.Builder().build());
        }
        Bitmap small = Books.scaleDown(photo, 1600);
        Text found;
        try {
            found = Tasks.await(recognizer.process(InputImage.fromBitmap(small, 0)));
        } catch (Exception e) {
            return new JSONObject().put("spots", new JSONArray());  // tried again the next time the page opens
        }
        float w = small.getWidth(), h = small.getHeight();
        // Every column (or row) of text on its own: {left, top, right, bottom, letter size}. Manga columns are what the
        // reader calls lines; the letter size is a column's width (a row's height for sideways text).
        List<float[]> spots = new ArrayList<>();
        for (Text.TextBlock block : found.getTextBlocks()) {
            for (Text.Line line : block.getLines()) {
                android.graphics.Rect r = line.getBoundingBox();
                if (r == null || !Reader.JAPANESE.matcher(line.getText()).find()) continue;
                float l = r.left / w, t = r.top / h, rr = r.right / w, b = r.bottom / h;
                float letter = Math.min(rr - l, (b - t) * h / w);
                spots.add(new float[]{l, t, rr, b, letter});
            }
        }
        // Columns of one bubble sit almost touching, closer than a column is wide; the next bubble is further off.
        // Small reading columns (furigana) beside a column join it the same way. How close counts is learned from the
        // boxes you join by hand.
        List<Float> letters = new ArrayList<>();
        for (float[] s : spots) letters.add(s[4]);
        java.util.Collections.sort(letters);
        float letter = letters.isEmpty() ? 0 : letters.get(letters.size() / 2);
        SharedPreferences learned = context.getSharedPreferences("spots", Context.MODE_PRIVATE);
        float gapRule = learned.getFloat("joinGap", JOIN_GAP), shareRule = learned.getFloat("joinShare", JOIN_SHARE);
        for (boolean joined = true; joined; ) {
            joined = false;
            for (int i = 0; i < spots.size() && !joined; i++) {
                for (int j = i + 1; j < spots.size(); j++) {
                    if (oneBubble(spots.get(i), spots.get(j), h / w, gapRule, shareRule)) {
                        float[] a = spots.get(i), b = spots.remove(j);
                        a[0] = Math.min(a[0], b[0]); a[1] = Math.min(a[1], b[1]); a[2] = Math.max(a[2], b[2]); a[3] = Math.max(a[3], b[3]);
                        a[4] = Math.max(a[4], b[4]);
                        joined = true;
                        break;
                    }
                }
            }
        }
        List<float[]> boxes = new ArrayList<>();
        for (float[] s : spots) {
            if ((s[2] - s[0]) * (s[3] - s[1]) < 0.0004f) continue;  // a stray letter or two, not a bubble
            float pad = 0.008f;
            float[] text = {Math.max(0, s[0] - pad), Math.max(0, s[1] - pad), Math.min(1, s[2] + pad), Math.min(1, s[3] + pad)};
            boxes.add(bubbleAround(photo, text));  // the bubble's outline round the whole group, when there is one
        }
        // Two groups that ended up in the same outline are one bubble.
        for (int i = 0; i < boxes.size(); i++) {
            for (int j = boxes.size() - 1; j > i; j--) {
                if (overlap(boxes.get(i), boxes.get(j)) > 0.6f) {
                    float[] a = boxes.get(i), b = boxes.remove(j);
                    a[0] = Math.min(a[0], b[0]); a[1] = Math.min(a[1], b[1]); a[2] = Math.max(a[2], b[2]); a[3] = Math.max(a[3], b[3]);
                }
            }
        }
        spots = boxes;
        books.setSpots(pageId, spots, letter);
        JSONObject saved = books.page(pageId);
        return new JSONObject().put("spots", saved == null ? new JSONArray() : saved.optJSONArray("spots"));
    }

    /** The speech bubble's outline round some text, when one is found that holds all of it (and isn't half the page); else the text's own box. */
    private static float[] bubbleAround(Bitmap photo, float[] text) {
        float[] bubble = Books.findBubble(photo, (text[0] + text[2]) / 2, (text[1] + text[3]) / 2);
        boolean holds = bubble != null && bubble[0] <= text[0] + 0.01f && bubble[2] >= text[2] - 0.01f
                && bubble[1] <= text[1] + 0.01f && bubble[3] >= text[3] - 0.01f
                && (bubble[2] - bubble[0]) * (bubble[3] - bubble[1]) < 0.25f;
        return holds ? bubble : text;
    }

    static final float JOIN_GAP = 0.6f, JOIN_SHARE = 1 / 3f;
    private static final float MOST_GAP = 2.5f;  // never learn to join things further apart than this many letters

    /**
     * Two groups of text that belong to one bubble ({l, t, r, b, letter size}; tall = page height / width): side by side
     * with a gap under gapRule letters and lined up (sharing at least shareRule of the shorter one's length), or overlapping.
     */
    static boolean oneBubble(float[] a, float[] b, float tall, float gapRule, float shareRule) {
        float gapX = Math.max(a[0], b[0]) - Math.min(a[2], b[2]);  // below 0: they overlap that way
        float gapY = (Math.max(a[1], b[1]) - Math.min(a[3], b[3])) * tall;  // in the same units as across
        if (gapX <= 0 && gapY <= 0) return true;
        float letter = Math.max(a[4], b[4]);
        float sharedY = Math.min(a[3], b[3]) - Math.max(a[1], b[1]), shorterY = Math.min(a[3] - a[1], b[3] - b[1]);
        float sharedX = Math.min(a[2], b[2]) - Math.max(a[0], b[0]), shorterX = Math.min(a[2] - a[0], b[2] - b[0]);
        boolean beside = gapX <= letter * gapRule && sharedY >= shorterY * shareRule;  // columns of vertical text
        boolean above = gapY <= letter * gapRule && sharedX >= shorterX * shareRule;   // rows of sideways text
        return beside || above;
    }

    /**
     * Two boxes you joined by hand (fractions of the page's photo): how far apart and how lined up they were is learned,
     * so boxes like them are joined by themselves on pages found after this. Returns what's now used, to show.
     */
    JSONObject learnJoin(String pageId, float[] a, float[] b) throws JSONException {
        JSONObject page = Books.get(context).page(pageId);
        float letter = page == null ? 0 : (float) page.optDouble("letter", 0);
        SharedPreferences learned = context.getSharedPreferences("spots", Context.MODE_PRIVATE);
        float gapRule = learned.getFloat("joinGap", JOIN_GAP), shareRule = learned.getFloat("joinShare", JOIN_SHARE);
        android.graphics.BitmapFactory.Options size = new android.graphics.BitmapFactory.Options();
        size.inJustDecodeBounds = true;
        if (page != null) android.graphics.BitmapFactory.decodeFile(Books.get(context).photoFile(pageId).getPath(), size);
        if (letter > 0 && size.outWidth > 0) {
            float tall = size.outHeight / (float) size.outWidth;
            float gapX = Math.max(a[0], b[0]) - Math.min(a[2], b[2]);
            float gapY = (Math.max(a[1], b[1]) - Math.min(a[3], b[3])) * tall;
            boolean beside = gapX >= gapY;
            float gap = Math.max(0, beside ? gapX : gapY) / letter;
            float shared = beside ? Math.min(a[3], b[3]) - Math.max(a[1], b[1]) : Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
            float shorter = beside ? Math.min(a[3] - a[1], b[3] - b[1]) : Math.min(a[2] - a[0], b[2] - b[0]);
            if (gap <= MOST_GAP) {  // much further apart is a one-off, not a rule
                gapRule = Math.max(gapRule, gap + 0.1f);
                if (shorter > 0) shareRule = Math.max(0, Math.min(shareRule, shared / shorter - 0.05f));
                learned.edit().putFloat("joinGap", gapRule).putFloat("joinShare", shareRule).apply();
            }
        }
        return new JSONObject().put("joinGap", gapRule).put("joinShare", shareRule);
    }

    /** How much two boxes overlap, as a share of the smaller one. */
    private static float overlap(float[] a, float[] b) {
        float w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]), h = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
        if (w <= 0 || h <= 0) return 0;
        float smaller = Math.min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]));
        return smaller <= 0 ? 0 : w * h / smaller;
    }

    /** Cover art for books that have none yet, from AniList (the PC does the same; whichever is first). */
    boolean fillCovers() throws JSONException {
        boolean any = false;
        Books books = Books.get(context);
        for (JSONObject book : books.booksWithoutCover()) {
            String cover = findCover(book.optString("title"));
            if (cover == null) break;  // offline: tried again later
            any |= books.setCover(book.getString("id"), cover) != null;
        }
        return any;
    }

    /** Like the PC's books.series_name: the series without its volume ("Yotsuba&! 1" gives "Yotsuba&!"). */
    static String seriesName(String title) {
        String clean = Books.cleanTitle(title);
        String name = clean.replaceAll("(?i)[\\s,.\\-#]*(vol(ume)?\\.?|v\\.?|book|第)?\\s*\\d+\\s*(巻)?\\s*$", "").trim();
        return name.isEmpty() ? clean : name;
    }

    /** Like the PC's books.find_cover: "" when nothing fits, null when AniList can't be reached. */
    static String findCover(String title) {
        List<String> names = new ArrayList<>();
        names.add(Books.cleanTitle(title));
        if (!seriesName(title).equals(names.get(0))) names.add(seriesName(title));
        for (String name : names) {
            try {
                JSONObject body = new JSONObject().put("query", "query ($s: String) { Media(search: $s, type: MANGA) { coverImage { large } } }")
                        .put("variables", new JSONObject().put("s", name));
                HttpURLConnection c = (HttpURLConnection) new URL("https://graphql.anilist.co").openConnection();
                c.setConnectTimeout(6000);
                c.setReadTimeout(10000);
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("Accept", "application/json");
                c.setRequestProperty("User-Agent", "AnkiCardMiner");
                c.getOutputStream().write(body.toString().getBytes(StandardCharsets.UTF_8));
                int code = c.getResponseCode();
                if (code == 404) continue;  // no manga by that name
                if (code != 200) return null;
                JSONObject media = new JSONObject(PcLink.readAll(c.getInputStream())).optJSONObject("data");
                media = media == null ? null : media.optJSONObject("Media");
                JSONObject image = media == null ? null : media.optJSONObject("coverImage");
                String cover = image == null ? "" : image.optString("large", "");
                if (!cover.isEmpty()) return cover;
            } catch (IOException | JSONException e) {
                return null;
            }
        }
        return "";
    }

    /** How many Anki cards each book has given, by its manga:: tag (book id -> count). */
    JSONObject bookCards() throws JSONException {
        JSONObject counts = new JSONObject();
        JSONArray shelf = Books.get(context).shelf();
        for (int i = 0; i < shelf.length(); i++) {
            JSONObject book = shelf.getJSONObject(i);
            int n = Anki.get(context).countTag(Anki.mangaTag(book.optString("title")));
            if (n >= 0) counts.put(book.getString("id"), n);
        }
        return counts;
    }

    /**
     * A tap on a book page (box = {x, y}) or a box dragged around a bubble (box = {l, t, r, b}): reads the bubble, keeps it
     * as a line here and sends it to the PC. Tapping a bubble read before opens its line again.
     */
    JSONObject readBubble(String pageId, float[] at) throws JSONException {
        Books books = Books.get(context);
        JSONObject page = books.page(pageId);
        if (page == null) return new JSONObject().put("error", "That page is gone.");
        Bitmap photo = books.photo(pageId);
        if (photo == null) return new JSONObject().put("error", "This page's photo hasn't arrived from your PC yet.");
        float[] box;
        if (at.length == 2) {
            JSONArray bubbles = Books.liveBubbles(page);
            for (int i = 0; i < bubbles.length(); i++) {
                JSONObject bubble = bubbles.getJSONObject(i);
                JSONArray b = bubble.optJSONArray("box");
                if (b != null && b.optDouble(0) <= at[0] && at[0] <= b.optDouble(2) && b.optDouble(1) <= at[1] && at[1] <= b.optDouble(3)) {
                    return openBubble(page, bubble, photo);
                }
            }
            box = Books.findBubble(photo, at[0], at[1]);
            if (box == null) return new JSONObject().put("error", "No speech bubble there. Drag a box around it instead.");
        } else {
            box = new float[]{Math.min(at[0], at[2]), Math.min(at[1], at[3]), Math.max(at[0], at[2]), Math.max(at[1], at[3])};
            if ((box[2] - box[0]) * photo.getWidth() < 12 || (box[3] - box[1]) * photo.getHeight() < 12) {
                return new JSONObject().put("error", "Drag a bigger box around the bubble.");
            }
        }
        String text = readJapanese(Books.crop(photo, box, 0.04f));
        if (!Reader.JAPANESE.matcher(text).find()) return new JSONObject().put("error", "No Japanese found there. Drag a box around just the bubble.");
        JSONObject auto = Fixes.get(context).apply(text, books.titleOf(page.optString("book")));  // your past fixes
        text = auto.getString("text");
        JSONObject bubble = books.addBubble(pageId, box, text, null);
        JSONObject result = openBubble(page, bubble, photo);
        if (auto.getJSONArray("fixed").length() > 0) result.put("autoFixed", auto.getJSONArray("fixed"));
        return result;
    }

    /** manga-ocr on the PC while it's there (it reads manga best); this device's own reader otherwise. */
    private String readJapanese(Bitmap bubble) {
        PcLink link = PcLink.get(context);
        if (link.linked()) {
            try {
                ByteArrayOutputStream png = new ByteArrayOutputStream();
                bubble.compress(Bitmap.CompressFormat.PNG, 100, png);
                JSONObject reply = link.post("/book/read", new JSONObject().put("picture", Screen.base64(png.toByteArray())), 30000);
                String text = tidy(reply.optString("text"));
                if (!text.isEmpty()) return text;
            } catch (IOException | JSONException ignored) {
            }
        }
        return readHere(bubble);
    }

    /** ML Kit. Manga is written in columns, right to left; small columns beside the text are readings, left out. */
    String readHere(Bitmap bubble) {
        synchronized (this) {
            if (recognizer == null) recognizer = TextRecognition.getClient(new JapaneseTextRecognizerOptions.Builder().build());
        }
        Bitmap picture = bubble;
        if (Math.max(bubble.getWidth(), bubble.getHeight()) < 600) {
            float by = 600f / Math.max(bubble.getWidth(), bubble.getHeight());
            picture = Bitmap.createScaledBitmap(bubble, Math.round(bubble.getWidth() * by), Math.round(bubble.getHeight() * by), true);
        }
        Text found;
        try {
            found = Tasks.await(recognizer.process(InputImage.fromBitmap(picture, 0)));
        } catch (Exception e) {
            return "";
        }
        List<Text.Line> lines = new ArrayList<>();
        for (Text.TextBlock block : found.getTextBlocks()) for (Text.Line line : block.getLines()) if (line.getBoundingBox() != null) lines.add(line);
        if (lines.isEmpty()) return "";
        int tall = 0, biggest = 0;
        for (Text.Line line : lines) {
            android.graphics.Rect r = line.getBoundingBox();
            if (r.height() > r.width() * 1.3) tall++;
        }
        boolean columns = tall * 2 > lines.size();
        for (Text.Line line : lines) {
            android.graphics.Rect r = line.getBoundingBox();
            biggest = Math.max(biggest, columns ? r.width() : r.height());
        }
        final int most = biggest;
        lines.removeIf(line -> (columns ? line.getBoundingBox().width() : line.getBoundingBox().height()) < most * 0.6f);
        if (columns) lines.sort((a, b) -> Integer.compare(b.getBoundingBox().right, a.getBoundingBox().right));
        else lines.sort((a, b) -> Integer.compare(a.getBoundingBox().top, b.getBoundingBox().top));
        StringBuilder text = new StringBuilder();
        for (Text.Line line : lines) text.append(line.getText().replaceAll("\\s+", ""));
        return tidy(text.toString());
    }

    /** The line kept for a bubble, made the first time: its card picture is the bubble with the panel around it. */
    private JSONObject openBubble(JSONObject page, JSONObject bubble, Bitmap photo) throws JSONException {
        String bubbleId = bubble.getString("id");
        String text = bubble.optString("text");
        JSONObject kept = lineFor(bubbleId);
        if (kept != null) {
            return new JSONObject().put("file", kept.getString("file")).put("text", kept.optString("text")).put("lineId", bubbleId)
                    .put("bubble", bubble).put("page", page.getString("id"));
        }
        Books books = Books.get(context);
        String title = books.titleOf(page.optString("book"));
        Object number = page.isNull("number") ? JSONObject.NULL : page.opt("number");
        JSONArray b = bubble.getJSONArray("box");
        float[] box = {(float) b.getDouble(0), (float) b.getDouble(1), (float) b.getDouble(2), (float) b.getDouble(3)};
        byte[] picture = Books.cardPicture(photo, box);
        long savedAt = bubble.optLong("at", System.currentTimeMillis());
        long now = System.currentTimeMillis();
        String file = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(now) + String.format(Locale.US, "_%03d", now % 1000);
        try {
            try (FileOutputStream out = new FileOutputStream(new File(lines(), file + ".png"))) {
                out.write(picture);
            }
            JSONObject item = new JSONObject().put("file", file).put("text", text).put("sentence", text.replace("\n", ""))
                    .put("speaker", JSONObject.NULL).put("book", title).put("page", number).put("bookPage", page.getString("id"))
                    .put("lineId", bubbleId).put("savedAt", savedAt).put("audio", JSONObject.NULL);
            try (FileOutputStream out = new FileOutputStream(new File(lines(), file + ".json"))) {
                out.write(item.toString().getBytes(StandardCharsets.UTF_8));
            }
        } catch (IOException e) {
            return new JSONObject().put("error", "Couldn't keep the bubble.");
        }
        // It shows in Anki Card Miner's Manga tab now if the PC is on, or the next time it's found.
        PcLink.get(context).share(new JSONObject().put("path", "/book/line").put("lineId", bubbleId).put("page", page.getString("id"))
                .put("text", text).put("title", title).put("number", number).put("savedAt", savedAt).put("picture", Screen.base64(picture)));
        return new JSONObject().put("file", file).put("text", text).put("lineId", bubbleId).put("bubble", bubble).put("page", page.getString("id"));
    }

    private JSONObject lineFor(String lineId) {
        File[] files = lines().listFiles((dir, name) -> name.endsWith(".json"));
        if (files != null) for (File f : files) {
            JSONObject item = line(f.getName().replace(".json", ""));
            if (item != null && lineId.equals(item.optString("lineId"))) return item;
        }
        return null;
    }

    /** The text of a bubble's line was fixed: kept here, and on the PC. */
    JSONObject fixBookLine(String file, String fixed) throws JSONException {
        JSONObject item = line(file);
        String text = tidy(fixed);
        if (item == null) return new JSONObject().put("error", "That line is gone.");
        if (!Reader.JAPANESE.matcher(text).find()) return new JSONObject().put("error", "Type the Japanese in the bubble.");
        item.put("text", text).put("sentence", text.replace("\n", ""));
        try (FileOutputStream out = new FileOutputStream(new File(lines(), file + ".json"))) {
            out.write(item.toString().getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            return new JSONObject().put("error", "Couldn't keep the fix.");
        }
        Books.get(context).fixBubble(item.optString("bookPage"), item.optString("lineId"), text);
        PcLink.get(context).share(new JSONObject().put("path", "/book/line").put("lineId", item.optString("lineId"))
                .put("text", text).put("fixed", true).put("savedAt", System.currentTimeMillis()));
        return new JSONObject().put("file", file).put("text", text);
    }

    // ----- Fixing misread letters -----

    private static String glob(String text) {
        StringBuilder out = new StringBuilder();
        for (char c : text.toCharArray()) out.append(c == '*' || c == '?' || c == '[' || c == ']' ? "[" + c + "]" : String.valueOf(c));
        return out.toString();
    }

    private static String toHiragana(String text) {
        StringBuilder out = new StringBuilder();
        for (char c : text.toCharArray()) out.append(c >= 'ァ' && c <= 'ヶ' ? (char) (c - 0x60) : c);
        return out.toString();
    }

    private static String toKatakana(String text) {
        StringBuilder out = new StringBuilder();
        for (char c : text.toCharArray()) out.append(c >= 'ぁ' && c <= 'ゖ' ? (char) (c + 0x60) : c);
        return out.toString();
    }

    /**
     * What could go in place of the letters picked (wrong, between before and after):
     * fits = letters that make real words with the letters around them (with that reading, when one is typed),
     * spelled = ways to write the reading typed, learned = swaps you've made before for these letters.
     */
    JSONObject replacements(String before, String wrong, String after, String reading, String book) throws JSONException {
        Words words;
        try {
            words = Words.get(context);
        } catch (IOException e) {
            return new JSONObject().put("error", "The dictionary couldn't be opened.");
        }
        reading = toHiragana(reading.trim());
        Map<String, JSONObject> fits = new HashMap<>();
        int[][] around = {{1, 1}, {2, 0}, {0, 2}, {2, 1}, {1, 2}, {1, 0}, {0, 1}};
        int[] sizes = {wrong.length(), wrong.length() + 1, wrong.length() - 1};
        for (int size : sizes) {
            if (size < 1 || size > 4) continue;
            for (int[] side : around) {
                if (side[0] > before.length() || side[1] > after.length()) continue;
                String left = before.substring(before.length() - side[0]), right = after.substring(0, side[1]);
                StringBuilder gap = new StringBuilder();
                for (int i = 0; i < size; i++) gap.append('?');
                for (String[] row : words.matching(glob(left) + gap + glob(right), 300)) {
                    String form = row[0];
                    if (form.length() != left.length() + size + right.length()) continue;
                    String letters = form.substring(left.length(), left.length() + size);
                    if (letters.equals(wrong) || !Reader.JAPANESE.matcher(letters).find()) continue;
                    if (!reading.isEmpty() && !toHiragana(row[1]).contains(reading) && !toHiragana(letters).equals(reading)) continue;
                    double score = Double.parseDouble(row[2]) + 1.5 * (side[0] + side[1]) - (size == wrong.length() ? 0 : 1);
                    JSONObject known = fits.get(letters);
                    if (known == null || known.getDouble("score") < score) {
                        fits.put(letters, new JSONObject().put("text", letters).put("word", form).put("kana", row[1].split(" ")[0]).put("score", score));
                    }
                }
            }
        }
        List<JSONObject> fitList = new ArrayList<>(fits.values());
        fitList.sort((a, b) -> Double.compare(b.optDouble("score"), a.optDouble("score")));
        JSONArray fitOut = new JSONArray();
        for (int i = 0; i < Math.min(30, fitList.size()); i++) fitOut.put(fitList.get(i));

        JSONArray spelled = new JSONArray();
        if (!reading.isEmpty()) {
            Set<String> seen = new HashSet<>();
            for (Words.Hit hit : words.lookup(reading)) {
                if (spelled.length() >= 24) break;
                String base = toHiragana(hit.matched);
                int same = 0;
                while (same < base.length() && same < reading.length() && base.charAt(same) == reading.charAt(same)) same++;
                String baseEnd = base.substring(same), typedEnd = reading.substring(same);
                String gloss = "";
                JSONArray glosses = hit.entry.senses.optJSONObject(0).optJSONArray("gloss");
                if (glosses != null && glosses.length() > 0) gloss = glosses.optString(0);
                for (int k = 0; k < Math.min(3, hit.entry.kanji.size()); k++) {
                    String form = hit.entry.kanji.get(k);
                    if (!form.endsWith(baseEnd)) continue;
                    String surface = form.substring(0, form.length() - baseEnd.length()) + typedEnd;
                    if (seen.add(surface)) spelled.put(new JSONObject().put("text", surface).put("kana", reading).put("gloss", gloss).put("common", hit.entry.common));
                }
            }
            for (String kana : new String[]{reading, toKatakana(reading)}) {
                if (seen.add(kana)) spelled.put(new JSONObject().put("text", kana).put("kana", reading).put("gloss", "").put("common", false));
            }
        }
        return new JSONObject().put("fits", fitOut).put("spelled", spelled).put("learned", Fixes.get(context).suggestions(wrong, book));
    }

    /** The picture a line was read from: the bubble, for a book line. */
    Bitmap bubblePicture(String file) {
        JSONObject item = file == null || file.isEmpty() ? null : line(file);
        if (item == null || item.optString("bookPage").isEmpty()) return null;
        Books books = Books.get(context);
        JSONObject page = books.page(item.optString("bookPage"));
        Bitmap photo = books.photo(item.optString("bookPage"));
        if (page == null || photo == null) return null;
        JSONArray bubbles = page.optJSONArray("bubbles");
        for (int i = 0; bubbles != null && i < bubbles.length(); i++) {
            JSONObject bubble = bubbles.optJSONObject(i);
            JSONArray b = bubble.optJSONArray("box");
            if (b != null && item.optString("lineId").equals(bubble.optString("id"))) {
                return Books.crop(photo, new float[]{(float) b.optDouble(0), (float) b.optDouble(1), (float) b.optDouble(2), (float) b.optDouble(3)}, 0.04f);
            }
        }
        return null;
    }

    /** The same picture read by both readers: this device's, and manga-ocr on the PC when it's there. */
    JSONObject otherReadings(Bitmap picture) throws JSONException {
        JSONArray out = new JSONArray();
        if (picture == null) return new JSONObject().put("readings", out);
        String here = readHere(picture);
        if (!here.isEmpty()) out.put(new JSONObject().put("who", "phone").put("text", here));
        PcLink link = PcLink.get(context);
        if (link.linked()) {
            try {
                ByteArrayOutputStream png = new ByteArrayOutputStream();
                picture.compress(Bitmap.CompressFormat.PNG, 100, png);
                String text = tidy(link.post("/book/read", new JSONObject().put("picture", Screen.base64(png.toByteArray())), 30000).optString("text"));
                if (!text.isEmpty()) out.put(new JSONObject().put("who", "pc").put("text", text));
            } catch (IOException ignored) {
            }
        }
        return new JSONObject().put("readings", out);
    }

    /** Claude, on the PC, looks at the picture and fixes the text, knowing the swaps you've made before. */
    JSONObject claudeFix(String text, String book, Bitmap picture) throws JSONException {
        PcLink link = PcLink.get(context);
        String away = "Claude fixes text through Anki Card Miner on your PC. Open it there to use this.";
        if (!link.linked()) return new JSONObject().put("error", away);
        JSONObject body = new JSONObject().put("text", text).put("book", book).put("fixes", Fixes.get(context).recent(30));
        if (picture != null) {
            ByteArrayOutputStream png = new ByteArrayOutputStream();
            picture.compress(Bitmap.CompressFormat.PNG, 100, png);
            body.put("picture", Screen.base64(png.toByteArray()));
        }
        try {
            JSONObject reply = link.post("/thor/fixline", body, 180000);
            if (!reply.has("text") && !reply.has("error")) return new JSONObject().put("error", "Update Anki Card Miner on your PC to use this.");
            return reply;
        } catch (IOException e) {
            return new JSONObject().put("error", away);
        }
    }

    // ----- Grammar -----

    /** Claude finds the grammar on the PC (it uses your Claude account there). Answers are kept, so a line asked once works offline. */
    private JSONObject grammar(String file) throws JSONException {
        JSONObject item = line(file);
        if (item == null) return new JSONObject().put("error", "That line is gone.");
        String sentence = item.optString("sentence");
        File kept = new File(context.getFilesDir(), "grammar.json");
        JSONObject all;
        try {
            all = new JSONObject(new String(Files.readAllBytes(kept.toPath()), StandardCharsets.UTF_8));
        } catch (IOException | JSONException e) {
            all = new JSONObject();
        }
        JSONArray points = all.optJSONArray(sentence);
        if (points == null) {
            PcLink link = PcLink.get(context);
            if (!link.linked()) return new JSONObject().put("error", "Grammar is found by Claude on your PC. Open Anki Card Miner there to use it.");
            try {
                JSONObject reply = link.post("/thor/grammar", new JSONObject().put("sentence", sentence), 120000);
                if (reply.has("error")) return new JSONObject().put("error", reply.getString("error"));
                points = reply.optJSONArray("found");
                if (points == null) return new JSONObject().put("error", "Update Anki Card Miner on your PC to use grammar.");
            } catch (IOException e) {
                return new JSONObject().put("error", "Grammar is found by Claude on your PC. Open Anki Card Miner there to use it.");
            }
            all.put(sentence, points);
            try (FileOutputStream out = new FileOutputStream(kept)) {
                out.write(all.toString().getBytes(StandardCharsets.UTF_8));
            } catch (IOException ignored) {
            }
        }
        // Grammar already on a card is left out: a new example doesn't make it new.
        JSONArray result = new JSONArray();
        int already = 0;
        Anki anki = Anki.get(context);
        for (int i = 0; i < points.length(); i++) {
            JSONObject point = points.getJSONObject(i);
            if (anki.hasGrammar(point.optString("pattern"))) already++;
            else result.put(point);
        }
        return new JSONObject().put("points", result).put("alreadyInDeck", already);
    }
}

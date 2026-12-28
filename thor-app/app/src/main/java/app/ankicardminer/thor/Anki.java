package app.ankicardminer.thor;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Your Anki, through AnkiDroid on the Thor (it syncs with your PC's Anki through AnkiWeb). Cards are built the same way
 * as the PC's miner/anki.py builds them: same note type, fields, readings, picture, sound and tags.
 */
final class Anki {
    static final String PACKAGE = "com.ichi2.anki";
    static final String PERMISSION = "com.ichi2.anki.permission.READ_WRITE_DATABASE";
    private static final String AUTHORITY = "com.ichi2.anki.flashcards";
    private static final Uri NOTES = Uri.parse("content://" + AUTHORITY + "/notes");
    private static final Uri MODELS = Uri.parse("content://" + AUTHORITY + "/models");
    private static final Uri DECKS = Uri.parse("content://" + AUTHORITY + "/decks");
    private static final Uri MEDIA = Uri.parse("content://" + AUTHORITY + "/media");
    private static final String AUDIO_URL = "https://assets.languagepod101.com/dictionary/japanese/audiomp3.php?kanji=%s&kana=%s";
    private static final String NO_AUDIO_MD5 = "7e2c2f954ef6051373ba916f000168dc";  // the source's "no recording" clip
    static final String GAME_TAG = "koto-battle";

    private static Anki instance;
    private final Context context;
    private final ContentResolver resolver;
    private volatile Map<String, List<String>> index = new HashMap<>();  // spelling -> decks it's in
    private volatile long indexedAt;
    private final Map<String, byte[]> wordAudio = new HashMap<>();

    static synchronized Anki get(Context context) {
        if (instance == null) instance = new Anki(context.getApplicationContext());
        return instance;
    }

    private Anki(Context context) {
        this.context = context;
        resolver = context.getContentResolver();
    }

    static boolean installed(Context context) {
        try {
            context.getPackageManager().getPackageInfo(PACKAGE, 0);
            return true;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    static boolean allowed(Context context) {
        return context.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED;
    }

    /** "ready", "missing" (AnkiDroid not installed) or "ask" (not allowed yet). */
    static String state(Context context) {
        if (!installed(context)) return "missing";
        return allowed(context) ? "ready" : "ask";
    }

    // ----- What's already in your decks -----

    /** Words in the word and grammar decks, read again when older than five minutes (or after a card is added). */
    Map<String, List<String>> index() {
        if (System.currentTimeMillis() - indexedAt > 5 * 60 * 1000) refresh();
        return index;
    }

    synchronized void refresh() {
        if (!allowed(context)) return;
        Local.Setup setup = Local.setup(context);
        Map<Long, List<String>> fieldsOf = models();
        Map<String, List<String>> fresh = new HashMap<>();
        for (String deck : new LinkedHashSet<>(Arrays.asList(setup.deck, setup.grammarDeck))) {
            try (Cursor c = resolver.query(NOTES, new String[]{"_id", "mid", "flds"}, "deck:\"" + escape(deck) + "\"", null, null)) {
                if (c == null) continue;
                while (c.moveToNext()) {
                    List<String> names = fieldsOf.get(c.getLong(1));
                    int at = names == null ? -1 : names.indexOf(setup.field("word"));
                    if (at < 0) continue;
                    String[] values = c.getString(2).split("\u001f", -1);
                    if (at >= values.length) continue;
                    for (String spelling : spellingsOnCard(cleanWord(values[at]))) {
                        List<String> decks = fresh.computeIfAbsent(spelling, k -> new ArrayList<>());
                        if (!decks.contains(deck)) decks.add(deck);
                    }
                }
            } catch (RuntimeException e) {
                return;  // AnkiDroid isn't answering; keep the last list
            }
        }
        index = fresh;
        indexedAt = System.currentTimeMillis();
    }

    /** The deck a word is in, or null. A word usually written in kanji must match by kanji: はし could be 橋 or 箸. */
    String deckOf(List<String> kanji, List<String> kana, boolean normallyKana) {
        List<String> spellings = new ArrayList<>(kanji);
        if (normallyKana || kanji.isEmpty()) spellings.addAll(kana);
        Map<String, List<String>> now = index();
        for (String spelling : spellings) {
            List<String> decks = now.get(spelling);
            if (decks != null && !decks.isEmpty()) return decks.get(0);
        }
        return null;
    }

    /** Grammar is written many ways, so 〜ている, ～ている and ている all count as the same. */
    boolean hasGrammar(String pattern) {
        String grammarDeck = Local.setup(context).grammarDeck;
        Set<String> wanted = new HashSet<>();
        for (String part : pattern.split("/|／|[()（）]|、|,")) if (!plainPattern(part).isEmpty()) wanted.add(plainPattern(part));
        for (Map.Entry<String, List<String>> e : index().entrySet()) {
            if (e.getValue().contains(grammarDeck) && wanted.contains(plainPattern(e.getKey()))) return true;
        }
        return false;
    }

    static String plainPattern(String text) {
        return text.replaceAll("[〜～~\\-・…\\s]", "");
    }

    static String cleanWord(String value) {
        return value.replaceAll("<[^>]+>|&nbsp;|\\s", "");
    }

    /** 昔(むかし) and 使いかた/使い方 are written by hand, and each hold more than one spelling. */
    static Set<String> spellingsOnCard(String word) {
        Set<String> result = new LinkedHashSet<>();
        result.add(word);
        String withoutNotes = word.replaceAll("[(（][^)）]*[)）]", "");
        Matcher notes = Pattern.compile("[(（]([^)）]*)[)）]").matcher(word);
        for (String part : withoutNotes.split("/|／|or")) if (!part.isEmpty()) result.add(part);
        while (notes.find()) if (!notes.group(1).isEmpty()) result.add(notes.group(1));
        return result;
    }

    private Map<Long, List<String>> models() {
        Map<Long, List<String>> result = new HashMap<>();
        try (Cursor c = resolver.query(MODELS, new String[]{"_id", "name", "field_names"}, null, null, null)) {
            while (c != null && c.moveToNext()) result.put(c.getLong(0), Arrays.asList(c.getString(2).split("\u001f", -1)));
        }
        return result;
    }

    private long modelId(String name) {
        try (Cursor c = resolver.query(MODELS, new String[]{"_id", "name"}, null, null, null)) {
            while (c != null && c.moveToNext()) if (name.equals(c.getString(1))) return c.getLong(0);
        }
        return -1;
    }

    private long deckId(String name) {
        try (Cursor c = resolver.query(DECKS, new String[]{"deck_id", "deck_name"}, null, null, null)) {
            while (c != null && c.moveToNext()) if (name.equals(c.getString(1))) return c.getLong(0);
        }
        ContentValues values = new ContentValues();
        values.put("deck_name", name);
        Uri made = resolver.insert(DECKS, values);
        return made == null ? -1 : Long.parseLong(made.getLastPathSegment());
    }

    // ----- Adding a card -----

    static final class Card {
        String deck, word, reading, sentence, surface, translation;
        JSONArray senses;
        byte[] picture;      // PNG
        byte[] lineAudio;    // the game's own sound around the line
        byte[] audio;        // the word said on its own
        String audioType = "m4a";
        List<String> tags = new ArrayList<>();
    }

    /** Adds the card. Returns the new note's id. Throws with a message for the player when it can't. */
    long add(Card card) throws Exception {
        if (!installed(context)) throw new Exception("Install AnkiDroid on the Thor first.");
        if (!allowed(context)) throw new Exception("Allow Anki Card Miner to use AnkiDroid first.");
        Local.Setup setup = Local.setup(context);
        long model = modelId(setup.noteType);
        if (model < 0) throw new Exception("AnkiDroid has no note type called " + setup.noteType + ". Sync AnkiDroid with AnkiWeb first.");
        List<String> names = models().get(model);
        String wordField = setup.field("word");
        if (alreadyIn(card.deck, setup.noteType, wordField, card.word)) throw new Exception(card.word + " is already in " + card.deck + ".");
        long deck = deckId(card.deck);
        if (deck < 0) throw new Exception("Couldn't find the deck " + card.deck + " in AnkiDroid.");

        Map<String, String> values = new HashMap<>();
        put(values, wordField, card.word);
        put(values, setup.field("meaning"), meaningHtml(card.senses));
        put(values, setup.field("reading"), rubyReading(card.word, card.reading));
        put(values, setup.field("sentence"), card.surface == null || card.surface.isEmpty() ? card.sentence
                : card.sentence.replaceFirst(Pattern.quote(card.surface), Matcher.quoteReplacement("<b>" + card.surface + "</b>")));
        put(values, setup.field("translation"), card.translation == null ? "" : card.translation);
        String prefix = card.tags.isEmpty() || card.tags.get(0).equals(GAME_TAG) ? "koto_battle" : "game";
        if (!setup.field("image").isEmpty() && card.picture != null) {
            String name = media(card.picture, prefix + "_" + md5(card.picture).substring(0, 12), "png", "image/png");
            if (name != null) append(values, setup.field("image"), "<img src=\"" + name + "\">");
        }
        if (!setup.field("audio").isEmpty()) {
            if (card.lineAudio != null) {
                String name = media(card.lineAudio, prefix + "_" + md5(card.lineAudio).substring(0, 12), card.audioType, card.audioType.equals("wav") ? "audio/wav" : "audio/mp4");
                if (name != null) append(values, setup.field("audio"), "[sound:" + name + "]");
            }
            if (card.audio != null) {
                String name = media(card.audio, prefix + "_" + md5(card.audio).substring(0, 12), "mp3", "audio/mpeg");
                if (name != null) append(values, setup.field("audio"), "[sound:" + name + "]");
            }
        }
        StringBuilder fields = new StringBuilder();
        for (int i = 0; i < names.size(); i++) {
            if (i > 0) fields.append('\u001f');
            String value = values.get(names.get(i));
            fields.append(value == null ? "" : value);
        }
        ContentValues note = new ContentValues();
        note.put("mid", model);
        note.put("flds", fields.toString());
        note.put("tags", String.join(" ", card.tags));
        Uri made = resolver.insert(NOTES, note);
        if (made == null) throw new Exception("AnkiDroid didn't take the card.");
        // New cards go to the note type's own deck; move them to the deck chosen.
        Uri cards = Uri.withAppendedPath(made, "cards");
        try (Cursor c = resolver.query(cards, null, null, null, null)) {
            while (c != null && c.moveToNext()) {
                ContentValues move = new ContentValues();
                move.put("deck_id", deck);
                resolver.update(Uri.withAppendedPath(cards, c.getString(c.getColumnIndexOrThrow("ord"))), move, null, null);
            }
        }
        long id = Long.parseLong(made.getLastPathSegment());
        indexedAt = 0;  // read the decks again, so the word shows as in your deck
        return id;
    }

    boolean remove(long note) {
        try {
            boolean gone = resolver.delete(Uri.withAppendedPath(NOTES, String.valueOf(note)), null, null) > 0;
            indexedAt = 0;
            return gone;
        } catch (RuntimeException e) {
            return false;
        }
    }

    /** How many notes carry this tag (a book's manga:: tag): the cards that book has given. -1 when AnkiDroid won't say. */
    int countTag(String tag) {
        try (Cursor c = resolver.query(NOTES, new String[]{"_id"}, "\"tag:" + escape(tag) + "\"", null, null)) {
            return c == null ? -1 : c.getCount();
        } catch (RuntimeException e) {
            return -1;
        }
    }

    private boolean alreadyIn(String deck, String noteType, String field, String word) {
        String query = "deck:\"" + escape(deck) + "\" note:\"" + escape(noteType) + "\" \"" + escape(field) + ":" + escape(word) + "\"";
        try (Cursor c = resolver.query(NOTES, new String[]{"_id"}, query, null, null)) {
            return c != null && c.getCount() > 0;
        } catch (RuntimeException e) {
            return false;
        }
    }

    private static String escape(String text) {
        return text.replace("\\", "\\\\").replace("\"", "\\\"").replace("*", "\\*").replace("_", "\\_");
    }

    /** Hands a picture or sound to AnkiDroid's media folder. Returns the name AnkiDroid gave it. */
    private String media(byte[] data, String name, String extension, String type) throws IOException {
        File folder = new File(context.getCacheDir(), "to-anki");
        folder.mkdirs();
        File file = new File(folder, name + "." + extension);
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(data);
        }
        Uri uri = FileShare.uri(file);
        context.grantUriPermission(PACKAGE, uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        ContentValues values = new ContentValues();
        values.put("file_uri", uri.toString());
        values.put("preferred_name", name);
        try {
            Uri made = resolver.insert(MEDIA, values);
            if (made == null) return null;
            String path = made.toString();
            return path.substring(path.lastIndexOf('/') + 1);
        } finally {
            context.revokeUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
            file.delete();
        }
    }

    private static void put(Map<String, String> values, String field, String value) {
        if (field != null && !field.isEmpty()) values.put(field, value);
    }

    private static void append(Map<String, String> values, String field, String value) {
        values.put(field, (values.containsKey(field) ? values.get(field) : "") + value);
    }

    static String meaningHtml(JSONArray senses) {
        StringBuilder items = new StringBuilder();
        for (int i = 0; i < senses.length(); i++) {
            JSONArray gloss = senses.optJSONObject(i).optJSONArray("gloss");
            List<String> parts = new ArrayList<>();
            for (int g = 0; gloss != null && g < gloss.length(); g++) parts.add(gloss.optString(g));
            items.append("<li>").append(String.join("; ", parts)).append("</li>");
        }
        return "<div style=\"text-align: left;\"><ol>" + items + "</ol></div>";
    }

    /** 守る + まもる becomes <ruby>守<rt>まも</rt></ruby>る, matching the existing cards. */
    static String rubyReading(String word, String reading) {
        if (word.equals(reading)) return reading;
        int end = 0;
        while (end < Math.min(word.length(), reading.length()) - 1 && word.charAt(word.length() - 1 - end) == reading.charAt(reading.length() - 1 - end)) end++;
        int start = 0;
        while (start < Math.min(word.length(), reading.length()) - end - 1 && word.charAt(start) == reading.charAt(start)) start++;
        String tail = end > 0 ? word.substring(word.length() - end) : "";
        return word.substring(0, start) + "<ruby>" + word.substring(start, word.length() - end) + "<rt>"
                + reading.substring(start, reading.length() - end) + "</rt></ruby>" + tail;
    }

    /** A manga's own tag, like the PC's manga_tag: manga::Yotsuba_1. */
    static String mangaTag(String title) {
        String name = String.valueOf(title == null ? "" : title).replaceAll("['’]", "")
                .replaceAll("[^\\p{L}\\p{N}_]+", "_").replaceAll("^_+|_+$", "");
        return name.isEmpty() ? "manga" : "manga::" + name;
    }

    static String gameTag(String game) {
        if (game == null || game.isEmpty() || game.equals("Koto Battle")) return GAME_TAG;
        return "game::" + game.replaceAll("[^\\p{L}\\p{N}_]+", "_").replaceAll("^_+|_+$", "");
    }

    /** The word said on its own, trying each spelling. Null if there's no recording or no internet. */
    byte[] wordAudio(String word, String reading, List<String> kanji) {
        String key = word + "|" + reading;
        synchronized (wordAudio) {
            if (wordAudio.containsKey(key)) return wordAudio.get(key);
        }
        byte[] found = null;
        Set<String> spellings = new LinkedHashSet<>();
        spellings.add(word);
        spellings.addAll(kanji);
        for (String spelling : spellings) {
            found = fetch(spelling, reading);
            if (found != null) break;
        }
        synchronized (wordAudio) {
            wordAudio.put(key, found);
        }
        return found;
    }

    private static byte[] fetch(String word, String reading) {
        try {
            URL url = new URL(String.format(AUDIO_URL, URLEncoder.encode(word, "UTF-8"), URLEncoder.encode(reading, "UTF-8")));
            HttpURLConnection connection = (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(10000);
            try (InputStream in = connection.getInputStream()) {
                java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
                byte[] buffer = new byte[16384];
                int got;
                while ((got = in.read(buffer)) > 0) out.write(buffer, 0, got);
                byte[] data = out.toByteArray();
                return data.length == 0 || md5(data).equals(NO_AUDIO_MD5) ? null : data;
            } finally {
                connection.disconnect();
            }
        } catch (IOException e) {
            return null;
        }
    }

    static String md5(byte[] data) {
        try {
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("MD5").digest(data)) hex.append(String.format("%02x", b));
            return hex.toString();
        } catch (java.security.NoSuchAlgorithmException e) {
            return "000000000000";
        }
    }

    static JSONObject optionDeck(String deck, long note) {
        try {
            return new JSONObject().put("deck", deck).put("note", note);
        } catch (org.json.JSONException e) {
            return null;
        }
    }
}

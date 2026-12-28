package app.ankicardminer.thor;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Splits a line into words with JMdict, on the Thor itself. A line-for-line copy of the PC's miner/words.py, so a line
 * splits the same way on both: change one, change the other.
 */
final class Words {
    static final String PUNCTUATION = "「」『』【】、。！？♥ー…・：～〜♪♫（）()＜＞≪≫";
    private static final int MAX_WORD_LENGTH = 14;
    private static final String ONE_LETTER_WORDS = "はがをにでとのもやへかねよなぞわさ";
    private static final String U = "うくぐすつぬぶむる";
    private static final String ROW_I = "いきぎしちにびみり", ROW_A = "わかがさたなばまら", ROW_E = "えけげせてねべめれ", ROW_O = "おこごそとのぼもろ";
    private static final Map<String, String> TE = new HashMap<>();
    private static final String[] AFTER_TE = {"", "いる", "います", "いた", "いました", "いて", "いない", "いません", "る", "た", "ます", "ない",
            "ください", "しまう", "しまった", "おく", "みる", "みて", "ね"};
    private static final String[] AFTER_TA = {"", "ら", "り", "ろう"};
    private static final String[] AFTER_I = {"ます", "ました", "ません", "ませんでした", "ましょう", "まして", "たい", "たかった", "たくない", "ながら", "なさい", "そう"};
    private static final String[] AFTER_A = {"ない", "なかった", "なくて", "なければ", "なきゃ", "ず", "れる", "れた", "せる", "せた"};
    private static final String[] AFTER_E = {"ば", "る", "た", "て", "ない", "ます", ""};
    private static final String[] ADJECTIVE = {"く", "かった", "かったら", "くない", "くて", "ければ", "くなかった", "さ", "そう"};
    static final Set<String> GRAMMAR_WORDS = new HashSet<>(Arrays.asList("は", "が", "を", "に", "で", "と", "の", "も", "や", "へ", "か", "ね", "よ", "な", "ぞ", "さ", "わ",
            "て", "から", "まで", "より", "だけ", "ほど", "など", "よね", "だ", "です", "なら", "にも", "だが", "ねー", "よー", "なあ"));
    private static final Set<String> GRAMMAR_PHRASES = new HashSet<>(Arrays.asList("でしょ", "でしょう", "でした", "だった", "だろう", "ですか", "んだ", "のだ", "です", "ってば", "ってばよ"));
    private static final Map<String, String> PHRASE_BASE = new HashMap<>();
    private static final double GRAMMAR_FIRST_PENALTY = 6, WORD_AFTER_GRAMMAR_PENALTY = 6, WHOLE_PHRASE_BONUS = 40;
    private static final double COMMON_UNLISTED = 4.0, COMMON_ENOUGH = 3.5, ONE_LETTER_SCORE = 3;
    private static final Set<String> GRAMMAR_TYPES = new HashSet<>(Arrays.asList("prt", "cop", "cop-da", "aux", "aux-v", "conj", "suf"));
    private static final Map<String, List<String[]>> VERB_ENDINGS = new HashMap<>();  // ending -> [base ending, kind...]

    static {
        String[] te = {"って", "いて", "いで", "して", "って", "んで", "んで", "んで", "って"};
        for (int i = 0; i < U.length(); i++) TE.put(U.substring(i, i + 1), te[i]);
        PHRASE_BASE.put("でした", "です");
        PHRASE_BASE.put("ですか", "です");
        PHRASE_BASE.put("だった", "だ");
        PHRASE_BASE.put("だろう", "だ");
        PHRASE_BASE.put("ってばよ", "ってば");
        for (int i = 0; i < U.length(); i++) {
            String base = U.substring(i, i + 1);
            teForms(TE.get(base), base, "v5");
            for (String extra : AFTER_I) add(ROW_I.charAt(i) + extra, base, "v5");
            for (String extra : AFTER_A) add(ROW_A.charAt(i) + extra, base, "v5");
            for (String extra : AFTER_E) add(ROW_E.charAt(i) + extra, base, "v5");
            add(ROW_O.charAt(i) + "う", base, "v5");
        }
        teForms("て", "る", "v1");
        List<String> ichidan = new ArrayList<>(Arrays.asList(AFTER_I));
        ichidan.addAll(Arrays.asList(AFTER_A));
        ichidan.addAll(Arrays.asList("よう", "れば", "られる", "させる"));
        for (String extra : ichidan) add(extra, "る", "v1");
        teForms("して", "する", "vs");
        for (String extra : AFTER_I) add("し" + extra, "する", "vs");
        teForms("きて", "くる", "vk");
        for (String extra : AFTER_I) add("き" + extra, "くる", "vk");
        for (String extra : AFTER_A) add("し" + extra, "する", "vs");
        for (String extra : AFTER_A) add("こ" + extra, "くる", "vk");
        for (String form : new String[]{"する", "すれば", "しよう"}) add(form, "する", "vs");
        for (String extra : ADJECTIVE) add(extra, "い", "adj-i");
    }

    private static void add(String ending, String base, String kind) {
        VERB_ENDINGS.computeIfAbsent(ending, k -> new ArrayList<>()).add(new String[]{base, kind});
    }

    private static void teForms(String te, String base, String kind) {
        String ta = te.substring(0, te.length() - 1) + (te.endsWith("て") ? "た" : "だ");
        for (String extra : AFTER_TE) add(te + extra, base, kind);
        for (String extra : AFTER_TA) add(ta + extra, base, kind);
    }

    /** One dictionary entry, as stored in jmdict.sqlite. */
    static final class Entry {
        long id;
        List<String> kanji = new ArrayList<>(), kana = new ArrayList<>();
        JSONArray senses;
        boolean common, grammar;
        double zipf;

        boolean has(String key, String value) {
            for (int s = 0; s < senses.length(); s++) {
                JSONArray list = senses.optJSONObject(s).optJSONArray(key);
                for (int i = 0; list != null && i < list.length(); i++) if (value.equals(list.optString(i))) return true;
            }
            return false;
        }

        boolean firstSenseHas(String misc) {
            JSONArray list = senses.optJSONObject(0).optJSONArray("misc");
            for (int i = 0; list != null && i < list.length(); i++) if (misc.equals(list.optString(i))) return true;
            return false;
        }

        boolean hasType(String kind) {
            for (int s = 0; s < senses.length(); s++) {
                JSONArray pos = senses.optJSONObject(s).optJSONArray("pos");
                for (int i = 0; pos != null && i < pos.length(); i++) if (pos.optString(i).startsWith(kind)) return true;
            }
            return false;
        }
    }

    /** An entry and the spelling it was found under (a conjugated word finds its dictionary form). */
    static final class Hit {
        final Entry entry;
        final String matched;
        String casual;  // the standard spelling, when the text is a casual one (うっせえ: うるさい)

        Hit(Entry entry, String matched) {
            this.entry = entry;
            this.matched = matched;
        }
    }

    // Casual speech (shonen manga is full of it): sounds bent the way people really talk, tried as the standard word.
    // すげえ = すごい, うっせえ = うるさい, 知らねー = 知らない, わかんねえ = わからない, しちまった = してしまった.
    private static final String E_ROW = "えけげせぜてでねへべぺめれ", A_ROW = "あかがさざただなはばぱまら", O_ROW = "おこごそぞとどのほぼぽもろ";
    private static final String I_ROW = "いきぎしじちぢにひびぴみり", U_ROW = "うくぐすずつづぬふぶぷむる";
    private static final double CASUAL_PENALTY = 0.7;  // a word that only fits as casual speech counts for a little less
    private static final String SMALL_KANA = "っゃゅょぁぃぅぇぉッャュョァィゥェォ";

    private static String stripEnd(String text, String letters) {
        int end = text.length();
        while (end > 0 && letters.indexOf(text.charAt(end - 1)) >= 0) end--;
        return text.substring(0, end);
    }

    /** Standard spellings casual text could be, with whether only an adjective fits. Empty for most text. */
    static java.util.LinkedHashMap<String, Boolean> casualForms(String text) {
        java.util.LinkedHashMap<String, Boolean> out = new java.util.LinkedHashMap<>();
        boolean hiragana = false;
        for (char c : text.toCharArray()) hiragana |= isHiragana(c);
        if (text.length() < 2 || !hiragana) return out;
        String plain = text.replace('ぁ', 'あ').replace('ぃ', 'い').replace('ぅ', 'う').replace('ぇ', 'え').replace('ぉ', 'お');  // やべぇ -> やべえ
        java.util.LinkedHashSet<String> starts = new java.util.LinkedHashSet<>();
        starts.add(plain);
        if (plain.contains("っせ")) starts.add(plain.replace("っせ", "るせ"));  // うっせえ -> うるせえ
        for (String start : new ArrayList<>(starts)) {
            for (String after : new String[]{"な", "ね"}) {  // わかんない, すんな: ん for ら or る
                if (start.substring(1).contains("ん" + after)) {
                    starts.add(start.replace("ん" + after, "ら" + after));
                    starts.add(start.replace("ん" + after, "る" + after));
                }
            }
        }
        for (String start : starts) {
            if (!start.equals(text)) out.putIfAbsent(start, false);
            // すげえ / やべー / うるせえ / 知らねえ: an "e" sound drawn out = "ai" or "oi" (ない, すごい, うるさい).
            String body = stripEnd(start, "ーえ");
            boolean drawn = body.length() < start.length();
            if (body.length() >= 1 && E_ROW.indexOf(body.charAt(body.length() - 1)) >= 0 && (drawn || body.length() >= 2)) {
                int n = E_ROW.indexOf(body.charAt(body.length() - 1));
                for (String row : new String[]{A_ROW, O_ROW}) out.putIfAbsent(body.substring(0, body.length() - 1) + row.charAt(n) + "い", !drawn);
            }
            // わりい / さみー: "ui" said as "ii" (わるい, さむい).
            body = stripEnd(start, "ーい");
            if (body.length() >= 1 && body.length() < start.length() && I_ROW.indexOf(body.charAt(body.length() - 1)) >= 0) {
                out.putIfAbsent(body.substring(0, body.length() - 1) + U_ROW.charAt(I_ROW.indexOf(body.charAt(body.length() - 1))) + "い", true);
            }
            // しちまう / しちゃった / 飲んじゃう: てしまう, でしまう.
            String[][] always = {{"ちま", "てしま"}, {"じま", "でしま"}};
            for (String[] pair : always) if (start.contains(pair[0])) out.putIfAbsent(start.replace(pair[0], pair[1]), false);
            String[][] before = {{"ちゃ", "てしま"}, {"じゃ", "でしま"}};
            for (String[] pair : before) {
                int at = start.indexOf(pair[0]);
                if (at > 0 && at + 3 <= start.length() && "うっおえ".indexOf(start.charAt(at + 2)) >= 0) {
                    out.putIfAbsent(start.substring(0, at) + pair[1] + start.substring(at + 2), false);
                }
            }
            // してん / やってん: ている said as てん.
            if ((start.endsWith("てん") || start.endsWith("でん")) && start.length() > 2) {
                out.putIfAbsent(start.substring(0, start.length() - 1) + "る", false);
            }
        }
        out.remove(text);
        return out;
    }

    static final class Word {
        final String text, kind;
        List<Hit> entries;

        Word(String text, String kind, List<Hit> entries) {
            this.text = text;
            this.kind = kind;
            this.entries = entries;
        }
    }

    // A rare reading of a common kanji word must not win, e.g. 大人 read as うし.
    private static final Comparator<Entry> RANK = Comparator.<Entry>comparingInt(e -> e.grammar ? 0 : 1)
            .thenComparingDouble(e -> -(e.zipf + (e.common ? 2 : 0)))
            .thenComparingLong(e -> e.id);

    private static Words instance;
    private final SQLiteDatabase db;
    final Set<String> names = Collections.synchronizedSet(new HashSet<>());
    private final Map<String, List<Entry>> cache = Collections.synchronizedMap(new LinkedHashMap<String, List<Entry>>(512, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, List<Words.Entry>> eldest) {
            return size() > 4000;
        }
    });

    /** The dictionary ships inside the app and is unpacked once (a few seconds, the first time only). */
    static synchronized Words get(Context context) throws IOException {
        if (instance == null) instance = new Words(context.getApplicationContext());
        return instance;
    }

    private Words(Context context) throws IOException {
        File file = new File(context.getNoBackupFilesDir(), "jmdict.sqlite");
        File done = new File(context.getNoBackupFilesDir(), "jmdict.version");
        // Unpacked again after each app update, in case the dictionary changed.
        String version;
        try {
            version = String.valueOf(context.getPackageManager().getPackageInfo(context.getPackageName(), 0).lastUpdateTime);
        } catch (android.content.pm.PackageManager.NameNotFoundException e) {
            version = "0";
        }
        String unpacked = "";
        if (done.exists()) try (InputStream in = new java.io.FileInputStream(done)) {
            unpacked = PcLink.readAll(in);
        }
        if (!file.exists() || !version.equals(unpacked)) {
            File part = new File(file.getPath() + ".part");
            try (InputStream in = context.getAssets().open("jmdict.sqlite"); OutputStream out = new FileOutputStream(part)) {
                byte[] buffer = new byte[1 << 16];
                int got;
                while ((got = in.read(buffer)) > 0) out.write(buffer, 0, got);
            }
            if (!part.renameTo(file)) {
                file.delete();
                if (!part.renameTo(file)) throw new IOException("Couldn't unpack the dictionary.");
            }
            try (OutputStream out = new FileOutputStream(done)) {
                out.write(version.getBytes("UTF-8"));
            }
        }
        db = SQLiteDatabase.openDatabase(file.getPath(), null, SQLiteDatabase.OPEN_READONLY | SQLiteDatabase.NO_LOCALIZED_COLLATORS);
        names.addAll(Local.names(context));
    }

    private double frequency(String form) {
        try (Cursor c = db.rawQuery("SELECT zipf FROM frequency WHERE form = ?", new String[]{form})) {
            return c.moveToFirst() ? c.getDouble(0) : 0.0;
        }
    }

    private double howCommon(Entry entry) {
        double kana = frequency(entry.kana.get(0));
        if (entry.kanji.isEmpty()) return kana;
        double kanji = 0;
        for (String form : entry.kanji) kanji = Math.max(kanji, frequency(form));
        if (entry.has("misc", "uk")) return Math.max(kanji, kana);
        return kanji;
    }

    /** All dictionary entries with this exact spelling, most likely first. */
    List<Entry> exact(String form) {
        List<Entry> known = cache.get(form);
        if (known != null) return known;
        List<Entry> entries = new ArrayList<>();
        try (Cursor c = db.rawQuery("SELECT e.data, f.common FROM forms f JOIN entries e ON e.id = f.entry WHERE f.form = ?", new String[]{form})) {
            while (c.moveToNext()) {
                JSONObject data = new JSONObject(c.getString(0));
                Entry entry = new Entry();
                entry.id = data.getLong("id");
                JSONArray kanji = data.getJSONArray("kanji"), kana = data.getJSONArray("kana");
                for (int i = 0; i < kanji.length(); i++) entry.kanji.add(kanji.getString(i));
                for (int i = 0; i < kana.length(); i++) entry.kana.add(kana.getString(i));
                entry.senses = data.getJSONArray("senses");
                entry.common = c.getInt(1) != 0;
                double how = howCommon(entry);
                // Compounds like 晩御飯 are often missing from the frequency list, which counts 晩 and 御飯 apart.
                if (how == 0 && entry.common) how = COMMON_UNLISTED;
                entry.zipf = how + (entry.common ? 0.5 : 0);
                boolean grammar = false;
                if (GRAMMAR_WORDS.contains(form)) for (String type : GRAMMAR_TYPES) grammar |= entry.has("pos", type);
                entry.grammar = grammar;
                entries.add(entry);
            }
        } catch (JSONException e) {
            // a broken row is skipped
        }
        entries.sort(RANK);
        cache.put(form, entries);
        return entries;
    }

    /** Everything text could be, including conjugated forms. */
    List<Hit> lookup(String text) {
        return lookup(text, true);
    }

    /** With casual, slang spellings of it too. */
    List<Hit> lookup(String text, boolean casual) {
        List<Hit> found = new ArrayList<>();
        Set<Long> seen = new HashSet<>();
        java.util.function.BiConsumer<List<Entry>, String> add = (entries, surface) -> {
            for (Entry entry : entries) if (seen.add(entry.id)) found.add(new Hit(entry, surface));
        };
        if (casual) {
            for (java.util.Map.Entry<String, Boolean> form : casualForms(text).entrySet()) {
                for (Hit hit : lookup(form.getKey(), false)) {
                    if (seen.contains(hit.entry.id) || (form.getValue() && !hit.entry.hasType("adj-i"))) continue;
                    seen.add(hit.entry.id);
                    hit.casual = form.getKey();
                    found.add(hit);
                }
            }
        }
        add.accept(exact(text), text);
        if (PHRASE_BASE.containsKey(text)) add.accept(exact(PHRASE_BASE.get(text)), PHRASE_BASE.get(text));
        if (allKatakana(text, false)) {
            StringBuilder hiragana = new StringBuilder();
            for (char letter : text.toCharArray()) hiragana.append((char) (letter - 0x60));
            add.accept(exact(hiragana.toString()), hiragana.toString());
        }
        for (int size = Math.min(text.length(), 8); size > 0; size--) {
            String ending = text.substring(text.length() - size);
            List<String[]> forms = VERB_ENDINGS.get(ending);
            if (forms == null) continue;
            for (String[] form : forms) {
                String base = text.substring(0, text.length() - size) + form[0];
                if (form[1].equals("vs") && base.endsWith("する") && base.length() > 2) {
                    String noun = base.substring(0, base.length() - 2);
                    add.accept(withType(exact(noun), "vs"), noun + "する");
                    continue;
                }
                add.accept(withType(exact(base), form[1]), base);
            }
        }
        if (text.endsWith("ー") && text.length() > 1 && GRAMMAR_WORDS.contains(text.substring(0, text.length() - 1))) {
            add.accept(exact(text.substring(0, text.length() - 1)), text.substring(0, text.length() - 1));
        }
        for (String variant : longVowelVariants(text)) add.accept(exact(variant), variant);
        found.sort((a, b) -> RANK.compare(a.entry, b.entry));
        return found;
    }

    /**
     * Thor only (not in words.py): spellings matching a GLOB pattern (? = any one letter), most common first, as
     * {form, its readings joined by spaces, how common}. Used to find what a misread letter should have been.
     */
    List<String[]> matching(String pattern, int most) {
        List<String[]> out = new ArrayList<>();
        String sql = "SELECT f.form, e.data, f.common, IFNULL(q.zipf, 0) AS z FROM forms f JOIN entries e ON e.id = f.entry "
                + "LEFT JOIN frequency q ON q.form = f.form WHERE f.form GLOB ? ORDER BY f.common DESC, z DESC LIMIT " + most;
        try (Cursor c = db.rawQuery(sql, new String[]{pattern})) {
            while (c.moveToNext()) {
                JSONArray kana = new JSONObject(c.getString(1)).getJSONArray("kana");
                StringBuilder readings = new StringBuilder();
                for (int i = 0; i < kana.length(); i++) readings.append(i > 0 ? " " : "").append(kana.getString(i));
                out.add(new String[]{c.getString(0), readings.toString(), String.valueOf(c.getDouble(3) + (c.getInt(2) != 0 ? 1 : 0))});
            }
        } catch (JSONException e) {
            // a broken row is skipped
        }
        return out;
    }

    private static List<Entry> withType(List<Entry> entries, String kind) {
        List<Entry> result = new ArrayList<>();
        for (Entry entry : entries) if (entry.hasType(kind)) result.add(entry);
        return result;
    }

    private static boolean allKatakana(String text, boolean longMark) {
        if (text.isEmpty()) return false;
        for (char c : text.toCharArray()) if (!((c >= 'ァ' && c <= 'ヶ') || (longMark && c == 'ー'))) return false;
        return true;
    }

    private static boolean isHiragana(char c) {
        return c >= 'ぁ' && c <= 'ん';
    }

    /** そーだ can mean そうだ, and ねー can mean ね. */
    private static List<String> longVowelVariants(String text) {
        List<String> variants = new ArrayList<>();
        boolean hiragana = false;
        for (char c : text.toCharArray()) hiragana |= isHiragana(c);
        if (!text.contains("ー") || !hiragana) return variants;
        variants.add(text.replace("ー", ""));
        for (char vowel : "あいうえお".toCharArray()) variants.add(text.replace("ー", String.valueOf(vowel)));
        return variants;
    }

    private static final class Step {
        final double score;
        final Word word;
        final int previous;

        Step(double score, Word word, int previous) {
            this.score = score;
            this.word = word;
            this.previous = previous;
        }
    }

    private static final class Candidate {
        final double score;
        final Word word;

        Candidate(double score, Word word) {
            this.score = score;
            this.word = word;
        }
    }

    /**
     * Chooses the best way to cut one space-free piece of text into words. spaced: the text used spaces between
     * phrases, like the 2DS games; unspaced text has whole sentences as one chunk, where a word after a particle is
     * normal, so it isn't penalised there (words.py split()).
     */
    List<Word> split(String chunk, boolean spaced) {
        final int START = 0, AFTER_WORD = 1, AFTER_GRAMMAR = 2;
        int size = chunk.length() + 1;
        Step[][] best = new Step[size][3];
        best[0][START] = new Step(0, null, -1);
        for (int start = 0; start < chunk.length(); start++) {
            for (int state = 0; state < 3; state++) {
                if (best[start][state] == null) continue;
                double soFar = best[start][state].score;
                for (int end = start + 1; end <= Math.min(chunk.length(), start + MAX_WORD_LENGTH); end++) {
                    Candidate candidate = candidate(chunk.substring(start, end));
                    if (candidate == null) continue;
                    double score = candidate.score;
                    Word item = candidate.word;
                    // The game put spaces around this, so one word filling it is very likely.
                    if (start == 0 && end == chunk.length() && item.kind.equals("word") && !isWordPlusParticle(chunk)) {
                        score = Math.max(score, 0) + WHOLE_PHRASE_BONUS;
                    }
                    int next;
                    if (item.kind.equals("punctuation")) {
                        next = START;
                    } else if (GRAMMAR_WORDS.contains(item.text) || GRAMMAR_PHRASES.contains(item.text)) {
                        next = AFTER_GRAMMAR;
                        if (state == START) score -= GRAMMAR_FIRST_PENALTY;
                    } else {
                        next = AFTER_WORD;
                        if (state == AFTER_GRAMMAR && spaced) score -= WORD_AFTER_GRAMMAR_PENALTY;
                    }
                    if (best[end][next] == null || soFar + score > best[end][next].score) best[end][next] = new Step(soFar + score, item, state);
                }
            }
        }
        int position = chunk.length();
        int state = START;
        for (int s = 0; s < 3; s++) {
            double here = best[position][s] == null ? Double.NEGATIVE_INFINITY : best[position][s].score;
            double then = best[position][state] == null ? Double.NEGATIVE_INFINITY : best[position][state].score;
            if (here > then) state = s;
        }
        List<Word> words = new ArrayList<>();
        while (position > 0 && best[position][state] != null) {
            Step step = best[position][state];
            words.add(step.word);
            position -= step.word.text.length();
            state = step.previous;
        }
        Collections.reverse(words);
        return words;
    }

    /** きょうが is far more likely to be きょう + が than the rare word 恭賀. */
    private boolean isWordPlusParticle(String chunk) {
        if (chunk.length() < 3) return true;
        if (ONE_LETTER_WORDS.indexOf(chunk.charAt(chunk.length() - 1)) < 0) return false;
        List<Hit> entries = lookup(chunk.substring(0, chunk.length() - 1));
        return !entries.isEmpty() && entries.get(0).entry.zipf >= COMMON_ENOUGH;
    }

    private Candidate candidate(String text) {
        int n = text.length();
        if (n == 1 && PUNCTUATION.contains(text)) return new Candidate(0, new Word(text, "punctuation", new ArrayList<>()));
        if (names.contains(text) || (text.endsWith("ー") && names.contains(text.substring(0, n - 1)))) {
            return new Candidate(n * n * 8, new Word(text, "name", lookup(text)));
        }
        if (text.startsWith("ー")) return null;
        // No word starts with a small っ/ゃ/ゅ/ょ (やったー is never や + ったー). A lone one stays possible as a leftover.
        if (n > 1 && SMALL_KANA.indexOf(text.charAt(0)) >= 0) return null;
        if (text.matches("[0-9]+")) return new Candidate(n * n * 8, new Word(text, "number", new ArrayList<>()));
        List<Hit> entries = lookup(text);
        if (GRAMMAR_PHRASES.contains(text) && !entries.isEmpty()) return new Candidate(n * n * 6, new Word(text, "word", entries));
        if (entries.isEmpty()) {
            if (n == 1) return new Candidate(-6, new Word(text, "unknown", entries));
            // Sound words such as ぽわっと are often unlisted, but they should stay whole.
            boolean allHiragana = true;
            for (char c : text.toCharArray()) allHiragana &= isHiragana(c);
            if (n == 4 && text.endsWith("っと") && allHiragana) return new Candidate(12, new Word(text, "unknown", entries));
            // An unlisted katakana run is probably one new word, so keep it whole.
            if (n >= 3 && allKatakana(text, true)) return new Candidate(n * 3, new Word(text, "unknown", entries));
            return null;
        }
        Word item = new Word(text, "word", entries);
        if (n == 1) return new Candidate(ONE_LETTER_WORDS.contains(text) ? ONE_LETTER_SCORE : -3, item);
        // A word that only fits as casual speech counts for a little less, even when a plain word with the same
        // spelling is also listed (いてん: 居る as a contraction of いている beat the plain 移転 at full strength).
        double weight = Math.max(entries.get(0).entry.zipf - 2, 0.5);
        if (entries.get(0).casual != null) {
            weight *= CASUAL_PENALTY;
            for (Hit hit : entries) if (hit.casual == null) weight = Math.max(weight, Math.max(hit.entry.zipf - 2, 0.5));
        }
        double score = n * n * weight;
        // Katakana runs are normally one word, so don't chop them into smaller words.
        if (n >= 3 && allKatakana(text, true)) score *= 2;
        return new Candidate(score, item);
    }

    /** The words of a line read on the Thor, in order (the PC's analyse()). */
    List<Word> analyse(String text) {
        List<String> texts = new ArrayList<>();
        for (String line : text.split("\n")) texts.add(line.strip());
        if (texts.size() >= 2 && texts.get(1).startsWith("「") && !texts.get(0).startsWith("「")) texts.remove(0);  // the speaker's name
        List<Word> words = new ArrayList<>();
        // Spaced between phrases (the 2DS games) or not (subtitles, manga, books, most Thor games): see split().
        boolean spaced = false;
        for (String line : texts) spaced |= line.strip().split("[\\s\\u3000]+").length > 1;
        for (String line : texts) {
            for (String chunk : line.split("[\\s\\u3000]+")) if (!chunk.isEmpty()) words.addAll(split(chunk, spaced));
        }
        // コ straight after a number is the counter: 20コ means "20 of something".
        for (int i = 1; i < words.size(); i++) {
            Word word = words.get(i);
            if (words.get(i - 1).kind.equals("number") && (word.text.equals("コ") || word.text.equals("こ"))) {
                List<Hit> sorted = new ArrayList<>(word.entries);
                sorted.sort(Comparator.comparingInt(h -> h.entry.kanji.contains("個") ? 0 : 1));
                word.entries = sorted;
            }
        }
        return words;
    }
}

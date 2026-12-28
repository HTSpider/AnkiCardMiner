package app.ankicardminer.thor;

import android.content.Context;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/**
 * Fixes to misread text, learned from the ones made by hand. Each fix keeps the letters swapped (末 -> 未) and the same
 * swap with a letter either side (末来 -> 未来). Only the second kind is made by itself on new lines, so 週末 stays 週末:
 * once in the same book (or game), or twice anywhere. The first kind is only offered as a suggestion.
 */
final class Fixes {
    private static final int MAX_WRONG = 6, MAX_RIGHT = 8, MAX_KEPT = 2000;
    private static Fixes instance;
    private final File file;
    private final List<JSONObject> pairs = new ArrayList<>();  // {w, r, book, n, ctx, at}

    static synchronized Fixes get(Context context) {
        if (instance == null) instance = new Fixes(new File(context.getFilesDir(), "fixes.json"));
        return instance;
    }

    private Fixes(File file) {
        this.file = file;
        try {
            JSONArray list = new JSONObject(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8)).getJSONArray("pairs");
            for (int i = 0; i < list.length(); i++) pairs.add(list.getJSONObject(i));
        } catch (IOException | JSONException ignored) {
            // none yet
        }
    }

    private void save() {
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(new JSONObject().put("pairs", new JSONArray(pairs)).toString().getBytes(StandardCharsets.UTF_8));
        } catch (IOException | JSONException ignored) {
        }
    }

    /** The parts of before that were changed to make after: {start, end, replacement}, from a letter-by-letter match. */
    static List<Object[]> changes(String before, String after) {
        int n = before.length(), m = after.length();
        int[][] same = new int[n + 1][m + 1];
        for (int i = n - 1; i >= 0; i--) for (int j = m - 1; j >= 0; j--) {
            same[i][j] = before.charAt(i) == after.charAt(j) ? same[i + 1][j + 1] + 1 : Math.max(same[i + 1][j], same[i][j + 1]);
        }
        List<Object[]> found = new ArrayList<>();
        int i = 0, j = 0, startI = -1, startJ = -1;
        while (i < n || j < m) {
            if (i < n && j < m && before.charAt(i) == after.charAt(j)) {
                if (startI >= 0) { found.add(new Object[]{startI, i, after.substring(startJ, j)}); startI = -1; }
                i++; j++;
                continue;
            }
            if (startI < 0) { startI = i; startJ = j; }
            if (j < m && (i == n || same[i][j + 1] >= same[i + 1][j])) j++;
            else i++;
        }
        if (startI >= 0) found.add(new Object[]{startI, n, after.substring(startJ, m)});
        return found;
    }

    /** A line was fixed by hand: every swap in it is learned. */
    synchronized void learn(String before, String after, String book) {
        before = before.replace("\n", "");
        after = after.replace("\n", "");
        if (before.equals(after)) return;
        for (Object[] change : changes(before, after)) {
            int start = (int) change[0], end = (int) change[1];
            String wrong = before.substring(start, end), right = (String) change[2];
            if (wrong.isEmpty() || wrong.length() > MAX_WRONG || right.length() > MAX_RIGHT) continue;
            add(wrong, right, book, false);
            String left = start > 0 ? before.substring(start - 1, start) : "";
            String rightSide = end < before.length() ? before.substring(end, end + 1) : "";
            if (!left.isEmpty() || !rightSide.isEmpty()) add(left + wrong + rightSide, left + right + rightSide, book, true);
        }
        while (pairs.size() > MAX_KEPT) pairs.remove(0);
        save();
    }

    private void add(String wrong, String right, String book, boolean ctx) {
        for (JSONObject pair : pairs) {
            if (pair.optString("w").equals(wrong) && pair.optString("r").equals(right) && pair.optString("book").equals(book)) {
                try { pair.put("n", pair.optInt("n") + 1).put("at", System.currentTimeMillis()); } catch (JSONException ignored) { }
                return;
            }
        }
        try {
            pairs.add(new JSONObject().put("w", wrong).put("r", right).put("book", book).put("n", 1).put("ctx", ctx).put("at", System.currentTimeMillis()));
        } catch (JSONException ignored) {
        }
    }

    /** A fix made by itself was undone: it isn't made by itself again. */
    synchronized void forget(String wrong, String right) {
        pairs.removeIf(pair -> pair.optBoolean("ctx") && pair.optString("w").contains(wrong) && pair.optString("r").contains(right));
        save();
    }

    /** How sure: the number of times in this book, or anywhere (halved). */
    private double weight(String wrong, String right, String book, boolean ctx) {
        int here = 0, anywhere = 0;
        for (JSONObject pair : pairs) {
            if (pair.optBoolean("ctx") != ctx || !pair.optString("w").equals(wrong) || !pair.optString("r").equals(right)) continue;
            anywhere += pair.optInt("n");
            if (pair.optString("book").equals(book)) here += pair.optInt("n");
        }
        return Math.max(here, anywhere / 2.0);
    }

    /** New text with the fixes learned well enough made, and what was changed: {text, fixed: [{from, to}]}. */
    synchronized JSONObject apply(String text, String book) throws JSONException {
        JSONArray fixed = new JSONArray();
        List<JSONObject> sure = new ArrayList<>();
        for (JSONObject pair : pairs) if (pair.optBoolean("ctx") && weight(pair.optString("w"), pair.optString("r"), book, true) >= 1) sure.add(pair);
        sure.sort((a, b) -> b.optString("w").length() - a.optString("w").length());
        StringBuilder out = new StringBuilder(text);
        boolean[] touched = new boolean[text.length() + 64];
        for (JSONObject pair : sure) {
            String wrong = pair.optString("w"), right = pair.optString("r");
            int at = out.indexOf(wrong);
            while (at >= 0) {
                boolean free = true;
                for (int k = at; k < at + wrong.length() && k < touched.length; k++) free &= !touched[k];
                if (!free || right.length() != wrong.length()) {  // only same-length swaps, so places stay put
                    at = out.indexOf(wrong, at + 1);
                    continue;
                }
                out.replace(at, at + wrong.length(), right);
                for (int k = at; k < at + right.length() && k < touched.length; k++) touched[k] = true;
                fixed.put(new JSONObject().put("from", wrong).put("to", right).put("at", at));
                at = out.indexOf(wrong, at + right.length());
            }
        }
        return new JSONObject().put("text", out.toString()).put("fixed", fixed);
    }

    /** Swaps made before for exactly these letters, most made first. */
    synchronized JSONArray suggestions(String wrong, String book) {
        List<String> rights = new ArrayList<>();
        List<Double> weights = new ArrayList<>();
        for (JSONObject pair : pairs) {
            if (pair.optBoolean("ctx") || !pair.optString("w").equals(wrong)) continue;
            String right = pair.optString("r");
            if (rights.contains(right)) continue;
            rights.add(right);
            weights.add(weight(wrong, right, book, false));
        }
        List<Integer> order = new ArrayList<>();
        for (int i = 0; i < rights.size(); i++) order.add(i);
        order.sort((a, b) -> Double.compare(weights.get(b), weights.get(a)));
        JSONArray out = new JSONArray();
        for (int i : order) out.put(rights.get(i));
        return out;
    }

    /** The latest swaps, for Claude to know what this reader often gets wrong. */
    synchronized JSONArray recent(int most) {
        JSONArray out = new JSONArray();
        for (int i = pairs.size() - 1; i >= 0 && out.length() < most; i--) {
            JSONObject pair = pairs.get(i);
            if (!pair.optBoolean("ctx")) out.put(new JSONArray().put(pair.optString("w")).put(pair.optString("r")));
        }
        return out;
    }
}

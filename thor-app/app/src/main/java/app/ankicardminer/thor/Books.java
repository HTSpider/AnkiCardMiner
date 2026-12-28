package app.ankicardminer.thor;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.media.ExifInterface;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Random;

/**
 * Physical manga: photos of pages, kept in books. Line for line the same as the PC's miner/books.py, so the two can swap
 * changes: the newer record (by "updated") wins, the bubbles read on both are kept, and a delete is kept as "deleted".
 */
final class Books {
    static final int PHOTO_LONGEST = 2400;
    private static final int THUMB_LONGEST = 360;
    private static final int FIND_LONGEST = 700;
    static final int CARD_LONGEST = 800;
    /** How bubbles are found by themselves: raised when that changes, so pages find theirs again. 2: columns joined. */
    static final int SPOTS_VERSION = 2;

    private static Books instance;

    private final File folder;
    final File photos;
    private final File file;
    final JSONObject books;
    final JSONObject pages;
    /** Set by anything changed here; cleared once the PC has it. */
    volatile boolean changed;
    private final Random random = new Random();

    static synchronized Books get(Context context) {
        if (instance == null) instance = new Books(new File(context.getApplicationContext().getFilesDir(), "books"));
        return instance;
    }

    Books(File folder) {
        this.folder = folder;
        photos = new File(folder, "pages");
        photos.mkdirs();
        file = new File(folder, "books.json");
        JSONObject data;
        try {
            data = new JSONObject(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8));
        } catch (IOException | JSONException e) {
            data = new JSONObject();
        }
        JSONObject b = data.optJSONObject("books"), p = data.optJSONObject("pages");
        books = b == null ? new JSONObject() : b;
        pages = p == null ? new JSONObject() : p;
        changed = data.optBoolean("changed", false);
    }

    synchronized void save() {
        try {
            File temp = new File(folder, "books.tmp");
            try (FileOutputStream out = new FileOutputStream(temp)) {
                out.write(new JSONObject().put("books", books).put("pages", pages).put("changed", changed).toString().getBytes(StandardCharsets.UTF_8));
            }
            if (!temp.renameTo(file)) {
                file.delete();
                temp.renameTo(file);
            }
        } catch (IOException | JSONException ignored) {
        }
    }

    /** Counts changes made here, so a send that crossed with a change doesn't clear it. */
    volatile int edits;

    private void touched() {
        changed = true;
        edits++;
        save();
        if (listener != null) listener.run();
    }

    /** Told whenever something changes here (to send it to the PC). */
    volatile Runnable listener;

    static long now() {
        return System.currentTimeMillis();
    }

    String newId(String kind) {
        return kind + Long.toHexString(now()) + String.format(Locale.US, "%06x", random.nextInt(0xFFFFFF));
    }

    static String cleanTitle(String title) {
        String clean = String.join(" ", String.valueOf(title == null ? "" : title).trim().split("\\s+"));
        return clean.length() > 120 ? clean.substring(0, 120) : clean;
    }

    private static List<JSONObject> values(JSONObject map) {
        List<JSONObject> out = new ArrayList<>();
        for (Iterator<String> k = map.keys(); k.hasNext(); ) {
            JSONObject item = map.optJSONObject(k.next());
            if (item != null) out.add(item);
        }
        return out;
    }

    // ----- Books and pages -----

    synchronized JSONObject addBook(String title) throws JSONException {
        title = cleanTitle(title);
        if (title.isEmpty()) return null;
        for (JSONObject book : values(books)) {
            if (!book.optBoolean("deleted") && book.optString("title").equalsIgnoreCase(title)) return book;
        }
        JSONObject book = new JSONObject().put("id", newId("b")).put("title", title).put("updated", now());
        books.put(book.getString("id"), book);
        touched();
        return book;
    }

    synchronized JSONObject renameBook(String id, String title) throws JSONException {
        title = cleanTitle(title);
        JSONObject book = books.optJSONObject(id);
        if (book == null || book.optBoolean("deleted") || title.isEmpty()) return null;
        book.put("title", title).put("updated", now());
        book.remove("cover");  // a new name may be a different series: its cover is looked for again
        joinSameNames();
        touched();
        if (!book.optBoolean("deleted")) return book;
        for (JSONObject other : values(books)) if (!other.optBoolean("deleted") && other.optString("title").equalsIgnoreCase(title)) return other;
        return book;
    }

    synchronized boolean deleteBook(String id) throws JSONException {
        JSONObject book = books.optJSONObject(id);
        if (book == null) return false;
        book.put("deleted", true).put("updated", now());
        for (JSONObject page : values(pages)) {
            if (id.equals(page.optString("book")) && !page.optBoolean("deleted")) forgetPage(page);
        }
        touched();
        return true;
    }

    private void forgetPage(JSONObject page) throws JSONException {
        page.put("deleted", true).put("updated", now()).put("bubbles", new JSONArray());
        photoFile(page.getString("id")).delete();
        thumbFile(page.getString("id")).delete();
    }

    synchronized boolean deletePage(String id) throws JSONException {
        JSONObject page = pages.optJSONObject(id);
        if (page == null) return false;
        forgetPage(page);
        touched();
        return true;
    }

    synchronized JSONObject setPage(String id, String number, Boolean done) throws JSONException {
        JSONObject page = pages.optJSONObject(id);
        if (page == null || page.optBoolean("deleted")) return null;
        if (number != null) {
            String clean = number.trim();
            if (clean.length() > 8) clean = clean.substring(0, 8);
            page.put("number", clean.isEmpty() ? JSONObject.NULL : clean);
        }
        if (done != null) page.put("done", done.booleanValue());
        page.put("updated", now());
        touched();
        return page;
    }

    /** The book's cover art, found online ("" when there's none). */
    synchronized JSONObject setCover(String id, String url) throws JSONException {
        JSONObject book = books.optJSONObject(id);
        String clean = url == null ? "" : url.length() > 500 ? url.substring(0, 500) : url;
        if (book == null || book.optBoolean("deleted") || (book.has("cover") && clean.equals(book.optString("cover")))) return null;
        book.put("cover", clean).put("updated", now());
        touched();
        return book;
    }

    synchronized List<JSONObject> booksWithoutCover() {
        List<JSONObject> out = new ArrayList<>();
        for (JSONObject book : values(books)) if (!book.optBoolean("deleted") && !book.has("cover")) out.add(book);
        return out;
    }

    /** The speech bubbles found on a page by themselves: boxes as fractions of the photo. */
    synchronized JSONObject setSpots(String id, List<float[]> spots, float letter) throws JSONException {
        JSONObject page = pages.optJSONObject(id);
        if (page == null || page.optBoolean("deleted")) return null;
        JSONArray list = new JSONArray();
        for (float[] box : spots) {
            JSONArray where = new JSONArray();
            for (int i = 0; i < 4; i++) where.put(Math.round(box[i] * 10000) / 10000.0);
            list.put(where);
        }
        page.put("spots", list).put("spotsVersion", SPOTS_VERSION).put("updated", now());
        if (letter > 0) page.put("letter", Math.round(letter * 10000) / 10000.0);  // the text's letter size, as a share of the width
        touched();
        return page;
    }

    /** Turns a page's photo clockwise (a photo of a book lying flat often comes out sideways), with its bubbles. */
    synchronized JSONObject turnPage(String id, int degrees) throws JSONException, IOException {
        JSONObject page = pages.optJSONObject(id);
        if (page == null || page.optBoolean("deleted")) return null;
        turn(page, degrees, true);
        page.put("turn", ((page.optInt("turn") + degrees) % 360 + 360) % 360).put("updated", now());
        touched();
        return page;
    }

    /** Turns the photo file and the boxes kept here (not the turn number). Like the PC's Books._turn. */
    private void turn(JSONObject page, int degrees, boolean spots) throws JSONException, IOException {
        degrees = ((degrees % 360) + 360) % 360;
        if (degrees == 0) return;
        String id = page.getString("id");
        Bitmap photo = photo(id);
        if (photo != null) {
            Matrix m = new Matrix();
            m.postRotate(degrees);
            writeJpeg(Bitmap.createBitmap(photo, 0, 0, photo.getWidth(), photo.getHeight(), m, true), photoFile(id), 88);
        }
        thumbFile(id).delete();
        JSONArray bubbles = page.optJSONArray("bubbles");
        for (int i = 0; bubbles != null && i < bubbles.length(); i++) {
            JSONObject bubble = bubbles.getJSONObject(i);
            JSONArray box = bubble.optJSONArray("box");
            if (box != null) bubble.put("box", turnBox(box, degrees));
        }
        JSONArray found = page.optJSONArray("spots");
        if (spots && found != null) {
            JSONArray turned = new JSONArray();
            for (int i = 0; i < found.length(); i++) turned.put(turnBox(found.getJSONArray(i), degrees));
            page.put("spots", turned);
        }
    }

    /** A box (fractions of the photo) after the photo is turned clockwise. Like the PC's turn_box. */
    static JSONArray turnBox(JSONArray box, int degrees) throws JSONException {
        double l = box.getDouble(0), t = box.getDouble(1), r = box.getDouble(2), b = box.getDouble(3);
        double[] out = degrees == 90 ? new double[]{1 - b, l, 1 - t, r} : degrees == 180 ? new double[]{1 - r, 1 - b, 1 - l, 1 - t}
                : degrees == 270 ? new double[]{t, 1 - r, b, 1 - l} : new double[]{l, t, r, b};
        JSONArray turned = new JSONArray();
        for (double v : out) turned.put(Math.round(v * 10000) / 10000.0);
        return turned;
    }

    /** A photo of a page: turned upright, made smaller, kept as a new page of the book. Null if it isn't a picture. */
    JSONObject addPhoto(String bookId, byte[] data, long taken) throws JSONException, IOException {
        Bitmap image = upright(data, PHOTO_LONGEST);
        if (image == null) return null;
        synchronized (this) {
            JSONObject book = books.optJSONObject(bookId);
            if (book == null || book.optBoolean("deleted")) return null;
            JSONObject page = new JSONObject().put("id", newId("p")).put("book", bookId).put("number", orNull(nextNumber(bookId)))
                    .put("done", false).put("taken", taken > 0 ? taken : now()).put("updated", now()).put("bubbles", new JSONArray());
            writeJpeg(image, photoFile(page.getString("id")), 88);
            pages.put(page.getString("id"), page);
            touched();
            return page;
        }
    }

    private static Object orNull(Object value) {
        return value == null ? JSONObject.NULL : value;
    }

    /** One after the book's highest page number, so photos taken in order are numbered by themselves. */
    private String nextNumber(String bookId) {
        int most = -1;
        for (JSONObject page : values(pages)) {
            String number = page.isNull("number") ? "" : page.optString("number");
            if (bookId.equals(page.optString("book")) && !page.optBoolean("deleted") && number.matches("\\d{1,7}")) {
                most = Math.max(most, Integer.parseInt(number));
            }
        }
        return most < 0 ? null : String.valueOf(most + 1);
    }

    synchronized JSONObject addBubble(String pageId, float[] box, String text, String bubbleId) throws JSONException {
        JSONObject page = pages.optJSONObject(pageId);
        if (page == null || page.optBoolean("deleted")) return null;
        JSONArray bubbles = page.optJSONArray("bubbles");
        if (bubbles == null) page.put("bubbles", bubbles = new JSONArray());
        for (int i = 0; bubbleId != null && i < bubbles.length(); i++) {
            JSONObject old = bubbles.getJSONObject(i);
            if (bubbleId.equals(old.optString("id"))) {
                old.put("text", text);
                touched();
                return old;
            }
        }
        JSONArray where = new JSONArray();
        for (float v : box) where.put(Math.round(v * 10000) / 10000.0);
        JSONObject bubble = new JSONObject().put("id", bubbleId != null ? bubbleId : newId("u")).put("box", where).put("text", text).put("at", now());
        bubbles.put(bubble);
        touched();
        return bubble;
    }

    /** A bubble taken off the page (joined into another, or read wrongly). Kept marked, so the PC hears. Like the PC's delete_bubble. */
    synchronized boolean deleteBubble(String pageId, String bubbleId) throws JSONException {
        JSONObject page = page(pageId);
        JSONArray bubbles = page == null ? null : page.optJSONArray("bubbles");
        for (int i = 0; bubbles != null && i < bubbles.length(); i++) {
            JSONObject bubble = bubbles.getJSONObject(i);
            if (bubbleId.equals(bubble.optString("id")) && !bubble.optBoolean("deleted")) {
                bubble.put("deleted", true);
                page.put("updated", now());
                touched();
                return true;
            }
        }
        return false;
    }

    /** A page's bubbles that haven't been taken off. Like the PC's live_bubbles. */
    static JSONArray liveBubbles(JSONObject page) {
        JSONArray out = new JSONArray();
        JSONArray bubbles = page.optJSONArray("bubbles");
        for (int i = 0; bubbles != null && i < bubbles.length(); i++) {
            JSONObject bubble = bubbles.optJSONObject(i);
            if (bubble != null && !bubble.optBoolean("deleted")) out.put(bubble);
        }
        return out;
    }

    /** A bubble's text was fixed by hand. */
    synchronized void fixBubble(String pageId, String bubbleId, String text) throws JSONException {
        JSONObject page = page(pageId);
        JSONArray bubbles = page == null ? null : page.optJSONArray("bubbles");
        for (int i = 0; bubbles != null && i < bubbles.length(); i++) {
            if (bubbleId.equals(bubbles.getJSONObject(i).optString("id"))) {
                bubbles.getJSONObject(i).put("text", text);
                save();
                return;
            }
        }
    }

    File photoFile(String id) {
        return new File(photos, id + ".jpg");
    }

    File thumbFile(String id) {
        return new File(photos, id + "_t.jpg");
    }

    Bitmap photo(String id) {
        File f = photoFile(id);
        return f.exists() ? BitmapFactory.decodeFile(f.getPath()) : null;
    }

    /** The page's small picture, made once. Null if its photo hasn't arrived. */
    File thumb(String id) {
        File thumb = thumbFile(id);
        if (thumb.exists()) return thumb;
        File photo = photoFile(id);
        if (!photo.exists()) return null;
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = 4;
        Bitmap small = BitmapFactory.decodeFile(photo.getPath(), options);
        if (small == null) return null;
        try {
            writeJpeg(scaleDown(small, THUMB_LONGEST), thumb, 80);
        } catch (IOException e) {
            return null;
        }
        return thumb;
    }

    /** The books that aren't deleted, newest first, each with its pages in order. */
    synchronized JSONArray shelf() throws JSONException {
        List<JSONObject> list = new ArrayList<>();
        for (JSONObject book : values(books)) {
            if (book.optBoolean("deleted")) continue;
            List<JSONObject> mine = new ArrayList<>();
            int toMine = 0, read = 0;
            long latest = book.optLong("updated"), lastRead = 0, lastTaken = -1;
            Object lastPage = JSONObject.NULL, lastTakenPage = JSONObject.NULL;
            for (JSONObject page : values(pages)) {
                if (page.optBoolean("deleted") || !book.optString("id").equals(page.optString("book"))) continue;
                JSONArray bubbles = liveBubbles(page);
                JSONObject shown = new JSONObject().put("id", page.getString("id")).put("number", page.opt("number"))
                        .put("done", page.optBoolean("done")).put("taken", page.optLong("taken"))
                        .put("read", bubbles == null ? 0 : bubbles.length()).put("photo", photoFile(page.getString("id")).exists())
                        .put("turn", page.optInt("turn"));
                mine.add(shown);
                if (!page.optBoolean("done")) toMine++;
                latest = Math.max(latest, page.optLong("taken"));
                // Where you left off: the page of the bubble read last, else the page photographed last.
                for (int b = 0; bubbles != null && b < bubbles.length(); b++) {
                    read++;
                    long at = bubbles.getJSONObject(b).optLong("at");
                    if (at > lastRead) { lastRead = at; lastPage = page.opt("number"); }
                }
                if (page.optLong("taken") > lastTaken) { lastTaken = page.optLong("taken"); lastTakenPage = page.opt("number"); }
            }
            if (lastRead == 0) lastPage = lastTakenPage;
            mine.sort((a, b) -> {
                int byNumber = compareNumbers(a.isNull("number") ? "" : a.optString("number"), b.isNull("number") ? "" : b.optString("number"));
                return byNumber != 0 ? byNumber : Long.compare(a.optLong("taken"), b.optLong("taken"));
            });
            JSONObject shown = new JSONObject().put("id", book.getString("id")).put("title", book.optString("title"))
                    .put("pages", new JSONArray(mine)).put("toMine", toMine).put("done", mine.size() - toMine).put("read", read)
                    .put("lastPage", lastPage == null ? JSONObject.NULL : lastPage).put("cover", book.optString("cover", ""))
                    .put("latest", latest);
            list.add(shown);
        }
        list.sort((a, b) -> Long.compare(b.optLong("latest"), a.optLong("latest")));
        return new JSONArray(list);
    }

    /** Like the PC's page_order: numbers in order, then other labels, then pages with no number. */
    static int compareNumbers(String a, String b) {
        int ka = a.matches("\\d{1,9}") ? 0 : a.isEmpty() ? 2 : 1, kb = b.matches("\\d{1,9}") ? 0 : b.isEmpty() ? 2 : 1;
        if (ka != kb) return Integer.compare(ka, kb);
        if (ka == 0) return Long.compare(Long.parseLong(a), Long.parseLong(b));
        return a.compareTo(b);
    }

    synchronized int toMine() {
        int count = 0;
        for (JSONObject page : values(pages)) {
            JSONObject book = books.optJSONObject(page.optString("book"));
            if (!page.optBoolean("deleted") && !page.optBoolean("done") && book != null && !book.optBoolean("deleted")) count++;
        }
        return count;
    }

    synchronized JSONObject page(String id) {
        JSONObject page = pages.optJSONObject(id);
        return page == null || page.optBoolean("deleted") ? null : page;
    }

    synchronized String titleOf(String bookId) {
        JSONObject book = books.optJSONObject(bookId);
        return book == null ? "" : book.optString("title");
    }

    // ----- Swapping changes with the PC -----

    /** Takes the PC's records. Returns true if anything here changed. */
    synchronized boolean merge(JSONArray theirBooks, JSONArray theirPages) throws JSONException {
        boolean any = false;
        for (int i = 0; theirBooks != null && i < theirBooks.length(); i++) {
            JSONObject book = theirBooks.optJSONObject(i);
            if (book == null || book.optString("id").isEmpty()) continue;
            JSONObject mine = books.optJSONObject(book.getString("id"));
            if (mine == null || book.optLong("updated") > mine.optLong("updated")) {
                JSONObject kept = new JSONObject();
                for (String key : new String[]{"id", "title", "updated", "deleted", "cover"}) if (book.has(key)) kept.put(key, book.get(key));
                books.put(book.getString("id"), kept);
                any = true;
            }
        }
        for (int i = 0; theirPages != null && i < theirPages.length(); i++) {
            JSONObject page = theirPages.optJSONObject(i);
            if (page == null || page.optString("id").isEmpty()) continue;
            String id = page.getString("id");
            JSONObject mine = pages.optJSONObject(id);
            JSONArray bubbles = page.optJSONArray("bubbles");
            if (mine == null) {
                JSONObject kept = pageFields(page);
                kept.put("bubbles", page.optBoolean("deleted") || bubbles == null ? new JSONArray() : bubbles);
                pages.put(id, kept);
                any = true;
                continue;
            }
            if (page.optLong("updated") > mine.optLong("updated")) {
                // Turned over there: this photo and the bubbles known here turn the same way. Its spots come already
                // turned with the record.
                try {
                    turn(mine, page.optInt("turn") - mine.optInt("turn"), false);
                } catch (IOException ignored) {
                }
                boolean wasDeleted = mine.optBoolean("deleted");
                JSONObject fields = pageFields(page);
                for (Iterator<String> k = fields.keys(); k.hasNext(); ) {
                    String key = k.next();
                    mine.put(key, fields.get(key));
                }
                if (page.optBoolean("deleted") && !wasDeleted) {
                    forgetPage(mine);
                    mine.put("updated", page.optLong("updated"));
                }
                any = true;
            }
            if (!mine.optBoolean("deleted") && bubbles != null) {
                JSONArray own = mine.optJSONArray("bubbles");
                if (own == null) mine.put("bubbles", own = new JSONArray());
                List<String> known = new ArrayList<>();
                for (int b = 0; b < own.length(); b++) known.add(own.getJSONObject(b).optString("id"));
                for (int b = 0; b < bubbles.length(); b++) {
                    JSONObject bubble = bubbles.optJSONObject(b);
                    if (bubble == null || bubble.optString("id").isEmpty()) continue;
                    int at = known.indexOf(bubble.optString("id"));
                    if (at < 0) {
                        own.put(bubble);
                        any = true;
                    } else if (bubble.optBoolean("deleted") && !own.getJSONObject(at).optBoolean("deleted")) {  // taken off on the PC
                        own.getJSONObject(at).put("deleted", true);
                        any = true;
                    }
                }
            }
        }
        any |= joinSameNames();
        if (any) save();
        return any;
    }

    /**
     * A book made on both sides under the same name before they met is one book: the one with the smaller id stays, and
     * gets the other's pages. The PC does the same, so both end up alike.
     */
    private boolean joinSameNames() throws JSONException {
        boolean any = false;
        java.util.Map<String, String> keep = new java.util.HashMap<>();
        List<String> ids = new ArrayList<>();
        for (Iterator<String> k = books.keys(); k.hasNext(); ) ids.add(k.next());
        java.util.Collections.sort(ids);
        for (String id : ids) {
            JSONObject book = books.getJSONObject(id);
            if (book.optBoolean("deleted")) continue;
            String name = book.optString("title").toLowerCase(Locale.ROOT);
            if (!keep.containsKey(name)) {
                keep.put(name, id);
                continue;
            }
            book.put("deleted", true).put("updated", now());
            for (JSONObject page : values(pages)) {
                if (id.equals(page.optString("book")) && !page.optBoolean("deleted")) page.put("book", keep.get(name)).put("updated", now());
            }
            any = true;
        }
        return any;
    }

    private static JSONObject pageFields(JSONObject page) throws JSONException {
        JSONObject kept = new JSONObject();
        for (String key : new String[]{"id", "book", "number", "done", "taken", "updated", "deleted", "spots", "turn"}) if (page.has(key)) kept.put(key, page.get(key));
        return kept;
    }

    synchronized JSONArray bookRecords() {
        return new JSONArray(values(books));
    }

    synchronized JSONArray pageRecords() {
        return new JSONArray(values(pages));
    }

    synchronized List<String> missingPhotos() {
        List<String> out = new ArrayList<>();
        for (JSONObject page : values(pages)) {
            String id = page.optString("id");
            if (!page.optBoolean("deleted") && !photoFile(id).exists()) out.add(id);
        }
        return out;
    }

    /** A page's photo sent by the PC. */
    boolean takePhoto(String id, byte[] data) throws IOException {
        synchronized (this) {
            if (page(id) == null) return false;
        }
        Bitmap image = upright(data, PHOTO_LONGEST);
        if (image == null) return false;
        writeJpeg(image, photoFile(id), 88);
        thumbFile(id).delete();
        return true;
    }

    // ----- Pictures -----

    /** Decodes a photo, turned the way the camera was held, no bigger than `longest`. */
    static Bitmap upright(byte[] data, int longest) throws IOException {
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(data, 0, data.length, bounds);
        if (bounds.outWidth <= 0) return null;
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = 1;
        while (Math.max(bounds.outWidth, bounds.outHeight) / (options.inSampleSize * 2) >= longest) options.inSampleSize *= 2;
        Bitmap image = BitmapFactory.decodeByteArray(data, 0, data.length, options);
        if (image == null) return null;
        int degrees = 0;
        try {
            int turn = new ExifInterface(new ByteArrayInputStream(data)).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL);
            degrees = turn == ExifInterface.ORIENTATION_ROTATE_90 ? 90 : turn == ExifInterface.ORIENTATION_ROTATE_180 ? 180
                    : turn == ExifInterface.ORIENTATION_ROTATE_270 ? 270 : 0;
        } catch (IOException ignored) {
        }
        image = scaleDown(image, longest);
        if (degrees != 0) {
            Matrix turn = new Matrix();
            turn.postRotate(degrees);
            image = Bitmap.createBitmap(image, 0, 0, image.getWidth(), image.getHeight(), turn, true);
        }
        return image;
    }

    static Bitmap scaleDown(Bitmap image, int longest) {
        int most = Math.max(image.getWidth(), image.getHeight());
        if (most <= longest) return image;
        float by = longest / (float) most;
        return Bitmap.createScaledBitmap(image, Math.max(1, Math.round(image.getWidth() * by)), Math.max(1, Math.round(image.getHeight() * by)), true);
    }

    static void writeJpeg(Bitmap image, File out, int quality) throws IOException {
        File temp = new File(out.getPath() + ".tmp");
        try (FileOutputStream stream = new FileOutputStream(temp)) {
            image.compress(Bitmap.CompressFormat.JPEG, quality, stream);
        }
        if (!temp.renameTo(out)) {
            out.delete();
            if (!temp.renameTo(out)) throw new IOException("Couldn't keep the photo.");
        }
    }

    static Bitmap crop(Bitmap image, float[] box, float pad) {
        float pw = (box[2] - box[0]) * pad, ph = (box[3] - box[1]) * pad;
        int l = Math.round(Math.max(0, box[0] - pw) * image.getWidth()), t = Math.round(Math.max(0, box[1] - ph) * image.getHeight());
        int r = Math.round(Math.min(1, box[2] + pw) * image.getWidth()), b = Math.round(Math.min(1, box[3] + ph) * image.getHeight());
        return Bitmap.createBitmap(image, l, t, Math.max(1, r - l), Math.max(1, b - t));
    }

    /** The bubble with some of the panel around it, for the card (PNG). */
    static byte[] cardPicture(Bitmap image, float[] box) {
        float grow = Math.max(box[2] - box[0], box[3] - box[1]) * 0.6f;
        float[] area = {Math.max(0, box[0] - grow), Math.max(0, box[1] - grow), Math.min(1, box[2] + grow), Math.min(1, box[3] + grow)};
        Bitmap picture = scaleDown(crop(image, area, 0), CARD_LONGEST);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        picture.compress(Bitmap.CompressFormat.PNG, 100, out);
        return out.toByteArray();
    }

    // ----- Finding a speech bubble (the PC's find_bubble) -----

    /** The box (fractions of the picture) around the speech bubble at x, y (fractions). Null if nothing is there. */
    static float[] findBubble(Bitmap image, float x, float y) {
        Bitmap small = scaleDown(image, FIND_LONGEST);
        int w = small.getWidth(), h = small.getHeight();
        int[] pixels = new int[w * h];
        small.getPixels(pixels, 0, w, 0, 0, w, h);
        float[] gray = new float[w * h];
        for (int i = 0; i < pixels.length; i++) {
            int c = pixels[i];
            gray[i] = 0.299f * ((c >> 16) & 0xFF) + 0.587f * ((c >> 8) & 0xFF) + 0.114f * (c & 0xFF);
        }
        int px = Math.min(w - 1, Math.max(0, (int) (x * w))), py = Math.min(h - 1, Math.max(0, (int) (y * h)));
        // Paper in photos is lit unevenly, so "white" is judged against the paper near the tap.
        int r = Math.max(20, (int) (0.12 * Math.max(w, h)));
        int x0 = Math.max(0, px - r), x1 = Math.min(w, px + r), y0 = Math.max(0, py - r), y1 = Math.min(h, py + r);
        int[] histogram = new int[256];
        int count = 0;
        for (int yy = y0; yy < y1; yy++) for (int xx = x0; xx < x1; xx++) {
            histogram[Math.min(255, (int) gray[yy * w + xx])]++;
            count++;
        }
        int target = (int) (count * 0.92), seen = 0, level = 255;
        for (int v = 0; v < 256; v++) {
            seen += histogram[v];
            if (seen > target) {
                level = v;
                break;
            }
        }
        float paper = level;
        boolean[] light = new boolean[w * h], dark = new boolean[w * h];
        for (int i = 0; i < gray.length; i++) {
            light[i] = gray[i] > paper * 0.72f;
            dark[i] = gray[i] < paper * 0.55f;
        }
        boolean anyDark = false;
        for (int yy = y0; yy < y1 && !anyDark; yy++) for (int xx = x0; xx < x1; xx++) if (dark[yy * w + xx]) {
            anyDark = true;
            break;
        }
        if (!anyDark) return null;
        int[] box = fillBox(light, dark, px, py, w, h);
        if (box == null) box = textBox(dark, px, py, w, h);
        if (box == null) return null;
        float pad = 0.012f * Math.max(w, h);
        return new float[]{Math.max(0f, (box[0] - pad) / w), Math.max(0f, (box[1] - pad) / h), Math.min(1f, (box[2] + pad) / w), Math.min(1f, (box[3] + pad) / h)};
    }

    /** Spreads from the seed through allowed pixels (4 neighbours). Null if it passes `most` pixels. */
    private static boolean[] grow(boolean[] allowed, int seed, int w, int h, int most) {
        boolean[] region = new boolean[w * h];
        int[] queue = new int[w * h];
        int head = 0, tail = 0, count = 0;
        region[seed] = true;
        queue[tail++] = seed;
        while (head < tail) {
            int at = queue[head++];
            if (++count > most) return null;
            int ax = at % w, ay = at / w;
            int[] next = {ax > 0 ? at - 1 : -1, ax < w - 1 ? at + 1 : -1, ay > 0 ? at - w : -1, ay < h - 1 ? at + w : -1};
            for (int n : next) {
                if (n >= 0 && allowed[n] && !region[n]) {
                    region[n] = true;
                    queue[tail++] = n;
                }
            }
        }
        return region;
    }

    private static int[] boxOf(boolean[] mask, boolean[] also, int w, int h) {
        int l = w, t = h, r = -1, b = -1;
        for (int i = 0; i < mask.length; i++) {
            if (!mask[i] || (also != null && !also[i])) continue;
            int xx = i % w, yy = i / w;
            l = Math.min(l, xx);
            r = Math.max(r, xx);
            t = Math.min(t, yy);
            b = Math.max(b, yy);
        }
        return r < 0 ? null : new int[]{l, t, r + 1, b + 1};
    }

    private static boolean bubbleSized(int[] box, int w, int h) {
        int bw = box[2] - box[0], bh = box[3] - box[1];
        return bw <= 0.5 * w && bh <= 0.5 * h && (long) bw * bh <= 0.15 * w * h;
    }

    private static int[] fillBox(boolean[] light, boolean[] dark, int px, int py, int w, int h) {
        int seed = -1;
        for (int radius = 0; radius < 14 && seed < 0; radius++) {
            for (int yy = Math.max(0, py - radius); yy < Math.min(h, py + radius + 1) && seed < 0; yy++) {
                for (int xx = Math.max(0, px - radius); xx < Math.min(w, px + radius + 1); xx++) {
                    if (light[yy * w + xx]) {
                        seed = yy * w + xx;
                        break;
                    }
                }
            }
        }
        if (seed < 0) return null;
        boolean[] filled = grow(light, seed, w, h, (int) (0.3 * w * h));
        if (filled == null) return null;
        int[] box = boxOf(filled, null, w, h);
        if (box == null || box[2] - box[0] < 0.03 * w || box[3] - box[1] < 0.03 * h) return null;  // inside a letter's loop
        if (!bubbleSized(box, w, h)) return null;  // the inside of a whole panel
        int inside = 0, white = 0, area = (box[2] - box[0]) * (box[3] - box[1]);
        for (int yy = box[1]; yy < box[3]; yy++) for (int xx = box[0]; xx < box[2]; xx++) {
            int i = yy * w + xx;
            if (filled[i]) white++;
            else if (dark[i]) inside++;
        }
        if (inside < 0.002 * area || inside < 12) return null;  // a white gap between panels, with no letters in it
        if (white < 0.3 * area) return null;
        return box;
    }

    /** The letters near the tap, joined into a block (letters closer than about a letter's width belong together). */
    private static int[] textBox(boolean[] dark, int px, int py, int w, int h) {
        int size = Math.max(2, (int) (0.012 * Math.max(w, h)));
        boolean[] joined = dilate(dark, w, h, size);
        int r = Math.max(10, (int) (0.04 * Math.max(w, h)));
        int seed = -1;
        long best = Long.MAX_VALUE;
        for (int yy = Math.max(0, py - r); yy < Math.min(h, py + r + 1); yy++) {
            for (int xx = Math.max(0, px - r); xx < Math.min(w, px + r + 1); xx++) {
                if (!joined[yy * w + xx]) continue;
                long d = (long) (xx - px) * (xx - px) + (long) (yy - py) * (yy - py);
                if (d < best) {
                    best = d;
                    seed = yy * w + xx;
                }
            }
        }
        if (seed < 0) return null;
        boolean[] block = grow(joined, seed, w, h, (int) (0.2 * w * h));
        if (block == null) return null;
        int[] box = boxOf(block, dark, w, h);
        if (box == null) box = boxOf(block, null, w, h);
        if (box == null || !bubbleSized(box, w, h)) return null;
        int ink = 0;
        for (int yy = box[1]; yy < box[3]; yy++) for (int xx = box[0]; xx < box[2]; xx++) if (dark[yy * w + xx]) ink++;
        if (ink < 0.04 * (box[2] - box[0]) * (box[3] - box[1])) return null;  // a panel's border, not letters
        return box;
    }

    /** Thickens dark pixels by `size` each way, using running sums. */
    private static boolean[] dilate(boolean[] mask, int w, int h, int size) {
        int[] sums = new int[(w + 1) * (h + 1)];
        for (int yy = 0; yy < h; yy++) {
            int row = 0;
            for (int xx = 0; xx < w; xx++) {
                row += mask[yy * w + xx] ? 1 : 0;
                sums[(yy + 1) * (w + 1) + xx + 1] = sums[yy * (w + 1) + xx + 1] + row;
            }
        }
        boolean[] out = new boolean[w * h];
        for (int yy = 0; yy < h; yy++) {
            int t = Math.max(0, yy - size), b = Math.min(h, yy + size + 1);
            for (int xx = 0; xx < w; xx++) {
                int l = Math.max(0, xx - size), r = Math.min(w, xx + size + 1);
                int total = sums[b * (w + 1) + r] - sums[t * (w + 1) + r] - sums[b * (w + 1) + l] + sums[t * (w + 1) + l];
                out[yy * w + xx] = total > 0;
            }
        }
        return out;
    }
}

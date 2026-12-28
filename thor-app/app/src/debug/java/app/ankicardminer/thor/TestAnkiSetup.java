package app.ankicardminer.thor;

import android.content.BroadcastReceiver;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.util.Log;

/**
 * Test builds only: makes a note type like the user's ("Japaneese", same fields) in the emulator's AnkiDroid, which a
 * real Thor gets from AnkiWeb. adb shell am broadcast -n app.ankicardminer.thor/.TestAnkiSetup
 */
public final class TestAnkiSetup extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        PendingResult pending = goAsync();
        new Thread(() -> {
            try {
                String what = intent.getStringExtra("do");
                if ("dump".equals(what)) {
                    dump(context);
                    return;
                }
                if ("page".equals(what)) {  // a photo of a book page, as if the camera took it: --es file /data/local/tmp/page.jpg --es book Name
                    Books books = Books.get(context);
                    org.json.JSONObject book = books.addBook(intent.getStringExtra("book"));
                    org.json.JSONObject page = books.addPhoto(book.getString("id"),
                            java.nio.file.Files.readAllBytes(new java.io.File(intent.getStringExtra("file")).toPath()), System.currentTimeMillis());
                    Log.i("ThorTest", "page: " + page);
                    return;
                }
                if ("bubble".equals(what)) {  // finds the bubble at --ef x --ef y on the newest page and reads it with ML Kit only
                    Books books = Books.get(context);
                    String newest = null;
                    long when = 0;
                    for (java.util.Iterator<String> k = books.pages.keys(); k.hasNext(); ) {
                        org.json.JSONObject p = books.pages.getJSONObject(k.next());
                        if (!p.optBoolean("deleted") && p.optLong("taken") >= when) { when = p.optLong("taken"); newest = p.getString("id"); }
                    }
                    android.graphics.Bitmap photo = books.photo(newest);
                    long started = System.currentTimeMillis();
                    float[] box = Books.findBubble(photo, intent.getFloatExtra("x", 0), intent.getFloatExtra("y", 0));
                    long found = System.currentTimeMillis() - started;
                    String text = box == null ? "" : new Local(context).readHere(Books.crop(photo, box, 0.04f));
                    Log.i("ThorTest", "bubble: " + java.util.Arrays.toString(box) + " in " + found + "ms text=" + text);
                    return;
                }
                if ("m4a".equals(what)) {
                    encode(context);
                    return;
                }
                Log.i("ThorTest", "anki setup: " + make(context));
            } catch (Exception e) {
                Log.e("ThorTest", "anki setup failed", e);
            } finally {
                pending.finish();
            }
        }).start();
    }

    /** Logs every note: its fields and tags, as AnkiDroid holds them. */
    private static void dump(Context context) {
        try (Cursor c = context.getContentResolver().query(Uri.parse("content://com.ichi2.anki.flashcards/notes"),
                new String[]{"_id", "flds", "tags"}, "", null, null)) {
            while (c != null && c.moveToNext()) {
                Log.i("ThorTest", "note " + c.getLong(0) + " tags=[" + c.getString(2) + "]");
                for (String field : c.getString(1).split("\u001f", -1)) Log.i("ThorTest", "  | " + field);
            }
        }
    }

    /** Encodes two seconds of a tone, as a saved line's sound would be. */
    private static void encode(Context context) {
        int rate = SoundKeeper.RATE;
        java.nio.ByteBuffer wav = java.nio.ByteBuffer.allocate(44 + rate * 4).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        wav.position(44);
        for (int i = 0; i < rate * 2; i++) wav.putShort((short) (8000 * Math.sin(2 * Math.PI * 440 * i / rate)));
        byte[] m4a = new Local(context).m4a(wav.array());
        Log.i("ThorTest", "m4a: " + (m4a == null ? "null" : m4a.length + " bytes from " + wav.capacity()
                + " head=" + new String(m4a, 4, 8, java.nio.charset.StandardCharsets.US_ASCII)));
    }

    private static String make(Context context) {
        ContentResolver resolver = context.getContentResolver();
        Uri models = Uri.parse("content://com.ichi2.anki.flashcards/models");
        try (Cursor c = resolver.query(models, new String[]{"_id", "name"}, null, null, null)) {
            while (c != null && c.moveToNext()) if ("Japaneese".equals(c.getString(1))) return "already there";
        }
        ContentValues values = new ContentValues();
        values.put("name", "Japaneese");
        values.put("field_names", String.join("\u001f", "Vocab (Front)", "Meaning (Back)", "Reading", "Source Sentence", "Translation", "Image", "Audio"));
        values.put("num_cards", 1);
        values.put("css", ".card { font-size: 24px; text-align: center; }");
        values.put("sort_field_index", 0);
        values.put("type", 0);
        Uri made = resolver.insert(models, values);
        ContentValues template = new ContentValues();
        template.put("name", "Card 1");
        template.put("question_format", "<div style='font-size:48px'>{{Vocab (Front)}}</div>{{Image}}");
        template.put("answer_format", "{{FrontSide}}<hr id=answer>{{Reading}}<br>{{Meaning (Back)}}<br>{{Source Sentence}}<br>{{Translation}}<br>{{Audio}}");
        resolver.update(Uri.withAppendedPath(made, "templates/0"), template, null, null);
        return "made " + made;
    }
}

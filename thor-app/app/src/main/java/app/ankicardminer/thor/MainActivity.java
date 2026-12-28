package app.ankicardminer.thor;

import android.Manifest;
import android.app.Activity;
import android.app.ActivityOptions;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.hardware.display.DisplayManager;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Bundle;
import android.view.Display;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The bottom screen: the line on the top screen, its words, and Anki. On a phone: book pages, their bubbles and Anki. */
public final class MainActivity extends Activity {
    private static final int ASK_RECORDING = 1;
    private static final int ASK_PERMISSIONS = 2;
    private static final int ASK_ANKI = 3;
    private static final int ASK_CAMERA = 4;
    private static final int ASK_GALLERY = 5;
    private static final String BOOK_HOST = "book.local";  // the page asks for page photos here; they come from files/books

    private boolean phone;
    private String photoBook;  // the book the camera or gallery is adding to

    private WebView page;
    private final ExecutorService work = Executors.newCachedThreadPool();
    // Photos are added one after another here, so "done" is only told after every photo of a burst is in.
    private final ExecutorService photoWork = Executors.newSingleThreadExecutor();
    private final org.json.JSONArray burst = new org.json.JSONArray();  // pages added since the camera opened
    private volatile boolean coversBusy = false;
    private Local local;
    private volatile Reader.Line shown;
    private boolean asked;
    private boolean asking;  // Android is showing a permission question, which needs this screen in front
    /** This screen while it's on the bottom screen (for the Quick Settings button); null while hidden. */
    static volatile MainActivity onScreen;
    /** This screen while the app is open at all, shown or hidden. */
    static volatile MainActivity running;
    /** On the Thor: the panel that floats over a screen. Null on a phone, or if "Display over other apps" isn't allowed. */
    private Overlay overlay;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        page = new WebView(this);
        WebSettings settings = page.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setTextZoom(100);
        phone = LaunchActivity.isPhone(this);
        page.setBackgroundColor(phone ? 0xFF141210 : 0xFF0D0F14);  // the page's own background, so opening never flashes
        if (phone) getWindow().setStatusBarColor(0xFF141210);
        LaunchActivity.pickIcon(this);  // also when opened another way (an update, a Quick Settings tile)
        setTaskDescription(new android.app.ActivityManager.TaskDescription(LaunchActivity.name(this)));  // recent apps
        page.setWebChromeClient(new WebChromeClient());  // lets the page ask (a book's name, are you sure)
        page.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return BOOK_HOST.equals(request.getUrl().getHost()) ? bookFile(request.getUrl()) : null;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (overlay == null) return;
                // The panel has its own Hide button; and it only takes key presses while a text box is being typed in.
                view.evaluateJavascript("(function(){var s=document.createElement('style');s.textContent='#hideBtn{display:none!important}';"
                        + "document.head.appendChild(s);var t=function(e){return e&&e.matches&&e.matches('input:not([type=checkbox]),textarea')};"
                        + "document.addEventListener('focusin',function(e){if(t(e.target))Thor.typing(true)});"
                        + "document.addEventListener('focusout',function(){setTimeout(function(){if(!t(document.activeElement))Thor.typing(false)},100)});})()", null);
            }
        });
        page.addJavascriptInterface(new Bridge(), "Thor");
        page.loadUrl("file:///android_asset/www/index.html");
        running = this;
        if (!phone && Overlay.allowed(this)) {
            overlay = new Overlay(this, page);
            android.view.View blank = new android.view.View(this);
            blank.setBackgroundColor(0xFF0D0F14);
            setContentView(blank);
            overlay.show();
            onScreen = this;
        } else {
            setContentView(page);
        }
        CaptureService.lineListener = line -> {
            shown = line;
            send("onLine", lineJson(line));
        };
        // Test builds only: lets the PC look inside the page while testing in the emulator.
        WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        PcLink.get(this).onBooks = () -> send("booksChanged", "null");
        local = new Local(this);
        InkReader.prepare();  // the handwriting model downloads in the background, ready for drawing a kanji
        work.execute(() -> {  // unpack the dictionary and read your decks before the first line
            try {
                Words.get(this);
            } catch (java.io.IOException ignored) {
            }
            Anki.get(this).refresh();
        });
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (overlay == null) onScreen = this;
        ToggleTile.refresh(this);
        Updater.offer(this); // a newer version downloaded (PC or GitHub): Android's installer opens (once per version)
        Updater.checkOnline(this); // a newer release on GitHub, for when the PC isn't around
    }

    @Override
    protected void onStop() {
        if (overlay == null && onScreen == this) onScreen = null;
        ToggleTile.refresh(this);
        super.onStop();
    }

    /** Back goes back a step in book pages; past that, the Thor hides the app (reading carries on) and a phone leaves it. */
    @Override
    public void onBackPressed() {
        page.evaluateJavascript("window.goBack ? window.goBack() : false", handled -> {
            if ("true".equals(handled)) return;
            if (phone) moveTaskToBack(true);
            else hide();
        });
    }

    /** A page photo or its small picture, for the page. */
    private WebResourceResponse bookFile(android.net.Uri uri) {
        java.util.List<String> parts = uri.getPathSegments();
        if (parts.size() != 2 || !parts.get(1).matches("[0-9a-zA-Z]+")) return new WebResourceResponse("text/plain", "utf-8", 404, "Not found", null, null);
        Books books = Books.get(this);
        File file = "thumb".equals(parts.get(0)) ? books.thumb(parts.get(1)) : "photo".equals(parts.get(0)) ? books.photoFile(parts.get(1)) : null;
        try {
            if (file == null || !file.exists()) throw new IOException("none");
            WebResourceResponse response = new WebResourceResponse("image/jpeg", null, new FileInputStream(file));
            response.setResponseHeaders(java.util.Collections.singletonMap("Access-Control-Allow-Origin", "*"));
            return response;
        } catch (IOException e) {
            return new WebResourceResponse("text/plain", "utf-8", 404, "Not found", null, null);
        }
    }

    /** Out of the way of the game: the bottom screen goes back to what was there. Reading carries on. */
    void hide() {
        if (overlay == null) {
            moveTaskToBack(true);
            return;
        }
        overlay.hide();
        if (onScreen == this) onScreen = null;
        ToggleTile.refresh(this);
    }

    /** Shows the floating panel again, without bringing this screen forward (the game stays where it is). */
    void showPanel() {
        if (overlay == null) return;
        overlay.show();
        onScreen = this;
        ToggleTile.refresh(this);
    }

    boolean floats() {
        return overlay != null;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (overlay != null) showPanel();
    }

    /** Asks once to put the Card Miner and Save line buttons in Quick Settings (Android asks Add / Don't add for each). */
    private void offerTile() {
        if (Build.VERSION.SDK_INT < 33 || getSharedPreferences("settings", MODE_PRIVATE).getBoolean("tilesOffered", false)) return;
        getSharedPreferences("settings", MODE_PRIVATE).edit().putBoolean("tilesOffered", true).apply();
        offer(ToggleTile.class, "Card Miner", R.drawable.tile, () -> offer(SaveTile.class, "Save line", R.drawable.save, null));
    }

    private void offer(Class<?> tile, String label, int icon, Runnable then) {
        try {
            getSystemService(android.app.StatusBarManager.class).requestAddTileService(
                    new android.content.ComponentName(this, tile), label,
                    android.graphics.drawable.Icon.createWithResource(this, icon), getMainExecutor(), result -> {
                        if (then != null) then.run();
                    });
        } catch (RuntimeException ignored) {
            if (then != null) then.run();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (page != null && !phone && CaptureService.instance == null && !asked) startReading();
        // However this screen was brought forward (the icon, Quick Settings, a launcher switching to it), on the Thor
        // it's only a blank stand-in: show the panel and step out of the way, unless Android is asking for a permission.
        if (overlay != null) {
            showPanel();
            if (!asking) stepBack();
        }
        if (phone && !asked) askForAnki();
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && overlay != null && !asking) stepBack();  // a launcher brought the blank stand-in back to the front
    }

    private void stepBack() {
        page.postDelayed(() -> {
            if (!isFinishing() && !asking) moveTaskToBack(true);
        }, 150);
    }

    private void startReading() {
        asked = true;
        asking = overlay != null;
        boolean needSound = checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED;
        boolean needNotes = Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED;
        boolean needAnki = Anki.installed(this) && !Anki.allowed(this);
        if (needSound || needNotes || needAnki) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS, Anki.PERMISSION}, ASK_PERMISSIONS);
            return;
        }
        askToRecord();
    }

    /** A phone only needs AnkiDroid (no screen to record). */
    private void askForAnki() {
        asked = true;
        if (Anki.installed(this) && !Anki.allowed(this)) requestPermissions(new String[]{Anki.PERMISSION}, ASK_ANKI);
    }

    private void askToRecord() {
        MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
        startActivityForResult(manager.createScreenCaptureIntent(), ASK_RECORDING);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (Anki.allowed(this)) work.execute(() -> Anki.get(this).refresh());
        if (code == ASK_PERMISSIONS) askToRecord();  // without sound the line still reads; it just has no voice
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code == ASK_CAMERA || code == ASK_GALLERY) {
            tookPhotos(code, result, data);
            return;
        }
        if (code != ASK_RECORDING) return;
        if (asking) {
            asking = false;
            if (overlay != null) moveTaskToBack(true);
        }
        if (result != RESULT_OK || data == null) {
            send("onNotice", quote("The top screen can't be read without screen recording. Tap Start to allow it."));
            return;
        }
        Intent service = new Intent(this, CaptureService.class)
                .putExtra(CaptureService.EXTRA_CODE, result)
                .putExtra(CaptureService.EXTRA_DATA, data);
        startForegroundService(service);
        offerTile();
        if (overlay != null) moveTaskToBack(true);  // reading has started; the panel floats over whatever was there
    }

    @Override
    protected void onDestroy() {
        if (overlay != null) overlay.remove();
        if (running == this) running = null;
        if (onScreen == this) onScreen = null;
        if (page != null) {
            CaptureService.lineListener = null;
            if (isFinishing()) stopService(new Intent(this, CaptureService.class));
        }
        super.onDestroy();
    }

    /** Photos from the camera (opened straight away, to mine now) or the gallery (added to the book, to mine later). */
    private void tookPhotos(int code, int result, Intent data) {
        String book = photoBook;
        if (code == ASK_CAMERA && book != null && data != null && data.hasExtra(PageCamera.EXTRA_SHOTS)) {
            tookPageCameraPhotos(book, data.getStringArrayListExtra(PageCamera.EXTRA_SHOTS));
            return;
        }
        if (code == ASK_CAMERA && book != null && data != null && data.getBooleanExtra("refused", false)) {
            send("onNotice", quote("Photos need the camera. Allow it in the app's settings to take them here."));
            return;
        }
        if (code == ASK_CAMERA && book != null) {
            tookCameraPhoto(book, result == RESULT_OK);
            return;
        }
        if (result != RESULT_OK || book == null) return;
        work.execute(() -> {
            org.json.JSONArray added = new org.json.JSONArray();
            int refused = 0;
            try {
                if (code == ASK_CAMERA) {
                    File shot = CameraFile.shot(this);
                    JSONObject page = Books.get(this).addPhoto(book, java.nio.file.Files.readAllBytes(shot.toPath()), System.currentTimeMillis());
                    shot.delete();
                    if (page != null) added.put(page.getString("id"));
                    else refused++;
                } else if (data != null) {
                    java.util.List<android.net.Uri> chosen = new java.util.ArrayList<>();
                    if (data.getClipData() != null) {
                        for (int i = 0; i < data.getClipData().getItemCount(); i++) chosen.add(data.getClipData().getItemAt(i).getUri());
                    } else if (data.getData() != null) {
                        chosen.add(data.getData());
                    }
                    for (android.net.Uri uri : chosen) {
                        JSONObject page = null;
                        try (InputStream in = getContentResolver().openInputStream(uri)) {
                            if (in != null) page = Books.get(this).addPhoto(book, readAll(in), System.currentTimeMillis());
                        } catch (IOException | RuntimeException ignored) {
                        }
                        if (page != null) {
                            added.put(page.getString("id"));
                            local.autoTurn(page.getString("id"));  // the right way up, like a photo just taken
                        } else refused++;
                    }
                }
                send("onPhotos", new JSONObject().put("added", added).put("refused", refused).put("camera", code == ASK_CAMERA).toString());
            } catch (IOException | JSONException e) {
                send("onPhotos", "{\"added\":[],\"refused\":1}");
            }
        });
    }

    /**
     * Burst mode: each photo is added in the background and the camera opens again straight away for the next page.
     * Going back from the camera finishes: one photo opens to mine now, several show the book's pages.
     */
    private void tookCameraPhoto(String book, boolean took) {
        if (!took) {
            photoWork.execute(() -> {
                org.json.JSONArray added;
                synchronized (burst) {
                    added = new org.json.JSONArray();
                    for (int i = 0; i < burst.length(); i++) added.put(burst.opt(i));
                    while (burst.length() > 0) burst.remove(0);
                }
                try {
                    send("onPhotos", new JSONObject().put("added", added).put("refused", 0).put("camera", true).toString());
                } catch (JSONException ignored) {
                }
            });
            return;
        }
        byte[] data;
        try {
            data = java.nio.file.Files.readAllBytes(CameraFile.shot(this).toPath());
        } catch (IOException e) {
            data = null;
        }
        final byte[] photo = data;
        photoWork.execute(() -> {
            try {
                JSONObject page = photo == null ? null : Books.get(this).addPhoto(book, photo, System.currentTimeMillis());
                if (page == null) return;
                synchronized (burst) {
                    burst.put(page.getString("id"));
                }
                String id = page.getString("id");
                local.autoTurn(id);  // the right way up before it opens (done while you take the next one)
                work.execute(() -> {  // its bubbles are found while you take the next one
                    try {
                        local.findSpots(id);
                    } catch (Exception ignored) {
                    }
                });
            } catch (IOException | JSONException ignored) {
            }
        });
        openCamera(book);
    }

    /**
     * The app's own camera (PageCamera) is done: its photos are added to the book, turned the right way up, and then
     * one photo opens to mine now, several show the book's pages. Their bubbles are found in the background.
     */
    private void tookPageCameraPhotos(String book, java.util.ArrayList<String> files) {
        photoWork.execute(() -> {
            org.json.JSONArray added = new org.json.JSONArray();
            int refused = 0;
            for (String path : files == null ? new java.util.ArrayList<String>() : files) {
                File file = new File(path);
                try {
                    JSONObject page = Books.get(this).addPhoto(book, java.nio.file.Files.readAllBytes(file.toPath()), System.currentTimeMillis());
                    if (page == null) { refused++; continue; }
                    String id = page.getString("id");
                    added.put(id);
                    local.autoTurn(id);
                } catch (IOException | JSONException | RuntimeException e) {
                    refused++;
                } finally {
                    file.delete();
                }
            }
            try {
                send("onPhotos", new JSONObject().put("added", added).put("refused", refused).put("camera", true).toString());
            } catch (JSONException ignored) {
            }
            for (int i = 0; i < added.length(); i++) {
                String id = added.optString(i);
                work.execute(() -> {
                    try {
                        local.findSpots(id);
                    } catch (Exception ignored) {
                    }
                });
            }
        });
    }

    private void openCamera(String bookId) {
        photoBook = bookId;
        // The app's own camera (sharp on small print, back to the app after ✓); the phone's camera app only without one.
        if (getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            try {
                startActivityForResult(new Intent(this, PageCamera.class), ASK_CAMERA);
                return;
            } catch (RuntimeException ignored) {
            }
        }
        CameraFile.shot(this).delete();
        Intent camera = new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
                .putExtra(android.provider.MediaStore.EXTRA_OUTPUT, CameraFile.SHOT)
                .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
        camera.setClipData(android.content.ClipData.newRawUri("", CameraFile.SHOT));
        try {
            startActivityForResult(camera, ASK_CAMERA);
        } catch (RuntimeException e) {
            send("onNotice", quote("No camera app was found."));
        }
    }

    /** Cover art for books with none yet, looked up in the background; the shelf is drawn again when some arrive. */
    private void fillCovers() {
        if (coversBusy || Books.get(this).booksWithoutCover().isEmpty()) return;
        coversBusy = true;
        work.execute(() -> {
            try {
                if (local.fillCovers()) send("booksChanged", "null");
            } catch (JSONException ignored) {
            } finally {
                coversBusy = false;
            }
        });
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[65536];
        int got;
        while ((got = in.read(buffer)) > 0) out.write(buffer, 0, got);
        return out.toByteArray();
    }

    /** A line from the top screen for the page, with the fixes you've made before on game lines made by themselves. */
    private String lineJson(Reader.Line line) {
        try {
            JSONObject auto = Fixes.get(this).apply(line.text, "game");
            JSONObject json = new JSONObject().put("id", line.id).put("text", auto.getString("text")).put("at", line.appearedAt);
            if (auto.getJSONArray("fixed").length() > 0) json.put("autoFixed", auto.getJSONArray("fixed"));
            return json.toString();
        } catch (JSONException e) {
            return "null";
        }
    }

    /** The picture a line was read from: the bubble for a book line, else the reading area of the screen. */
    private android.graphics.Bitmap linePicture(String file) {
        android.graphics.Bitmap bubble = local.bubblePicture(file);
        if (bubble != null) return bubble;
        Reader.Line line = shown;
        CaptureService capture = CaptureService.instance;
        if ((file == null || file.isEmpty()) && line != null && line.picture != null && capture != null && capture.reader != null) {
            return capture.reader.area(line.picture);
        }
        return null;
    }

    private static String quote(String text) {
        return JSONObject.quote(text);
    }

    private void send(String function, String json) {
        if (page == null) return;
        page.post(() -> page.evaluateJavascript("window." + function + " && window." + function + "(" + json + ")", null));
    }

    private void reply(String id, String json) {
        send("reply", quote(id) + "," + json);
    }

    /** What the page can ask for. Slow things answer later through window.reply(id, result). */
    private final class Bridge {
        @JavascriptInterface
        public String state() {
            PcLink link = PcLink.get(MainActivity.this);
            CaptureService capture = CaptureService.instance;
            try {
                float[] area = capture != null && capture.reader != null ? capture.reader.area() : Settings.area(MainActivity.this);
                return new JSONObject()
                        .put("pc", link.linked() ? "linked" : link.looking ? "looking" : "missing")
                        .put("pcName", link.pcName)
                        .put("game", link.game)
                        .put("anki", Anki.state(MainActivity.this))
                        .put("deck", Local.setup(MainActivity.this).deck)
                        .put("waiting", link.waiting())
                        .put("reading", capture != null)
                        .put("sound", capture != null && capture.sound.listening())
                        .put("live", Settings.live(MainActivity.this))
                        .put("area", new org.json.JSONArray(new float[]{area[0], area[1], area[2], area[3]}))
                        .toString();
            } catch (JSONException e) {
                return "{}";
            }
        }

        @JavascriptInterface
        public String kind() {
            return phone ? "phone" : "thor";
        }

        @JavascriptInterface
        public boolean hasCamera() {
            return getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY); // the app's own camera
        }

        /** Every book with its pages, and how many pages are still to mine. */
        @JavascriptInterface
        public String books() {
            try {
                Books books = Books.get(MainActivity.this);
                fillCovers();
                return new JSONObject().put("books", books.shelf()).put("toMine", books.toMine()).toString();
            } catch (JSONException e) {
                return "{\"books\":[]}";
            }
        }

        @JavascriptInterface
        public String page(String id) {
            Books books = Books.get(MainActivity.this);
            JSONObject page = books.page(id);
            if (page == null) return "null";
            try {
                return new JSONObject(page.toString()).put("bubbles", Books.liveBubbles(page)).put("title", books.titleOf(page.optString("book")))
                        .put("photo", books.photoFile(id).exists()).toString();
            } catch (JSONException e) {
                return "null";
            }
        }

        @JavascriptInterface
        public String newBook(String title) {
            try {
                JSONObject book = Books.get(MainActivity.this).addBook(title);
                return book == null ? "{\"error\":\"Type the book's name.\"}" : book.toString();
            } catch (JSONException e) {
                return "{\"error\":\"Couldn't make the book.\"}";
            }
        }

        @JavascriptInterface
        public String renameBook(String id, String title) {
            try {
                JSONObject book = Books.get(MainActivity.this).renameBook(id, title);
                return book == null ? "{\"error\":\"Type the book's name.\"}" : book.toString();
            } catch (JSONException e) {
                return "{\"error\":\"Couldn't rename the book.\"}";
            }
        }

        @JavascriptInterface
        public boolean deleteBook(String id) {
            try {
                return Books.get(MainActivity.this).deleteBook(id);
            } catch (JSONException e) {
                return false;
            }
        }

        /** done: "true", "false", or "" to leave it. number: null to leave it. */
        @JavascriptInterface
        public String setPage(String id, String number, String done) {
            try {
                JSONObject page = Books.get(MainActivity.this).setPage(id, number, done == null || done.isEmpty() ? null : Boolean.valueOf(done));
                return page == null ? "{\"error\":\"That page is gone.\"}" : page.toString();
            } catch (JSONException e) {
                return "{\"error\":\"That page is gone.\"}";
            }
        }

        @JavascriptInterface
        public boolean deletePage(String id) {
            try {
                return Books.get(MainActivity.this).deletePage(id);
            } catch (JSONException e) {
                return false;
            }
        }

        /** Takes a bubble off a page (it's joined into another, or is read again). */
        @JavascriptInterface
        public boolean deleteBubble(String pageId, String bubbleId) {
            try {
                return Books.get(MainActivity.this).deleteBubble(pageId, bubbleId);
            } catch (JSONException e) {
                return false;
            }
        }

        /** The bubbles found by themselves after you changed them (one deleted, two joined). */
        @JavascriptInterface
        public boolean saveSpots(String pageId, String spotsJson) {
            try {
                org.json.JSONArray list = new org.json.JSONArray(spotsJson);
                java.util.List<float[]> spots = new java.util.ArrayList<>();
                for (int i = 0; i < list.length(); i++) {
                    org.json.JSONArray b = list.getJSONArray(i);
                    spots.add(new float[]{(float) b.getDouble(0), (float) b.getDouble(1), (float) b.getDouble(2), (float) b.getDouble(3)});
                }
                return Books.get(MainActivity.this).setSpots(pageId, spots, -1) != null;
            } catch (JSONException e) {
                return false;
            }
        }

        /** Two boxes you joined: learned from, for pages found after this. */
        @JavascriptInterface
        public String learnJoin(String pageId, float al, float at, float ar, float ab, float bl, float bt, float br, float bb) {
            try {
                return local.learnJoin(pageId, new float[]{al, at, ar, ab}, new float[]{bl, bt, br, bb}).toString();
            } catch (JSONException e) {
                return "{}";
            }
        }

        /** Turns a page's photo a quarter turn clockwise, with its bubbles (the PC follows when it next syncs). */
        @JavascriptInterface
        public void turnPage(String id, String pageId) {
            work.execute(() -> {
                try {
                    JSONObject page = Books.get(MainActivity.this).turnPage(pageId, 90);
                    reply(id, page == null ? "{\"error\":\"That page is gone.\"}" : "{\"turned\":true}");
                } catch (Exception e) {
                    reply(id, "{\"error\":\"Couldn't turn the photo.\"}");
                }
            });
        }

        /** The camera app takes a photo of a page; it's added to the book and opens, to mine now (or later). */
        @JavascriptInterface
        public void takePhoto(String bookId) {
            runOnUiThread(() -> {
                synchronized (burst) {
                    while (burst.length() > 0) burst.remove(0);
                }
                openCamera(bookId);
            });
        }

        /** The speech bubbles found on a page by themselves (found the first time it's asked). */
        @JavascriptInterface
        public void findSpots(String id, String pageId) {
            work.execute(() -> {
                try {
                    reply(id, local.findSpots(pageId).toString());
                } catch (Exception e) {
                    reply(id, "{\"spots\":[]}");
                }
            });
        }

        /** How many Anki cards each book has given (from AnkiDroid's notes with the book's tag). */
        @JavascriptInterface
        public void bookCards(String id) {
            work.execute(() -> {
                try {
                    reply(id, local.bookCards().toString());
                } catch (Exception e) {
                    reply(id, "{}");
                }
            });
        }

        /** Photos already taken (in the gallery), added to the book in the order chosen. */
        @JavascriptInterface
        public void addPhotos(String bookId) {
            runOnUiThread(() -> {
                photoBook = bookId;
                Intent pick = new Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE)
                        .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try {
                    startActivityForResult(Intent.createChooser(pick, "Add photos"), ASK_GALLERY);
                } catch (RuntimeException e) {
                    send("onNotice", quote("No gallery app was found."));
                }
            });
        }

        /** A tap (right < 0) or a box on a page: reads the bubble and keeps it as a line. */
        @JavascriptInterface
        public void readBubble(String id, String pageId, float left, float top, float right, float bottom) {
            work.execute(() -> {
                try {
                    float[] at = right < 0 ? new float[]{left, top} : new float[]{left, top, right, bottom};
                    reply(id, local.readBubble(pageId, at).toString());
                } catch (Exception e) {
                    android.util.Log.e("Thor", "couldn't read the bubble", e);
                    reply(id, "{\"error\":\"Couldn't read the bubble. Please try again.\"}");
                }
            });
        }

        @JavascriptInterface
        public void fixBookLine(String id, String file, String text) {
            work.execute(() -> {
                try {
                    reply(id, local.fixBookLine(file, text).toString());
                } catch (JSONException e) {
                    reply(id, "{\"error\":\"Couldn't keep the fix.\"}");
                }
            });
        }

        // ----- Fixing misread letters -----

        /** What could replace the letters picked: words that fit, ways to write a typed reading, past fixes. */
        @JavascriptInterface
        public void replacements(String id, String before, String wrong, String after, String reading, String book) {
            work.execute(() -> {
                try {
                    reply(id, local.replacements(before, wrong, after, reading, book).toString());
                } catch (Exception e) {
                    android.util.Log.e("Thor", "couldn't find replacements", e);
                    reply(id, "{\"error\":\"Couldn't look that up.\"}");
                }
            });
        }

        /** The line's picture read again by both readers. */
        @JavascriptInterface
        public void otherReadings(String id, String file) {
            work.execute(() -> {
                try {
                    reply(id, local.otherReadings(linePicture(file)).toString());
                } catch (Exception e) {
                    reply(id, "{\"readings\":[]}");
                }
            });
        }

        @JavascriptInterface
        public void claudeFix(String id, String file, String text, String book) {
            work.execute(() -> {
                try {
                    reply(id, local.claudeFix(text, book, linePicture(file)).toString());
                } catch (Exception e) {
                    reply(id, "{\"error\":\"Couldn't ask Claude. Please try again.\"}");
                }
            });
        }

        /** ready, downloading or failed: the handwriting model. */
        @JavascriptInterface
        public String inkState() {
            return InkReader.state();
        }

        @JavascriptInterface
        public void readInk(String id, String strokes, String before, float width, float height) {
            work.execute(() -> {
                try {
                    reply(id, new JSONObject().put("guesses", InkReader.read(new org.json.JSONArray(strokes), before, width, height)).toString());
                } catch (Exception e) {
                    reply(id, "{\"guesses\":[]}");
                }
            });
        }

        /** A line fixed by hand: its swaps are learned, and made by themselves on new lines once sure. */
        @JavascriptInterface
        public void learnFix(String before, String after, String book) {
            work.execute(() -> Fixes.get(MainActivity.this).learn(before, after, book));
        }

        /** A fix made by itself was undone. */
        @JavascriptInterface
        public void forgetFix(String wrong, String right) {
            work.execute(() -> Fixes.get(MainActivity.this).forget(wrong, right));
        }

        @JavascriptInterface
        public String currentLine() {
            Reader.Line line = shown;
            CaptureService capture = CaptureService.instance;
            if (line == null && capture != null && capture.reader != null) {
                line = capture.reader.current();  // the app was reopened while the same line is still on screen
                shown = line;
            }
            return line == null ? "null" : lineJson(line);
        }

        @JavascriptInterface
        public void typing(boolean on) {
            runOnUiThread(() -> {
                if (overlay != null) overlay.setTyping(on);
            });
        }

        @JavascriptInterface
        public void hide() {
            runOnUiThread(MainActivity.this::hide);
        }

        @JavascriptInterface
        public void start() {
            runOnUiThread(() -> {
                if (CaptureService.instance != null) return;
                if (overlay == null) {
                    startReading();
                    return;
                }
                // Android's "Start recording?" needs this screen in front: bring it forward; onResume asks.
                asked = false;
                Display bottom = LaunchActivity.bottomScreen(MainActivity.this);
                Bundle options = bottom == null ? null : ActivityOptions.makeBasic().setLaunchDisplayId(bottom.getDisplayId()).toBundle();
                startActivity(new Intent(MainActivity.this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), options);
            });
        }

        /** Words, translation, cards and grammar: answered on the Thor (Local); anything else goes to the PC. */
        @JavascriptInterface
        public void request(String id, String path, String body) {
            work.execute(() -> {
                try {
                    JSONObject answer = local.handle(path, new JSONObject(body));
                    if (answer != null) {
                        reply(id, answer.toString());
                        return;
                    }
                } catch (Exception e) {
                    android.util.Log.e("Thor", "couldn't answer " + path, e);
                    reply(id, "{\"error\":\"Something went wrong on the Thor. Please try again.\"}");
                    return;
                }
                try {
                    JSONObject reply = PcLink.get(MainActivity.this).post(path, new JSONObject(body), 60000);
                    reply(id, reply.toString());
                } catch (Exception e) {
                    reply(id, "{\"offline\":true}");
                }
            });
        }

        /** Reads the top screen now (for when reading by itself is off). */
        @JavascriptInterface
        public void readNow(String id) {
            work.execute(() -> {
                CaptureService capture = CaptureService.instance;
                Bitmap picture = capture == null ? null : capture.screen.get();
                if (picture == null) {
                    reply(id, "{\"error\":\"Tap Start first, so the top screen can be read.\"}");
                    return;
                }
                String text = capture.reader.read(picture);
                if (text.isEmpty()) {
                    reply(id, "{\"error\":\"No Japanese found on the top screen.\"}");
                    return;
                }
                Reader.Line line = new Reader.Line("r" + System.currentTimeMillis(), text, System.currentTimeMillis() - 4000, picture);
                shown = line;
                reply(id, lineJson(line));
            });
        }

        /** Keeps the line shown (with any fixes typed into it) on the Thor, and sends it to Anki Card Miner. */
        @JavascriptInterface
        public void saveLine(String id, String lineId, String text) {
            work.execute(() -> {
                try {
                    Reader.Line line = shown;
                    CaptureService capture = CaptureService.instance;
                    if (line == null || capture == null || !line.id.equals(lineId)) {
                        reply(id, "{\"error\":\"That line is gone from the top screen.\"}");
                        return;
                    }
                    JSONObject result = local.saveLine(line, text, capture);
                    reply(id, result.toString());
                } catch (JSONException e) {
                    reply(id, "{\"error\":\"Couldn't save the line.\"}");
                }
            });
        }

        /** The top screen now, for choosing the reading area. */
        @JavascriptInterface
        public String snapshot() {
            CaptureService capture = CaptureService.instance;
            Bitmap picture = capture == null ? null : capture.screen.get();
            if (picture == null) return "";
            return "data:image/jpeg;base64," + Screen.base64(Screen.jpeg(picture, 1240, 80));
        }

        @JavascriptInterface
        public void setArea(float left, float top, float right, float bottom) {
            Settings.setArea(MainActivity.this, left, top, right, bottom);
            CaptureService capture = CaptureService.instance;
            if (capture != null && capture.reader != null) capture.reader.setArea(left, top, right, bottom);
        }

        @JavascriptInterface
        public void setLive(boolean on) {
            Settings.setLive(MainActivity.this, on);
        }

        /** The game's name, for card tags. Kept on the Thor, and told to the PC when it can be reached. */
        @JavascriptInterface
        public void setGame(String id, String name) {
            work.execute(() -> {
                String clean = String.join(" ", name.trim().split("\\s+"));
                PcLink link = PcLink.get(MainActivity.this);
                if (clean.isEmpty()) {
                    reply(id, "{\"error\":\"Type the game's name.\"}");
                    return;
                }
                link.setGame(clean);
                if (link.linked()) {
                    try {
                        link.post("/thor/game", new JSONObject().put("name", clean), 8000);
                    } catch (Exception ignored) {
                    }
                }
                reply(id, "{\"game\":" + JSONObject.quote(clean) + "}");
            });
        }

        /** AnkiDroid isn't installed: its store page. Not allowed yet: Android's question. */
        @JavascriptInterface
        public void fixAnki() {
            runOnUiThread(() -> {
                if (!Anki.installed(MainActivity.this)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, android.net.Uri.parse("market://details?id=" + Anki.PACKAGE)));
                    } catch (RuntimeException e) {
                        startActivity(new Intent(Intent.ACTION_VIEW, android.net.Uri.parse("https://play.google.com/store/apps/details?id=" + Anki.PACKAGE)));
                    }
                } else if (!Anki.allowed(MainActivity.this)) {
                    requestPermissions(new String[]{Anki.PERMISSION}, ASK_ANKI);
                }
            });
        }
    }
}

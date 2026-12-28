package app.ankicardminer.thor;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.util.DisplayMetrics;
import android.view.Display;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.ByteBuffer;

/** Watches the top screen and listens to the game while the app is open. */
public final class CaptureService extends Service {
    static final String EXTRA_CODE = "code";
    static final String EXTRA_DATA = "data";
    static final String ACTION_SAVE = "app.ankicardminer.thor.SAVE_LINE";
    private static final String READING = "Reading the top screen";
    private static final long LOOK_EVERY = 300;     // ms between reads of the top screen
    private static final long PICTURE_GAP = 45;     // ms; pictures are copied at most about 20 times a second
    static final long SOUND_BEFORE = 500;   // ms of sound kept before a line starts appearing
    static final long SOUND_LONGEST = 12000;

    static volatile CaptureService instance;
    interface LineListener {
        void onLine(Reader.Line line);
    }
    static volatile LineListener lineListener;

    final Screen screen = new Screen();
    final SoundKeeper sound = new SoundKeeper();
    Reader reader;
    private MediaProjection projection;
    private VirtualDisplay display;
    private ImageReader images;
    private HandlerThread pictureThread;
    private ThorServer server;
    private volatile boolean running;
    private long lastPicture;

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_SAVE.equals(intent.getAction())) {
            if (projection != null) new Thread(this::saveFromNotification, "save line").start();
            return START_NOT_STICKY;
        }
        if (intent == null || projection != null) return START_NOT_STICKY;
        startForeground(1, notification(READING), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
        projection = manager.getMediaProjection(intent.getIntExtra(EXTRA_CODE, Activity.RESULT_CANCELED), intent.getParcelableExtra(EXTRA_DATA));
        if (projection == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        projection.registerCallback(new MediaProjection.Callback() {
            @Override
            public void onStop() {
                stopSelf();
            }
        }, new Handler(getMainLooper()));
        watchTopScreen();
        sound.start(projection);
        reader = new Reader(line -> {
            LineListener listener = lineListener;
            if (listener != null) listener.onLine(line);
        });
        float[] area = Settings.area(this);
        reader.setArea(area[0], area[1], area[2], area[3]);
        running = true;
        Thread looking = new Thread(this::keepReading, "reading");
        looking.setDaemon(true);
        looking.start();
        server = new ThorServer(screen, PcLink.get(this), this::readNow);
        server.start();
        instance = this;
        SaveTile.refresh(this);
        return START_NOT_STICKY;
    }

    /** The top screen is Android's main display on the Thor, which is the one screen recording sees. */
    private void watchTopScreen() {
        Display top = getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
        DisplayMetrics size = new DisplayMetrics();
        top.getRealMetrics(size);
        // getRealMetrics answers with the size of the screen this app is on (the bottom one), so ask the panel itself.
        Display.Mode mode = top.getMode();
        int width = mode.getPhysicalWidth(), height = mode.getPhysicalHeight();
        int turned = top.getRotation();
        if (turned == android.view.Surface.ROTATION_90 || turned == android.view.Surface.ROTATION_270) {
            int swap = width;
            width = height;
            height = swap;
        }
        float scale = Math.min(1f, 1920f / Math.max(width, height));
        width = Math.round(width * scale) & ~1;
        height = Math.round(height * scale) & ~1;
        pictureThread = new HandlerThread("pictures");
        pictureThread.start();
        images = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2);
        final int w = width, h = height;
        images.setOnImageAvailableListener(reader -> {
            Image image = reader.acquireLatestImage();
            if (image == null) return;
            try {
                long now = System.currentTimeMillis();
                if (now - lastPicture < PICTURE_GAP) return;
                lastPicture = now;
                Image.Plane plane = image.getPlanes()[0];
                ByteBuffer buffer = plane.getBuffer();
                int pixel = plane.getPixelStride(), row = plane.getRowStride();
                Bitmap picture = Bitmap.createBitmap(row / pixel, h, Bitmap.Config.ARGB_8888);
                picture.copyPixelsFromBuffer(buffer);
                if (picture.getWidth() != w) picture = Bitmap.createBitmap(picture, 0, 0, w, h);
                screen.put(picture);
            } finally {
                image.close();
            }
        }, new Handler(pictureThread.getLooper()));
        display = projection.createVirtualDisplay("top screen", width, height, size.densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, images.getSurface(), null, null);
    }

    private void keepReading() {
        long seen = 0;
        while (running) {
            long started = System.currentTimeMillis();
            if (Settings.live(this)) {
                Bitmap picture = screen.waitNewer(seen, LOOK_EVERY);
                if (picture != null) {
                    seen = screen.number();
                    reader.look(picture, screen.at());
                } else {
                    reader.settle();  // Android only sends pictures when something moves: a still screen means the line is done
                }
            }
            long left = LOOK_EVERY - (System.currentTimeMillis() - started);
            if (left > 0) {
                try {
                    Thread.sleep(left);
                } catch (InterruptedException e) {
                    return;
                }
            }
        }
    }

    /** Everything a saved line needs: its text, the picture and the game's sound from when it appeared. */
    JSONObject lineToSave(Reader.Line line, String text) throws JSONException {
        long now = System.currentTimeMillis();
        long from = line.appearedAt - SOUND_BEFORE;
        long to = Math.min(now, line.appearedAt + SOUND_LONGEST);
        byte[] wav = sound.wav(from, to);
        JSONObject saved = new JSONObject()
                .put("text", text == null || text.trim().isEmpty() ? line.text : text)
                .put("picture", Screen.base64(Screen.jpeg(line.picture, 1920, 88)))
                .put("lineId", line.id)
                .put("savedAt", now);
        if (wav != null) saved.put("audio", Screen.base64(wav));
        String game = PcLink.get(this).game;
        if (game != null) saved.put("game", game);
        return saved;
    }

    /** For Save line on the PC: the line on screen now, read straight away. */
    private JSONObject readNow() {
        try {
            Bitmap picture = screen.get();
            if (picture == null) return new JSONObject().put("error", "No picture of the top screen yet.");
            Reader.Line shown = reader.current();
            String text = reader.read(picture);
            Reader.Line line = shown != null && shown.text.equals(text) ? shown
                    : new Reader.Line("p" + System.currentTimeMillis(), text, System.currentTimeMillis() - 4000, picture);
            JSONObject saved = lineToSave(line, text);
            saved.put("text", text);
            return saved;
        } catch (JSONException e) {
            return new JSONObject();
        }
    }

    /** Save line from the notification: keeps the line on the top screen without showing the app over the game. */
    private void saveFromNotification() {
        String said;
        try {
            Reader.Line line = reader == null ? null : reader.current();
            Bitmap picture = screen.get();
            if (line == null && picture != null) {
                String text = reader.read(picture);
                if (!text.isEmpty()) line = new Reader.Line("n" + System.currentTimeMillis(), text, System.currentTimeMillis() - 4000, picture);
            }
            if (line == null) {
                said = "No Japanese on the top screen right now.";
            } else {
                JSONObject result = new Local(this).saveLine(line, null, this);
                said = result.has("error") ? result.getString("error") : "Saved: " + result.optString("sentence");
            }
        } catch (JSONException e) {
            said = "Couldn't save the line.";
        }
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.notify(1, notification(said));
        SaveTile.said = said.startsWith("Saved") ? "Saved" : said;
        SaveTile.refresh(this);
        new Handler(getMainLooper()).postDelayed(() -> {
            if (projection != null) manager.notify(1, notification(READING));
            SaveTile.said = null;
            SaveTile.refresh(this);
        }, 5000);
    }

    private Notification notification(String text) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        // Not "silent" importance: those notifications are folded away, hiding the Save line button. It still makes no sound.
        NotificationChannel channel = new NotificationChannel("miner", "Reading the top screen", NotificationManager.IMPORTANCE_DEFAULT);
        channel.setSound(null, null);
        channel.enableVibration(false);
        channel.setShowBadge(false);
        manager.createNotificationChannel(channel);
        manager.deleteNotificationChannel("reading");
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, LaunchActivity.class), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent save = PendingIntent.getService(this, 1, new Intent(this, CaptureService.class).setAction(ACTION_SAVE),
                PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, "miner")
                .setSmallIcon(R.drawable.tile)
                .setContentTitle(text)
                .setCategory(Notification.CATEGORY_SERVICE)
                .setContentIntent(open)
                .addAction(new Notification.Action.Builder(null, "Save line", save).build())
                .setOnlyAlertOnce(true)
                .setOngoing(true)
                .build();
    }

    @Override
    public void onDestroy() {
        running = false;
        instance = null;
        SaveTile.refresh(this);
        sound.stop();
        if (server != null) server.stop();
        if (display != null) display.release();
        if (images != null) images.close();
        if (pictureThread != null) pictureThread.quitSafely();
        if (projection != null) projection.stop();
        super.onDestroy();
    }
}

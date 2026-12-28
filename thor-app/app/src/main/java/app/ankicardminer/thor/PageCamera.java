package app.ankicardminer.thor;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.graphics.SurfaceTexture;
import android.graphics.drawable.GradientDrawable;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CameraMetadata;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.camera2.params.MeteringRectangle;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Range;
import android.util.Size;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;

/**
 * The app's own camera for book pages (the phone's camera app struggled to focus on small print). Focus is locked on
 * the page before every photo, a tap focuses on that spot, zoom lets the phone be held further back (where it can
 * focus) while the page still fills the frame, and Light turns the torch on. After each photo: ✓ goes straight back to
 * the app, Next page keeps going, Retake throws it away. Returns the photos' files in EXTRA_SHOTS.
 */
public final class PageCamera extends Activity {
    static final String EXTRA_SHOTS = "shots";
    private static final int ASK_PERMISSION = 41;
    private static final float[] ZOOMS = {1f, 1.5f, 2f};
    private static final int ORANGE = 0xFFF47B20, PAPER = 0xFFF6EAD2, BLACK = 0xFF141210;

    private TextureView view;
    private FrameLayout frame, review;
    private ImageView reviewImage;
    private TextView shutter, done, light, count, focusRing;
    private final ArrayList<TextView> zoomButtons = new ArrayList<>();

    private HandlerThread thread;
    private Handler handler;
    private CameraDevice camera;
    private CameraCaptureSession session;
    private CaptureRequest.Builder preview;
    private ImageReader reader;
    private CameraCharacteristics chars;
    private Size previewSize, photoSize;
    private Rect active;
    private int sensorTurn = 90;
    private boolean zoomRatio, torch, hasFlash;
    private float zoom = 1.5f, maxZoom = 1f;

    private volatile boolean shooting, waitingFocus;
    private long focusAsked;
    private final ArrayList<String> shots = new ArrayList<>();
    private File lastShot;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setStatusBarColor(Color.BLACK);
        getWindow().setNavigationBarColor(Color.BLACK);
        zoom = prefs().getFloat("zoom", 1.5f);
        build();
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, ASK_PERMISSION);
        }
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("camera", MODE_PRIVATE);
    }

    private int dp(float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private TextView button(String text, boolean primary) {
        TextView b = new TextView(this);
        b.setText(text);
        b.setTextSize(16);
        b.setTextColor(primary ? BLACK : PAPER);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(16), dp(10), dp(16), dp(10));
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(22));
        bg.setColor(primary ? ORANGE : 0xCC2A2522);
        b.setBackground(bg);
        return b;
    }

    private void build() {
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        frame = new FrameLayout(this);
        view = new TextureView(this);
        frame.addView(view, new FrameLayout.LayoutParams(-1, -1));
        focusRing = new TextView(this);
        GradientDrawable ring = new GradientDrawable();
        ring.setShape(GradientDrawable.OVAL);
        ring.setStroke(dp(2), ORANGE);
        focusRing.setBackground(ring);
        focusRing.setVisibility(View.GONE);
        frame.addView(focusRing, new FrameLayout.LayoutParams(dp(64), dp(64)));
        root.addView(frame, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));

        // Top: close, pages taken, light.
        LinearLayout top = new LinearLayout(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPadding(dp(12), dp(12), dp(12), dp(12));
        TextView close = button("✕", false);
        close.setOnClickListener(v -> finishWithShots());
        top.addView(close);
        count = new TextView(this);
        count.setTextColor(PAPER);
        count.setTextSize(15);
        count.setGravity(Gravity.CENTER);
        top.addView(count, new LinearLayout.LayoutParams(0, -2, 1));
        light = button("Light", false);
        light.setOnClickListener(v -> setTorch(!torch));
        top.addView(light);
        root.addView(top, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));

        // Bottom: zoom, shutter, done.
        LinearLayout bottom = new LinearLayout(this);
        bottom.setOrientation(LinearLayout.VERTICAL);
        bottom.setGravity(Gravity.CENTER_HORIZONTAL);
        bottom.setPadding(dp(12), dp(8), dp(12), dp(24));
        LinearLayout zooms = new LinearLayout(this);
        zooms.setGravity(Gravity.CENTER);
        zooms.setPadding(0, 0, 0, dp(16));
        for (float z : ZOOMS) {
            TextView b = button(label(z), false);
            b.setTag(z);
            b.setOnClickListener(v -> setZoom((Float) v.getTag()));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
            lp.setMargins(dp(6), 0, dp(6), 0);
            zooms.addView(b, lp);
            zoomButtons.add(b);
        }
        bottom.addView(zooms);
        FrameLayout row = new FrameLayout(this);
        shutter = new TextView(this);
        GradientDrawable dot = new GradientDrawable();
        dot.setShape(GradientDrawable.OVAL);
        dot.setColor(PAPER);
        dot.setStroke(dp(5), ORANGE);
        shutter.setBackground(dot);
        shutter.setContentDescription("Take photo");
        shutter.setOnClickListener(v -> shoot());
        row.addView(shutter, new FrameLayout.LayoutParams(dp(76), dp(76), Gravity.CENTER));
        done = button("✓", true);
        done.setTextSize(22);
        done.setContentDescription("Done");
        done.setOnClickListener(v -> finishWithShots());
        row.addView(done, new FrameLayout.LayoutParams(dp(60), dp(60), Gravity.END | Gravity.CENTER_VERTICAL));
        bottom.addView(row, new LinearLayout.LayoutParams(-1, dp(80)));
        root.addView(bottom, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));

        // The photo just taken: ✓ back to the app, Next page, Retake.
        review = new FrameLayout(this);
        review.setBackgroundColor(Color.BLACK);
        reviewImage = new ImageView(this);
        reviewImage.setScaleType(ImageView.ScaleType.FIT_CENTER);
        review.addView(reviewImage, new FrameLayout.LayoutParams(-1, -1));
        LinearLayout choices = new LinearLayout(this);
        choices.setGravity(Gravity.CENTER);
        choices.setPadding(dp(12), dp(12), dp(12), dp(28));
        TextView retake = button("Retake", false);
        retake.setOnClickListener(v -> retake());
        TextView next = button("Next page", false);
        next.setOnClickListener(v -> hideReview());
        TextView ok = button("✓", true);
        ok.setTextSize(22);
        ok.setContentDescription("Done");
        ok.setOnClickListener(v -> finishWithShots());
        for (TextView b : new TextView[]{retake, next, ok}) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, dp(56));
            lp.setMargins(dp(8), 0, dp(8), 0);
            choices.addView(b, lp);
        }
        ok.setMinWidth(dp(72));
        review.addView(choices, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));
        review.setVisibility(View.GONE);
        root.addView(review, new FrameLayout.LayoutParams(-1, -1));

        view.setOnTouchListener((v, e) -> {
            if (e.getAction() == MotionEvent.ACTION_UP) focusAt(e.getX(), e.getY());
            return true;
        });
        setContentView(root);
        drawState();
    }

    private static String label(float z) {
        return (z == (int) z ? String.valueOf((int) z) : String.valueOf(z)) + "×";
    }

    private void drawState() {
        count.setText(shots.isEmpty() ? "" : shots.size() == 1 ? "1 page" : shots.size() + " pages");
        done.setVisibility(shots.isEmpty() ? View.INVISIBLE : View.VISIBLE);
        light.setVisibility(hasFlash ? View.VISIBLE : View.INVISIBLE);
        ((GradientDrawable) light.getBackground()).setColor(torch ? ORANGE : 0xCC2A2522);
        light.setTextColor(torch ? BLACK : PAPER);
        for (TextView b : zoomButtons) {
            float z = (Float) b.getTag();
            b.setVisibility(z <= maxZoom + 0.01f ? View.VISIBLE : View.GONE);
            boolean on = Math.abs(z - zoom) < 0.01f;
            ((GradientDrawable) b.getBackground()).setColor(on ? ORANGE : 0xCC2A2522);
            b.setTextColor(on ? BLACK : PAPER);
        }
    }

    // ----- Opening the camera -----

    @Override
    protected void onResume() {
        super.onResume();
        thread = new HandlerThread("page-camera");
        thread.start();
        handler = new Handler(thread.getLooper());
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return;
        if (view.isAvailable()) open();
        else view.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
            @Override public void onSurfaceTextureAvailable(SurfaceTexture s, int w, int h) { open(); }
            @Override public void onSurfaceTextureSizeChanged(SurfaceTexture s, int w, int h) {}
            @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture s) { return true; }
            @Override public void onSurfaceTextureUpdated(SurfaceTexture s) {}
        });
    }

    @Override
    protected void onPause() {
        closeCamera();
        if (thread != null) {
            thread.quitSafely();
            thread = null;
        }
        super.onPause();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (code != ASK_PERMISSION) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            if (view.isAvailable()) open();
            else onResume();
        } else {
            setResult(RESULT_CANCELED, new Intent().putExtra("refused", true));
            finish();
        }
    }

    private void open() {
        if (camera != null) return;
        CameraManager manager = (CameraManager) getSystemService(CAMERA_SERVICE);
        try {
            String id = null;
            for (String c : manager.getCameraIdList()) {
                CameraCharacteristics cc = manager.getCameraCharacteristics(c);
                Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
                if (facing != null && facing == CameraMetadata.LENS_FACING_BACK) { id = c; chars = cc; break; }
            }
            if (id == null) { finishWithShots(); return; }
            StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Integer turn = chars.get(CameraCharacteristics.SENSOR_ORIENTATION);
            sensorTurn = turn == null ? 90 : turn;
            active = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
            Boolean flash = chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
            hasFlash = flash != null && flash;
            Range<Float> ratio = Build.VERSION.SDK_INT >= 30 ? chars.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE) : null;
            zoomRatio = ratio != null;
            Float digital = chars.get(CameraCharacteristics.SCALER_AVAILABLE_MAX_DIGITAL_ZOOM);
            maxZoom = ratio != null ? ratio.getUpper() : digital == null ? 1f : digital;
            if (zoom > maxZoom) zoom = 1f;

            // The biggest photo the camera makes, and a preview of the same shape.
            Size[] jpegs = map.getOutputSizes(ImageFormat.JPEG);
            photoSize = Arrays.stream(jpegs).max((a, b) -> Long.compare((long) a.getWidth() * a.getHeight(), (long) b.getWidth() * b.getHeight())).get();
            double shape = (double) photoSize.getWidth() / photoSize.getHeight();
            Size best = null;
            for (Size s : map.getOutputSizes(SurfaceTexture.class)) {
                if (s.getWidth() > 1920 || s.getHeight() > 1440) continue;
                boolean same = Math.abs((double) s.getWidth() / s.getHeight() - shape) < 0.02;
                if (best == null) { best = s; continue; }
                boolean bestSame = Math.abs((double) best.getWidth() / best.getHeight() - shape) < 0.02;
                if (same && !bestSame || same == bestSame && s.getWidth() * s.getHeight() > best.getWidth() * best.getHeight()) best = s;
            }
            previewSize = best != null ? best : map.getOutputSizes(SurfaceTexture.class)[0];
            reader = ImageReader.newInstance(photoSize.getWidth(), photoSize.getHeight(), ImageFormat.JPEG, 2);
            reader.setOnImageAvailableListener(this::saveShot, handler);
            runOnUiThread(this::fitPreview);
            manager.openCamera(id, new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice c) { camera = c; startPreview(); }
                @Override public void onDisconnected(CameraDevice c) { c.close(); camera = null; }
                @Override public void onError(CameraDevice c, int error) { c.close(); camera = null; }
            }, handler);
        } catch (CameraAccessException | RuntimeException e) {
            finishWithShots();
        }
    }

    /** The preview the same shape as the photo (upright), as big as fits between the bars. */
    private void fitPreview() {
        boolean sideways = sensorTurn == 90 || sensorTurn == 270;
        int w = sideways ? previewSize.getHeight() : previewSize.getWidth();
        int h = sideways ? previewSize.getWidth() : previewSize.getHeight();
        View root = (View) frame.getParent();
        int rw = root.getWidth() > 0 ? root.getWidth() : getResources().getDisplayMetrics().widthPixels;
        int rh = root.getHeight() > 0 ? root.getHeight() : getResources().getDisplayMetrics().heightPixels;
        float scale = Math.min((float) rw / w, (float) rh / h);
        frame.setLayoutParams(new FrameLayout.LayoutParams((int) (w * scale), (int) (h * scale), Gravity.CENTER));
        drawState();
    }

    private void startPreview() {
        try {
            SurfaceTexture texture = view.getSurfaceTexture();
            if (texture == null || camera == null) return;
            texture.setDefaultBufferSize(previewSize.getWidth(), previewSize.getHeight());
            Surface surface = new Surface(texture);
            preview = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            preview.addTarget(surface);
            preview.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO);
            preview.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
            preview.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON);
            applyZoom(preview);
            applyTorch(preview);
            camera.createCaptureSession(Arrays.asList(surface, reader.getSurface()), new CameraCaptureSession.StateCallback() {
                @Override public void onConfigured(CameraCaptureSession s) {
                    session = s;
                    repeat();
                }
                @Override public void onConfigureFailed(CameraCaptureSession s) { finishWithShots(); }
            }, handler);
        } catch (CameraAccessException | IllegalStateException e) {
            finishWithShots();
        }
    }

    private final CameraCaptureSession.CaptureCallback watcher = new CameraCaptureSession.CaptureCallback() {
        @Override
        public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult result) {
            if (!waitingFocus) return;
            Integer af = result.get(CaptureResult.CONTROL_AF_STATE);
            boolean settled = af == null || af == CaptureResult.CONTROL_AF_STATE_FOCUSED_LOCKED
                    || af == CaptureResult.CONTROL_AF_STATE_NOT_FOCUSED_LOCKED;
            if (settled || SystemClock.elapsedRealtime() - focusAsked > 1800) {
                waitingFocus = false;
                still();
            }
        }
    };

    private void repeat() {
        try {
            if (session != null) session.setRepeatingRequest(preview.build(), watcher, handler);
        } catch (CameraAccessException | IllegalStateException ignored) {
        }
    }

    private void closeCamera() {
        waitingFocus = false;
        shooting = false;
        if (session != null) { try { session.close(); } catch (RuntimeException ignored) {} session = null; }
        if (camera != null) { camera.close(); camera = null; }
        if (reader != null) { reader.close(); reader = null; }
    }

    // ----- Zoom, light, focus -----

    private void applyZoom(CaptureRequest.Builder b) {
        if (zoomRatio && Build.VERSION.SDK_INT >= 30) {
            b.set(CaptureRequest.CONTROL_ZOOM_RATIO, zoom);
        } else if (active != null) {
            b.set(CaptureRequest.SCALER_CROP_REGION, cropRect());
        }
    }

    /** The part of the sensor in view (only used where the camera has no zoom ratio). */
    private Rect cropRect() {
        int w = (int) (active.width() / zoom), h = (int) (active.height() / zoom);
        int x = active.left + (active.width() - w) / 2, y = active.top + (active.height() - h) / 2;
        return new Rect(x, y, x + w, y + h);
    }

    private void applyTorch(CaptureRequest.Builder b) {
        b.set(CaptureRequest.FLASH_MODE, torch ? CameraMetadata.FLASH_MODE_TORCH : CameraMetadata.FLASH_MODE_OFF);
    }

    private void setZoom(float z) {
        zoom = z;
        prefs().edit().putFloat("zoom", z).apply();
        drawState();
        if (preview == null) return;
        preview.set(CaptureRequest.CONTROL_AF_REGIONS, null);
        preview.set(CaptureRequest.CONTROL_AE_REGIONS, null);
        preview.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
        applyZoom(preview);
        repeat();
    }

    private void setTorch(boolean on) {
        torch = on;
        drawState();
        if (preview == null) return;
        applyTorch(preview);
        repeat();
    }

    /** A tap: focus (and light the picture) on that spot until the next photo. */
    private void focusAt(float x, float y) {
        if (preview == null || session == null || shooting || active == null) return;
        focusRing.setTranslationX(x - dp(32));
        focusRing.setTranslationY(y - dp(32));
        focusRing.setVisibility(View.VISIBLE);
        focusRing.animate().cancel();
        focusRing.setAlpha(1f);
        focusRing.animate().alpha(0f).setStartDelay(900).setDuration(400).start();
        // From the upright view to the sensor, which is turned sensorTurn degrees from it.
        float nx = x / view.getWidth(), ny = y / view.getHeight(), sx, sy;
        if (sensorTurn == 90) { sx = ny; sy = 1 - nx; }
        else if (sensorTurn == 270) { sx = 1 - ny; sy = nx; }
        else if (sensorTurn == 180) { sx = 1 - nx; sy = 1 - ny; }
        else { sx = nx; sy = ny; }
        Rect area = zoomRatio ? active : cropRect();
        int half = Math.max(area.width(), area.height()) / 16;
        int cx = area.left + (int) (sx * area.width()), cy = area.top + (int) (sy * area.height());
        Rect spot = new Rect(Math.max(area.left, cx - half), Math.max(area.top, cy - half),
                Math.min(area.right, cx + half), Math.min(area.bottom, cy + half));
        spot.offset(-active.left, -active.top); // regions count from the active area's corner
        MeteringRectangle[] regions = {new MeteringRectangle(spot, MeteringRectangle.METERING_WEIGHT_MAX - 1)};
        try {
            session.stopRepeating();
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_CANCEL);
            session.capture(preview.build(), null, handler);
            Integer maxAf = chars.get(CameraCharacteristics.CONTROL_MAX_REGIONS_AF);
            Integer maxAe = chars.get(CameraCharacteristics.CONTROL_MAX_REGIONS_AE);
            if (maxAf != null && maxAf > 0) preview.set(CaptureRequest.CONTROL_AF_REGIONS, regions);
            if (maxAe != null && maxAe > 0) preview.set(CaptureRequest.CONTROL_AE_REGIONS, regions);
            preview.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_AUTO);
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_START);
            session.capture(preview.build(), null, handler);
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_IDLE);
            repeat();
        } catch (CameraAccessException | IllegalStateException ignored) {
        }
    }

    // ----- Taking the photo -----

    /** Focus is locked on the page first (up to ~2 s), then the full-size photo is taken. */
    private void shoot() {
        if (shooting || session == null || preview == null) return;
        shooting = true;
        shutter.setAlpha(0.5f);
        try {
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_START);
            focusAsked = SystemClock.elapsedRealtime();
            waitingFocus = true;
            session.capture(preview.build(), watcher, handler);
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_IDLE);
        } catch (CameraAccessException | IllegalStateException e) {
            waitingFocus = false;
            still();
        }
    }

    private void still() {
        try {
            if (camera == null || session == null || reader == null) { shotFailed(); return; }
            CaptureRequest.Builder b = camera.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
            b.addTarget(reader.getSurface());
            b.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO);
            b.set(CaptureRequest.CONTROL_AF_MODE, preview.get(CaptureRequest.CONTROL_AF_MODE));
            b.set(CaptureRequest.CONTROL_AF_REGIONS, preview.get(CaptureRequest.CONTROL_AF_REGIONS));
            b.set(CaptureRequest.CONTROL_AE_REGIONS, preview.get(CaptureRequest.CONTROL_AE_REGIONS));
            b.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON);
            applyZoom(b);
            applyTorch(b);
            b.set(CaptureRequest.JPEG_ORIENTATION, sensorTurn); // upright when the phone is held upright
            b.set(CaptureRequest.JPEG_QUALITY, (byte) 95);
            b.set(CaptureRequest.EDGE_MODE, CameraMetadata.EDGE_MODE_HIGH_QUALITY);
            b.set(CaptureRequest.NOISE_REDUCTION_MODE, CameraMetadata.NOISE_REDUCTION_MODE_HIGH_QUALITY);
            session.capture(b.build(), null, handler);
        } catch (CameraAccessException | IllegalStateException e) {
            shotFailed();
        }
    }

    private void shotFailed() {
        shooting = false;
        runOnUiThread(() -> shutter.setAlpha(1f));
        unlockFocus();
    }

    /** Back to watching the page: focus follows it again (a tapped spot is let go). */
    private void unlockFocus() {
        if (preview == null || session == null) return;
        try {
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_CANCEL);
            session.capture(preview.build(), null, handler);
            preview.set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_IDLE);
            preview.set(CaptureRequest.CONTROL_AF_REGIONS, null);
            preview.set(CaptureRequest.CONTROL_AE_REGIONS, null);
            preview.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
            repeat();
        } catch (CameraAccessException | IllegalStateException ignored) {
        }
    }

    private void saveShot(ImageReader r) {
        File file = new File(new File(getCacheDir(), "camera"), "page-" + System.currentTimeMillis() + ".jpg");
        try (Image image = r.acquireNextImage()) {
            if (image == null) return;
            ByteBuffer buffer = image.getPlanes()[0].getBuffer();
            byte[] bytes = new byte[buffer.remaining()];
            buffer.get(bytes);
            file.getParentFile().mkdirs();
            try (FileOutputStream out = new FileOutputStream(file)) {
                out.write(bytes);
            }
        } catch (IOException | IllegalStateException e) {
            shotFailed();
            return;
        }
        shooting = false;
        unlockFocus();
        Bitmap small = smallCopy(file);
        runOnUiThread(() -> {
            shots.add(file.getPath());
            lastShot = file;
            shutter.setAlpha(1f);
            reviewImage.setImageBitmap(small);
            review.setVisibility(View.VISIBLE);
            drawState();
        });
    }

    private Bitmap smallCopy(File file) {
        BitmapFactory.Options size = new BitmapFactory.Options();
        size.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(file.getPath(), size);
        BitmapFactory.Options o = new BitmapFactory.Options();
        int longest = Math.max(size.outWidth, size.outHeight);
        o.inSampleSize = 1;
        while (longest / (o.inSampleSize * 2) >= 1600) o.inSampleSize *= 2;
        Bitmap small = BitmapFactory.decodeFile(file.getPath(), o);
        // Turned the way the photo says (as the book page will be), so it looks the same as when it opens.
        int degrees = 0;
        try {
            int turn = new android.media.ExifInterface(file.getPath()).getAttributeInt(android.media.ExifInterface.TAG_ORIENTATION, 1);
            degrees = turn == 6 ? 90 : turn == 3 ? 180 : turn == 8 ? 270 : 0;
        } catch (IOException ignored) {
        }
        if (small == null || degrees == 0) return small;
        android.graphics.Matrix m = new android.graphics.Matrix();
        m.postRotate(degrees);
        return Bitmap.createBitmap(small, 0, 0, small.getWidth(), small.getHeight(), m, true);
    }

    private void retake() {
        if (lastShot != null) {
            shots.remove(lastShot.getPath());
            lastShot.delete();
            lastShot = null;
        }
        hideReview();
    }

    private void hideReview() {
        review.setVisibility(View.GONE);
        reviewImage.setImageBitmap(null);
        drawState();
    }

    @Override
    public void onBackPressed() {
        if (review.getVisibility() == View.VISIBLE) hideReview();
        else finishWithShots();
    }

    private void finishWithShots() {
        Intent result = new Intent().putStringArrayListExtra(EXTRA_SHOTS, new ArrayList<>(shots));
        setResult(shots.isEmpty() ? RESULT_CANCELED : RESULT_OK, result);
        finish();
    }
}

package app.ankicardminer.thor;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioPlaybackCaptureConfiguration;
import android.media.AudioRecord;
import android.media.projection.MediaProjection;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** Keeps the last few minutes of the game's sound, so a saved line can have its voice on the card. */
final class SoundKeeper {
    static final int RATE = 24000;
    private static final int SECONDS = 180;  // a line read slowly can still be saved with its voice (about 9 MB)
    private static final int QUIET = 150;  // a clip whose loudest moment is below this is silence

    private final short[] ring = new short[RATE * SECONDS];
    private long written;     // samples written since the start
    private long writtenAt;   // when the last sample was written
    private AudioRecord record;
    private volatile boolean running;

    /** Starts listening. Returns false if Android wouldn't allow it (e.g. no permission). */
    boolean start(MediaProjection projection) {
        try {
            AudioPlaybackCaptureConfiguration config = new AudioPlaybackCaptureConfiguration.Builder(projection)
                    .addMatchingUsage(AudioAttributes.USAGE_GAME)
                    .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                    .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                    .build();
            record = new AudioRecord.Builder()
                    .setAudioFormat(new AudioFormat.Builder()
                            .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                            .setSampleRate(RATE)
                            .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
                            .build())
                    .setBufferSizeInBytes(RATE * 2)
                    .setAudioPlaybackCaptureConfig(config)
                    .build();
            record.startRecording();
        } catch (SecurityException | UnsupportedOperationException | IllegalStateException | IllegalArgumentException e) {
            record = null;
            return false;
        }
        running = true;
        Thread thread = new Thread(this::listen, "game sound");
        thread.setDaemon(true);
        thread.start();
        return true;
    }

    boolean listening() {
        return running;
    }

    void stop() {
        running = false;
    }

    private void listen() {
        short[] chunk = new short[RATE / 10];
        while (running) {
            int got = record.read(chunk, 0, chunk.length);
            if (got <= 0) continue;
            synchronized (this) {
                for (int i = 0; i < got; i++) ring[(int) ((written + i) % ring.length)] = chunk[i];
                written += got;
                writtenAt = System.currentTimeMillis();
            }
        }
        try {
            record.stop();
        } catch (IllegalStateException ignored) {
        }
        record.release();
    }

    /** The sound between two times as a WAV file, or null if there's none or it's silent. */
    byte[] wav(long fromMs, long toMs) {
        short[] clip;
        synchronized (this) {
            if (written == 0) return null;
            long end = written - (writtenAt - toMs) * RATE / 1000;
            long start = written - (writtenAt - fromMs) * RATE / 1000;
            end = Math.min(end, written);
            start = Math.max(start, Math.max(0, written - ring.length));
            if (end - start < RATE / 4) return null;
            clip = new short[(int) (end - start)];
            for (int i = 0; i < clip.length; i++) clip[i] = ring[(int) ((start + i) % ring.length)];
        }
        int loudest = 0;
        for (short s : clip) loudest = Math.max(loudest, Math.abs((int) s));
        if (loudest < QUIET) return null;
        ByteBuffer data = ByteBuffer.allocate(44 + clip.length * 2).order(ByteOrder.LITTLE_ENDIAN);
        data.put("RIFF".getBytes()).putInt(36 + clip.length * 2).put("WAVE".getBytes());
        data.put("fmt ".getBytes()).putInt(16).putShort((short) 1).putShort((short) 1)
                .putInt(RATE).putInt(RATE * 2).putShort((short) 2).putShort((short) 16);
        data.put("data".getBytes()).putInt(clip.length * 2);
        for (short s : clip) data.putShort(s);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(data.array(), 0, data.position());
        return out.toByteArray();
    }
}

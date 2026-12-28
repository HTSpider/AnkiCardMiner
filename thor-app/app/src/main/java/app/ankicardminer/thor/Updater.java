package app.ankicardminer.thor;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Keeps this app up to date by itself, with or without the PC. Each hello from the PC says which version it has, and
 * on its own the app looks at the newest phone release on GitHub (at most every 3 hours, tagged phone-<versionCode>). When
 * either is newer, it's downloaded quietly and Android's installer opens the next time the app is on screen (once per
 * version, so it never nags). Only the very first install needs the QR code on the PC.
 */
final class Updater {
    private static volatile boolean downloading = false;

    private Updater() {}

    static long ownVersion(Context context) {
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            return info.getLongVersionCode();
        } catch (PackageManager.NameNotFoundException e) {
            return 0;
        }
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("update", Context.MODE_PRIVATE);
    }

    private static File file(Context context, long version) {
        return new File(new File(context.getCacheDir(), "to-anki"), "update-" + version + ".apk");
    }

    /** From PcLink's hello (a background thread): the PC has `version` at http://host:DOOR_PORT/phone/app.apk. */
    static void heard(Context context, String host, long version) {
        fetch(context, version, "http://" + host + ":" + PcLink.DOOR_PORT + "/phone/app.apk");
    }

    static final String RELEASES = "https://api.github.com/repos/HTSpider/AnkiCardMiner/releases?per_page=20";
    private static final long CHECK_EVERY = 3 * 60 * 60 * 1000L;

    /** With the app opened: asks GitHub for the newest phone release, in the background (no PC needed). */
    static void checkOnline(Context context) {
        SharedPreferences prefs = prefs(context);
        long now = System.currentTimeMillis();
        if (downloading || now - prefs.getLong("checkedAt", 0) < CHECK_EVERY) return;
        prefs.edit().putLong("checkedAt", now).apply();
        Context app = context.getApplicationContext();
        new Thread(() -> {
            try {
                HttpURLConnection connection = (HttpURLConnection) new URL(RELEASES).openConnection();
                connection.setConnectTimeout(8000);
                connection.setReadTimeout(15000);
                connection.setRequestProperty("Accept", "application/vnd.github+json");
                connection.setRequestProperty("User-Agent", "AnkiCardMiner-phone");
                String body;
                try (InputStream in = connection.getInputStream()) {
                    if (connection.getResponseCode() != 200) return;
                    body = new String(readAll(in), java.nio.charset.StandardCharsets.UTF_8);
                } finally {
                    connection.disconnect();
                }
                // Newest first; the first phone-<versionCode> one that isn't a draft (other releases are left alone).
                org.json.JSONArray releases = new org.json.JSONArray(body);
                org.json.JSONObject release = null;
                for (int i = 0; i < releases.length() && release == null; i++) {
                    org.json.JSONObject r = releases.getJSONObject(i);
                    if (r.optString("tag_name").startsWith("phone-") && !r.optBoolean("draft")) release = r;
                }
                if (release == null) return;
                long version = Long.parseLong(release.optString("tag_name").substring(6));
                org.json.JSONArray assets = release.optJSONArray("assets");
                if (assets == null) return;
                for (int i = 0; i < assets.length(); i++) {
                    org.json.JSONObject asset = assets.getJSONObject(i);
                    if (asset.optString("name").endsWith(".apk")) {
                        fetch(app, version, asset.optString("browser_download_url"));
                        return;
                    }
                }
            } catch (Exception ignored) {
                // offline or GitHub busy: next time the app opens after CHECK_EVERY
            }
        }, "update-check").start();
    }

    private static byte[] readAll(InputStream in) throws IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buffer = new byte[1 << 14];
        for (int n; (n = in.read(buffer)) > 0; ) out.write(buffer, 0, n);
        return out.toByteArray();
    }

    /** Downloads `version` from `from` unless it's not newer or already here, then offers it when on screen. */
    private static void fetch(Context context, long version, String from) {
        if (version <= ownVersion(context) || downloading) return;
        File apk = file(context, version);
        if (!apk.isFile()) {
            downloading = true;
            try {
                download(from, apk);
            } catch (IOException e) {
                apk.delete();
                return;
            } finally {
                downloading = false;
            }
        }
        prefs(context).edit().putLong("ready", version).apply();
        MainActivity shown = MainActivity.onScreen;
        if (shown != null) shown.runOnUiThread(() -> offer(shown));
    }

    private static void download(String from, File to) throws IOException {
        to.getParentFile().mkdirs();
        File part = new File(to.getPath() + ".part");
        HttpURLConnection connection = (HttpURLConnection) new URL(from).openConnection();
        connection.setConnectTimeout(8000);
        connection.setReadTimeout(30000);
        connection.setRequestProperty("User-Agent", "AnkiCardMiner-phone");
        long expected;
        try (InputStream in = connection.getInputStream(); FileOutputStream out = new FileOutputStream(part)) {
            if (connection.getResponseCode() != 200) throw new IOException("answered " + connection.getResponseCode());
            expected = connection.getContentLengthLong();
            byte[] buffer = new byte[1 << 16];
            for (int n; (n = in.read(buffer)) > 0; ) out.write(buffer, 0, n);
        } finally {
            connection.disconnect();
        }
        if (expected > 0 && part.length() != expected) { part.delete(); throw new IOException("cut short"); }
        if (!part.renameTo(to)) throw new IOException("couldn't keep it");
    }

    /** With the app on screen: opens Android's installer for a downloaded newer version (once per version). */
    static void offer(Activity activity) {
        SharedPreferences prefs = prefs(activity);
        long ready = prefs.getLong("ready", 0);
        long own = ownVersion(activity);
        // Already updated: tidy up what's left.
        if (ready <= own) {
            File[] old = new File(activity.getCacheDir(), "to-anki").listFiles((dir, name) -> name.startsWith("update-"));
            if (old != null) for (File f : old) f.delete();
            return;
        }
        File apk = file(activity, ready);
        if (!apk.isFile() || prefs.getLong("offered", 0) == ready) return;
        prefs.edit().putLong("offered", ready).apply();
        Intent install = new Intent(Intent.ACTION_VIEW)
                .setDataAndType(FileShare.uri(apk), "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            activity.startActivity(install);
        } catch (RuntimeException ignored) {
        }
    }
}

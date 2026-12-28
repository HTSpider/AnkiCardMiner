package app.ankicardminer.thor;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.wifi.WifiManager;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Finds Anki Card Miner on the PC and talks to it. The Thor works without it: saved lines wait on the Thor and go to
 * Anki Card Miner whenever it can be reached, and the PC shares its Anki setup and names.
 */
final class PcLink {
    static final int FIND_PORT = 8771;
    static final int DOOR_PORT = 8772;
    static final String EMULATOR_HOST = "10.0.2.2";  // the PC, as seen from Android's emulator
    private static final byte[] FIND_ASK = "ankicardminer?".getBytes(StandardCharsets.US_ASCII);
    private static final long HELLO_EVERY = 4000;

    private static PcLink instance;

    private final Context context;
    private final SharedPreferences prefs;
    private final File queue;
    volatile String address;
    volatile String pcName;
    volatile String game;
    private String pcGame;  // the game last named by the PC: a change there is followed here
    volatile String deck;
    volatile long lastReached;
    volatile boolean looking = true;
    private volatile String pcBooks;  // the PC's book pages version, from its last hello
    private String syncedBooks;  // ...as it was after the last swap
    /** Told when book pages changed here because of the PC (to show them). */
    volatile Runnable onBooks;

    static synchronized PcLink get(Context context) {
        if (instance == null) instance = new PcLink(context.getApplicationContext());
        return instance;
    }

    private PcLink(Context context) {
        this.context = context;
        prefs = context.getSharedPreferences("link", Context.MODE_PRIVATE);
        address = prefs.getString("pc", null);
        game = prefs.getString("game", null);
        pcGame = prefs.getString("pcGame", null);
        queue = new File(context.getFilesDir(), "queue");
        queue.mkdirs();
        syncedBooks = prefs.getString("syncedBooks", null);
        // A change to the book pages goes to the PC straight away when it's there.
        Books.get(context).listener = () -> {
            if (linked()) background(this::syncBooks, "send books");
        };
        Thread thread = new Thread(this::keepInTouch, "pc link");
        thread.setDaemon(true);
        thread.start();
    }

    boolean linked() {
        return System.currentTimeMillis() - lastReached < HELLO_EVERY * 3;
    }

    int waiting() {
        String[] names = queue.list();
        return names == null ? 0 : names.length;
    }

    private void keepInTouch() {
        int missed = 0;
        while (true) {
            boolean reached = address != null && hello(address);
            if (!reached) {
                missed++;
                if (address == null || missed >= 2) {
                    String found = find();
                    if (found != null && hello(found)) {
                        address = found;
                        prefs.edit().putString("pc", found).apply();
                        reached = true;
                    }
                }
            }
            looking = false;  // "looking…" only until the first try is over; after that it's found or not found
            if (reached) {
                missed = 0;
                sendWaiting();
                syncBooks();
            }
            sleep(reached ? HELLO_EVERY : HELLO_EVERY / 2);
        }
    }

    private boolean hello(String host) {
        try {
            JSONObject reply = post(host, "/thor/hello", new JSONObject(), 2500);
            if (!"ankicardminer".equals(reply.optString("app"))) return false;
            pcName = reply.optString("pc", null);
            String named = reply.optString("game", null);
            if (named != null && !named.equals(pcGame)) {  // changed on the PC (or first link): follow it
                pcGame = named;
                game = named;
                prefs.edit().putString("game", game).putString("pcGame", pcGame).apply();
            }
            deck = reply.optString("deck", deck);
            pcBooks = reply.optString("books", null);
            JSONObject setup = reply.optJSONObject("setup");
            if (setup != null) Local.saveSetup(context, setup, reply.optJSONArray("names"));
            lastReached = System.currentTimeMillis();
            long appVersion = reply.optLong("appVersion", 0);
            if (appVersion > 0) background(() -> Updater.heard(context, host, appVersion), "update");
            return true;
        } catch (IOException | JSONException e) {
            return false;
        }
    }

    /** Calls out on the Wi-Fi for the PC. Returns its address, or null. */
    private String find() {
        Set<String> places = new LinkedHashSet<>();
        places.add("255.255.255.255");
        try {
            WifiManager wifi = (WifiManager) context.getSystemService(Context.WIFI_SERVICE);
            android.net.DhcpInfo dhcp = wifi.getDhcpInfo();
            if (dhcp != null && dhcp.ipAddress != 0) {
                int broadcast = (dhcp.ipAddress & dhcp.netmask) | ~dhcp.netmask;
                if (dhcp.netmask == 0) broadcast = dhcp.ipAddress | 0xFF000000;
                places.add(String.format("%d.%d.%d.%d", broadcast & 0xFF, (broadcast >> 8) & 0xFF, (broadcast >> 16) & 0xFF, (broadcast >>> 24) & 0xFF));
            }
        } catch (RuntimeException ignored) {
        }
        try (DatagramSocket socket = new DatagramSocket()) {
            socket.setBroadcast(true);
            socket.setSoTimeout(1500);
            for (String place : places) {
                socket.send(new DatagramPacket(FIND_ASK, FIND_ASK.length, InetAddress.getByName(place), FIND_PORT));
            }
            byte[] buffer = new byte[512];
            DatagramPacket answer = new DatagramPacket(buffer, buffer.length);
            socket.receive(answer);
            JSONObject reply = new JSONObject(new String(answer.getData(), 0, answer.getLength(), StandardCharsets.UTF_8));
            if ("ankicardminer".equals(reply.optString("app"))) return answer.getAddress().getHostAddress();
        } catch (SocketTimeoutException ignored) {
        } catch (IOException | JSONException ignored) {
        }
        return looksLikeEmulator() ? EMULATOR_HOST : null;
    }

    static boolean looksLikeEmulator() {
        return Build.FINGERPRINT.contains("generic") || Build.HARDWARE.contains("ranchu") || Build.PRODUCT.contains("sdk");
    }

    /** A request to the PC. Throws if it can't be reached. */
    JSONObject post(String path, JSONObject body, int timeoutMs) throws IOException, JSONException {
        String host = address;
        if (host == null) throw new IOException("No PC yet");
        return post(host, path, body, timeoutMs);
    }

    private JSONObject post(String host, String path, JSONObject body, int timeoutMs) throws IOException, JSONException {
        body.put("port", ThorServer.PORT);
        body.put("device", Build.MODEL);
        body.put("kind", LaunchActivity.isPhone(context) ? "phone" : "thor");
        if (EMULATOR_HOST.equals(host)) body.put("reachAt", "127.0.0.1");  // the PC reaches the emulator through adb
        HttpURLConnection connection = (HttpURLConnection) new URL("http://" + host + ":" + DOOR_PORT + path).openConnection();
        connection.setConnectTimeout(Math.min(timeoutMs, 3000));
        connection.setReadTimeout(timeoutMs);
        connection.setRequestMethod("POST");
        connection.setDoOutput(true);
        connection.setRequestProperty("Content-Type", "application/json");
        byte[] data = body.toString().getBytes(StandardCharsets.UTF_8);
        connection.setFixedLengthStreamingMode(data.length);
        try (OutputStream out = connection.getOutputStream()) {
            out.write(data);
        }
        if (connection.getResponseCode() != 200) throw new IOException("PC answered " + connection.getResponseCode());
        try (InputStream in = connection.getInputStream()) {
            return new JSONObject(readAll(in));
        } finally {
            connection.disconnect();
        }
    }

    /** Sends a saved line to Anki Card Miner in the background; it waits here while the PC can't be reached. */
    void share(JSONObject line) {
        String name = line.optLong("savedAt", System.currentTimeMillis()) + (line.has("path") ? "_" + System.nanoTime() % 100000 : "");
        try (FileOutputStream out = new FileOutputStream(new File(queue, name + ".json"))) {
            out.write(line.toString().getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            return;
        }
        if (linked()) {
            Thread send = new Thread(this::sendWaiting, "send lines");
            send.setDaemon(true);
            send.start();
        }
    }

    private synchronized void sendWaiting() {
        File[] files = queue.listFiles();
        if (files == null || files.length == 0) return;
        List<File> sorted = new ArrayList<>(Arrays.asList(files));
        sorted.sort((a, b) -> a.getName().compareTo(b.getName()));
        for (File file : sorted) {
            try {
                JSONObject line = new JSONObject(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8));
                post(line.optString("path", "/thor/line"), line, 30000);  // bubbles from book pages go to /book/line
                file.delete();  // sent; a line the PC refused (e.g. no Japanese) would be refused again
            } catch (JSONException e) {
                file.delete();
            } catch (IOException e) {
                return;  // the PC went away; try again later
            }
        }
    }

    // ----- Book pages -----

    /**
     * Swaps book pages with the PC: both send all their records and keep the newer of each, then photos either side
     * lacks are sent across. Only when something changed here, or the PC says its pages changed.
     */
    synchronized void syncBooks() {
        Books books = Books.get(context);
        boolean needPhotos = !books.missingPhotos().isEmpty();
        if (!books.changed && pcBooks != null && pcBooks.equals(syncedBooks) && !needPhotos) return;
        try {
            int edits = books.edits;
            JSONObject reply = post("/book/sync", new JSONObject().put("books", books.bookRecords()).put("pages", books.pageRecords()), 30000);
            if (!reply.has("version")) return;  // an older Anki Card Miner on the PC, with no book pages
            boolean shown = books.merge(reply.optJSONArray("books"), reply.optJSONArray("pages"));
            if (books.edits == edits) {
                books.changed = false;
                books.save();
            }
            syncedBooks = reply.getString("version");
            pcBooks = syncedBooks;
            prefs.edit().putString("syncedBooks", syncedBooks).apply();
            JSONArray need = reply.optJSONArray("need");
            for (int i = 0; need != null && i < need.length(); i++) {
                File photo = books.photoFile(need.getString(i));
                if (!photo.exists()) continue;
                post("/book/photo", new JSONObject().put("id", need.getString(i)).put("photo", Screen.base64(Files.readAllBytes(photo.toPath()))), 60000);
            }
            for (String id : books.missingPhotos()) {
                JSONObject got = post("/book/get-photo", new JSONObject().put("id", id), 60000);
                if (got.has("photo") && books.takePhoto(id, android.util.Base64.decode(got.getString("photo"), android.util.Base64.DEFAULT))) shown = true;
            }
            Runnable show = onBooks;
            if (shown && show != null) show.run();
        } catch (IOException | JSONException ignored) {
            // the PC went away; the next hello tries again
        }
    }

    private static void background(Runnable work, String name) {
        Thread thread = new Thread(work, name);
        thread.setDaemon(true);
        thread.start();
    }

    void setGame(String name) {
        game = name;
        prefs.edit().putString("game", name).apply();
    }

    static String readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[16384];
        int got;
        while ((got = in.read(buffer)) > 0) out.write(buffer, 0, got);
        return out.toString("UTF-8");
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }
}

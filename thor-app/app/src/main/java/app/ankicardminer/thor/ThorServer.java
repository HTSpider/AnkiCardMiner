package app.ankicardminer.thor;

import android.graphics.Bitmap;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

/**
 * What the PC asks the Thor for: /top.mjpg (the top screen as live video, for the PC's live view)
 * and /read (the line on the top screen now, for Save line on the PC). Only the linked PC may ask.
 */
final class ThorServer {
    static final int PORT = 8790;
    private static final int LIVE_WIDTH = 960;
    private static final long LIVE_GAP = 1000 / 20;  // at most 20 pictures a second

    interface ReadNow {
        JSONObject read();
    }

    private final Screen screen;
    private final PcLink link;
    private final ReadNow readNow;
    private ServerSocket server;
    private volatile boolean running;

    ThorServer(Screen screen, PcLink link, ReadNow readNow) {
        this.screen = screen;
        this.link = link;
        this.readNow = readNow;
    }

    void start() {
        try {
            server = new ServerSocket(PORT);
        } catch (IOException e) {
            return;
        }
        running = true;
        Thread thread = new Thread(() -> {
            while (running) {
                try {
                    Socket client = server.accept();
                    Thread worker = new Thread(() -> answer(client), "pc request");
                    worker.setDaemon(true);
                    worker.start();
                } catch (IOException e) {
                    if (!running) return;
                }
            }
        }, "thor server");
        thread.setDaemon(true);
        thread.start();
    }

    void stop() {
        running = false;
        try {
            if (server != null) server.close();
        } catch (IOException ignored) {
        }
    }

    private boolean allowed(InetAddress from) {
        if (from.isLoopbackAddress()) return true;  // the emulator, reached through adb
        String pc = link.address;
        return pc != null && pc.equals(from.getHostAddress());
    }

    private void answer(Socket client) {
        try (Socket socket = client) {
            socket.setSoTimeout(15000);
            BufferedReader in = new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
            String request = in.readLine();
            if (request == null) return;
            String line;
            while ((line = in.readLine()) != null && !line.isEmpty()) {
                // headers aren't needed
            }
            OutputStream out = socket.getOutputStream();
            String[] parts = request.split(" ");
            String path = parts.length > 1 ? parts[1] : "/";
            if (!allowed(socket.getInetAddress())) {
                out.write("HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                return;
            }
            if (path.startsWith("/top.mjpg")) {
                live(out);
            } else if (path.startsWith("/read")) {
                byte[] body = readNow.read().toString().getBytes(StandardCharsets.UTF_8);
                out.write(("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + body.length
                        + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                out.write(body);
            } else {
                out.write("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
            }
            out.flush();
        } catch (IOException ignored) {
            // the PC closed the live view
        }
    }

    private void live(OutputStream out) throws IOException {
        out.write(("HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\n"
                + "Cache-Control: no-store\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        long shown = 0;
        long last = 0;
        while (running) {
            Bitmap picture = screen.waitNewer(shown, 1000);
            if (picture == null) {
                if (screen.get() == null) continue;
                picture = screen.get();  // a still game still shows, about once a second
            }
            shown = screen.number();
            long wait = LIVE_GAP - (System.currentTimeMillis() - last);
            if (wait > 0) {
                try {
                    Thread.sleep(wait);
                } catch (InterruptedException e) {
                    return;
                }
            }
            last = System.currentTimeMillis();
            byte[] jpeg = Screen.jpeg(picture, LIVE_WIDTH, 75);
            out.write(("--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + jpeg.length + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            out.write(jpeg);
            out.write("\r\n".getBytes(StandardCharsets.US_ASCII));
            out.flush();
        }
    }
}

"""Step 5: receives the console's screens directly from NTR, with no viewer program.

The protocol details come from the open-source Snickerstream viewer (include/ntr.au3).
"""
import io
import socket
import threading
import time

from PIL import Image

CONSOLE_IP = ""  # set in Settings > Game
COMMAND_PORT = 8000
VIDEO_PORT = 8001
TOP, BOTTOM = "top", "bottom"
STARTUP_WAIT = 3  # seconds NTR needs before it starts sending pictures
RECENT = 2  # a picture newer than this many seconds means the stream is alive


def start_packet(top_priority=True, priority_factor=5, quality=90, qos=20):
    """The 84-byte "start remote play" command."""
    packet = bytearray(84)
    packet[0:16] = bytes.fromhex("78563412B80B00000000000085030000")
    packet[0x10] = priority_factor
    packet[0x11] = 1 if top_priority else 0
    packet[0x14] = quality
    packet[0x1A] = qos * 2  # NTR expects double the intended value
    return bytes(packet)


def send_start(ip=None, port=COMMAND_PORT, wait=STARTUP_WAIT):
    """Asks NTR to start streaming. NTR expects a disconnect, a wait, then a reconnect."""
    ip = ip or CONSOLE_IP
    if not ip:
        raise OSError("No console address in Settings")
    with socket.create_connection((ip, port), timeout=5) as connection:
        connection.sendall(start_packet())
    time.sleep(wait)
    with socket.create_connection((ip, port), timeout=5):
        pass


def console_answers(ip=None, port=COMMAND_PORT):
    """True if NTR is running on the console. Only connects, sends nothing."""
    ip = ip or CONSOLE_IP
    if not ip:
        return False
    try:
        with socket.create_connection((ip, port), timeout=1.5):
            return True
    except OSError:
        return False


class Assembler:
    """Joins the small network packets of one screen back into a whole JPEG picture."""

    def __init__(self):
        self.frame = None
        self.expected = 0
        self.parts = []

    def add(self, packet):
        """Returns finished JPEG bytes, or None. A lost packet drops only that picture."""
        frame, flags, number = packet[0], packet[1], packet[3]
        if number == 0:
            self.frame, self.expected, self.parts = frame, 0, []
        if frame != self.frame or number != self.expected:
            self.frame = None
            return None
        self.parts.append(packet[4:])
        self.expected = (self.expected + 1) & 0xFF
        if flags >> 4 != 1:
            return None
        picture = b"".join(self.parts)
        self.frame = None
        return picture if picture.endswith(b"\xff\xd9") else None


def decode(jpeg):
    """NTR sends pictures lying on their side, so turn them upright."""
    return Image.open(io.BytesIO(jpeg)).convert("RGB").transpose(Image.ROTATE_90)


class Stream:
    def __init__(self, port=VIDEO_PORT):
        self.port = port
        self.socket = None
        self.latest = {TOP: None, BOTTOM: None}
        self.times = {TOP: [], BOTTOM: []}
        self.lock = threading.Lock()
        self.fresh = threading.Condition(self.lock)  # woken each time a new picture arrives
        self.running = False
        self.thread = None

    def listen(self):
        """Starts listening. Returns False if another program, like the viewer, has the port."""
        if self.running:
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
        try:
            sock.bind(("0.0.0.0", self.port))
        except OSError:
            sock.close()
            return False
        sock.settimeout(0.5)
        self.socket = sock
        self.running = True
        self.thread = threading.Thread(target=self._receive, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        """Stops listening and frees the video port for another program."""
        self.running = False
        if self.thread:
            self.thread.join(2)
            self.thread = None

    def _receive(self):
        assemblers = {TOP: Assembler(), BOTTOM: Assembler()}
        while self.running:
            try:
                packet = self.socket.recv(2048)
            except socket.timeout:
                continue
            except OSError:
                # Windows can report an error for one packet; the socket is still usable.
                continue
            if len(packet) <= 4:
                continue
            screen = TOP if packet[1] & 0x0F == 1 else BOTTOM
            picture = assemblers[screen].add(packet)
            if picture is None:
                continue
            now = time.time()
            with self.lock:
                self.latest[screen] = (now, picture)
                self.times[screen] = [t for t in self.times[screen] if now - t < 2] + [now]
                self.fresh.notify_all()
        self.socket.close()

    def alive(self):
        with self.lock:
            return any(item and time.time() - item[0] < RECENT for item in self.latest.values())

    def frames_per_second(self, screen=TOP):
        now = time.time()
        with self.lock:
            return sum(now - t < 2 for t in self.times[screen]) / 2

    def jpeg(self, screen=TOP):
        """The newest picture of a screen as the console sent it, or None if there isn't a recent one."""
        with self.lock:
            item = self.latest[screen]
        if not item or time.time() - item[0] > RECENT:
            return None
        return item[1]

    def next_jpeg(self, screen, after, wait=1.0):
        """Waits for a picture newer than `after` (a time). Returns (time, jpeg) or None."""
        with self.lock:
            self.fresh.wait_for(lambda: self.latest[screen] and self.latest[screen][0] > after, wait)
            item = self.latest[screen]
        if not item or item[0] <= after:
            return None
        return item

    def picture(self, screen=TOP):
        """The newest picture of a screen if it's recent, otherwise None."""
        with self.lock:
            item = self.latest[screen]
        if not item or time.time() - item[0] > RECENT:
            return None
        return decode(item[1])


class LiveView:
    """Serves the console's screen to the app as a smooth video (MJPEG) on a private local port,
    with every picture the console sends, turned upright."""

    def __init__(self, stream):
        self.stream = stream
        self.port = None

    def start(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        view = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                stream = view.stream  # the console can be changed in Settings while the app is open
                turn = getattr(stream, "decode", decode)
                screen = BOTTOM if self.path.startswith("/bottom") else TOP
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                shown = 0
                try:
                    while True:
                        item = stream.next_jpeg(screen, shown)
                        if item is None:
                            continue
                        shown = item[0]
                        out = io.BytesIO()
                        turn(item[1]).save(out, "JPEG", quality=90)
                        data = out.getvalue()
                        head = b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(data)
                        self.wfile.write(head + data + b"\r\n")
                        self.wfile.flush()
                except (ConnectionError, OSError):
                    pass  # the app closed the picture or switched screens

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return self.port

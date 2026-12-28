"""The AYN Thor. Its own app reads the top screen and talks to this app over Wi-Fi.

The Thor app finds this PC by calling out on the Wi-Fi (FIND_PORT), then sends its lines,
lookups and Add presses to the door (DOOR_PORT). The PC's live view pulls the Thor's top screen
from the Thor app (THOR_PORT), the same way the New 2DS XL's pictures come from NTR.
"""
import io
import ipaddress
import json
import os
import re
import socket
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

import error_log
from ntr import BOTTOM, RECENT, TOP

FIND_PORT = 8771
DOOR_PORT = 8772
THOR_PORT = 8790
FIND_ASK = b"ankicardminer?"
SEEN_FOR = 12  # seconds after the Thor's last word that it still counts as there
# Tests with the Android emulator only need this PC itself, which never asks the firewall.
LISTEN_ON = os.environ.get("ANKI_CARD_MINER_THOR_HOST", "0.0.0.0")
WANTED_FOR = 6  # seconds the live picture keeps coming after the last look at it


def nearby(address):
    """Only devices on your own network may use the door."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


PHONE_APK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "thor-app", "AnkiCardMinerThor.apk")


def phone_apk_version():
    """The version number of the app this PC hands out (0 when there's none): written next to it by build.cmd."""
    for place in (PHONE_APK[:-4] + ".json", os.path.join(os.path.dirname(PHONE_APK), "app", "build", "outputs", "apk", "release", "output-metadata.json")):
        try:
            if os.path.exists(PHONE_APK) and os.path.getmtime(place) >= os.path.getmtime(PHONE_APK) - 120:
                with open(place, encoding="utf-8") as f:
                    return int(json.load(f)["elements"][0]["versionCode"])
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass
    return 0


def wifi_address():
    """This PC's address on your home network (nothing is sent: it only asks which way out the PC would use)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.0.1", 9))
            address = s.getsockname()[0]
        return address if nearby(address) and not address.startswith("127.") else None
    except OSError:
        return None


class OnlyServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def handle_error(self, request, client_address):
        error_log.note_request()
        super().handle_error(request, client_address)


class Door:
    """Answers the Thor app, and the same app on a phone: `handle(path, body)` returns the reply. Always open."""

    def __init__(self, handle):
        self.handle = handle
        self.server = None
        self.finder = None
        self.address = None  # the Thor's address, from its last message
        self.port = THOR_PORT
        self.seen = 0
        self.name = None

    def open(self):
        if self.server:
            return True
        door = self

        class Handler(BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.do_GET(body=False)

            def do_GET(self, body=True):
                # The phone app itself, for the QR code in Settings > Manga Scanner (opened in the phone's browser).
                # Phone download managers may ask for the size first (HEAD) or fetch it in pieces (Range), and wait
                # forever at 100% when those aren't answered properly.
                if not nearby(self.client_address[0]) or self.path.split("?")[0] != "/phone/app.apk" or not os.path.exists(PHONE_APK):
                    self.send_error(404)
                    return
                with open(PHONE_APK, "rb") as f:
                    data = f.read()  # read at once, so a rebuild mid-download can't mix two versions
                start, end = 0, len(data) - 1
                wanted = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
                if wanted and (wanted.group(1) or wanted.group(2)):
                    if wanted.group(1):
                        start = int(wanted.group(1))
                        end = min(int(wanted.group(2)), end) if wanted.group(2) else end
                    else:
                        start = max(0, len(data) - int(wanted.group(2)))
                    if start > end:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{len(data)}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                else:
                    self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", 'attachment; filename="MangaScanner.apk"')
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                if body:
                    view = memoryview(data)[start:end + 1]
                    for at in range(0, len(view), 1 << 20):
                        self.wfile.write(view[at:at + (1 << 20)])
                    self.wfile.flush()
                self.close_connection = True

            def do_POST(self):
                client = self.client_address[0]
                if not nearby(client):
                    self.send_error(403)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                if length > 40_000_000:
                    self.send_error(413)
                    return
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                door.heard(client, body)
                try:
                    reply = door.handle(self.path, body)
                except Exception as problem:  # one bad request must never close the door
                    error_log.note("Phone or Thor request", problem)
                    reply = {"error": f"Something went wrong: {problem}"}
                if reply is None:
                    self.send_error(404)
                    return
                data = json.dumps(reply).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        try:
            self.server = OnlyServer((LISTEN_ON, DOOR_PORT), Handler)
        except OSError as problem:
            error_log.note("Phone and Thor link didn't open", problem)
            self.server = None
            return False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.finder = Finder()
        self.finder.start()
        return True

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.finder:
            self.finder.stop()
            self.finder = None

    def heard(self, client, body):
        if body.get("kind") == "phone":
            return  # the same app on a phone (book pages): it has no top screen to show
        # The emulator reaches the PC through adb, so it says where it can be reached instead.
        self.address = str(body.get("reachAt") or client)
        if body.get("port"):
            self.port = int(body["port"])
        self.name = body.get("device") or self.name
        self.seen = time.time()

    def there(self):
        return self.server is not None and time.time() - self.seen < SEEN_FOR

    def ask(self, path, timeout=8):
        """A request to the Thor app itself, e.g. /read for what's on its top screen now."""
        if not self.address:
            raise OSError("The Thor hasn't been in touch yet.")
        with urllib.request.urlopen(f"http://{self.address}:{self.port}{path}", timeout=timeout) as reply:
            return json.load(reply)


class Finder:
    """Replies when the Thor app calls out on the Wi-Fi looking for this PC."""

    def __init__(self):
        self.running = False
        self.sock = None

    def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((LISTEN_ON, FIND_PORT))
        except OSError as problem:
            error_log.note("Phone and Thor finder didn't open", problem)
            sock.close()
            return False
        sock.settimeout(0.5)
        self.sock, self.running = sock, True
        threading.Thread(target=self._answer, daemon=True).start()
        return True

    def stop(self):
        self.running = False

    def _answer(self):
        reply = json.dumps({"app": "ankicardminer", "port": DOOR_PORT, "name": socket.gethostname()}).encode()
        while self.running:
            try:
                data, sender = self.sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                continue
            if data.strip() == FIND_ASK and nearby(sender[0]):
                try:
                    self.sock.sendto(reply, sender)
                except OSError as problem:
                    error_log.note("Phone and Thor finder didn't answer", problem)
        self.sock.close()


def decode(jpeg):
    """The Thor sends its pictures upright already."""
    return Image.open(io.BytesIO(jpeg)).convert("RGB")


class ThorStream:
    """The Thor's top screen as pictures, pulled from the Thor app only while someone is looking.

    Works like ntr.Stream, so the live view and the status use it the same way.
    """

    decode = staticmethod(decode)

    def __init__(self, door):
        self.door = door
        self.latest = {TOP: None, BOTTOM: None}
        self.times = {TOP: [], BOTTOM: []}
        self.lock = threading.Lock()
        self.fresh = threading.Condition(self.lock)
        self.wanted = 0
        self.thread = None
        self.running = True

    def listen(self):
        return True

    def stop(self):
        self.running = False

    def want(self):
        self.wanted = time.time()
        if self.running and (self.thread is None or not self.thread.is_alive()) and self.door.there():
            self.thread = threading.Thread(target=self._pull, daemon=True)
            self.thread.start()

    def _pull(self):
        try:
            url = f"http://{self.door.address}:{self.door.port}/top.mjpg"
            with urllib.request.urlopen(url, timeout=5) as reply:
                while self.running and time.time() - self.wanted < WANTED_FOR:
                    length = None
                    while True:  # the part's headers, up to the blank line
                        line = reply.readline()
                        if not line:
                            return
                        line = line.strip()
                        if line.lower().startswith(b"content-length:"):
                            length = int(line.split(b":")[1])
                        elif not line and length is not None:
                            break
                    picture = reply.read(length)
                    now = time.time()
                    with self.lock:
                        self.latest[TOP] = (now, picture)
                        self.times[TOP] = [t for t in self.times[TOP] if now - t < 2] + [now]
                        self.fresh.notify_all()
        except (OSError, ValueError):
            pass  # the Thor went away or stopped sending; the next look tries again

    def alive(self):
        return self.door.there()

    def frames_per_second(self, screen=TOP):
        now = time.time()
        with self.lock:
            return sum(now - t < 2 for t in self.times[screen]) / 2

    def jpeg(self, screen=TOP):
        self.want()
        with self.lock:
            item = self.latest[screen]
        return item[1] if item and time.time() - item[0] < RECENT else None

    def next_jpeg(self, screen, after, wait=1.0):
        self.want()
        with self.lock:
            self.fresh.wait_for(lambda: self.latest[screen] and self.latest[screen][0] > after, wait)
            item = self.latest[screen]
        if not item or item[0] <= after:
            return None
        return item

    def picture(self, screen=TOP):
        jpeg = self.jpeg(screen)
        return decode(jpeg) if jpeg else None

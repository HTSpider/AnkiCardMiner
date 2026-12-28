"""Tests the AYN Thor link: a pretend Thor app talks to the door like the real one does."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import base64
import io
import json
import math
import socket
import struct
import tempfile
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageDraw

import thor
# Spare ports, so the test never meets a copy of the app that's open.
thor.DOOR_PORT, thor.FIND_PORT = 18772, 18771
import app

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


def post(path, body):
    request = urllib.request.Request(f"http://127.0.0.1:{thor.DOOR_PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.load(reply)


def png_b64(colour):
    image = Image.new("RGB", (1920, 1080), colour)
    ImageDraw.Draw(image).rectangle((100, 800, 1800, 1050), fill=(20, 20, 60))
    out = io.BytesIO()
    image.save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


def wav_b64(seconds=1.5):
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(24000)
        file.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 24000 * 2 * math.pi * 440))) for i in range(int(24000 * seconds))))
    return base64.b64encode(out.getvalue()).decode()


# ----- A pretend Thor app: /read for what's on its top screen, /top.mjpg for the live picture -----
frame = base64.b64decode(png_b64((40, 120, 200)))


class FakeThor(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/read":
            data = json.dumps({"text": "ゆうしゃよ\nまおうを たおすのだ", "picture": png_b64((200, 80, 40)), "audio": wav_b64(),
                               "lineId": "read-1", "game": "Dragon Quest V"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/top.mjpg":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                for _ in range(60):
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(frame) + frame + b"\r\n")
                    self.wfile.flush()
                    time.sleep(1 / 30)
            except OSError:
                pass
            return
        self.send_error(404)


fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeThor)
fake.daemon_threads = True
threading.Thread(target=fake.serve_forever, daemon=True).start()
fake_port = fake.server_address[1]

temp = Path(tempfile.mkdtemp())
for name in ("KNOWN_FILE", "CHATS_FILE", "SETTINGS_FILE", "MEANINGS_FILE", "CHOICES_FILE", "NOTES_FILE", "GRAMMAR_FILE"):
    setattr(app, name, temp / Path(getattr(app, name)).name)
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
app.USER_DATA = temp
api = app.Api()
api.history = []

# ----- Choosing the Thor opens the door -----
check("Only your own network may use the door", thor.nearby("192.168.1.30") and thor.nearby("127.0.0.1") and not thor.nearby("8.8.8.8"))
check("The New 2DS XL is the console to begin with", api.status()["consoleKind"] == "2ds")
api.set_console_kind("thor")
api.check_connection()
check("Choosing the Thor is remembered", app.read_json(app.SETTINGS_FILE, {}).get("consoleKind") == "thor" and api.settings_info()["consoleKind"] == "thor")
check("Before the Thor is in touch it isn't found", api.status()["link"] == "no_console", api.status()["link"])

# ----- The Thor app finds the PC on the Wi-Fi -----
finder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
finder.settimeout(3)
finder.sendto(thor.FIND_ASK, ("127.0.0.1", thor.FIND_PORT))
answer = json.loads(finder.recvfrom(512)[0])
check("The PC answers the Thor's call", answer.get("app") == "ankicardminer" and answer.get("port") == thor.DOOR_PORT, answer)

hello = post("/thor/hello", {"port": fake_port, "device": "AYN Thor"})
api.set_game("Dragon Quest V")
check("Hello tells the Thor the game and deck", hello.get("app") == "ankicardminer" and hello.get("deck"), hello)
api.check_connection()
check("Once the Thor is in touch it shows as the console", api.status()["link"] == "streaming", api.status()["link"])

# ----- Looking up the line on the Thor's screen -----
looked = post("/thor/lookup", {"text": "まおうを たおすのだ"})
check("Lookup splits the line into words with meanings", any(row["options"] for row in looked["rows"]),
      [row["text"] for row in looked["rows"]])
check("Hello shares the Anki setup and names, for cards made on the Thor",
      hello.get("setup", {}).get("noteType") and "word" in hello["setup"].get("fields", {}) and isinstance(hello.get("names"), list))

# ----- Grammar for a line kept on the Thor (Claude is stood in for) -----
asked = []
real_ask = api._ask_grammar
api._ask_grammar = lambda sentence: asked.append(sentence) or [{"pattern": "〜のだ", "in_line": "のだ", "meaning": "explains",
                                                                "explanation": "x", "example_japanese": "y", "example_english": "z"}]
first = post("/thor/grammar", {"sentence": "まおうを たおすのだ"})
again = post("/thor/grammar", {"sentence": "まおうを たおすのだ"})
check("Grammar for a Thor line comes back as Claude found it", first.get("found", [{}])[0].get("pattern") == "〜のだ", first)
check("Each line is only asked about once", len(asked) == 1 and again == first, asked)
api._ask_grammar = real_ask

# ----- Save line on the Thor -----
saved = post("/thor/line", {"text": "せかいを すくって\nくれ", "picture": png_b64((10, 200, 10)), "audio": wav_b64(),
                            "lineId": "thor-1", "savedAt": time.time() * 1000})
item = next((h for h in api.history if h["file"] == saved.get("file")), None)
check("A line saved on the Thor is kept with its picture", item is not None and (app.CAPTURES / item["file"]).exists(), saved)
check("It's filed as a game line from the Thor", item and item["source"] == "game" and item["device"] == "thor" and item["game"] == "Dragon Quest V")
check("Its sound is kept as MP3", item and item.get("audio") and (app.CAPTURES / item["audio"]).stat().st_size > 1000)
picture = Image.open(app.CAPTURES / item["file"])
check("Its picture is made card-sized", picture.width == 960, picture.size)
again = post("/thor/line", {"text": "せかいを すくって\nくれ", "picture": png_b64((10, 200, 10)), "lineId": "thor-1"})
check("The same line sent twice is kept once", again.get("again") and sum(h.get("lineId") == "thor-1" for h in api.history) == 1)
check("A picture with no Japanese is refused", "error" in post("/thor/line", {"text": "HP 120", "picture": png_b64((0, 0, 0))}))
check("A name alone on the first line is the speaker", app.thor_speaker("村人\nこの先の森には魔物がいるぞ。") == ("村人", "この先の森には魔物がいるぞ。"))
check("A name before 「 is the speaker", app.thor_speaker("ルーク\n「行くぞ」") == ("ルーク", "「行くぞ」"))
check("A short line of speech isn't a name", app.thor_speaker("はい。\nそうです") == (None, "はい。そうです"))
check("Half-width ! from the Thor's reader isn't a word", "!" not in [r["text"] for r in post("/thor/lookup", {"text": "よくぞ来た!勇者よ"})["rows"]])
check("One line has no speaker", app.thor_speaker("まおうを たおすのだ") == (None, "まおうを たおすのだ"))
opened = api.open_capture(saved["file"])
check("A Thor line opens as it was read", opened.get("plain") == "せかいを すくって\nくれ" and opened.get("words"), opened.get("plain"))

# ----- Save line on the PC asks the Thor -----
read = api.read_screen("top")
check("Save line on the PC reads the Thor's screen", read.get("plain") == "ゆうしゃよ\nまおうを たおすのだ", read.get("error") or read.get("plain"))
check("That line goes into Lines too", api.history[0].get("lineId") == "read-1" and api.history[0].get("audio"))

# ----- The live view shows the Thor's top screen -----
view = api.live_view("top")
with urllib.request.urlopen(view["url"], timeout=10) as reply:
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        head += reply.read(1)
    length = int([line for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")][0].split(b":")[1])
    shown = Image.open(io.BytesIO(reply.read(length)))
check("The live view shows the Thor's screen the right way up", shown.size == (1920, 1080), shown.size)
time.sleep(1)
check("Frames a second are counted", api.status()["fps"] > 5, api.status()["fps"])

# ----- Back to the New 2DS XL: the door stays open for book pages from the phone -----
api.set_console_kind("2ds")
api.check_connection()
try:
    answered = post("/thor/hello", {"kind": "phone"}).get("app") == "ankicardminer"
except OSError:
    answered = False
check("Going back to the New 2DS XL keeps the door open for the phone's book pages", answered)
check("...but the live view goes back to the New 2DS XL", api.stream is api.ntr_stream)

print("ALL PASSED" if not failures else f"{failures} FAILED")
sys.exit(1 if failures else 0)

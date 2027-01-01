"""Kotatsu's manga pages: /manga-read with a stand-in for the reader, and manga cards with a made-up Anki. Light: it never
loads the real reader (test_manga_reader.py does). Every page is drawn here.
Run: .venv\\Scripts\\python.exe tests\\test_manga_page.py
"""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import base64
import io
import json
import socket
import tempfile
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock

import paths
paths.USER_DATA = Path(tempfile.mkdtemp())
(paths.USER_DATA / "names.json").write_text("[]", encoding="utf-8")

from PIL import Image

import anki
import font_match
import seanime
font_match.load_font = lambda path: ([], [])
import app
import manga_page
from manga_drawing import draw_page
from manga_reader import MangaReader

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail if not passed else "")


def free_port():
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        return spare.getsockname()[1]


def post(path, body, headers=None):
    request = urllib.request.Request(f"http://127.0.0.1:{seanime.PORT}{path}", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as problem:
        return problem.code


def packed(image, kind="PNG"):
    out = io.BytesIO()
    image.save(out, kind)
    return base64.b64encode(out.getvalue()).decode()


class StandIn(MangaReader):
    """Knows a text by how tall it is, takes its time, and isn't sure of anything else."""
    texts = {2: "いぬ", 3: "ねこだ", 4: "はしるよ", 5: "おはよう！", 6: "またあした…"}
    looks, slow = 0, 0

    def _open(self, download):
        return lambda image: "tapped!"

    def _look(self, images):
        time.sleep(self.slow)
        StandIn.looks += 1
        out = []
        for image in images:
            letters = round((image.height - 16) / 30)
            out.append((self.texts[letters], 0.99) if image.width < 80 and letters in self.texts else ("それでも、", 0.3))
        return out


anki.ANKI_URL = f"http://127.0.0.1:{free_port()}"  # closed for now
seanime.PORT = free_port()
app.translate = lambda text: "In English"
anki.fetch_audio = lambda word, reading: b"word sound"
api = app.Api()
check("the listener starts on a spare port", api._bridge.start())
check("nothing is loaded when the app opens", api.manga_reader.state == "off" and "torch" not in sys.modules and "manga_ocr" not in sys.modules)

# A web page can't use it.
page, drawn = draw_page([(700, 60, ["いぬ"]), (150, 80, ["ねこだ"]), (420, 500, ["はしるよ"]), (680, 900, ["おはよう！"])])
check("a web page is refused", post("/manga-read", {"picture": packed(page)}, {"Origin": "https://example.com"}) == 403)
check("and doesn't load the reader", api.manga_reader.state == "off")

# Reading.
api.manga_reader = StandIn()
answer = post("/manga-read", {"picture": packed(page)})
check("every bubble, in reading order", [b["text"] for b in answer["bubbles"]] == ["いぬ", "ねこだ", "はしるよ", "おはよう！"], answer)
centres = [((l + r) / 2 / 960, (t + b) / 2 / 1400) for l, t, r, b in drawn]
check("each box is round its own text", all(b["box"][0] < x < b["box"][2] and b["box"][1] < y < b["box"][3] for b, (x, y) in zip(answer["bubbles"], centres)), answer)
check("boxes are fractions", all(0 <= l < r <= 1 and 0 <= t < b <= 1 for l, t, r, b in (b["box"] for b in answer["bubbles"])))
check("a data: prefix is fine", post("/manga-read", {"picture": "data:image/png;base64," + packed(page)}) == answer)
for kind in ("JPEG", "WEBP", "GIF", "BMP", "AVIF"):
    got = post("/manga-read", {"picture": packed(page, kind)})
    check(f"{kind} works", [b["text"] for b in got.get("bubbles", [])] == ["いぬ", "ねこだ", "はしるよ", "おはよう！"], got)
spread, _ = draw_page([(1500, 700, ["いぬ"]), (1100, 100, ["ねこだ"]), (600, 60, ["はしるよ"]), (100, 800, ["おはよう！"])], size=(1920, 1400))
check("a spread's right page comes first", [b["text"] for b in post("/manga-read", {"picture": packed(spread)})["bubbles"]] == ["ねこだ", "いぬ", "はしるよ", "おはよう！"])
touching = [((700, 100, 800, 300), "a"), ((500, 200, 720, 420), "b"), ((100, 150, 300, 280), "c"), ((400, 700, 500, 900), "d")]
check("bubbles that overlap are read from the right", [t for _, t in manga_page.in_reading_order(touching[::-1], 960, 1400)] == list("abcd"))

# Nothing to read.
check("a page with no speech", post("/manga-read", {"picture": packed(draw_page([])[0])}) == {"bubbles": []})
check("white, black and tiny pages", [post("/manga-read", {"picture": packed(Image.new("RGB", size, colour))}) for size, colour in
      (((900, 1300), "white"), ((900, 1300), "black"), ((1, 1), "white"), ((3000, 20), "white"))] == [{"bubbles": []}] * 4)

# Pictures that can't be read.
whole = base64.b64decode(packed(page))
for name, body in (("no picture", {}), ("an empty one", {"picture": ""}), ("not base64", {"picture": "日本"}), ("not a picture", {"picture": "aGVsbG8="}),
                   ("a number", {"picture": 5}), ("half a picture", {"picture": base64.b64encode(whole[:len(whole) // 2]).decode()})):
    got = post("/manga-read", body)
    check(f"{name} says so", got == {"error": "The page's picture didn't come through.", "code": "picture"}, got)
for size in ((9500, 9500), (20000, 20000)):
    began = time.monotonic()
    got = post("/manga-read", {"picture": packed(Image.new("1", size, 1))})
    check(f"{size[0]} pixels each way is too big, said quickly", got == {"error": "That page is too big to read.", "code": "big"} and time.monotonic() - began < 5, got)
check("a big page is made smaller", max(manga_page.open_page(packed(Image.new("L", (4000, 6000), 255))).size) == manga_page.PAGE_LONGEST)
clear = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
check("see-through is white", manga_page.open_page(packed(clear)).getpixel((5, 5)) == (255, 255, 255))
check("the listener is still there", post("/manga-read", {"picture": packed(page)}) == answer)

# Two pages at once: one after the other, both right.
api.manga_reader.slow = 0.02
reading, most, real_read = [0], [0], manga_page.read_page


def watched(*args):
    reading[0] += 1
    most[0] = max(most[0], reading[0])
    try:
        return real_read(*args)
    finally:
        reading[0] -= 1


manga_page.read_page, got = watched, []
both = [threading.Thread(target=lambda: got.append(post("/manga-read", {"picture": packed(page)}))) for _ in range(2)]
for thread in both:
    thread.start()
for thread in both:
    thread.join()
manga_page.read_page = real_read
check("two pages at once are both right, one at a time", got == [answer, answer] and most == [1], most)

# Kotatsu hangs up: the page stops at the next bubble, and so does one still waiting its turn.
api.manga_reader.slow, manga_page.TOGETHER = 0.3, 1  # a look for each bubble, to stop between them


def ask_and_hang_up(until):
    body = json.dumps({"picture": packed(page)}).encode()
    line = socket.create_connection(("127.0.0.1", seanime.PORT))
    line.sendall(b"POST /manga-read HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
    until()
    line.close()


def first_look():
    end = time.monotonic() + 20
    while StandIn.looks == before and time.monotonic() < end:
        time.sleep(0.01)


before = StandIn.looks
ask_and_hang_up(first_look)
time.sleep(1.5)  # long enough for all four bubbles
check("hanging up stops the page at the next look", StandIn.looks - before in (1, 2) and not api._page_turn.locked(), StandIn.looks - before)
api._page_turn.acquire()
before = StandIn.looks
ask_and_hang_up(lambda: time.sleep(0.5))
time.sleep(0.5)
api._page_turn.release()
time.sleep(1)
check("a page waiting its turn is dropped too", StandIn.looks == before and not api._page_turn.locked(), StandIn.looks - before)
check("and the next page is read whole", post("/manga-read", {"picture": packed(page)}) == answer)

# It stops while the text is still being found too: after the bubbles, and before and after each of Windows' passes.
passes, real_lines, before = [], manga_page.find_lines, StandIn.looks


def stop_at(look):
    """Reads the page for someone who's gone the `look`th time it's checked. Gives back how many passes Windows made."""
    passes.clear()
    checks = iter(range(1, 1000))
    return api._read_manga_page({"picture": packed(page)}, lambda: next(checks) >= look).get("code"), len(passes)


manga_page.find_lines = lambda *args: passes.append(1) or real_lines(*args)
# Checks 1 and 2 are either side of the reader's load. Then: after the bubbles, after pass 1, before pass 2, after pass 2.
check("finding the text stops between its steps", [stop_at(look) for look in (1, 2, 3, 4, 5, 6)] == [("stopped", n) for n in (0, 0, 0, 1, 1, 2)]
      and StandIn.looks == before and not api._page_turn.locked())


def no_japanese(*args):
    raise RuntimeError("Windows can't read Japanese on this PC yet.")


manga_page.find_lines = no_japanese
check("Windows without Japanese has its own code", post("/manga-read", {"picture": packed(page)}).get("code") == "windows")
manga_page.find_lines = lambda *args: 1 / 0
check("anything unexpected is 'failed'", post("/manga-read", {"picture": packed(page)}).get("code") == "failed" and not api._page_turn.locked())
manga_page.find_lines, kept_reader = real_lines, api.manga_reader

# The reader isn't loaded for someone who's gone, and says so while it's still loading.
api.manga_reader = StandIn()
check("no first load once they've gone", stop_at(1)[0] == "stopped" and api.manga_reader.state == "off")
hold = threading.Event()
api.manga_reader._open = lambda download: hold.wait(20) and (lambda image: "tapped!")
reader_seconds, app.READER_SECONDS = app.READER_SECONDS, 0.2
got = post("/manga-read", {"picture": packed(page)})
check("still getting ready has its own code", got.get("code") == "loading" and got["error"], got)
hold.set()
app.READER_SECONDS, api.manga_reader = reader_seconds, kept_reader

# A page that takes too long is an error, never half a page.
most_seconds, app.PAGE_SECONDS = app.PAGE_SECONDS, 0.8
got = post("/manga-read", {"picture": packed(page)})
check("a page that takes too long says so", got == {"error": "That page took too long to read.", "code": "slow"}, got)
app.PAGE_SECONDS = most_seconds
check("and the one after is fine", post("/manga-read", {"picture": packed(page)}) == answer)
check("loading and one page fit in Kotatsu's 120 seconds", app.READER_SECONDS + app.PAGE_SECONDS < 120)

# A tap while a page is being read waits for the bubble under way and no more.
api.manga_reader.slow = 0.1
stop = threading.Event()


def keep_reading():
    while not stop.is_set():
        api.manga_reader._read_sure([Image.new("L", (46, 76), 255)])


page_thread = threading.Thread(target=keep_reading)
page_thread.start()
waited = []
for _ in range(8):
    time.sleep(0.13)
    before = StandIn.looks
    text = api.manga_reader.read(Image.new("L", (46, 76), 255))
    waited.append(StandIn.looks - before)
stop.set()
page_thread.join()
check("a tap waits for one bubble at most", max(waited) <= 1, waited)

# Taps read as they always have: the same picture, no settings of the page's, and the same tidying.
calls = []
tap = MangaReader()
tap._open = lambda download: lambda *args, **settings: calls.append((args, settings)) or " え!?... "
check("a tap's text is tidied as before", tap.read(Image.new("L", (9, 9))) == "え！？…")
check("and the reader is asked as before", len(calls) == 1 and calls[0][0][0].mode == "RGB" and calls[0][0][0].size == (9, 9) and not calls[0][1])

# A tap that goes wrong doesn't count as waiting afterwards, or no page would ever be read again.
def broken(image):
    raise OSError("the reader broke")


tap._open = lambda download: broken
tap.state = "off"
for name, picture in (("the reader breaks", Image.new("L", (9, 9))), ("its picture is no good", None)):
    try:
        tap.read(picture)
        raised = False
    except Exception:
        raised = True
    check(f"a tap where {name} stops waiting", raised and tap._taps == 0 and not tap.lock.locked())
tap._look = lambda images: [("いぬ", 0.9)]
after = []
reads = threading.Thread(target=lambda: after.append(tap._read_sure([None])), daemon=True)
reads.start()
reads.join(5)
check("and pages are still read", after == [[("いぬ", 0.9)]])

# Loading, for taps and pages: this PC's copy first. Only a tap may download it, when it's missing or only half here.
opened, copy = [], None  # the copy on this PC: None, "half" or "whole"


def find_copy(name, local_files_only=False):
    if not local_files_only:
        opened.append("ONLINE")
    if copy is None:
        raise FileNotFoundError("not on this PC")
    return copy


def open_reader(place="download"):
    opened.append(place)
    if place == "half":
        raise OSError("no file named model.safetensors")
    return lambda image: "tapped"


sys.modules["huggingface_hub"] = types.SimpleNamespace(snapshot_download=find_copy)
sys.modules["manga_ocr"] = types.SimpleNamespace(MangaOcr=open_reader)
for copy, by_tap, by_page in (("whole", ["whole"], ["whole"]), (None, ["download"], []), ("half", ["half", "download"], ["half"])):
    name = {"whole": "here", None: "missing", "half": "half downloaded"}[copy]
    opened.clear()
    check(f"copy {name}: a tap reads", MangaReader().read(Image.new("L", (9, 9)), wait=10) == "tapped" and opened == by_tap, opened)
    opened.clear()
    api.manga_reader = MangaReader()
    got = post("/manga-read", {"picture": packed(draw_page([])[0])})
    if copy == "whole":
        check(f"copy {name}: a page opens it", api.manga_reader.state == "ready" and opened == by_page, (got, opened))
        continue
    check(f"copy {name}: a page says so and downloads nothing", got.get("code") == "reader" and api.manga_reader.state == "failed" and opened == by_page, (got, opened))
    opened.clear()
    check(f"copy {name}: a tap after that still downloads it", api.manga_reader.read(Image.new("L", (9, 9)), wait=10) == "tapped" and opened == by_tap, opened)
del sys.modules["huggingface_hub"], sys.modules["manga_ocr"]

# Cards.
added = []
real_ask, anki.ask = anki.ask, lambda action, _timeout=20, **params: added.append(params["note"]) or len(added) if action == "addNote" else []
card = {"word": "忘れる", "reading": "わすれる", "surface": "忘れない", "text": "約束を忘れないで", "title": "A Show", "mediaId": 7, "english": "Don't forget",
        "picture": packed(Image.new("RGB", (8, 8)))}
sounds = lambda note: [base64.b64decode(sound["data"]) for sound in note.get("audio", [])]
for choice in ("line", "word", "both"):  # the choice is for anime cards
    api.settings["cardAudio"] = choice
    post("/word-card", {**card, "source": "manga"})
    check(f"a manga card has the word's sound ({choice})", sounds(added[-1]) == [b"word sound"], added[-1].get("audio"))
check("and Save bubble's tags", added[-1]["tags"] == ["manga", "manga::A_Show", "anilist::7"] == api._tags_for({"source": "manga", "show": "A Show", "mediaId": 7}), added[-1]["tags"])
check("and the bubble's picture", base64.b64decode(added[-1]["picture"][0]["data"]) == base64.b64decode(card["picture"]))
heard = base64.b64encode(b"line sound").decode()
for choice, silent, spoken in (("line", [b"word sound"], [b"line sound"]), ("word", [b"word sound"], [b"word sound"]), ("both", [b"word sound"], [b"line sound", b"word sound"])):
    api.settings["cardAudio"] = choice
    post("/word-card", card)
    quiet = sounds(added[-1])
    post("/word-card", {**card, "audio": heard})
    check(f"an anime card has the line, the word or both, and the word when there is no line ({choice})", quiet == silent and sorted(sounds(added[-1])) == spoken and added[-1]["tags"] == ["anime::A_Show", "anilist::7"],
          (quiet, sounds(added[-1]), added[-1]["tags"]))
anki.ask = real_ask

# The app's own page can call everything on the app that doesn't start with _. page_calls.txt is all of it: a new line there
# is something the page can newly do, so it should be meant. What isn't the app's own code, like a folder, is one line.
import webview.util
api.manga_reader = MangaReader()
listed = []
window = MagicMock(_js_api=api, _functions={}, _expose_lock=threading.Lock(), run_js=listed.append)
webview.util.load_js_files = lambda window, platform: ("", "%(functions)s")
before = set(threading.enumerate())
webview.util.inject_pywebview("edgechromium", window)  # lists the calls on a thread of its own
for thread in set(threading.enumerate()) - before:
    thread.join(60)
own = {path.stem for path in (_Path(__file__).resolve().parent.parent / "miner").glob("*.py")}
calls = set()
for name in (item["func"] for item in json.loads(listed[-1])):
    thing, way = api, name.split(".")
    for n, step in enumerate(way[:-1], 1):
        thing = getattr(thing, step)
        if type(thing).__module__ not in own:
            name = ".".join(way[:n]) + ".*"
            break
    calls.add(name)
kept = set((_Path(__file__).with_name("page_calls.txt")).read_text("utf-8").split())
check("the page can call what it could, and nothing more", calls == kept, (sorted(calls - kept), sorted(kept - calls)))

print("\nAll passed" if not failures else f"\n{failures} failed")
sys.exit(bool(failures))

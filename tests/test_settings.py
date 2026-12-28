"""What the Settings page asks the app for, with a made-up Anki, made-up lines and temporary files.
Run: .venv\\Scripts\\python.exe tests\\test_settings.py
"""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import base64
import io
import json
import tempfile
import time
from pathlib import Path

import paths
paths.USER_DATA = Path(tempfile.mkdtemp())
(paths.USER_DATA / "names.json").write_text("[]", encoding="utf-8")

from PIL import Image

import anki
import font_match
import seanime
font_match.load_font = lambda path: ([], [])  # no letters learned: this test doesn't read game letters
anki.ANKI_URL = "http://127.0.0.1:9"  # closed
import app

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail if not passed else "")


def picture_of(url):
    return Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))


api = app.Api()

# Nothing saved yet, and Anki closed.
check("with nothing saved there are no pictures", api.settings_pictures() == {"anime": None, "game": None, "manga": None, "claude": None}, api.settings_pictures())
check("with Anki closed there's no card", api.settings_card() is None and api.settings_card(5) is None)

# The newest of each kind, small.
for name, size in (("anime-new.png", (1920, 1080)), ("anime-old.png", (960, 540)), ("game.png", (400, 240)), ("manga.png", (900, 1400))):
    Image.effect_noise(size, 60).convert("RGB").save(app.CAPTURES / name)
(app.CAPTURES / "anime-new.mp3").write_bytes(b"made-up sound")
api.history = [{"file": "gone.png", "sentence": "消えた", "source": "anime"},
               {"file": "anime-new.png", "sentence": "新しい", "source": "anime", "audio": "anime-new.mp3"},
               {"file": "anime-old.png", "sentence": "古い", "source": "anime"},
               {"file": "game.png", "sentence": "ゲーム"}, {"file": "manga.png", "sentence": "漫画", "source": "manga"}]
api.chats = {"古い": [["Learner", "Old?"], ["Claude", "Old."]], "新しい": [["Learner", "First?"], ["Claude", "First."], ["Learner", "Why?"], ["Claude", "Because."]]}
began = time.perf_counter()
found = api.settings_pictures()
first = time.perf_counter() - began
began = time.perf_counter()
api.settings_pictures()
print(f"     pictures: {first * 1000:.0f} ms the first time, {(time.perf_counter() - began) * 1000:.0f} ms after that")
check("the newest anime line whose picture is still there", picture_of(found["anime"]["picture"]).size == (1280, 720))
check("with its sound and how long it runs either side", found["anime"]["audio"].endswith(base64.b64encode(b"made-up sound").decode())
      and found["anime"]["lead"] == [seanime.LEAD_IN, seanime.LEAD_OUT])
check("a game picture is left as it is", base64.b64decode(found["game"]["picture"].split(",")[1]) == (app.CAPTURES / "game.png").read_bytes())
check("a tall manga picture keeps its shape", picture_of(found["manga"]["picture"]).size in ((822, 1280), (823, 1280)),picture_of(found["manga"]["picture"]).size)
check("the latest question, its answer, the line it was about and that line's picture", found["claude"] ==
      {"picture": found["anime"]["picture"], "line": "新しい", "question": "Why?", "answer": "Because."}, {key: str(value)[:40] for key, value in found["claude"].items()})
check("a manga picture with no known bubble has no box", "box" not in found["manga"])
chats = api.chats
api.chats = {"book:漫画": [["Learner", "Who?"], ["Claude", "Her."]]}
asked = api.settings_pictures()["claude"]
check("a question asked on the phone finds its bubble", (asked["line"], asked["picture"]) == ("漫画", found["manga"]["picture"]))
api.chats = {"消えた": [["Learner", "Gone?"], ["Claude", "Yes."]]}
asked = api.settings_pictures()["claude"]
check("a line whose picture is gone gets the newest one", (asked["line"], asked["picture"]) == ("消えた", found["anime"]["picture"]))
api.chats = {}
check("with no question there's only the newest picture", api.settings_pictures()["claude"] == {"picture": found["anime"]["picture"]})
api.chats = chats

# A line read from a book page shows the whole page, and where its bubble is.
buffer = io.BytesIO()
Image.effect_noise((1000, 1500), 60).convert("RGB").save(buffer, "JPEG")
page = api.books.add_photo(api.books.add_book("A Book")["id"], buffer.getvalue())
bubble = api.books.add_bubble(page["id"], [.6, .1, .8, .3], "漫画")
api.history[-1].update({"bookPage": page["id"], "lineId": bubble["id"]})
manga = api.settings_pictures()["manga"]
tall = picture_of(manga["picture"]).size
check("a book line shows its whole page, small, and where its bubble is", max(tall) == 1280 and tall[0] < tall[1] and manga.get("box") == [.6, .1, .8, .3], (tall, manga.get("box")))
api.books.turn_page(page["id"])
manga = api.settings_pictures()["manga"]
turned = picture_of(manga["picture"]).size
check("a turned page is shown turned, with its bubble", turned == tall[::-1] and manga["box"] == bubble["box"] != [.6, .1, .8, .3], (turned, manga["box"]))
api.books.delete_bubble(page["id"], bubble["id"])
check("a bubble taken off the page leaves the line's own picture", api.settings_pictures()["manga"] == found["manga"])

# Asking about an older line again makes it the latest question, on the phone and here.
real_chat, app.ai.chat = app.ai.chat, lambda context, history, question, model, **more: ("New.", history + [["Learner", question], ["Claude", "New."]])
api._rows_for_text = lambda text: []
api._box_part = lambda box: ("古い", [])
api._chat_context = lambda sentence, box: ""
latest = lambda: [api.settings_pictures()["claude"][key] for key in ("line", "question", "answer")]
api.chats = {"book:漫画": [["Learner", "Who?"], ["Claude", "Her."]], "古い": [["Learner", "Old?"], ["Claude", "Old."]]}
api._ask_about_bubble({"sentence": "漫画", "question": "Where?"})
check("a bubble asked about again on the phone is the latest question", latest() == ["漫画", "Where?", "New."], latest())
api.ask_again()
check("so is a line whose answer was asked for again", latest() == ["古い", "Old?", "New."], latest())
app.ai.chat = real_chat
del api._rows_for_text, api._box_part, api._chat_context
api.chats = chats

most, Image.MAX_IMAGE_PIXELS, api._small = Image.MAX_IMAGE_PIXELS, 1000, {}
check("a picture too big to open is only left out", api.settings_pictures()["anime"]["picture"] is None)
Image.MAX_IMAGE_PIXELS = most
whole = (app.CAPTURES / "anime-new.png").read_bytes()
second = whole.index(b"IDAT", whole.index(b"IDAT") + 4)
(app.CAPTURES / "anime-new.png").write_bytes(whole[:second] + b"\1\2\3\4" + whole[second + 4:])
try:
    left_out = api.settings_pictures()["anime"]["picture"] is None
except SyntaxError as problem:  # what Pillow says about a damaged PNG
    left_out = problem
check("a damaged PNG is only left out", left_out is True, left_out)
(app.CAPTURES / "anime-new.png").write_bytes(b"not a picture")
api._small = {}
check("a broken picture is only left out", api.settings_pictures()["anime"]["picture"] is None)

# The card beside the settings.
MEDIA = {"p.png": base64.b64encode((app.CAPTURES / "game.png").read_bytes()).decode(), "s.mp3": base64.b64encode(b"card sound").decode()}
NOTE = {"noteId": 7, "tags": ["anime::A_Show"], "fields": {anki.FIELDS[key]: {"value": value} for key, value in {
    "word": "約束", "reading": "<ruby>約束<rt>やくそく</rt></ruby>", "meaning": "<ol><li>promise</li></ol>", "sentence": "<b>約束</b>しよう",
    "translation": "Let&#x27;s <i>promise</i>", "image": '<img src="p.png">', "audio": "[sound:s.mp3]"}.items()}}
answers = {"findNotes": lambda query: [7], "notesInfo": lambda notes: [NOTE if n == 7 else {} for n in notes],
           "retrieveMediaFile": lambda filename: MEDIA.get(filename, False)}
real_ask, anki.ask = anki.ask, lambda action, _timeout=20, **params: answers[action](**params)
card = api.settings_card()
check("the card has all seven parts", (card["word"], card["reading"], card["meaning"], card["sentence"], card["translation"]) ==
      ("約束", "やくそく", "promise", "<b>約束</b>しよう", "Let's promise") and card["picture"].startswith("data:image/png")
      and card["audio"].endswith(MEDIA["s.mp3"]), {key: str(value)[:40] for key, value in card.items()})
check("the same card can be asked for again", api.settings_card(7)["note"] == 7 and api.settings_card(8) is None)
MEDIA.clear()
card = api.settings_card()
check("a card whose files are missing still shows", card["word"] == "約束" and card["picture"] is None and card["audio"] is None)
anki.ask = real_ask

# Settings save in the same place and form as before.
api.account = {"available": True, "plan": None, "problem": None}  # so Claude Code isn't asked
api.save_anime_settings(None, "0.3", "both")
api.set_open_anki(False)
api.set_game("A Game")
api.set_console("192.0.2.9")
api.save_igdb_key("made-up id", "made-up secret")
api.save_ai_settings("", "", False)
saved = json.loads((paths.USER_DATA / "settings.json").read_text(encoding="utf-8"))
check("settings.json is as it was", saved == {"subtitleOffset": 0.3, "cardAudio": "both", "openAnki": False, "currentGame": "A Game",
      "consoleIp": "192.0.2.9", "igdbClientId": "made-up id", "igdbClientSecret": "made-up secret",
      "quickModel": "", "strongModel": "", "autoMeanings": False}, saved)  # "" is Claude Code's default model

print(f"\n{failures} failed" if failures else "\nAll passed")
sys.exit(1 if failures else 0)

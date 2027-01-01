"""Kotatsu's word requests and the "Words you already know" list, with a made-up Anki and temporary files.
Run: .venv\\Scripts\\python.exe tests\\test_words.py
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
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import paths
paths.USER_DATA = Path(tempfile.mkdtemp())
KNOWN, NAMES = paths.USER_DATA / "known.json", paths.USER_DATA / "names.json"
KNOWN.write_text('[\n"学校",\n"約束"\n]', encoding="utf-8")
NAMES.write_text('[\n"ポチ"\n]', encoding="utf-8")

from PIL import Image

import anki
import font_match
import seanime
font_match.load_font = lambda path: ([], [])  # no letters learned: this test doesn't read game letters
import app

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail if not passed else "")


def free_port():
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        return spare.getsockname()[1]


class MadeUpAnki(BaseHTTPRequestHandler):
    notes = {1: "食べる"}  # note id -> word
    added = []

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        action, params, error, result = asked["action"], asked["params"], None, None
        first = 'deck:"Words ive found"' in params.get("query", "")
        if action in ("findNotes", "findCards"):
            result = list(self.notes) if first else []
        elif action == "cardsInfo":
            result = [{"note": n, "interval": 30} for n in params["cards"]]
        elif action == "notesInfo":
            result = [{"noteId": n, "fields": {anki.WORD_FIELD: {"value": self.notes[n]}}, "tags": []} for n in params["notes"]]
        elif action == "addNote":
            word = params["note"]["fields"][anki.WORD_FIELD]
            if word in self.notes.values():
                error = "cannot create note because it is a duplicate"
            else:
                result = max(self.notes) + 1
                self.notes[result] = word
                self.added.append(params["note"])
        elif action == "deleteNotes":
            for n in params["notes"]:
                self.notes.pop(n, None)
        data = json.dumps({"result": result, "error": error}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def post(path, body, headers=None):
    request = urllib.request.Request(f"http://127.0.0.1:{seanime.PORT}{path}", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as problem:
        return problem.code


anki.ANKI_URL = f"http://127.0.0.1:{free_port()}"
seanime.PORT = free_port()
app.translate = lambda text: "In English"
anki.fetch_audio = lambda word, reading: b"word sound"
api = app.Api()
check("the listener starts on a spare port", api._bridge.start())
LINES = [
    {"text": "（夢子）\n約束(やくそく)を忘れないで", "start": 1.0, "end": 2.5},
    {"text": "ポチと学校で約束を　忘れた", "start": 3.0, "end": 4.0},
    {"text": "リンゴを２枚 食べる", "start": 5.0, "end": 6.0},
    {"text": "三枚の枚数を持ち歩いて", "start": 7.0, "end": 8.0},
]

# Anki closed: no number rather than a wrong one.
closed = post("/words", {"lines": LINES})
check("with Anki closed it says so", "error" in closed and "total" not in closed, closed)

server = HTTPServer(("127.0.0.1", 0), MadeUpAnki)
threading.Thread(target=server.serve_forever, daemon=True).start()
anki.ANKI_URL = f"http://127.0.0.1:{server.server_port}"
api.deck.refresh()

before_files = KNOWN.read_bytes(), NAMES.read_bytes()
first = post("/words", {"lines": LINES})
words = {word["word"]: word for word in first["words"]}
check("total is known and new together", first["total"] == first["known"] + len(first["words"]), first)
check("a card, a word marked known and a user's name aren't new", not {"食べる", "学校", "約束", "ポチ"} & set(words), list(words))
check("most used first", first["words"][0]["word"] in ("忘れる", "枚") and first["words"][0]["count"] == 2, first["words"][:2])
forget = words["忘れる"]
check("a new word has its reading, meaning, line and times", (forget["reading"], forget["surface"], forget["text"], forget["start"], forget["end"])
      == ("わすれる", "忘れない", "約束を忘れないで", 1.0, 2.5) and "forget" in forget["meaning"], forget)
check("２枚 and 三枚 are both 枚", words["枚"]["count"] == 2 and "二枚" not in words and "三枚" not in words, list(words))
check("持ち in 持ち歩いて is 持つ", "持つ" in words and "持ち" not in words, list(words))
check("a speaker's name isn't a word, and isn't saved", "夢子" not in words and "夢子" not in api.dictionary.names, list(words))
check("counting saves nothing", (KNOWN.read_bytes(), NAMES.read_bytes()) == before_files)

# Known, and undo.
check("marking known answers", post("/word-known", {"word": "忘れる", "known": True}) == {"word": "忘れる", "known": True, "changed": True})
check("marking it again changes nothing, so there's nothing to undo", post("/word-known", {"word": "忘れる", "known": True})["changed"] is False)
second = post("/words", {"lines": LINES})
check("known goes up by one", (second["total"], second["known"]) == (first["total"], first["known"] + 1), second)
check("known.json is still a plain sorted list", json.loads(KNOWN.read_text(encoding="utf-8")) == ["学校", "忘れる", "約束"])
post("/word-known", {"word": "忘れる", "known": False})
check("undo brings the count back", post("/words", {"lines": LINES}) == first)
check("known.json is byte for byte the same", KNOWN.read_bytes().replace(b"\r\n", b"\n") == before_files[0].replace(b"\r\n", b"\n"))
check("a word that didn't come through is refused", all("error" in post("/word-known", body) for body in ({}, {"word": "", "known": True}, {"word": "犬"}, {"word": ["犬"], "known": True})))

# Real words beside さん count, people don't, and a bare number is neither.
def new_in(*texts):
    return {word["word"] for word in post("/words", {"lines": [{"text": text} for text in texts]})["words"]}


check("患者, 女将 and 皆 are words", {"患者", "女将"} <= new_in("患者さんが来た", "患者さんは強い", "女将さんが来た", "女将さんは強い")
      and "村人" in new_in("村人皆さん"), new_in("村人皆さん"))
check("people aren't", not {"早乙女", "芽亜里", "雫", "田中"} & new_in("早乙女さん", "私 早乙女芽亜里", "（芽亜里）\nはい", "雫ちゃんだ", "田中さん"))
check("a bare number isn't a word", new_in("２００", "二百", "１千万", "十") == set(), new_in("２００", "二百", "１千万", "十"))

# At the same time: a count, a second count and the app reading lines, from a dictionary that has remembered nothing yet.
from words import analyse
many = [{"text": f"{who}は{what}を{how}"} for who in ("先輩", "猫", "弁護士", "隣人") for what in ("荷物", "切符", "秘密", "眼鏡", "地図")
        for how in ("忘れなかった", "探している", "拾いました", "渡したい")]
read = lambda text: json.dumps(analyse(api.dictionary, [list(text)])[2], ensure_ascii=False, sort_keys=True)
right, lines_right = post("/words", {"lines": many}), [read(line["text"]) for line in many]
api.dictionary._cache.clear()
answers, problems = [], []
counts = [threading.Thread(target=lambda: answers.append(post("/words", {"lines": many}))) for _ in range(2)]
for thread in counts:
    thread.start()
for line, want in zip(many, lines_right):
    try:
        problems += [line["text"]] * (read(line["text"]) != want)
    except Exception as problem:
        problems.append(repr(problem))
for thread in counts:
    thread.join()
check("two counts at once are both right", answers == [right, right])
check("lines read during a count are right", not problems, problems[:3])
check("and so is what's remembered afterwards", [read(line["text"]) for line in many] == lines_right)

# The lists kept in memory only make it quicker.
from words import Dictionary
api.dictionary._cache.clear()
answers = []
counts = [threading.Thread(target=lambda: answers.append(post("/words", {"lines": many}))) for _ in range(2)]
for thread in counts:
    thread.start()
api._keep_word_lists()
for thread in counts:
    thread.join()
check("the lists are kept", bool(api.dictionary._zipf and api.dictionary._forms))
check("counts while they're being read are right", answers == [right, right])
api.dictionary._cache.clear()
check("and so are counts with them", post("/words", {"lines": many}) == right and [read(line["text"]) for line in many] == lines_right)
for name, content in (("empty", b""), ("damaged", b"not a dictionary" * 100)):
    file = paths.USER_DATA / f"{name}.sqlite"
    file.write_bytes(content)
    whole, api.dictionary = api.dictionary, Dictionary(file, NAMES)
    before = post("/words", {"lines": LINES})
    api._keep_word_lists()
    check(f"a dictionary that's {name} answers as before", "error" in before and post("/words", {"lines": LINES}) == before and file.read_bytes() == content, before)
    api.dictionary = whole

# The app's own page can call anything on the app that doesn't start with _, so nothing about the lists may be public.
import webview.util
from unittest.mock import MagicMock
listed = []
window = MagicMock(_js_api=api, _functions={}, _expose_lock=threading.Lock(), run_js=listed.append)
webview.util.load_js_files = lambda window, platform: ("", "%(functions)s")
before = set(threading.enumerate())
webview.util.inject_pywebview("edgechromium", window)  # lists the calls on a thread of its own
for thread in set(threading.enumerate()) - before:
    thread.join(60)
calls = [item["func"] for item in json.loads(listed[-1])]
check("the page can call the same parts of the dictionary as before", sorted(name for name in calls if name.startswith("dictionary"))
      == ["dictionary.exact", "dictionary.lookup", "dictionary.rows", "dictionary.split"], calls)
check("and nothing that keeps the lists", not [name for name in calls if "word_lists" in name or "keep_lists" in name])

# A web page can't use them.
page = {"Origin": "https://example.com"}
check("a web page is refused", [post(path, {"word": "犬", "known": True, "lines": LINES}, page) for path in seanime.WORD_PATHS] == [403] * len(seanime.WORD_PATHS))

# The goal: kept as Kotatsu sent it, and only Kotatsu's own address on this PC is ever asked to add its words.
goal = {"title": "Umbrella Weather", "part": "v1", "next": [], "added": []}
for address in ["http://example.com/api/goal/add", "http://127.0.0.1:80@example.com/api/goal/add", "http://127.0.0.1:5000/api/goal/stop", None]:
    check(f"a goal that would call {address} is refused", "error" in api.words_request("/goal", {"goal": {**goal, "add": address}}) and api.goal()["goal"] is None)
api.words_request("/goal", {"goal": {**goal, "add": "http://127.0.0.1:5000/api/goal/add"}})
check("a real one is kept, without its address", api.goal()["goal"] == {**goal, "cover": None} and api.goal()["open"], api.goal())
check("and changed nothing", "犬" not in api.known and not MadeUpAnki.added)

# Cards.
buffer = io.BytesIO()
Image.new("RGB", (8, 8)).save(buffer, "PNG")
api.current = {"marker": True}
card = {**{key: forget[key] for key in ("word", "reading", "surface", "text")}, "title": "A Show", "mediaId": 7}
plain = post("/word-card", card)
note = MadeUpAnki.added[-1]
check("a card with word and sentence only", plain.get("word") == "忘れる" and "picture" not in note
      and [base64.b64decode(sound["data"]) for sound in note["audio"]] == [b"word sound"], plain)
check("the word is bold in its sentence", note["fields"][anki.FIELDS["sentence"]] == "約束を<b>忘れない</b>で", note["fields"])
check("it's tagged like the show's other cards", note["tags"] == ["anime::A_Show", "anilist::7"], note["tags"])
check("the word counts as known once it has a card", post("/words", {"lines": LINES})["known"] == first["known"] + 1)
check("the same word twice is refused", "already in" in post("/word-card", card).get("error", ""))
sheet = {**{key: words["持つ"][key] for key in ("word", "reading", "surface", "text")}, "title": "A Show", "english": "Carry it",
         "picture": base64.b64encode(buffer.getvalue()).decode(), "audio": base64.b64encode(b"line sound").decode()}
post("/word-card", sheet)
note = MadeUpAnki.added[-1]
check("a card with the line's picture and sound", base64.b64decode(note["picture"][0]["data"]) == buffer.getvalue()
      and [base64.b64decode(sound["data"]) for sound in note["audio"]] == [b"line sound"]
      and note["fields"][anki.FIELDS["translation"]] == "Carry it", note.keys())
broken = {**sheet, "word": "枚", "reading": "まい", "picture": base64.b64encode(b"not a picture").decode()}
check("a broken picture is refused", "error" in post("/word-card", broken) and len(MadeUpAnki.added) == 2)
check("a word that isn't in the dictionary is refused", "error" in post("/word-card", {"word": "ぬぬぬ", "reading": "ぬぬぬ", "text": "ぬぬぬ"}))
check("the line on screen is left alone", api.current == {"marker": True})
real, anki.ANKI_URL = anki.ANKI_URL, f"http://127.0.0.1:{free_port()}"
check("adding with Anki closed says so", "Can't reach Anki" in post("/word-card", {**card, "word": "枚", "reading": "まい"}).get("error", ""))
check("undo with Anki closed says so", "Can't reach Anki" in post("/word-card-undo", {"note": plain["note"]}).get("error", ""))
anki.ANKI_URL = real

# Undo takes back a card /word-card made, and no other note.
before = dict(MadeUpAnki.notes)
refused = [post("/word-card-undo", body) for body in ({"note": 1}, {"note": 999}, {"note": str(plain["note"])}, {"note": True}, {"note": [plain["note"]]}, {})]
check("any other note is refused", all("error" in reply for reply in refused) and MadeUpAnki.notes == before, refused)
check("undo takes the card back", post("/word-card-undo", {"note": plain["note"]}) == {"note": plain["note"], "removed": True}
      and MadeUpAnki.notes == {n: word for n, word in before.items() if n != plain["note"]}, MadeUpAnki.notes)
check("the word is new again", "忘れる" in {word["word"] for word in post("/words", {"lines": LINES})["words"]})
check("a second undo is refused", "error" in post("/word-card-undo", {"note": plain["note"]}))
again, replies = post("/word-card", card), []
undos = [threading.Thread(target=lambda: replies.append(post("/word-card-undo", {"note": again["note"]}))) for _ in range(8)]
for thread in undos:
    thread.start()
for thread in undos:
    thread.join()
check("of eight undos at once, one takes the card back", [reply.get("removed") for reply in replies].count(True) == 1 and len(replies) == 8
      and again["note"] not in MadeUpAnki.notes, replies)

# A line's words are the ones the easy list ticks: 本 is ほん, not another spelling of 元.
def count(text):
    return post("/words", {"lines": [{"text": text}]})


for text, word, reading in (("本を読んだ", "本", "ほん"), ("前を見た", "前", "まえ"), ("市が決めた", "市", "し"), ("社に戻る", "社", "しゃ"), ("部屋に入った", "入る", "はいる")):
    listed = {w["word"]: w for w in count(text)["words"]}
    check(f"{word} in a line is {reading}", word in listed and listed[word]["reading"] == reading, list(listed.values()))
book = next(w for w in count("本を読んだ")["words"] if w["word"] == "本")
api.set_known_words(["本"], True)
check("ticked on the easy list, it's known in a line", not {"本", "元"} & {w["word"] for w in count("本を読んだ")["words"]})
api.set_known_words(["本"], False)
made = post("/word-card", {key: book[key] for key in ("word", "reading", "surface", "text")})
fields = MadeUpAnki.added[-1]["fields"]
check("and + makes a 本 card", made.get("word") == "本" and fields[anki.WORD_FIELD] == "本" and "ほん" in fields[anki.FIELDS["reading"]]
      and "book" in fields[anki.FIELDS["meaning"]], fields)
check("the word is known once it has that card", not {"本", "元"} & {w["word"] for w in count("本を読んだ")["words"]})
post("/word-card-undo", {"note": made.get("note")})

# Cards made from a manga's words before its pages were read get their panel later, and nothing else on them changes.
image = anki.FIELDS["image"]
def manga_note(n, word, had="", tags=("manga", "manga::A_Manga", "anilist::9")):
    return {"noteId": n, "fields": {anki.WORD_FIELD: {"value": word}, image: {"value": had}}, "tags": list(tags)}


manga_notes = [manga_note(21, "里"), manga_note(22, "影", '<img src="a.png">'), manga_note(23, "班", tags=("anime::A", "anilist::9"))]
updates, real_ask = [], anki.ask
anki.ask = lambda action, **params: {"findNotes": lambda: [21, 22, 23], "notesInfo": lambda: manga_notes, "updateNoteFields": lambda: updates.append(params["note"])}[action]()
panel = base64.b64encode(buffer.getvalue()).decode()
check("only the manga's cards without a picture", post("/manga-cards", {"mediaId": 9}) == {"cards": [{"note": 21, "word": "里"}]})
check("the panel goes on that card alone", post("/manga-card-picture", {"mediaId": 9, "note": 21, "picture": panel}) == {"note": 21}
      and len(updates) == 1 and updates[0]["id"] == 21 and updates[0]["fields"] == {} and updates[0]["picture"][0]["fields"] == [image], updates)
check("one with a picture, another show's or a broken picture is refused", all("error" in post("/manga-card-picture", {"mediaId": 9, "picture": panel, **body})
      for body in ({"note": 22}, {"note": 23}, {"note": 21, "picture": "bm8="}, {})) and len(updates) == 1)
anki.ask = real_ask

# The other requests still answer.
api._bridge.on_save = lambda: None
check("/status and /save", post("/status", {}) == {"messages": []} and post("/save", {}) == {"messages": []})
check("/japanese, /manga and /jimaku", "error" in post("/japanese", {}) and "error" in post("/manga", {}) and post("/jimaku", {}) == {"ok": False})
check("/discord", post("/discord/nothing", {}) == {"error": "Unknown request."} and post("/nothing", {}) == 404)

# Words you already know.
offered = api.easy_words()["words"]
easy = [option["word"] for option in offered]
readings = {option["word"]: option["reading"] for option in offered}
wanted = {"前": "まえ", "市": "し", "出来": "でき", "代": "だい", "社": "しゃ", "面": "めん", "官": "かん", "入る": "はいる", "笑い": "わらい",
          "家": "いえ", "上": "うえ", "後": "あと", "数": "かず", "話": "はなし", "目": "め", "店": "みせ", "明日": "あした"}  # the second row was right already
wrong = {word: readings[word] for word in wanted if word in readings and readings[word] != wanted[word]}
check("readings are the ones people use", not wrong and {"前", "笑い"} <= set(readings), wrong)
check("pieces of other words aren't offered", not {"書", "出", "小", "笑"} & set(readings))
check("common words with no card are offered", len(easy) > 200 and not {"食べる", "学校", "約束", "する"} & set(easy) and len(set(easy)) == len(easy), len(easy))
kept = KNOWN.read_bytes()
api.set_known_words(easy[:50], True)
check("ticked words leave the list", not set(easy[:50]) & {option["word"] for option in api.easy_words()["words"]})
check("an undo only covers what the ticks changed", api.set_known_words(easy[:50] + ["学校"], True) == [])
api.set_known_words(easy[:50], False)
check("one undo puts them all back", [option["word"] for option in api.easy_words()["words"]] == easy and KNOWN.read_bytes() == kept)

print(f"\n{failures} failed" if failures else "\nAll passed")
sys.exit(1 if failures else 0)

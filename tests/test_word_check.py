"""Tests words about to be added from a manga: the right entry for a listed word, and Claude's look at them (made up here). Nothing goes to Anki."""
import base64
import sys
import tempfile
import threading
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner

import ai
import anki
import app

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, "" if passed else detail)


def closed(*_, **__):
    raise OSError("Anki is closed")


anki.ask = closed
anki.is_open = lambda *_, **__: False
temp = Path(tempfile.mkdtemp())
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
for name in ("KNOWN_FILE", "CHOICES_FILE", "NAMES_FILE", "NOTES_FILE", "SETTINGS_FILE", "MEANINGS_FILE", "CHATS_FILE",
             "GRAMMAR_FILE", "BREAKDOWNS_FILE", "FONT_FILE"):
    setattr(app, name, temp / f"{name.lower()}.{'npz' if name == 'FONT_FILE' else 'json'}")
(temp / "names.json").write_text("[]", encoding="utf-8")
make_dictionary = app.Dictionary
app.Dictionary = lambda: make_dictionary(names_path=temp / "names.json")
app.load_font = lambda _: ([], [])
api = app.Api()
api.deck.connected = True
rows = {w["word"]: w for w in api._episode_words({"lines": [
    {"text": "里", "entry": 1550760}, {"text": "忍", "entry": 1467400}, {"text": "影", "entry": 1590145}, {"text": "本"}]})["words"]}
check("里 is さと from its number", rows.get("里", {}).get("reading") == "さと", rows)
check("忍 is しのび", any(w["reading"] == "しのび" for w in rows.values()), rows)
check("without a number it stays the usual one", rows.get("本", {}).get("reading") == "ほん", rows)
check("里 without a number is still found", len(api._episode_words({"lines": [{"text": "里"}]})["words"]) == 1)

api.ai_status = lambda *a: {"available": True}
asked = []
def answer(system, prompt, model, extra=()):
    asked.append(prompt)
    return {"structured_output": {"words": [
        {"number": 0, "name": False, "english": False, "special": True, "right": False, "reading": "ほかげ", "meaning": "Hokage, the village's leader"},
        {"number": 1, "name": True, "english": False, "special": False, "right": False, "reading": "イルカ", "meaning": "Iruka"},
        {"number": 2, "name": False, "english": False, "special": False, "right": True, "reading": "ふういん", "meaning": "seal"},
        {"number": 3, "name": False, "english": False, "special": False, "right": False, "reading": "not kana", "meaning": "x"},
        {"number": 4, "name": False, "english": True, "special": False, "right": True, "reading": "テスト", "meaning": "test"}, {"number": 9, "name": True, "english": False, "special": False, "right": True, "reading": "", "meaning": ""}]}}
ai._ask = answer
four = [{"word": w, "reading": "x", "meaning": "y"} for w in ("火影", "イルカ", "封印", "班", "テスト")]
reply = api.words_request("/words-check", {"title": "Naruto", "words": four})
plain = {"special": False}
check("what Claude said is taken word by word", reply == {"words": {"火影": {"reading": "ほかげ", "meaning": "Hokage, the village's leader", "special": True},
    "イルカ": {"reading": "イルカ", "meaning": "Iruka", "skip": "name", **plain}, "封印": plain, "班": plain, "テスト": {"skip": "english", **plain}}}, reply)
check("it was told the manga", "Naruto" in asked[0])

# With the speech bubble each word was found in, and its picture.
def bubbles(system, prompt, model, extra=()):
    asked.append(prompt)
    answers = [("掟", "ある掟が作られた", "掟", True), ("薬", "忍の輩を集めけり", "薬", True), ("代目", "三代目!", "代目", False), ("渡す", "巻物を 渡せ", "渡せ", True), ("木", "木の葉", "木", True)]
    return {"structured_output": {"words": [{"number": n, "printed": printed, "found": found, "there": there, "name": False, "english": False, "special": False,
                                             "right": True, "reading": "", "meaning": ""} for n, (_, printed, found, there) in enumerate(answers)]}}
ai._ask = bubbles
second = []
app.twice.words = lambda title, items: (second.append(items) or {n: {} for n in range(len(items))}, 0)
picture = base64.b64encode(b"a picture").decode()
reply = api.words_request("/words-check", {"title": "Naruto", "words": [{"word": w, "reading": "x", "meaning": "y", "text": t, "surface": w, "picture": picture} for w, t in
    (("掟", "ある掟が作られた"), ("薬", "忍の薬を"), ("代目", "三代目"), ("渡す", "巻物を渡せ"))] + [{"word": "木", "reading": "x", "meaning": "y"}]})["words"]
check("a word is only there when its letters are in what Claude read", [reply[w]["there"] for w in ("掟", "薬", "代目", "渡す", "木")] == [True, False, False, True, False], reply)
check("and comes back as it's printed", reply["渡す"]["printed"] == "巻物を渡せ" and reply["渡す"]["found"] == "渡せ" and "printed" not in reply["薬"], reply)
check("Claude gets each picture after its word", [part for part in asked[-1] if isinstance(part, bytes)] == [b"a picture"] * 4 and "忍の薬を" in asked[-1][3], asked[-1])
check("only the ones seen there are looked at again", [w["word"] for w in second[0]] == ["掟", "渡す"] and second[0][0]["found"] == "掟" and second[0][1]["entries"], second)
app.twice.words = lambda title, items: ({0: {"out": "the two looks don't agree"}, 1: {"meaning": "to hand over"}}, 0)
reply = api.words_request("/words-check", {"title": "Naruto", "words": [{"word": w, "reading": r, "meaning": "y", "text": t, "surface": w, "picture": picture} for w, r, t in
    (("掟", "おきて", "ある掟が作られた"), ("薬", "くすり", "忍の薬を"), ("代目", "だいめ", "三代目"), ("渡す", "わたす", "巻物を渡せ"))]})["words"]
check("one the two looks don't agree on isn't there, and a clearer meaning is kept", reply["掟"]["there"] is False and (reply["渡す"]["reading"], reply["渡す"]["meaning"]) == ("わたす", "to hand over"), reply)
del asked[1:]

api.settings["autoMeanings"] = False
check("switched off, Claude isn't asked", api.words_request("/words-check", {"title": "Naruto", "words": four}) == {"off": True} and len(asked) == 1)

sent = []
api._audio_for = lambda option: b"sound"
api._put_in_anki = lambda note, word, deck: sent.append(note) or {"note": 1, "word": word}
api._translation_of = lambda text: "a guess"
card = {"word": "火影", "surface": "火影", "text": "火影", "source": "manga", "title": "Naruto"}
api._add_episode_word({**card, "reading": "ほかげ", "meaning": "Hokage, the village's leader"})
fields = sent[0]["fields"]
check("its own meaning goes on the card", "Hokage" in fields[anki.FIELDS["meaning"]] and "firelight" not in fields[anki.FIELDS["meaning"]], fields)
check("a lone word gets no guessed translation", fields[anki.FIELDS["translation"]] == "", fields)
api._add_episode_word({**card, "reading": "ほかげ"})
check("without one the dictionary's stands", "firelight" in sent[1]["fields"][anki.FIELDS["meaning"]])
api._add_episode_word({**card, "word": "螺旋丸", "surface": "螺旋丸", "text": "螺旋丸だ", "reading": "らせんがん", "meaning": "Rasengan, a spinning ball of chakra"})
check("a word no dictionary has can be added", len(sent) == 3 and "Rasengan" in sent[2]["fields"][anki.FIELDS["meaning"]] and sent[2]["fields"][anki.FIELDS["translation"]] == "a guess")
print("All passed." if not failures else f"{failures} failed")
sys.exit(bool(failures))

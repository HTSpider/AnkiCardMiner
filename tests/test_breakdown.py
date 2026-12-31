"""Tests the line breakdown with a made-up answer, so it uses none of the plan's limit. Nothing goes to Anki."""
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


def word(text, base, kind="word", meaning="", note=""):
    return {"text": text, "base": base, "kind": kind, "meaning": meaning, "note": note}


SHOUT = "勝手にくだらん術を作るなっ！！"
ANSWER = {
    "english": "Quit making up stupid jutsu on your own!!",
    "parts": [
        {"japanese": "勝手に", "meaning": "on your own", "english": ["on your own"], "words": [word("勝手に", "勝手", note="How it's done.")]},
        {"japanese": "くだらん", "meaning": "stupid", "english": ["stupid"], "words": [word("くだらん", "くだらない", meaning="stupid")]},
        {"japanese": "術を", "meaning": "jutsu", "english": ["jutsu"], "words": [word("術", "術"), word("を", "を", "grammar")]},
        {"japanese": "作るな", "meaning": "don't make", "english": ["Quit making up", "up"], "words": [word("作る", "作る"), word("な", "な", "grammar")]}],
    "steps": [
        {"japanese": "作るな", "added": "作るな", "part": 3, "english": "Don't make it", "note": "The core.", "words": ["作る", "な"]},
        {"japanese": "術を作るな", "added": "術を", "part": 2, "english": "Don't make jutsu", "note": "What.", "words": ["術", "を"]}]}

tidy = ai.tidy_breakdown(SHOUT, ANSWER)
check("the parts cover the whole line, with the shout's っ", [SHOUT[p["start"]:p["end"]] for p in tidy["parts"]] == ["勝手に", "くだらん", "術を", "作るなっ！！"], tidy["parts"])
check("the English is all there, in order", "".join(text for text, _ in tidy["spans"]) == ANSWER["english"], tidy["spans"])
check("each part has its English", {n: t for t, n in tidy["spans"] if n is not None} == {3: "Quit making up", 1: "stupid", 2: "jutsu", 0: "on your own"}, tidy["spans"])
wrong = ai.tidy_breakdown(SHOUT, {**ANSWER, "parts": ANSWER["parts"][:-1]})
check("a cut that doesn't fit the line is left out, and the translation stays", wrong["parts"] == [] and wrong["english"] == ANSWER["english"])
again = ai.tidy_breakdown("何かしたか", {"english": "Did he?", "parts": [], "steps": [
    {"japanese": "何かした", "added": "何かした", "part": 0, "english": "", "note": "", "words": []},
    {"japanese": "何かしたか", "added": "か", "part": 0, "english": "", "note": "", "words": []}]})
check("the new か is marked, not the one in 何か", again["steps"][1]["from"] == 4, again["steps"])

asked = []


def answer(rules, prompt, model, extra=()):
    asked.append((prompt, model))
    time.sleep(0.3)
    return {"structured_output": ANSWER}


ai._ask = answer
api = app.Api()
api.account = {"available": True, "plan": "pro", "problem": None}
lines = [list(SHOUT)]
api.history = [{"file": "b.png", "sentence": SHOUT, "plain": SHOUT, "show": "Naruto", "time": 2}, {"file": "a.png", "sentence": "先生", "show": "Naruto", "time": 1}]
api.current = {"file": "b.png", "lines": lines, "picture": b"", "box_starts": [0]}
before = [row["text"] for row in api._analyse(lines, [])["words"]]
check("a saved line isn't asked about until it's wanted", api.breakdown() == {"none": True} and not asked)
api._break_new_line(api.history[0])
time.sleep(0.1)
check("nothing is asked by itself while testing", not asked)
threads = [threading.Thread(target=api.breakdown, args=(None, True)) for _ in range(3)]
[t.start() for t in threads]
time.sleep(0.1)
result = api.breakdown()
[t.join() for t in threads]
check("Claude is asked once, however often it's wanted", len(asked) == 1, len(asked))
check("with the stronger model, the title and the line before", asked[0][1] == "opus" and "Naruto" in asked[0][0] and "先生" in asked[0][0], asked)
check("the words are cut as Claude cut them", [w["text"] for w in result["words"]] == ["勝手に", "くだらん", "術", "を", "作る", "な"], (before, [w["text"] for w in result["words"]]))
check("a word finds its dictionary entry", [w["options"][0]["reading"] for w in result["words"]][1:3] == ["くだらない", "じゅつ"], [w["options"][:1] for w in result["words"]])
check("particles are grammar, not words to add", result["words"][3]["options"][0]["grammar"])
check("the letters still line up with the line", "".join(s["text"] for s in result["segments"]) == SHOUT)
check("the translation is the better one everywhere", api.translation_for() == ANSWER["english"] == api._translation_of(SHOUT))
card = api._card_english(ANSWER["english"], SHOUT, {"surface": "勝手に"})
check("a card's back has the translation, then what the word is doing", card.startswith(ANSWER["english"] + "<div") and "勝手に: How it's done." in card, card)
check("a line without a breakdown keeps its card as it was", api._card_english("Hi & bye", "先生", {"surface": "先生"}) == "Hi & bye")
api.dictionary.names.add("くだらん術")
named = [w["text"] for w in api._keep_corrections([{"text": t} for t in ("勝手に", "くだらん", "術", "を")], [{"text": "勝手に"}, {"text": "くだらん術"}, {"text": "を"}])]
check("a name set by hand stays whole", named == ["勝手に", "くだらん術", "を"], named)
api.dictionary.names.discard("くだらん術")
other = app.Api()
other.account, other.breakdowns, app.BREAKDOWNS_FILE = api.account, {}, temp / "other.json"
ai.usage_status = lambda: {"week": {"percent": 90}, "session": {"percent": 1}}
other.history = [{"file": "c.png", "sentence": SHOUT, "source": "manga"}, {"file": "d.png", "sentence": SHOUT, "source": "manga"},
                 {"file": "e.png", "sentence": "はい", "source": "discord"}]
other._break_saved_lines()
check("old lines wait when the week's limit is nearly used", len(asked) == 1)
ai.usage_status = lambda: {"week": {"percent": 7}, "session": None}
other._break_saved_lines()
other._break_saved_lines()
check("old manga and anime lines are done once each, and messages never", len(asked) == 2 and list(other.breakdowns) == [SHOUT], asked)
app.BREAKDOWNS_FILE = temp / "breakdowns_file.json"
check("it's kept for next time", app.Api().breakdowns[SHOUT]["english"] == ANSWER["english"])
api.current = {"file": "a.png", "lines": [list("先生")], "picture": b"", "box_starts": [0]}
api._analyse([list("先生")], [])


def broken(*_):
    raise ai.AiError("You've reached your Claude usage limit.")


ai._ask = broken
check("a problem is explained when asked for", "limit" in api.breakdown(None, True).get("error", ""))
check("and can be tried again", not api.breaking)
print("FAILED" if failures else "All passed.")
sys.exit(bool(failures))

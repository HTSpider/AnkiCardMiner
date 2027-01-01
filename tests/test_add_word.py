"""Tests adding a word from a line: its meaning there comes first, Add waits for nothing, and words no dictionary has. Nothing goes to Anki."""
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


def line(text, *words):
    parts = [{"start": 0, "end": len(text), "meaning": "m", "words": [dict(zip(("text", "base", "kind", "meaning", "reading", "note"), (*w, "", ""))) for w in words]}]
    api.breakdowns[text] = {"english": "e", "spans": [["e", 0]], "parts": parts, "steps": []}
    return {row["text"]: row for row in api._rows_for_text(text)}


first = lambda row: (row["options"][0]["reading"], "; ".join(row["options"][0]["senses"][0]["gloss"]))
rows = line("火影の里", ("火影", "火影", "word", "Hokage, village leader"), ("の", "の", "grammar", "of"), ("里", "里", "word", "village"))
check("火影 leads with Hokage", first(rows["火影"]) == ("ほかげ", "Hokage, village leader"), first(rows["火影"]))
check("and keeps the dictionary's after it", "firelight" in str(rows["火影"]["options"][0]["senses"][1:]))
check("里 as a village is さと", first(rows["里"])[0] == "さと", first(rows["里"]))
rows = line("学校いねェー", ("学校", "学校", "word", "school, academy"), ("いねェー", "いる", "word", "isn't there"))
check("a meaning the dictionary has isn't said twice", not any(s.get("here") for s in rows["学校"]["options"][0]["senses"]))
check("one that's only for this line stays off the card", not any(s.get("here") for s in rows["いねェー"]["options"][0]["senses"]))
rows = line("娘だ", ("娘", "娘", "word", "daughter; probably a misreading"), ("だ", "だ", "grammar", "is"))
check("doubts stay off the card", "misread" not in str(rows["娘"]["options"]))
rows = line("魔法帝だ", ("魔法帝", "魔法帝", "word", "Wizard King", "まほうてい"), ("だ", "だ", "grammar", "is"))
check("a word no dictionary has can be added", rows["魔法帝"]["options"] and first(rows["魔法帝"]) == ("まほうてい", "Wizard King"), rows["魔法帝"])

deck = api.deck
deck.added("Words ive found", "火影", 77)
check("a card just made counts at once", deck.status(["火影"])["note"] == 77)
deck.removed(77)
check("and not once it's taken back", deck.status(["火影"]) is None)
asks = []
anki.is_open = lambda *_, **__: True
def busy(action, _timeout=20, **p):
    asks.append(action)
    if len(asks) == 1:
        deck.added("Words ive found", "里", 5)  # made while the deck is being read
    return []
anki.ask = busy
deck.refresh()
check("a card made while the deck is read makes it read again", asks.count("cardsInfo") == 2 * len(anki.DECKS), asks)
check("< in a meaning stays text", "&lt;b&gt;" in anki.meaning_html([{"gloss": ["<b>"]}]))
fetched = []
api._audio_for = lambda option: fetched.append(option["word"])
api.current = {"source": "manga"}
rows = line("火影の里", ("火影", "火影", "word", "Hokage"), ("の", "の", "grammar", "of"), ("里", "里", "word", "village"))
api._sounds_ahead({"words": list(rows.values())})
time.sleep(0.5)
check("sounds are fetched ahead", fetched == ["火影", "里"], fetched)
print("All passed." if not failures else f"{failures} failed")
sys.exit(bool(failures))

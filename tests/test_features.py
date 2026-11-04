"""Tests audio, the glossary and backups on temporary copies. Creates no Anki cards."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import paths
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

import app
import backup

HERE = Path(__file__).parent
IMAGES = HERE / "test_images"
PREFIX = "3DSnickerStream-2026-11-01_"
failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


temp = Path(tempfile.mkdtemp())
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
app.KNOWN_FILE = temp / "known.json"
app.CHATS_FILE = temp / "chats.json"
app.SETTINGS_FILE = temp / "settings.json"
app.MEANINGS_FILE = temp / "meanings.json"
app.CHOICES_FILE = temp / "choices.json"
app.NAMES_FILE = temp / "names.json"
app.NOTES_FILE = temp / "notes.json"
app.FONT_FILE = temp / "font.npz"
app.BACKUPS = temp / "backups"
shutil.copy(paths.USER_DATA / "font.npz", app.FONT_FILE)
shutil.copy(paths.USER_DATA / "names.json", app.NAMES_FILE)
# A capture from before counting existed, with no word list.
(app.CAPTURES / "old.png").write_bytes(b"not really a picture")
app.write_json(app.HISTORY_FILE, [{"file": "old.png", "sentence": "モリビトのしけん", "speaker": None,
                                   "plain": "モリビトの しけん", "time": 1}])
api = app.Api()


def read(name):
    return api._read_frame(Image.open(IMAGES / (PREFIX + name + ".png")).convert("RGB"))


def row_for(result, text):
    return next(row for row in result["words"] if row["text"] == text)


# 1. Seen counts are gone.
first = read("16-30-07")
check("no seen counts in results", "seen" not in row_for(first, "モリビト") and "seen" not in row_for(first, "しけん")["options"][0])

# 2. Glossary.
data = api.get_glossary()
check("glossary lists names", any(item["term"] == "ハイダ" for item in data["terms"]))
api.save_note("ハイダ", "The main character")
check("a note is saved", json.loads(app.NOTES_FILE.read_text(encoding="utf-8"))["ハイダ"] == "The main character")
result = api.read_text("ハイダさま")
check("the note reaches the pop-up", row_for(result, "ハイダ")["note"] == "The main character")
check("add a term", api.add_term(" テンガイ "))
result = api.read_text("このテンガイを")
check("a new term is treated as a name", row_for(result, "テンガイ")["kind"] == "name")
api.remove_term("テンガイ")
result = api.read_text("このテンガイを")
check("a removed term goes back to the dictionary", row_for(result, "テンガイ")["kind"] == "word")
check("empty terms are refused", not api.add_term("   "))
api.save_note("ハイダ", "")
check("an empty note clears it", "ハイダ" not in api.notes)

# 3. Audio, using the real audio source for one word.
option = {"word": "試験", "reading": "しけん", "kanji": ["試験"]}
played = api.play_audio(option)
check("audio comes back playable", played.get("url", "").startswith("data:audio/mpeg;base64,"))
calls = []
real_fetch = app.anki.fetch_audio
app.anki.fetch_audio = lambda word, reading: calls.append(word) or b"mp3"
api.play_audio(option)
check("audio isn't downloaded twice", calls == [])
none = {"word": "ぽわっと", "reading": "ぽわっと", "kanji": []}
app.anki.fetch_audio = lambda word, reading: None
check("no recording gives a clear message", "error" in api.play_audio(none))
app.anki.fetch_audio = real_fetch

# 4. Backups.
files = [app.FONT_FILE, app.NAMES_FILE, app.CHOICES_FILE, app.NOTES_FILE, app.KNOWN_FILE]
made = backup.make_backup(HERE, app.BACKUPS, files, app.CAPTURES, day="2026-11-01")
check("a backup is made", made is not None and made.exists())
check("only one backup a day", backup.make_backup(HERE, app.BACKUPS, files, app.CAPTURES, day="2026-11-01") is None)
with zipfile.ZipFile(made) as archive:
    names = archive.namelist()
    check("it holds the learned letters", "font.npz" in names and archive.read("font.npz") == app.FONT_FILE.read_bytes())
    check("it holds captures", any(n.startswith("captures/") and n.endswith(".png") for n in names) and "captures/history.json" in names)
    # A real restore: unpack it and load the letters.
    restored = temp / "restored"
    archive.extractall(restored)
loaded = app.load_font(restored / "font.npz")
original = app.load_font(app.FONT_FILE)
check("a restored letter file works", loaded[0] == original[0] and len(loaded[1]) == len(original[1]))
for day in range(2, 12):
    backup.make_backup(HERE, app.BACKUPS, files, app.CAPTURES, day=f"2026-11-{day:02}")
kept = sorted(p.name for p in app.BACKUPS.glob("backup_*.zip"))
check("only the last 7 are kept", len(kept) == 7 and kept[0] == "backup_2026-11-05.zip" and kept[-1] == "backup_2026-11-11.zip", str(kept[0]))
check("no unfinished files remain", not list(app.BACKUPS.glob("unfinished_*")))
check("latest backup is reported", backup.latest(app.BACKUPS) == "backup_2026-11-11.zip")

# 5. Saving letters leaves a whole file.
before = len(api.letters)
app.save_font(app.FONT_FILE, api.letters, api.squares)
check("letters save through a second file", len(app.load_font(app.FONT_FILE)[0]) == before and not (temp / "font_saving.npz").exists())

api.stream.stop()
shutil.rmtree(temp, ignore_errors=True)
print("\nFailures:", failures)

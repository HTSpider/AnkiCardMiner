"""Tests the cleanup features using copies of app data. Creates no Anki cards."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import paths
import shutil
import tempfile
import time
from pathlib import Path

from PIL import Image

import app
from font_labels import ALL_LABELS

HERE = Path(__file__).parent
IMAGES = HERE / "test_images"
PREFIX = "3DSnickerStream-2026-11-01_"
failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


# Everything the test saves goes to a temporary folder, so real data is untouched.
temp = Path(tempfile.mkdtemp())
app.CAPTURES = temp / "captures"
app.HISTORY_FILE = app.CAPTURES / "history.json"
app.KNOWN_FILE = temp / "known.json"
app.CHATS_FILE = temp / "chats.json"
app.SETTINGS_FILE = temp / "settings.json"
app.MEANINGS_FILE = temp / "meanings.json"
app.CHOICES_FILE = temp / "choices.json"
app.NAMES_FILE = temp / "names.json"
app.FONT_FILE = temp / "font.npz"
shutil.copy(paths.USER_DATA / "font.npz", app.FONT_FILE)
app.translate = lambda text: f"EN[{text}]"
app.STABLE_WAIT = 0.01
api = app.Api()


def image(name):
    return Image.open(IMAGES / (PREFIX + name + ".png")).convert("RGB")


# 1. Half-written text: the app waits for it to stop changing.
full = image("16-29-58")
box = app.find_dialogue_box(full)
partial = full.copy()
left, top, right, bottom = box
partial.paste((0, 0, 170), (left + (right - left) // 2, top + 8, right - 6, bottom - 6))
frames = iter([partial, full, full, full])
picked = api._wait_for_text(lambda: next(frames))
result = api._read_frame(picked)
check("waits for a half-written line to finish", result["sentence"] == "「こんにちはハイダさまきょうがモリビトのしけんでしたよね？", result["sentence"])

# 2. Repeats don't add to the history.
count = len(api.history)
api._read_frame(full)
check("reading the same line again adds no duplicate", len(api.history) == count)

# 3. Learning asks first and can be undone.
tiles = api.current["tiles"]
square = tiles[1]
tiles[1] = ("ぬ", 0.05, square[2])
before = len(api.letters)
out = api.read_text(result["plain"])
check("a correction learns nothing until confirmed", len(api.letters) == before and out["teach"] == [{"was": "ぬ", "now": "こ"}], str(out["teach"]))
taught = api.confirm_teach()
check("confirm teaches the letter", taught == ["こ"] and len(api.letters) == before + 1)
check("undo removes it again", api.undo_teach() and len(api.letters) == before and not api.undo_teach())
reloaded = app.load_font(app.FONT_FILE)
check("undo is saved to the file", len(reloaded[0]) == before)
api.current["tiles"][1] = ("ぬ", 0.05, square[2])
api.read_text("completely different text")
check("a rewritten sentence teaches nothing", api.pending == [])

# 4. Reopened captures keep their spaces, and so split as well as the original.
first = api._read_frame(image("16-30-07"))
reopened = api.open_capture(api.history[0]["file"])
check("reopened capture keeps spaces", reopened["plain"] == first["plain"] and [w["text"] for w in reopened["words"]] == [w["text"] for w in first["words"]])

# 5. Your word choice reaches the translation and is remembered.
api._read_frame(image("16-19-56"))
row = next(w for w in api._analyse(api.current["lines"], [])["words"] if w["text"] == "じしん")
check("default for じしん is the wrong word", row["options"][0]["word"] == "自身")
check("translation starts with the default", "自身" in api.translation())
api.choose("じしん", "自信", "じしん")
check("translation follows your choice", "自信" in api.translation(), api.translation())
row = next(w for w in api._analyse(api.current["lines"], [])["words"] if w["text"] == "じしん")
check("your choice comes first next time", row["options"][0]["word"] == "自信")

# 6. Joining boxes.
one = api._read_frame(image("16-29-35"))
count = len(api.history)
same = api._read_frame(image("16-29-35"), join=True)
check("joining the same box is refused", "error" in same)
joined = api._read_frame(image("16-29-38"), join=True)
expected = "「これからでしょ？モリビトのしけん「タチバナせんせいがなかでまってるよ"
check("joined sentence drops the repeated speaker", joined["sentence"] == expected and joined["speaker"] == "レン", joined["sentence"])
check("joined capture replaces the first in history", len(api.history) == count and api.history[0]["sentence"] == expected)

# 7. Casual reading, grammar labels, whole sound words.
api._read_frame(image("16-29-27"))
words = {w["text"]: w for w in api._analyse(api.current["lines"], [])["words"]}
print("Words:", list(words))
warm = words.get("あったかく")
check("あったかく stays whole with its casual reading", warm is not None and warm["options"][0]["reading"] == "あったかい", warm and warm["options"][0]["reading"])
check("ぽわっと stays whole", "ぽわっと" in words and words["ぽわっと"]["kind"] == "unknown")
check("particles are labelled grammar", words["に"]["options"][0]["grammar"] and words["が"]["options"][0]["grammar"])
check("casual card reading looks right", app.anki.ruby_reading("暖かい", "あったかい") == "<ruby>暖<rt>あった</rt></ruby>かい")

# 8. Looking up selected letters.
looked = api.lookup_text("あったかく")
check("selection finds a word", looked[0]["kind"] == "word" and looked[0]["options"][0]["word"] == "暖かい")
check("selection reports unknown words", api.lookup_text("ぽわっと")[0]["kind"] == "unknown")

# 9. Deleting a capture.
name = api.history[0]["file"]
check("deleting removes a capture", api.delete_capture(name) and not (app.CAPTURES / name).exists() and all(h["file"] != name for h in api.history))

# 10. Menu text through the area reader.
MENUS = {"16-27-18": "・ゲームのデータをセーブします", "16-27-37": "・あつめたカードをしらべます", "16-27-39": "・メモをへんしゅうできません"}
for name, truth in MENUS.items():
    menu = image(name)
    screen = api._read_frame(menu)
    check("menu is treated as no box, area allowed", screen.get("canArea") is True)
    out = api.read_rectangle(78 / menu.width, 40 / menu.height, 300 / menu.width, 58 / menu.height)
    text = out.get("sentence", out.get("error"))
    right_count = sum(a == b for a, b in zip(text, truth))
    print(f"   menu truth {truth} | read {text} | unsure {out.get('unsure')} | {right_count}/{len(truth)} letters match in place")

api.stream.stop()
shutil.rmtree(temp, ignore_errors=True)
print("\nFailures:", failures)

"""Tests fixing letters and multi-box captures, using temporary copies of app data."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import paths
import difflib
import io
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

import app

HERE = Path(__file__).parent
images_folder = HERE / "test_images"
CAPTURE = images_folder / "3DSnickerStream-2026-11-01_16-30-07.png"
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
shutil.copy(paths.USER_DATA / "font.npz", app.FONT_FILE)
shutil.copy(paths.USER_DATA / "names.json", app.NAMES_FILE)
# Forget ま in this private copy, which recreates a real misread: また is read as あた.
forget_letters, forget_squares = app.load_font(app.FONT_FILE)
keep = [i for i, letter in enumerate(forget_letters) if letter != "ま"]
app.save_font(app.FONT_FILE, [forget_letters[i] for i in keep], [forget_squares[i] for i in keep])
api = app.Api()

# The misread.
result = api.read_file(str(CAPTURE))
print("Read:", result["sentence"], "| unsure:", result["unsure"])
check("the wrong letter is outlined", len(result["unsure"]) == 1 and "あたおいで" in result["sentence"], str(result["unsure"]))
position = result["sentence"].index("あたおいで")
check("it's the right letter that's outlined", position in result["unsure"])

# Suggestions.
options = api.letter_options(position)
letters = [item["letter"] for item in options["suggestions"]]
print("Suggestions:", [(s["letter"], s["text"], s["word"], s["meaning"]) for s in options["suggestions"]])
print("Looks similar:", options["similar"])
check("ま is suggested", "ま" in letters)
check("learned letters like よ aren't suggested", "よ" not in letters and "す" not in letters)
check("the game's pixels are provided", options["picture"].startswith("data:image/png"))
check("the chart holds every kana", "げ" in options["hiragana"] and "ゲ" in options["katakana"])

# Fixing it.
before = len(api.letters)
fixed = api.fix_letter(position, "ま")
print("Fixed:", fixed["sentence"], "| words:", [w["text"] for w in fixed["words"]], fixed["fixed"])
check("the sentence is corrected", "またおいで" in fixed["sentence"])
check("the outline is gone", position not in fixed["unsure"])
check("the letter is learned", len(api.letters) == before + 1 and "ま" in api.letters)
check("it's saved to the file", "ま" in app.load_font(app.FONT_FILE)[0])
check("the word list is right now", any(w["text"] == "また" for w in fixed["words"]), str([w["text"] for w in fixed["words"]]))

# The real proof: read the same picture from scratch, as a new session would.
fresh = app.Api()
again = fresh.read_file(str(CAPTURE))
check("a new session reads it correctly", "またおいで" in again["sentence"], again["sentence"])
check("a new session isn't unsure about it", again["unsure"] == [], str(again["unsure"]))
api = fresh

# Undo.
result = api.read_file(str(CAPTURE))
position = result["sentence"].index("またおいで")
before = len(api.letters)
api.fix_letter(position, "よ")
undone = api.undo_fix()
check("undo restores the sentence and letters", "またおいで" in undone["sentence"] and len(api.letters) == before)
check("undo is saved", len(app.load_font(app.FONT_FILE)[0]) == before)
check("a second undo is refused", "error" in api.undo_fix())

# One teach also solves the same unknown letter elsewhere in the sentence.
letters, squares = app.load_font(app.FONT_FILE)
keep = [i for i, letter in enumerate(letters) if letter != "ご"]
api.letters, api.squares = [letters[i] for i in keep], [squares[i] for i in keep]
repeat = api.read_file(str(images_folder / "3DSnickerStream-2026-11-01_16-29-36.png"))
print("With ご forgotten, read:", repeat["sentence"], "| unsure:", repeat["unsure"])

# An old capture can teach too.
api = app.Api()
shutil.copy(CAPTURE, app.CAPTURES / "old.png")
api.history.insert(0, {"file": "old.png", "sentence": "x", "speaker": None, "time": 1,
                       "plain": "モリビトの しけんに\nごうかくしたら\nあた おいで"})
letters, squares = app.load_font(app.FONT_FILE)
keep = [i for i, letter in enumerate(letters) if letter != "ま"]
api.letters, api.squares = [letters[i] for i in keep], [squares[i] for i in keep]
opened = api.open_capture("old.png")
position = opened["sentence"].index("あたおいで")
check("a reopened capture still outlines the letter", position in opened["unsure"], str(opened["unsure"]))
count = len(api.letters)
out = api.fix_letter(position, "ま")
check("a reopened capture can teach", out["fixed"]["learned"] and len(api.letters) == count + 1)

# An older joined capture: only its last box's picture survives, so earlier boxes edit text only.
api.history.insert(0, {"file": "old.png", "sentence": "x", "speaker": None, "time": 1,
                       "plain": "「はい、ちゅうもく！\nモリビトの しけんに\nごうかくしたら\nまた おいで"})
joined = api.open_capture("old.png")
first_box = api.fix_letter(joined["sentence"].index("ちゅ"), "し")
check("an earlier joined box changes text without learning", first_box["fixed"]["learned"] is False and "しゅう" in first_box["sentence"])

# The rest uses a full copy of the real letters again.
shutil.copy(paths.USER_DATA / "font.npz", app.FONT_FILE)

# A battle's taller box, with a portrait beside the text.
from font_labels import ALL_LABELS, BATTLE_IMAGE, BATTLE_TEXT

battle_api = app.Api()
battle = battle_api.read_file(str(images_folder / BATTLE_IMAGE))
print("Battle:", battle["plain"].replace("\n", " / "), "| unsure:", battle["unsure"])
check("a battle box is read correctly", battle["sentence"] == BATTLE_TEXT.replace("/", ""), battle["sentence"])
check("the portrait isn't read as letters", battle["unsure"] == [] and len(battle["plain"].split("\n")) == 4)
wrong = []
for name, truth in ALL_LABELS.items():
    normal = Image.open(images_folder / name).convert("RGB")
    cells = app.read_text(normal, app.find_dialogue_box(normal), battle_api.letters, battle_api.squares)
    read = "/".join("".join(cell[0] for cell in line if cell) for line in cells)
    if read != truth:
        wrong.append(f"{name}: {read}")
check("normal dialogue boxes still read correctly", not wrong, str(wrong[:3]))


def compressed(picture, quality):
    """What a picture looks like after passing through the video stream's compression."""
    buffer = io.BytesIO()
    picture.resize((400, 240)).save(buffer, "JPEG", quality=quality)
    return Image.open(io.BytesIO(buffer.getvalue())).convert("RGB")


for quality in (90, 70):
    wrong = []
    letters_total = letters_right = 0
    portrait_read = False
    for name, truth in [*ALL_LABELS.items(), (BATTLE_IMAGE, BATTLE_TEXT)]:
        original = Image.open(images_folder / name).convert("RGB")
        if original.width > 500:
            continue  # a full-window screenshot, not a picture of the console's screen
        if original.width < 380:
            # A saved capture is only the game's part of the screen, so put it back on one.
            screen = Image.new("RGB", (400, 240))
            screen.paste(original, ((400 - original.width) // 2, 0))
            original = screen
        picture = compressed(original, quality)
        cells = app.read_text(picture, app.find_dialogue_box(picture), battle_api.letters, battle_api.squares)
        read = "/".join("".join(cell[0] for cell in line if cell) for line in cells)
        letters_total += len(truth)
        # Compare properly, so one missing letter doesn't count everything after it as wrong.
        letters_right += sum(block.size for block in difflib.SequenceMatcher(None, read, truth, autojunk=False).get_matching_blocks())
        if name == BATTLE_IMAGE:
            portrait_read = any(not line.startswith(start) for line, start in zip(read.split("/"), ("バ", "つ", "で", "み")))
        if read != truth:
            wrong.append(f"{name}: {read}")
    print(f"   Compressed twice at {quality}: {letters_right}/{letters_total} letters right, differences: {wrong}")
    check(f"nearly everything reads correctly compressed twice at {quality}", letters_right / letters_total >= 0.97)
    check(f"the portrait stays out when compressed at {quality}", not portrait_read)
battle_api.stream.stop()

# Teaching digits and a new letter, from a battle line with a number.
from font_labels import NUMBER_IMAGE, NUMBER_TEXT

real_letters, real_squares = app.load_font(paths.USER_DATA / "font.npz")
keep = [i for i, letter in enumerate(real_letters) if letter not in ("2", "0", "び")]
app.save_font(app.FONT_FILE, [real_letters[i] for i in keep], [real_squares[i] for i in keep])
number_api = app.Api()
number_line = number_api.read_file(str(images_folder / NUMBER_IMAGE))
print("Number line:", number_line["sentence"], "| unsure:", number_line["unsure"])
check("unknown digits and letters are outlined", len(number_line["unsure"]) == 3, str(number_line["unsure"]))
options = number_api.letter_options(number_line["unsure"][0])
check("the chart offers digits", "2" in options["symbols"] and "0" in options["symbols"] and "…" in options["symbols"])
digit_position = number_line["unsure"][0]
number_api.fix_letter(digit_position, "2")
number_api.fix_letter(digit_position + 1, "0")
fixed_line = number_api.fix_letter(number_line["unsure"][2], "び")
expected = NUMBER_TEXT.replace("/", "")
check("the line is corrected", fixed_line["sentence"] == expected and fixed_line["unsure"] == [], fixed_line["sentence"])
number_rows = [row for row in fixed_line["words"] if row["kind"] == "number"]
check("20 is one number, not dictionary words", [row["text"] for row in number_rows] == ["20"])
check("the word after it is the counter", any(row["text"] == "コ" and row["options"] and row["options"][0]["word"] == "個" for row in fixed_line["words"]), str([row["text"] for row in fixed_line["words"]]))
check("そうび is found", any(row["options"] and row["options"][0]["word"] == "装備" for row in fixed_line["words"]))
relearned = app.Api()
check("a new session reads the digits", relearned.read_file(str(images_folder / NUMBER_IMAGE))["sentence"] == expected)
relearned.stream.stop()
number_api.stream.stop()
shutil.copy(paths.USER_DATA / "font.npz", app.FONT_FILE)

# Dark text on a light background, as on cards, reads the same as light text on dark.
menu = Image.open(images_folder / "3DSnickerStream-2026-11-01_16-27-18.png").convert("RGB")
menu_rectangle = (78, 40, 300, 58)
menu_letters, menu_squares = app.load_font(paths.USER_DATA / "font.npz")
normal_text = "".join(cell[0] for line in app.read_area(menu, menu_rectangle, menu_letters, menu_squares) for cell in line if cell)
flipped_text = "".join(cell[0] for line in app.read_area(ImageOps.invert(menu), menu_rectangle, menu_letters, menu_squares) for cell in line if cell)
print("Menu:", normal_text, "| flipped:", flipped_text)
check("a menu line still reads correctly", normal_text == "・ゲームのデータをセーブします", normal_text)
check("dark text on light reads the same", flipped_text == normal_text, flipped_text)

# Dragging over text finds the letters and leaves artwork out.
def area_text(picture, rectangle):
    cells = app.read_area(picture, rectangle, menu_letters, menu_squares)
    return "/".join("".join(cell[0] for cell in line if cell) for line in cells)


for name, rectangle, truth in (
    ("3DSnickerStream-2026-11-01_16-27-18.png", (78, 40, 300, 58), "・ゲームのデータをセーブします"),
    ("3DSnickerStream-2026-11-01_16-27-37.png", (78, 40, 300, 58), "・あつめたカードをしらべます"),
    ("3DSnickerStream-2026-11-01_16-27-39.png", (78, 40, 300, 58), "・メモをへんしゅうできません"),
    (BATTLE_IMAGE, (0, 165, 267, 235), BATTLE_TEXT),
):
    read = area_text(Image.open(images_folder / name).convert("RGB"), rectangle)
    check(f"dragging reads {truth[:8]}", read == truth, read)

# A card, from a blurry copy of a screenshot: the only card picture so far.
card = Image.open(images_folder / "card_blurry.png").convert("RGB")
check("dragging reads a card's title", area_text(card, (140, 8, 240, 28)) == "たいまつ", area_text(card, (140, 8, 240, 28)))
check("dragging finds a card's three description lines", area_text(card, (140, 186, 262, 232)).count("/") == 2, area_text(card, (140, 186, 262, 232)))
card_api = app.Api()
card_api._read_frame(card)
history_before = len(card_api.history)
whole_card = card_api.read_rectangle(0.1, 0.0, 0.9, 1.0)
check("dragging over the whole card is refused", "Drag closer" in whole_card.get("error", ""), str(whole_card.get("error")))
check("a refused drag changes nothing", len(card_api.history) == history_before and card_api.current["lines"] == [])
check("a screen with no box is kept for checking", (app.CAPTURES / "last_screen.png").exists())
card_api.stream.stop()

# Box splits.
images = HERE / "test_images"
api = app.Api()
one = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-29-35.png"))
check("a single box has no split", one["boxBreaks"] == [])
two = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-29-38.png"), join=True)
check("the split is where box 2 begins", two["boxBreaks"] == [len(one["sentence"])] and two["sentence"][two["boxBreaks"][0]:].startswith("「タチバナ"), str(two["boxBreaks"]))
three = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-30-07.png"), join=True)
check("a third box adds a second split", len(three["boxBreaks"]) == 2 and three["sentence"][three["boxBreaks"][1]:].startswith("モリビト"), str(three["boxBreaks"]))
reopened = api.open_capture(api.history[0]["file"])
check("a reopened capture keeps its splits", reopened["boxBreaks"] == three["boxBreaks"])
edited = api.read_text("short text")
check("rewriting the text drops the split", edited["boxBreaks"] == [])
single = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-29-58.png"))
check("a new line starts with no split", single["boxBreaks"] == [])

# Each box keeps its own picture.
files_before = set(app.CAPTURES.glob("*.png"))
first = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-14-45.png"))
second = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-15-16.png"), join=True)
third = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-19-39.png"), join=True)
check("three boxes give three pictures", len(third["boxPictures"]) == 3 and all(third["boxPictures"]))
check("each box's picture is different", len(set(third["boxPictures"])) == 3)
check("the first box's picture is its own", third["boxPictures"][0] == first["picture"])
item = api.history[0]
check("all three are kept on disk", len(item["box_files"]) == 3 and all((app.CAPTURES / f).exists() for f in item["box_files"]))
check("joining leaves one history entry", sum(1 for h in api.history if "ここは" in h["sentence"]) == 1)

# The card gets the picture of the word's own box. Nothing is really sent to Anki here.
sent = []
real_ask = app.anki.ask
app.anki.ask = lambda action, **params: sent.append(params) or 1
api.deck.refresh = lambda: True
app.anki.fetch_audio = lambda word, reading: None
app.translate = lambda text: "EN"
option = {"word": "村", "reading": "むら", "kanji": ["村"], "surface": "むら", "senses": [{"pos": [], "gloss": ["village"]}]}
api.add_card("Words ive found", option, third["sentence"], 0)
api.add_card("Words ive found", option, third["sentence"], 2)
api.add_card("Words ive found", option, third["sentence"], None)
import base64
own = [base64.b64decode(p["note"]["picture"][0]["data"]) for p in sent if "note" in p]
check("a word from box 1 gets box 1's picture", own[0] == api.current["box_pictures"][0])
check("a word from box 3 gets box 3's picture", own[1] == api.current["box_pictures"][2])
check("a word with no box gets the newest picture", own[2] == api.current["picture"])
notes = [p["note"]["fields"] for p in sent if "note" in p]
print("Card sentences:", [n["Source Sentence"] for n in notes])
check("box 1's card has only box 1's sentence", notes[0]["Source Sentence"].replace("<b>", "").replace("</b>", "") == "「ここは【コトノハのむら】です")
check("the word is bold in its own box", "<b>むら</b>" in notes[0]["Source Sentence"])
check("box 3's card has only box 3's sentence", notes[1]["Source Sentence"] == "オレはモリビトをまもるコトダマだからな")
translated = []
app.translate = lambda text: translated.append(text) or f"EN[{text}]"
api.translations = {}
api.add_card("Words ive found", option, third["sentence"], 0)
last = [p for p in sent if "note" in p][-1]["note"]["fields"]
check("the translation covers only that box", "コトダマ" not in last["Translation"] and "コトノハ" in last["Translation"], last["Translation"])
check("the whole-sentence translation still covers all boxes", "コトノハ" in api.translation() and "コトダマ" in api.translation())
check("translation can follow the box on screen", "コトダマ" not in api.translation_for(0) and "コトノハ" in api.translation_for(0))
check("translation for All covers everything", "コトノハ" in api.translation_for(None) and "コトダマ" in api.translation_for(None))
one_box = api.current
api.current = {**one_box, "box_starts": [0]}
whole, _ = api._box_part(None)
check("no box given keeps the whole text", whole == third["sentence"])
api.current = one_box
app.anki.ask = real_ask

# Reopening: pictures come back, and any box can teach.
name = api.history[0]["file"]
reopened = api.open_capture(name)
check("a reopened capture has all its pictures", len(reopened["boxPictures"]) == 3 and all(reopened["boxPictures"]))
position = reopened["sentence"].index("コトノハ")
check("box 1 of a reopened capture can teach", api.fix_letter(position, "コ")["fixed"]["learned"])
api.undo_fix()
continued = api.read_file(str(images / "3DSnickerStream-2026-11-01_16-19-54.png"), join=True)
check("joining after reopening keeps the pictures", len(continued["boxPictures"]) == 4 and all(continued["boxPictures"]))
latest = api.history[0]
api.delete_capture(latest["file"])
check("deleting removes every picture", not any((app.CAPTURES / f).exists() for f in latest["box_files"]))

# A capture from before pictures were kept per box.
old_item = {"file": "only_last.png", "sentence": "x", "speaker": None, "time": 1,
            "plain": "「はい、ちゅうもく！\nだいじなこと いうぞー\nモリビトの しけんに\nごうかくしたら\nまた おいで"}
shutil.copy(CAPTURE, app.CAPTURES / "only_last.png")
api.history.insert(0, old_item)
old = api.open_capture("only_last.png")
check("an old capture shows no picture for its earlier box", old["boxPictures"][0] is None and old["boxPictures"][1] is not None, str(len(old["boxPictures"])))

api.stream.stop()
shutil.rmtree(temp, ignore_errors=True)
print("\nFailures:", failures)

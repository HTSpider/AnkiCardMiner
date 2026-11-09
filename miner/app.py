"""The app: a window showing a game or anime line, its words, and an Add button for Anki."""
import base64
import ctypes
import hashlib
import html
import random
import re
from ctypes import wintypes
import io
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import webview
from PIL import Image

import ai
import anki
import backup
import discord
import library
import seanime
import subtitles
from capture import crop_game, find_dialogue_box, find_viewer_window, grab_window
from font_match import closest_letters, load_font, match_one, read_area, read_text, save_font, tile_picture
import ntr
from ntr import BOTTOM, TOP, Stream, console_answers, send_start
from translate import translate
from paths import CODE, USER_DATA
from windows_shell import APP_ID, ICON_FILE, set_window_identity
from words import PUNCTUATION, Dictionary, analyse, split_sentence, with_kanji

HERE = CODE
APP_TITLE = "Anki Card Miner"
DEMO_TITLE = "Anki Card Miner Demo"
CAPTURES = USER_DATA / "captures"
HISTORY_FILE = CAPTURES / "history.json"
KNOWN_FILE = USER_DATA / "known.json"
NAMES_FILE = USER_DATA / "names.json"
CHOICES_FILE = USER_DATA / "choices.json"
NOTES_FILE = USER_DATA / "notes.json"
SETTINGS_FILE = USER_DATA / "settings.json"
MEANINGS_FILE = USER_DATA / "meanings.json"
CHATS_FILE = USER_DATA / "chats.json"
GRAMMAR_FILE = USER_DATA / "grammar.json"
BACKUPS = USER_DATA / "backups"
SUBTITLE_CACHE = USER_DATA / "subtitles"
CARD_AUDIO = ("line", "word", "both")  # what an anime card plays: the show's line, the word, or both
FONT_FILE = USER_DATA / "font.npz"
UNSURE_ABOVE = 0.02  # letters scoring worse than this are highlighted for checking
AREA_CHECK_FROM = 25  # a dragged area with at least this many letters...
AREA_CHECK_ROWS = 4  # ...or this many rows...
AREA_MOST_UNSURE = 0.7  # ...is refused if more than this share of them are unsure
MAX_OPTIONS = 12
CHECK_EVERY = 3  # seconds between looks for the console while no pictures are arriving
RETRY_START_AFTER = 15  # seconds before asking NTR to start streaming again
STABLE_WAIT = 0.3  # seconds between looks while text is still appearing
STABLE_TRIES = 10
HIRAGANA = "あいうえおかがきぎくぐけげこごさざしじすずせぜそぞただちぢつづてでとどなにぬねのはばぱひびぴふぶぷへべぺほぼぽまみむめもやゆよらりるれろわをんぁぃぅぇぉっゃゅょ"
KATAKANA = "アイウエオカガキギクグケゲコゴサザシジスズセゼソゾタダチヂツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミムメモヤユヨラリルレロワヲンァィゥェォッャュョー"
SYMBOLS = "0123456789…。、！？「」『』【】ー・：♥"
MAX_SUGGESTIONS = 5
VERY_COMMON = 6.0  # word frequency (zipf) above which Learn next leaves a word out
KANJI = "[\u4e00-\u9fff]"
GRAMMAR_LABELS = {"exp", "prt", "conj", "int", "aux", "aux-v", "aux-adj", "cop"}  # dictionary labels for grammar
HISTORY_SHOWN = 60  # pictures are sent to the screen, so don't send thousands at once
WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG = 0, 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010


def data_url(png):
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def to_png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=0), encoding="utf-8")


def can_read_area(image):
    """The area reader needs a picture that shows the game at a known size."""
    is_screen = image.height <= 260 and image.width >= 380
    is_game = abs(image.width / image.height - 160 / 144) < 0.03
    return is_screen or is_game


def is_grammar_word(word, option):
    """Kana-only words whose main meaning is a particle, conjunction, set phrase or helper verb, like か, では, んだ and でる."""
    if re.search(KANJI, word) or not option["senses"]:
        return False
    return bool(set(option["senses"][0]["pos"]) & GRAMMAR_LABELS)


def short_meaning(field):
    """The first few meanings from a card's meaning field, without dictionary labels or example sentences."""
    blocks = re.findall(r'<ul[^>]*data-sc-content="glossary"[^>]*>(.*?)</ul>', field, re.S)
    items = [re.sub(r"<[^>]+>", "", li).strip() for block in blocks for li in re.findall(r"<li[^>]*>(.*?)</li>", block, re.S)]
    if not items:
        text = re.sub(r"<style.*?</style>", "", field, flags=re.S)
        text = re.sub(r"</(li|div|p)>|<br\s*/?>", "; ", text)
        items = [part.strip() for part in re.sub(r"<[^>]+>", "", text).split(";")]
    items = [re.sub(r"\([^)]*(JMdict|Jitendex)[^)]*\)", "", html.unescape(item)).replace("\xa0", " ").strip(" ;") for item in items]
    return "; ".join(list(dict.fromkeys(item for item in items if item))[:4])[:120]


def lines_to_text(lines):
    return "\n".join("".join(letter or " " for letter in line) for line in lines)


class Api:
    """Everything the screen can ask for. Each method is called from index.html."""

    def __init__(self):
        CAPTURES.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.dictionary = Dictionary()
        self.deck = anki.Deck()
        self.deck.refresh()  # fails fast when Anki is closed; refreshed again once it opens
        self.deck_refreshed = time.time()
        self.letters, self.squares = load_font(FONT_FILE)
        self.known = set(read_json(KNOWN_FILE, []))
        self.choices = read_json(CHOICES_FILE, {})
        self.history = read_json(HISTORY_FILE, [])
        self.current = None
        self.last_words = []
        self.translations = {}
        self.pending = []
        self.last_taught = 0
        self.stream = Stream()
        self.link = "checking"
        self.start_lock = threading.Lock()
        self.last_start = 0
        self.notes = read_json(NOTES_FILE, {})
        self.audio_cache = {}
        self.settings = read_json(SETTINGS_FILE, {})
        anki.configure(self.settings)
        ntr.CONSOLE_IP = self.settings.get("consoleIp") or ntr.CONSOLE_IP
        self.all_decks = []  # every deck in Anki, for the deck menus
        self.meanings = read_json(MEANINGS_FILE, {})
        self.chats = read_json(CHATS_FILE, {})
        self.grammar = read_json(GRAMMAR_FILE, {})
        self.account = None
        self.picked_spellings = {}  # kana -> the kanji the AI chose for the line on screen
        self._window = None
        self._bridge = seanime.Bridge(self.save_anime_line, self.discord_request)
        self._bridge.on_japanese = self.japanese_subtitles
        self._bridge.on_manga = self.save_manga_line
        self._bridge.on_jimaku = self.jimaku_from_kotatsu
        self._bridge_working = False
        self._subtitles = {}  # episode path -> what subtitles.find returned
        self._subtitle_lock = threading.Lock()
        self._finding = None
        self._library = library.Library(USER_DATA, self.settings)
        self._stats = None  # (when, deck numbers), so the tabs don't ask Anki every time
        self._line_words = {}  # capture file -> its words, for Learn next
        self._refreshing = False

    # ----- Backup -----

    def backup_today(self):
        """Makes today's backup if there isn't one yet."""
        files = [FONT_FILE, NAMES_FILE, CHOICES_FILE, NOTES_FILE, KNOWN_FILE, MEANINGS_FILE, CHATS_FILE, GRAMMAR_FILE,
                 SETTINGS_FILE]
        with self.lock:
            media = {name for item in self.history if item.get("source") == "anime"
                     for name in (item["file"], item.get("gif"), item.get("audio")) if name}
            return backup.make_backup(USER_DATA, BACKUPS, files, CAPTURES, media=media)

    # ----- Connection -----

    def open_anki(self):
        """Opens Anki minimised if it isn't running and the setting is on, so cards can be checked and added."""
        if self.settings.get("openAnki", True) and not anki.is_open(remember=0):
            anki.open_in_background()

    def status(self):
        if not self.deck.connected and anki.is_open() and not self._refreshing:
            # Anki has just opened: catch up on which words are in the decks, without holding up the screen.
            self._refreshing = True
            threading.Thread(target=self._catch_up_with_anki, daemon=True).start()
        with self.lock:
            link = "streaming" if self.stream.alive() else self.link
            return {
                "anki": self.deck.connected,
                "link": link,
                "fps": self.stream.frames_per_second(TOP),
                "fpsBottom": self.stream.frames_per_second(BOTTOM),
                "decks": self.all_decks or anki.DECKS,
                "cards": len(self.deck.index),
                "letters": len(set(self.letters)),
                "game": self.settings.get("currentGame", "Koto Battle"),
                "deck": self.settings.get("deck"),
                "grammarDeck": anki.GRAMMAR_DECK,
            }

    def _load_deck_names(self):
        try:
            self.all_decks = sorted(anki.ask("deckNames", _timeout=5), key=str.lower)
        except (OSError, RuntimeError, ValueError):
            pass

    def _catch_up_with_anki(self):
        try:
            self._load_deck_names()
            with self.lock:
                self.deck.refresh()
                self.deck_refreshed = time.time()
                self._stats = None
        finally:
            self._refreshing = False

    def set_anki_startup(self, on):
        if not anki.set_start_with_windows(bool(on)):
            return {"error": "Anki wasn't found in its usual place, so it can't be started with Windows."}
        return {"startup": anki.starts_with_windows()}

    def set_open_anki(self, on):
        with self.lock:
            self.settings["openAnki"] = bool(on)
            write_json(SETTINGS_FILE, self.settings)
        return {"openAnki": bool(on)}

    def live_frame(self, screen=TOP):
        """The console's screen right now, for the small live view on the Game tab."""
        picture = self.stream.picture(screen)  # turned upright; NTR sends it lying on its side
        if picture is None:
            return None
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")

    def start_auto_connect(self):
        """Keeps the connection going in the background while the app is open."""
        threading.Thread(target=self._auto_connect, daemon=True).start()

    def _auto_connect(self):
        while True:
            self.check_connection()
            time.sleep(CHECK_EVERY)

    def check_connection(self):
        """One look at the console. Only asks it to stream if no pictures are arriving."""
        # The viewer and this app can't both receive the video, so step aside for the viewer.
        if find_viewer_window() is not None:
            self.stream.stop()
            self.link = "viewer"
            return
        if not self.stream.listen():
            self.link = "port_busy"
            return
        if self.stream.alive():
            self.link = "streaming"
            return
        if not console_answers():
            self.link = "no_console"
            return
        if time.time() - self.last_start < RETRY_START_AFTER:
            self.link = "no_pictures"
            return
        self._start_stream()

    def _start_stream(self):
        with self.start_lock:
            if self.stream.alive():
                return
            self.link = "connecting"
            self.last_start = time.time()
            try:
                send_start()
            except OSError:
                self.link = "no_console"
                return
            for _ in range(16):
                if self.stream.alive():
                    self.link = "streaming"
                    return
                time.sleep(0.25)
            self.link = "no_pictures"

    def connect_console(self):
        """Used by Read Screen, in case the background check hasn't connected yet."""
        if find_viewer_window() is not None:
            return {"error": "Close 3DSnickerStream first. Only one program can receive the video."}
        if not self.stream.listen():
            return {"error": "Another program is using the video port. Close any other viewers."}
        if self.stream.alive():
            return {"ok": True}
        if not console_answers():
            return {"error": "Can't find the console. Check it's on, on Wi-Fi, with NTR started."}
        self._start_stream()
        if self.stream.alive():
            return {"ok": True}
        return {"error": "The console answered, but no pictures arrived. The app will keep trying."}

    # ----- Reading the game -----

    def read_screen(self, screen=TOP, join=False):
        hwnd = find_viewer_window()
        if hwnd is not None:
            if screen == BOTTOM:
                return {"error": "The bottom screen needs 3DSnickerStream closed, so the app can receive the game itself."}

            def get_frame():
                return grab_window(hwnd)
        else:
            connected = self.connect_console()
            if "error" in connected:
                return connected

            def get_frame():
                return self.stream.picture(screen)
        try:
            frame = self._wait_for_text(get_frame)
        except RuntimeError as problem:
            return {"error": str(problem)}
        if frame is None:
            return {"error": f"No picture from the {screen} screen yet. Try again in a moment."}
        return self._read_frame(frame, join)

    def _wait_for_text(self, get_frame):
        """Text appears letter by letter, so wait until it stops changing."""
        previous = None
        frame = None
        for _ in range(STABLE_TRIES):
            frame = get_frame()
            if frame is None:
                return None
            box = find_dialogue_box(frame)
            if box is None:
                return frame
            with self.lock:
                cells = read_text(frame, box, self.letters, self.squares)
            text = [[cell[0] if cell else None for cell in line] for line in cells]
            if text == previous:
                return frame
            previous = text
            time.sleep(STABLE_WAIT)
        return frame

    def read_file(self, path, join=False):
        return self._read_frame(Image.open(path).convert("RGB"), join)

    def _read_frame(self, frame, join=False):
        with self.lock:
            box = find_dialogue_box(frame)
            if box is None:
                # No blue box to read, but keep the picture so the text can be typed in.
                picture = to_png(frame)
                (CAPTURES / "last_screen.png").write_bytes(picture)  # kept for checking problems later
                self.current = {"picture": picture, "tiles": [], "lines": [], "image": frame, "file": None}
                self.last_words = []
                self.pending = []
                return {"speaker": None, "sentence": "", "unsure": [], "plain": "", "words": [], "segments": [],
                        "picture": data_url(picture), "canArea": can_read_area(frame),
                        "notice": "No dialogue box found. Drag over text on the picture to read it, or type it below."}
            if time.time() - self.deck_refreshed > 60:
                self.deck.refresh()
                self.deck_refreshed = time.time()
            cells = read_text(frame, box, self.letters, self.squares)
            image = crop_game(frame, box)
            picture = to_png(image)
            lines = [[cell[0] if cell else None for cell in line] for line in cells]
            flat = [cell for line in cells for cell in line if cell]
            box_text = lines_to_text(lines)
            previous = self.current if join and self.current and self.current.get("lines") else None
            if previous and previous.get("box_text") == box_text:
                return {"error": "That's still the same box. Move to the next box in the game, then try again."}
            if previous and len(lines) >= 2:
                # A later box can repeat the speaker's name, which isn't part of the sentence.
                first, second = lines_to_text(lines[:1]).strip(), lines_to_text(lines[1:2]).strip()
                if second.startswith("「") and not first.startswith("「"):
                    flat = flat[sum(1 for letter in lines[0] if letter):]
                    lines = lines[1:]
            if previous:
                lines = previous["lines"] + lines
                flat = previous["tiles"] + flat
            box_starts = (previous.get("box_starts", [0]) + [len(previous["lines"])]) if previous else [0]
            self.current = {"picture": picture, "tiles": flat, "lines": lines, "image": image, "box_text": box_text,
                            "box_starts": box_starts,
                            "box_pictures": (previous.get("box_pictures", [previous["picture"]]) + [picture]) if previous else [picture],
                            "box_files": list(previous.get("box_files", [previous.get("file")])) if previous else []}
            self.pending = []
            result = self._analyse(lines, self._unsure_letters())
            self._remember(result, picture, previous)
            result["picture"] = data_url(picture)
            result["canArea"] = True
            result["joined"] = bool(previous)
            return result

    def _remember(self, result, picture, previous):
        """Saves the line in the history, without repeating the line already on top."""
        if previous and previous.get("file"):
            # The earlier boxes' pictures stay on disk, because each box keeps its own.
            item = next((h for h in self.history if h["file"] == previous["file"]), None)
            if item:
                self.history.remove(item)
        elif self.history and self.history[0].get("plain") == result["plain"]:
            self.current["file"] = self.history[0]["file"]
            self.current["box_files"] = self.history[0].get("box_files", [self.history[0]["file"]])
            return
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03}.png"
        (CAPTURES / name).write_bytes(picture)
        box_files = [file for file in self.current.get("box_files", []) if file] + [name]
        self.current["box_files"] = box_files
        self.history.insert(0, {"file": name, "sentence": result["sentence"], "speaker": result["speaker"], "game": self._game_name(),
                                "plain": result["plain"], "time": time.time(),
                                "box_starts": self.current.get("box_starts", [0]), "box_files": box_files})
        write_json(HISTORY_FILE, self.history)
        self.current["file"] = name

    def read_rectangle(self, left, top, right, bottom):
        """The player dragged over part of the picture. Each value is a fraction of its size."""
        with self.lock:
            image = self.current.get("image") if self.current else None
            if image is None:
                return {"error": "Read the screen first."}
            if not can_read_area(image):
                return {"error": "Area reading needs 3DSnickerStream closed, so the app gets the game's own picture."}
            rectangle = (left * image.width, top * image.height, right * image.width, bottom * image.height)
            cells = read_area(image, rectangle, self.letters, self.squares)
            flat = [cell for line in cells for cell in line if cell]
            if not flat:
                return {"error": "No text found there. Try dragging a bit more around the letters."}
            doubtful = sum(1 for cell in flat if cell[1] > UNSURE_ABOVE)
            looks_large = len(flat) >= AREA_CHECK_FROM or len(cells) >= AREA_CHECK_ROWS
            if looks_large and doubtful / len(flat) > AREA_MOST_UNSURE:
                return {"error": "That area doesn't look like clear text. Drag closer around just the letters."}
            lines = [[cell[0] if cell else None for cell in line] for line in cells]
            self.current.update({"tiles": flat, "lines": lines, "box_text": lines_to_text(lines), "box_starts": [0],
                                 "box_pictures": [self.current["picture"]], "box_files": []})
            self.pending = []
            result = self._analyse(lines, self._unsure_letters())
            self._remember(result, self.current["picture"], None)
            result["picture"] = data_url(self.current["picture"])
            result["canArea"] = True
            return result

    def read_text(self, text):
        """The player typed or fixed the sentence. The picture stays attached."""
        with self.lock:
            lines = [[letter if letter.strip() else None for letter in line] for line in text.split("\n")]
            lines = [line for line in lines if any(line)]
            teach = self._find_teachable(text)
            result = self._finish_edit(lines)
            result["teach"] = teach
            return result

    def _finish_edit(self, lines):
        """Re-reads the words after the text changed, and keeps the history up to date."""
        if self.current:
            self.current["lines"] = lines
        result = self._analyse(lines, self._unsure_letters())
        if self.current:
            for item in self.history:
                if item["file"] == self.current.get("file"):
                    item.update({"sentence": result["sentence"], "speaker": result["speaker"], "plain": result["plain"]})
            write_json(HISTORY_FILE, self.history)
            result["picture"] = data_url(self.current["picture"])
            image = self.current.get("image")
            result["canArea"] = image is not None and can_read_area(image)
            self._anime_parts(result)
        return result

    def _unsure_letters(self):
        """Which letters to outline, as positions among all the letters on screen."""
        if not self.current:
            return []
        lines = self.current.get("lines", [])
        typed = [letter for line in lines for letter in line if letter]
        tiles = self.current.get("tiles", [])
        if len(typed) != len(tiles):
            return []
        return [i for i, cell in enumerate(tiles) if cell and cell[0] == typed[i] and cell[1] > UNSURE_ABOVE]

    def _sentence_places(self):
        """For each letter of the sentence: its line, its column, and its index in the tiles."""
        lines = self.current["lines"]
        speaker, _ = split_sentence(lines)
        places, index = [], 0
        for line_number, line in enumerate(lines):
            for column, letter in enumerate(line):
                if letter:
                    if not (speaker and line_number == 0):
                        places.append((line_number, column, index))
                    index += 1
        return places

    def _tile_at(self, index):
        lines = self.current["lines"]
        tiles = self.current.get("tiles", [])
        if sum(1 for line in lines for letter in line if letter) != len(tiles):
            return None
        return tiles[index]

    def _suggest(self, phrase, at, candidates):
        """Tries each candidate letter in the phrase, and keeps those that make a real word."""
        found = []
        for letter in candidates:
            attempt = phrase[:at] + letter + phrase[at + 1:]
            best = None
            for start in range(max(0, at - 4), at + 1):
                for end in range(at + 1, min(len(attempt), at + 6) + 1):
                    text = attempt[start:end]
                    if len(text) < 2:
                        continue
                    entries = self.dictionary.lookup(text)
                    if not entries:
                        continue
                    # A word running from the phrase's start fits the game's spacing best.
                    score = len(text) ** 2 * max(entries[0]["zipf"] - 2, 0.5) * (2 if start == 0 else 1)
                    if best is None or score > best[0]:
                        entry = entries[0]
                        best = (score, {
                            "letter": letter, "text": text, "word": entry["kanji"][0] if entry["kanji"] else entry["kana"][0],
                            "meaning": entry["senses"][0]["gloss"][0],
                        })
            if best:
                found.append(best)
        found.sort(key=lambda item: -item[0])
        return [item[1] for item in found[:MAX_SUGGESTIONS]]

    def letter_options(self, position):
        """Everything needed to fix one letter of the sentence."""
        with self.lock:
            if not self.current or not self.current.get("lines"):
                return {"error": "Read a line first."}
            places = self._sentence_places()
            if not 0 <= position < len(places):
                return {"error": "That letter has moved. Read the line again."}
            line_number, column, index = places[position]
            line = self.current["lines"][line_number]
            start = column
            while start > 0 and line[start - 1]:
                start -= 1
            end = column + 1
            while end < len(line) and line[end]:
                end += 1
            phrase = "".join(line[start:end])
            read = line[column]
            cell = self._tile_at(index)
            learned = set(self.letters)
            pool = KATAKANA if "ァ" <= read <= "ヶ" or read == "ー" else HIRAGANA
            unsure = bool(cell and cell[1] > UNSURE_ABOVE)
            # If it were a learned letter it would normally match well, so an unsure
            # letter is most likely one the app hasn't learned yet.
            candidates = [letter for letter in pool if letter not in learned] if unsure else [letter for letter in pool if letter != read]
            return {
                "position": position,
                "read": read,
                "unsure": unsure,
                "phrase": phrase,
                "picture": data_url(to_png(tile_picture(cell[2]))) if cell else None,
                "suggestions": self._suggest(phrase, column - start, candidates),
                "similar": [l for l in closest_letters(cell[2], self.letters, self.squares) if l != read] if cell else [],
                "hiragana": HIRAGANA,
                "katakana": KATAKANA,
                "symbols": SYMBOLS,
                "learned": sorted(learned),
            }

    def fix_letter(self, position, letter):
        """The player chose the right letter. Fix it, learn it, and re-check the other unsure ones."""
        with self.lock:
            places = self._sentence_places()
            if not 0 <= position < len(places) or len(letter) != 1:
                return {"error": "Couldn't fix that letter. Read the line again."}
            line_number, column, index = places[position]
            lines = self.current["lines"]
            cell = self._tile_at(index)
            self.last_fix = {"lines": [list(line) for line in lines], "tiles": list(self.current.get("tiles", [])),
                             "taught": 1 if cell else 0}
            lines[line_number][column] = letter
            also_fixed = []
            if cell:
                tiles = self.current["tiles"]
                self.letters.append(letter)
                self.squares.append(cell[2])
                tiles[index] = (letter, 0.0, cell[2])
                save_font(FONT_FILE, self.letters, self.squares)
                # The new letter may solve others in this sentence too.
                flat_places = [(l, c) for l, line in enumerate(lines) for c, value in enumerate(line) if value]
                for other, other_cell in enumerate(tiles):
                    if other_cell and other_cell[1] > UNSURE_ABOVE:
                        new_letter, difference = match_one(other_cell[2], self.letters, self.squares)
                        if difference <= UNSURE_ABOVE:
                            l, c = flat_places[other]
                            lines[l][c] = new_letter
                            tiles[other] = (new_letter, difference, other_cell[2])
                            also_fixed.append(new_letter)
            result = self._finish_edit(lines)
            result["fixed"] = {"letter": letter, "learned": bool(cell), "alsoFixed": also_fixed}
            return result

    def undo_fix(self):
        with self.lock:
            fix = getattr(self, "last_fix", None)
            if not fix:
                return {"error": "There's nothing to undo."}
            self.last_fix = None
            self.current["tiles"] = fix["tiles"]
            if fix["taught"]:
                del self.letters[-fix["taught"] :]
                del self.squares[-fix["taught"] :]
                save_font(FONT_FILE, self.letters, self.squares)
            return self._finish_edit(fix["lines"])

    def _find_teachable(self, text):
        """Finds letters the player corrected. Nothing is learned until they confirm it."""
        self.pending = []
        if not self.current or not self.current.get("tiles"):
            return []
        typed = [letter for letter in text if letter.strip()]
        tiles = self.current["tiles"]
        if len(typed) != len(tiles):
            return []
        for position, (letter, cell) in enumerate(zip(typed, tiles)):
            if cell and (letter != cell[0] or cell[1] > UNSURE_ABOVE):
                self.pending.append((position, letter, cell))
        return [{"was": cell[0], "now": letter} for _, letter, cell in self.pending]

    def confirm_teach(self):
        with self.lock:
            tiles = self.current["tiles"] if self.current else []
            taught = []
            for position, letter, cell in self.pending:
                self.letters.append(letter)
                self.squares.append(cell[2])
                tiles[position] = (letter, 0.0, cell[2])
                taught.append(letter)
            self.pending = []
            self.last_taught = len(taught)
            if taught:
                save_font(FONT_FILE, self.letters, self.squares)
            return taught

    def undo_teach(self):
        with self.lock:
            if not self.last_taught:
                return False
            del self.letters[-self.last_taught :]
            del self.squares[-self.last_taught :]
            self.last_taught = 0
            save_font(FONT_FILE, self.letters, self.squares)
            return True

    # ----- Words -----

    def _analyse(self, lines, unsure):
        speaker, sentence, words = analyse(self.dictionary, lines)
        offset = sum(1 for letter in lines[0] if letter) if speaker else 0
        self.last_words = words
        self.picked_spellings = {}
        rows, segments = [], []
        for word in words:
            if word["kind"] == "punctuation":
                segments.append({"text": word["text"], "row": None})
            else:
                segments.append({"text": word["text"], "row": len(rows)})
                rows.append(self._row(word))
        breaks = self._box_breaks(lines, speaker)
        return {
            "boxPictures": self._box_picture_urls(len(breaks) + 1) if breaks else [],
            "speaker": speaker,
            "sentence": sentence,
            "unsure": [i - offset for i in unsure if i >= offset],
            "plain": lines_to_text(lines),
            "words": rows,
            "segments": segments,
            "boxBreaks": breaks,
        }

    def _box_picture_urls(self, count):
        """One picture per box, or None for a box whose picture was never kept."""
        pictures = self.current.get("box_pictures", []) if self.current else []
        pictures = [None] * (count - len(pictures)) + list(pictures[-count:])
        return [data_url(picture) if picture else None for picture in pictures]

    def _box_breaks(self, lines, speaker):
        """Where each later box begins, counted in letters of the sentence."""
        starts = self.current.get("box_starts", [0]) if self.current else [0]
        breaks = []
        for start in starts[1:]:
            # Typing into the text box can remove lines, so a split may no longer apply.
            if start < len(lines):
                first_line = 1 if speaker else 0
                breaks.append(sum(1 for line in lines[first_line:start] for letter in line if letter))
        return breaks

    def _box_part(self, box):
        """The sentence and words of one box, or the whole lot if it can't be worked out."""
        whole = "".join(word["text"] for word in self.last_words)
        lines = self.current.get("lines", []) if self.current else []
        speaker, _ = split_sentence(lines)
        breaks = self._box_breaks(lines, speaker) if lines else []
        if box is None or not breaks or not 0 <= box <= len(breaks):
            return whole, self.last_words
        start = breaks[box - 1] if box else 0
        end = breaks[box] if box < len(breaks) else len(whole)
        words, position = [], 0
        for word in self.last_words:
            if start <= position < end:
                words.append(word)
            position += len(word["text"])
        return whole[start:end], words

    def translation_for(self, box=None):
        """Translates the box on screen, or everything if no single box is showing."""
        with self.lock:
            if self.current and self.current.get("english"):
                return self.current["english"]  # the show's own subtitle beats a machine translation
            _, words = self._box_part(box)
        return self.translation(words)

    def translation(self, words=None):
        """Only runs when the player reveals the translation or adds a card."""
        # The player's own choice beats the AI's.
        chosen = {**self.picked_spellings,
                  **{surface: choice["word"] for surface, choice in self.choices.items() if choice.get("swap")}}
        text = with_kanji(self.last_words if words is None else words, chosen)
        if not text:
            return None
        if text not in self.translations:
            result = translate(text)
            if result is None:
                return None
            self.translations[text] = result
        return self.translations[text]

    def _option(self, entry, surface):
        normally_kana = entry.get("grammar") or "uk" in entry["senses"][0]["misc"]
        # Keep the form the game used: あったかい stays あったかい, not あたたかい.
        matched = entry.get("matched")
        reading = matched if matched in entry["kana"] else entry["kana"][0]
        word = entry["kanji"][0] if entry["kanji"] and not normally_kana else reading
        return {
            "word": word,
            "reading": reading,
            "kanji": entry["kanji"][:3],
            "surface": surface,
            "grammar": bool(entry.get("grammar")),
            "senses": [{"pos": sense["pos"], "gloss": sense["gloss"]} for sense in entry["senses"][:6]],
            "deck": self.deck.word_status(entry["kanji"], entry["kana"], normally_kana),
            "known": word in self.known,
        }

    def _row(self, word):
        options = [self._option(entry, word["text"]) for entry in word["entries"][:MAX_OPTIONS]]
        choice = self.choices.get(word["text"])
        if choice:
            # Put the word the player picked last time first.
            options.sort(key=lambda option: option["word"] != choice["word"])
        base = word["text"].rstrip("ー")
        return {"text": word["text"], "kind": word["kind"], "options": options, "note": self.notes.get(base, "")}

    def choose(self, surface, word, reading):
        """The player picked a different word. Remember it, and use it for translation."""
        with self.lock:
            self.choices[surface] = {"word": word, "swap": reading == surface}
            write_json(CHOICES_FILE, self.choices)
            return True

    def lookup_at(self, sentence, position):
        """What could start at this letter? Longest first, as Yomitan does."""
        with self.lock:
            results = []
            for end in range(min(len(sentence), position + 14), position, -1):
                text = sentence[position:end]
                if any(letter in PUNCTUATION and letter != "ー" for letter in text):
                    continue
                if text in self.dictionary.names:
                    results.append({"text": text, "kind": "name", "options": [], "note": self.notes.get(text, "")})
                    continue
                entries = self.dictionary.lookup(text)
                if entries:
                    results.append({"text": text, "kind": "word", "options": [self._option(e, text) for e in entries[:6]]})
                if len(results) >= 5:
                    break
            return results

    def lookup_text(self, text):
        """Looks up exactly the letters the player selected."""
        with self.lock:
            if text in self.dictionary.names:
                return [{"text": text, "kind": "name", "options": [], "note": self.notes.get(text, "")}]
            entries = self.dictionary.lookup(text)
            kind = "word" if entries else "unknown"
            return [{"text": text, "kind": kind, "options": [self._option(e, text) for e in entries[:MAX_OPTIONS]]}]

    def set_known(self, word, known):
        with self.lock:
            (self.known.add if known else self.known.discard)(word)
            write_json(KNOWN_FILE, sorted(self.known))
            return True

    def mark_name(self, text):
        with self.lock:
            self.dictionary.names.add(text)
            write_json(NAMES_FILE, sorted(self.dictionary.names))
            return True

    # ----- Glossary -----

    def get_glossary(self):
        with self.lock:
            return {
                "terms": [{"term": term, "note": self.notes.get(term, "")} for term in sorted(self.dictionary.names)],
                "backup": backup.latest(BACKUPS),
            }

    def add_term(self, term):
        term = term.strip()
        if not term:
            return False
        self.mark_name(term)
        return True

    def save_note(self, term, note):
        with self.lock:
            note = note.strip()
            if note:
                self.notes[term] = note
            else:
                self.notes.pop(term, None)
            write_json(NOTES_FILE, self.notes)
            return True

    def remove_term(self, term):
        """Stops treating this as a name. Its note is kept in case it's added back."""
        with self.lock:
            self.dictionary.names.discard(term)
            write_json(NAMES_FILE, sorted(self.dictionary.names))
            return True

    # ----- Claude -----

    def ai_status(self, check_again=False):
        """The sign-in state is only looked up once, unless asked to check again."""
        if self.account is None or check_again:
            self.account = ai.account_status()
        return {
            **self.account,
            "quickModel": self._quick_model(),
            "strongModel": self._strong_model(),
            "models": ai.MODELS,
            "autoMeanings": self.settings.get("autoMeanings", True),
        }

    def claude_usage(self):
        return ai.usage_status()

    def _quick_model(self):
        return self.settings.get("quickModel", ai.QUICK_MODEL)

    def _strong_model(self):
        return self.settings.get("strongModel", ai.STRONG_MODEL)

    def save_ai_settings(self, quick_model, strong_model, auto_meanings):
        with self.lock:
            known = {option["id"] for option in ai.MODELS}
            if quick_model in known:
                self.settings["quickModel"] = quick_model
            if strong_model in known:
                self.settings["strongModel"] = strong_model
            self.settings["autoMeanings"] = bool(auto_meanings)
            write_json(SETTINGS_FILE, self.settings)
        return self.ai_status()

    # ----- Grammar -----

    def _grammar_points(self, sentence):
        """Grammar found for a line, minus any already on a card: a new example doesn't make it new."""
        points = self.grammar.get(sentence)
        if points is None:
            return {"points": None}
        result, already = [], 0
        for point in points:
            if self.deck.grammar_status(point["pattern"]):
                already += 1
                continue
            # Grammar keeps its own names in the known list, so は the word stays separate.
            key = f"grammar:{anki.plain_pattern(point['pattern'])}"
            result.append({**point, "deck": None, "knownKey": key, "known": key in self.known})
        return {"points": result, "alreadyInDeck": already}

    def _ask_grammar(self, sentence):
        return ai.find_grammar(sentence, self._strong_model(), self.deck.grammar_cards())

    def get_grammar(self, box=None):
        """Grammar already found for this line. This never asks Claude."""
        with self.lock:
            sentence, _ = self._box_part(box)
            return self._grammar_points(sentence)

    def find_grammar(self, box=None):
        """Only called when the player presses the button. Each line is only asked about once."""
        with self.lock:
            sentence, _ = self._box_part(box)
            if not sentence:
                return {"error": "Read a line first."}
            if sentence in self.grammar:
                return self._grammar_points(sentence)
        try:
            points = self._ask_grammar(sentence)
        except ai.AiError as problem:
            return {"error": str(problem)}
        with self.lock:
            self.grammar[sentence] = points
            write_json(GRAMMAR_FILE, self.grammar)
            return self._grammar_points(sentence)

    def add_grammar_card(self, point, box=None):
        """Only called when the player presses Add. Makes a card in the grammar deck."""
        senses = [
            {"gloss": [point["meaning"]]},
            {"gloss": [f"In this line: {point['explanation']}"]},
            {"gloss": [f"Example: {point['example_japanese']} ({point['example_english']})"]},
        ]
        option = {"word": point["pattern"], "reading": point["pattern"], "kanji": [],
                  "surface": point["in_line"], "senses": senses}
        return self._add_note(anki.GRAMMAR_DECK, option, box, with_audio=False)

    def _chat_context(self, sentence, box):
        _, words = self._box_part(box)
        speaker, _ = split_sentence(self.current.get("lines", []))
        word_lines = []
        for word in words:
            if word["kind"] == "punctuation":
                continue
            row = self._row(word)
            if row["kind"] == "word" and row["options"]:
                option = row["options"][0]
                glosses = "; ".join(gloss for sense in option["senses"][:4] for gloss in sense["gloss"][:2])
                word_lines.append(f"{row['text']}: {option['word']} ({option['reading']}) {glosses}")
            else:
                word_lines.append(f"{row['text']}: {row['kind']}")
        return f"Line: {sentence}\nSpeaker: {speaker or 'not shown'}\nThe app's word guesses:\n" + "\n".join(word_lines)

    def ask_ai(self, question, box=None):
        """The player asked about the line on screen. Each box has its own conversation."""
        question = question.strip()
        if not question:
            return {"error": "Type a question first."}
        with self.lock:
            sentence, _ = self._box_part(box)
            if not sentence:
                return {"error": "Read a line first."}
            context = self._chat_context(sentence, box)
            history = self.chats.get(sentence, [])
        try:
            answer, history = ai.chat(context, history, question, self._quick_model())
        except ai.AiError as problem:
            return {"error": str(problem)}
        with self.lock:
            self.chats[sentence] = history
            write_json(CHATS_FILE, self.chats)
        return {"answer": answer}

    def ask_again(self, box=None):
        """Replaces the latest answer with one from the stronger model."""
        with self.lock:
            sentence, _ = self._box_part(box)
            history = self.chats.get(sentence, [])
            if len(history) < 2:
                return {"error": "There's no question to ask again."}
            earlier, question = history[:-2], history[-2][1]
            context = self._chat_context(sentence, box)
        try:
            answer, updated = ai.chat(context, earlier, question, self._strong_model())
        except ai.AiError as problem:
            return {"error": str(problem)}
        with self.lock:
            self.chats[sentence] = updated
            write_json(CHATS_FILE, self.chats)
        return {"answer": answer}

    def get_chats(self):
        """Saved conversations, in the form the screen shows them."""
        with self.lock:
            return {sentence: [{"kind": "you" if speaker == "Learner" else "claude", "text": text}
                               for speaker, text in history]
                    for sentence, history in self.chats.items()}

    def pick_meanings(self, box=None):
        """Finds which dictionary meaning fits each word, once per box. Saved answers are free."""
        if not self.settings.get("autoMeanings", True) or not self.ai_status()["available"]:
            return {"picks": []}
        with self.lock:
            sentence, words = self._box_part(box)
            rows_by_word = {}
            for word in self.last_words:
                if word["kind"] != "punctuation":
                    rows_by_word[id(word)] = len(rows_by_word)
            asked = []
            for word in words:
                if word["kind"] != "word":
                    continue
                row = self._row(word)
                candidates = [(option, sense) for option in row["options"][:6] for sense in option["senses"][:6]]
                if len(candidates) >= 2:
                    asked.append((rows_by_word[id(word)], word["text"], candidates))
            if not asked:
                return {"picks": []}
            cached = self.meanings.get(sentence)
        if cached is None:
            listing = [(text, [f"{option['word']} ({option['reading']}): {'; '.join(sense['gloss'][:3])}"
                               for option, sense in candidates])
                       for _, text, candidates in asked]
            try:
                chosen = ai.pick_meanings(sentence, listing, self._quick_model())
            except ai.AiError as problem:
                return {"picks": [], "error": str(problem)}
            cached = []
            for number, (_, text, candidates) in enumerate(asked):
                if number in chosen:
                    option, sense = candidates[chosen[number]]
                    cached.append({"number": number, "text": text, "word": option["word"],
                                   "reading": option["reading"], "gloss": sense["gloss"]})
            with self.lock:
                self.meanings[sentence] = cached
                write_json(MEANINGS_FILE, self.meanings)
        picks = []
        for item in cached:
            number = item["number"]
            if number < len(asked) and asked[number][1] == item["text"]:
                # Only a plain, unconjugated word can be swapped into the translation.
                if item["reading"] == item["text"] and item["word"] != item["text"] and len(item["text"]) >= 2:
                    self.picked_spellings[item["text"]] = item["word"]
                picks.append({"row": asked[number][0], "word": item["word"], "reading": item["reading"], "gloss": item["gloss"]})
        return {"picks": picks}

    # ----- Audio -----

    def _audio_for(self, option):
        """Downloads this word's audio once, trying each spelling."""
        key = (option["word"], option["reading"])
        if key not in self.audio_cache:
            audio = None
            for spelling in dict.fromkeys([option["word"], *option.get("kanji", [])]):
                audio = anki.fetch_audio(spelling, option["reading"])
                if audio:
                    break
            self.audio_cache[key] = audio
        return self.audio_cache[key]

    def play_audio(self, option):
        """Called when the player presses the speaker button."""
        audio = self._audio_for(option)
        if not audio:
            return {"error": "No recording found for this word."}
        return {"url": "data:audio/mpeg;base64," + base64.b64encode(audio).decode("ascii")}

    # ----- Anki -----

    def add_card(self, deck, option, sentence, box=None):
        """Only ever called when the player presses Add. Uses the picture of the word's own box."""
        return self._add_note(deck, option, box)

    def _add_note(self, deck, option, box=None, with_audio=True):
        with self.lock:
            if not self.current or not self.current.get("picture"):
                return {"error": "Read a line first, so the card has a picture."}
            picture = self.current["picture"]
            pictures = self.current.get("box_pictures", [])
            own_picture = pictures[box] if box is not None and 0 <= box < len(pictures) else None
            picture = own_picture or picture
            # A card only shows the box its word came from, not the whole joined sentence.
            sentence, box_words = self._box_part(box)
            english = self.current.get("english")
            line_audio, with_audio = self._card_audio(with_audio)
            picture = self._line_gif() or picture  # a moving picture of the line beats a still
            tag = self._tags_for(self.current)
        audio = self._audio_for(option) if with_audio else None
        translation = english or self.translation(box_words)
        note = anki.build_note(deck, option["word"], option["reading"], option["senses"], sentence,
                               option["surface"], picture, audio, translation or "", line_audio, tag)
        try:
            note_id = anki.ask("addNote", note=note)
        except OSError:
            return {"error": "Can't reach Anki. Please open it and try again."}
        except RuntimeError as problem:
            message = str(problem)
            if "duplicate" in message:
                return {"error": f"{option['word']} is already in {deck}."}
            return {"error": message}
        with self.lock:
            self.deck.refresh()
            self.deck_refreshed = time.time()
        return {"note": note_id, "audio": audio is not None, "translation": translation is not None,
                "ownPicture": own_picture is not None}

    def view_card(self, note):
        """Opens Anki's card browser on this card."""
        try:
            anki.ask("guiBrowse", query=f"nid:{int(note)}")
        except (OSError, RuntimeError):
            return {"error": "Can't reach Anki. Please open it and try again."}
        return {"ok": True}

    def reload_decks(self):
        self._load_deck_names()
        with self.lock:
            refreshed = self.deck.refresh()
            self.deck_refreshed = time.time()
            return {**self.status(), "refreshed": refreshed}

    # ----- Anime from Seanime -----

    def start_seanime(self):
        """Listens for the Seanime plugin and YomiCord while the app is open."""
        self._bridge_working = self._bridge.start()
        if not self._bridge_working:
            threading.Thread(target=self._retry_bridge, daemon=True).start()
        threading.Thread(target=self._watch_episodes, daemon=True).start()

    def _retry_bridge(self):
        """Another copy of the app may still have the port; take it over as soon as that copy closes."""
        while not self._bridge_working:
            time.sleep(5)
            self._bridge_working = self._bridge.start()

    def _watch_episodes(self):
        """Looks for an episode's subtitles as soon as it starts, so saving a line is quick."""
        while True:
            playing = self._bridge.now_playing()
            if playing and playing.get("path") and playing["path"] not in self._subtitles:
                self._subtitles_for(playing)
            time.sleep(1)

    def _subtitles_for(self, playing):
        path = playing["path"]
        with self._subtitle_lock:
            if path not in self._subtitles:
                self._finding = path
                try:
                    self._subtitles[path] = subtitles.find(path, SUBTITLE_CACHE, playing.get("mediaId"),
                                                           playing.get("episode"), self.settings.get("jimakuKey", ""))
                finally:
                    self._finding = None
            return self._subtitles[path]

    def anime_status(self):
        playing = self._bridge.now_playing()
        found = self._subtitles.get(playing.get("path")) if playing else None
        streaming = bool(playing and not playing.get("path") and playing.get("streamUrl"))
        if streaming:
            found = {"japaneseFrom": "Kotatsu" if playing.get("hasJapanese") else None,
                     "englishFrom": "Kotatsu" if playing.get("hasEnglish") else None}
        return {
            "bridge": self._bridge_working,
            "connected": playing is not None,
            "player": "Kotatsu" if playing and playing.get("playbackType") == "kotatsu" else "Seanime",
            "stream": streaming,
            "show": playing.get("title") if playing else None,
            "episode": playing.get("episode") if playing else None,
            "file": bool(playing and playing.get("path")),
            "finding": bool(playing and self._finding == playing.get("path")),
            "japaneseFrom": found and found["japaneseFrom"],
            "englishFrom": found and found["englishFrom"],
            "jimakuProblem": bool(found and found.get("jimakuProblem")),
            "jimakuKey": bool(self.settings.get("jimakuKey")),
            "offset": self.settings.get("subtitleOffset", 0),
            "cardAudio": self.settings.get("cardAudio", "line"),
        }

    def save_anime_settings(self, jimaku_key, offset, card_audio="line"):
        """jimaku_key is None to keep the saved one."""
        with self.lock:
            self.settings["subtitleOffset"] = float(offset or 0)
            self.settings["cardAudio"] = card_audio if card_audio in CARD_AUDIO else "line"
            if jimaku_key is not None and jimaku_key.strip() != self.settings.get("jimakuKey", ""):
                self.settings["jimakuKey"] = jimaku_key.strip()
                # Look again for episodes that had no Japanese before there was a key.
                self._subtitles = {path: found for path, found in self._subtitles.items() if found["japanese"]}
            write_json(SETTINGS_FILE, self.settings)
        return self.anime_status()

    def jimaku_from_kotatsu(self, data):
        """Kotatsu sends the Jimaku key you saved there, so both apps use one key."""
        key = str(data.get("key") or "").strip()
        if not key:
            return {"ok": False}
        if key != self.settings.get("jimakuKey", ""):
            self.save_anime_settings(key, self.settings.get("subtitleOffset", 0), self.settings.get("cardAudio", "line"))
        return {"ok": True}

    def _offset_for(self, playing):
        """Subtitle timing: Kotatsu's own timing for what plays there (set in its player), else the one in Anime settings."""
        if playing and playing.get("playbackType") == "kotatsu" and playing.get("subtitleShift") is not None:
            return float(playing.get("subtitleShift") or 0)
        return float(self.settings.get("subtitleOffset", 0))

    def japanese_subtitles(self, playing):
        """The episode's Japanese subtitles as SRT, for Seanime's player (through the plugin) or Kotatsu's, when the file
        has none inside. For Seanime, subtitle timing from Settings is applied, so they line up the same way saved lines
        do. Kotatsu gets them as they are: its player applies its own timing to them, the same timing saved lines use."""
        path = playing.get("path")
        if not path or not Path(path).exists():
            return {"error": "Only episodes saved on this PC have subtitles the app can find."}
        found = self._subtitles_for(playing)
        if not found["japanese"]:
            return {"error": "No Japanese subtitles found for this episode."}
        offset = 0.0 if playing.get("playbackType") == "kotatsu" else float(self.settings.get("subtitleOffset", 0))
        clock = lambda t: f"{int(t // 3600):02}:{int(t % 3600 // 60):02}:{int(t % 60):02},{int(round(t % 1 * 1000)) % 1000:03}"
        blocks = [f"{n}\n{clock(max(cue['start'] + offset, 0))} --> {clock(max(cue['end'] + offset, 0))}\n{cue['text']}\n"
                  for n, cue in enumerate(found["japanese"], 1)]
        return {"srt": "\n".join(blocks), "from": found["japaneseFrom"]}

    def _stream_subtitles(self, url):
        """The Japanese and English lines Kotatsu's player has for the video it's streaming."""
        import urllib.request
        try:
            with urllib.request.urlopen(url, timeout=10) as reply:
                data = json.loads(reply.read().decode("utf-8"))
        except (OSError, ValueError):
            data = {}
        return {"japanese": data.get("japanese") or [], "english": data.get("english") or [],
                "japaneseFrom": "Kotatsu", "englishFrom": "Kotatsu"}

    def save_manga_line(self, data):
        """Kotatsu's manga reader sent a speech bubble: its picture and the Japanese read from it."""
        try:
            result = self._save_manga_line(data)
        except Exception as problem:  # a bad bubble must never take the listener down
            result = {"error": f"Couldn't save the bubble: {problem}"}
        if self._window:
            self._window.evaluate_js(f"window.mangaSaved && window.mangaSaved({json.dumps(result)})")
        return result

    def _save_manga_line(self, data):
        text = "\n".join(line.strip() for line in str(data.get("text") or "").strip().splitlines() if line.strip())
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text):
            return {"error": "No Japanese was found in that box. Try drawing it around just the speech bubble."}
        try:
            picture = base64.b64decode(str(data.get("picture") or "").split(",")[-1])
            Image.open(io.BytesIO(picture)).verify()
        except Exception:
            return {"error": "The bubble's picture didn't come through."}
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03}.png"
        (CAPTURES / name).write_bytes(picture)
        # The manga's cover, kept once for its Library tile.
        cover = None
        poster = str(data.get("poster") or "")
        if poster.startswith("https://"):
            cover = f"manga_cover_{re.sub(r'[^0-9A-Za-z]+', '_', str(data.get('mediaId') or data.get('title') or 'x'))}.jpg"
            if not (CAPTURES / cover).exists():
                try:
                    import urllib.request
                    with urllib.request.urlopen(urllib.request.Request(poster, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as reply:
                        (CAPTURES / cover).write_bytes(reply.read())
                except OSError:
                    cover = None
        item = {"file": name, "sentence": text.replace("\n", ""), "plain": text, "speaker": None, "time": time.time(),
                "box_starts": [0], "box_files": [name], "source": "manga", "show": str(data.get("title") or "")[:120],
                "chapter": data.get("chapter"), "page": data.get("page"), "mediaId": data.get("mediaId"), "cover": cover}
        with self.lock:
            self.history.insert(0, item)
            write_json(HISTORY_FILE, self.history)
        return {"sentence": item["sentence"], "file": name}

    def find_subtitles_again(self):
        """For when a subtitle file was added after the episode started."""
        playing = self._bridge.now_playing()
        if playing and playing.get("path"):
            self._subtitles.pop(playing["path"], None)
        return self.anime_status()

    def save_anime_line(self):
        """A Save line button was pressed, here or in Seanime. Saves the line without pausing anything."""
        try:
            result = self._save_anime_line()
        except Exception as problem:  # a failed save must never take the listener down with it
            result = {"error": f"Couldn't save the line: {problem}"}
        self._bridge.tell(result.get("error") or f"Saved: {result['sentence']}")
        if self._window:
            self._window.evaluate_js(f"window.lineSaved && window.lineSaved({json.dumps(result)})")
        return result

    def _save_anime_line(self):
        playing = self._bridge.now_playing()
        if not playing:
            return {"error": "Nothing is playing in Kotatsu or Seanime (or Seanime's Anki Card Miner plugin is off)."}
        path = playing.get("path")
        kotatsu = self._stream_subtitles(playing["subsUrl"]) if playing.get("playbackType") == "kotatsu" and playing.get("subsUrl") else None
        if path and Path(path).exists() and kotatsu and kotatsu["japanese"]:
            # Kotatsu is showing Japanese (and English) lines for this episode: the card uses those, so it matches what
            # you saw (already in Kotatsu's timing, so no offset on top).
            found = kotatsu
            if not found["english"]:
                found = {**found, "english": self._subtitles_for(playing)["english"]}
            playing = {**playing, "subtitleShift": 0}
        elif path and Path(path).exists():
            found = self._subtitles_for(playing)
            if kotatsu and not found["english"] and kotatsu["english"]:
                found = {**found, "english": kotatsu["english"], "englishFrom": "Kotatsu"}
        elif playing.get("streamUrl") and playing.get("subsUrl"):
            # Streaming in Kotatsu: ffmpeg cuts from Kotatsu's link to the video, with the lines Kotatsu is showing
            # (already moved to Kotatsu's timing, so no offset on top).
            path = playing["streamUrl"]
            found = self._stream_subtitles(playing["subsUrl"])
            playing = {**playing, "subtitleShift": 0}
        else:
            return {"error": "Only episodes saved on this PC can be mined. This one is streaming."}
        if not found["japanese"]:
            return {"error": "No Japanese subtitles found for this episode. See Anime settings."}
        offset = self._offset_for(playing)
        cue = subtitles.line_at(found["japanese"], playing["currentTime"] - offset)
        if not cue:
            return {"error": "Nobody is talking right now, so there's no line to save."}
        start = cue["start"] + offset
        with self.lock:
            for item in self.history[:5]:
                if item.get("video") == path and abs(item.get("start", -1) - start) < 0.01:
                    return {"error": f"Already saved: {cue['text'].replace(chr(10), '')}"}
        episode = {"show": playing.get("title"), "episode": playing.get("episode"), "mediaId": playing.get("mediaId")}
        self._library.link_title(playing.get("title"), playing.get("mediaId"))
        item = self._cut_line(path, found, cue, offset, episode)
        if "error" in item:
            return item
        with self.lock:
            self.history.insert(0, item)
            write_json(HISTORY_FILE, self.history)
        return {"sentence": item["sentence"], "audio": item["audio"] is not None, "english": bool(item["english"])}

    def _cut_line(self, path, found, cue, offset, episode):
        """Cuts the picture, GIF and audio for one subtitle line, and returns its history entry."""
        start, end = cue["start"] + offset, cue["end"] + offset
        lines = found["japanese"]
        at = lines.index(cue)
        previous_end = lines[at - 1]["end"] + offset if at > 0 else None
        next_start = lines[at + 1]["start"] + offset if at + 1 < len(lines) else None
        clip_start, clip_end = seanime.clip_span(start, end, previous_end, next_start)
        sentence = cue["text"].replace("\n", "")
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03}"
        picture, gif, audio = CAPTURES / f"{name}.png", CAPTURES / f"{name}.gif", CAPTURES / f"{name}.mp3"
        # All three read the same file, so run them side by side.
        cuts = [threading.Thread(target=seanime.cut_audio, args=(path, clip_start, clip_end, audio)),
                threading.Thread(target=seanime.cut_gif, args=(path, clip_start, clip_end, gif, cue["text"]))]
        for cut in cuts:
            cut.start()
        has_picture = seanime.cut_picture(path, (start + end) / 2, picture, cue["text"])
        for cut in cuts:
            cut.join()
        if not has_picture:
            audio.unlink(missing_ok=True)
            gif.unlink(missing_ok=True)
            return {"error": "Couldn't take a picture from the episode. Is ffmpeg installed?"}
        return {"file": picture.name, "sentence": sentence, "speaker": None, "plain": cue["text"], "time": time.time(),
                "box_starts": [0], "box_files": [picture.name], "source": "anime",
                "english": subtitles.lines_between(found["english"], start, end),
                "audio": audio.name if audio.exists() else None, "gif": gif.name if gif.exists() else None,
                **episode, "video": path, "start": start, "offset": offset}

    def shift_anime_line(self, name, step):
        """Swaps a saved line for the one before (step -1) or after (step 1), for when Save line was pressed a moment off."""
        with self.lock:
            item = next((h for h in self.history if h["file"] == name), None)
        if not item or item.get("source") != "anime":
            return {"error": "That line is gone."}
        path = item.get("video")
        if not path or not Path(path).exists():
            return {"error": "The episode file has moved or been deleted, so its other lines can't be cut."}
        found = self._subtitles_for({"path": path, "mediaId": item.get("mediaId"), "episode": item.get("episode")})
        lines = found["japanese"]
        if not lines:
            return {"error": "No Japanese subtitles found for this episode any more."}
        # Lines saved before the timing was kept with them use today's setting.
        offset = item.get("offset", float(self.settings.get("subtitleOffset", 0)))
        at = min(range(len(lines)), key=lambda n: abs(lines[n]["start"] + offset - item.get("start", 0)))
        if not 0 <= at + step < len(lines):
            return {"error": "That's the first line of the episode." if step < 0 else "That's the last line of the episode."}
        episode = {"show": item.get("show"), "episode": item.get("episode"), "mediaId": item.get("mediaId")}
        new = self._cut_line(path, found, lines[at + step], offset, episode)
        if "error" in new:
            return new
        with self.lock:
            if item in self.history:
                self.history[self.history.index(item)] = new
            else:
                self.history.insert(0, new)
            write_json(HISTORY_FILE, self.history)
            for file in filter(None, {item["file"], item.get("gif"), item.get("audio")}):
                (CAPTURES / file).unlink(missing_ok=True)
        return self.open_capture(new["file"])

    def save_discord_line(self, data, reuse=False):
        """YomiCord sent a Discord message. It's saved like an anime line, with a picture made from the message."""
        try:
            result = self._save_discord_line(data, reuse)
            if result.get("reused"):
                return result
        except Exception as problem:  # a bad message must never take the listener down
            result = {"error": f"Couldn't save the message: {problem}"}
        if self._window:
            self._window.evaluate_js(f"window.discordSaved && window.discordSaved({json.dumps(result)})")
        return result

    def _save_discord_line(self, data, reuse=False):
        text = "\n".join(line.strip() for line in str(data.get("text") or "").strip().splitlines() if line.strip())
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text):
            return {"error": "There's no Japanese in that message."}
        with self.lock:
            for item in self.history[:20]:
                if item.get("source") == "discord" and item.get("messageId") == data.get("id") and item.get("plain") == text:
                    if reuse:
                        return {"sentence": item["sentence"], "file": item["file"], "reused": True}
                    return {"error": "That message is already saved."}
        author = str(data.get("author") or "")[:60]
        picture = discord.picture(text, author, str(data.get("channel") or ""), str(data.get("server") or ""), discord.avatar(data.get("avatar")))
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03}.png"
        (CAPTURES / name).write_bytes(picture)
        item = {"file": name, "sentence": text.replace("\n", ""), "plain": text, "speaker": None, "time": time.time(),
                "box_starts": [0], "box_files": [name], "source": "discord", "author": author,
                "channel": data.get("channel"), "server": data.get("server"), "messageId": data.get("id"),
                "sent": data.get("time"), "message": data.get("message")}
        with self.lock:
            self.history.insert(0, item)
            write_json(HISTORY_FILE, self.history)
        return {"sentence": item["sentence"], "file": name}

    def _anime_parts(self, result):
        """Adds what only anime lines have: the English subtitle and the spoken line."""
        if self.current and self.current.get("source") == "discord":
            result.update({"source": "discord", "file": self.current.get("file"), "server": self.current.get("server"),
                           "channel": self.current.get("channel"), "author": self.current.get("author")})
        if self.current and self.current.get("source") == "manga":
            result.update({"source": "manga", "file": self.current.get("file"), "show": self.current.get("show"),
                           "chapter": self.current.get("chapter"), "page": self.current.get("page")})
        if self.current and self.current.get("source") == "anime":
            result.update({"source": "anime", "english": self.current.get("english", ""), "file": self.current.get("file"),
                           "episode": self.current.get("episode"), "start": self.current.get("start"),
                           "hasLineAudio": bool(self.current.get("audio")), "show": self.current.get("show")})
            # The screen plays the GIF and the audio together once, then shows the still again.
            gif, audio = self._line_gif(), self._line_audio()
            result["gif"] = "data:image/gif;base64," + base64.b64encode(gif).decode("ascii") if gif else None
            result["lineAudio"] = "data:audio/mpeg;base64," + base64.b64encode(audio).decode("ascii") if audio else None
        return result

    def _card_audio(self, with_word):
        """Which recordings a card gets: (the show's line or None, whether to fetch the word's audio).

        Game cards always get just the word. Anime cards follow the choice in Anime settings.
        """
        if not self.current or self.current.get("source") != "anime":
            return None, with_word
        choice = self.settings.get("cardAudio", "line")
        line = self._line_audio() if choice in ("line", "both") else None
        return line, with_word and choice in ("word", "both")

    def _line_gif(self):
        name = self.current.get("gif") if self.current else None
        path = CAPTURES / name if name else None
        return path.read_bytes() if path and path.exists() else None

    def _line_audio(self):
        name = self.current.get("audio") if self.current else None
        path = CAPTURES / name if name else None
        return path.read_bytes() if path and path.exists() else None

    def play_line(self):
        with self.lock:
            audio = self._line_audio()
        if not audio:
            return {"error": "This line has no audio clip."}
        return {"url": "data:audio/mpeg;base64," + base64.b64encode(audio).decode("ascii")}

    # ----- Today, Library and Anki -----

    def _anki_count(self, query, notes=False):
        if not anki.is_open():
            return None
        try:
            return len(anki.ask("findNotes" if notes else "findCards", query=query))
        except (OSError, RuntimeError):
            return None

    def deck_stats(self):
        """How the word cards are doing. Asked again at most once a minute."""
        if self._stats and time.time() - self._stats[0] < 60:
            return self._stats[1]
        if not anki.is_open():
            return {"connected": False}
        base = f'note:"{anki.NOTE_TYPE}"'
        total = self._anki_count(base)
        if total is None:
            return {"connected": False}
        mature = self._anki_count(f"{base} prop:ivl>=21") or 0
        new = self._anki_count(f"{base} is:new") or 0
        stats = {"connected": True, "cards": total, "mature": mature, "new": new, "young": max(total - mature - new, 0),
                 "reviewed": self._anki_count(f"{base} rated:1") or 0, "due": self._anki_count(f"{base} is:due") or 0,
                 "addedWeek": self._anki_count(f"{base} added:7", notes=True) or 0,
                 "leeches": self._anki_count(f"{base} tag:leech", notes=True) or 0}
        self._stats = (time.time(), stats)
        return stats

    def _game_name(self, item=None):
        return (item or {}).get("game") or self.settings.get("currentGame", "Koto Battle")

    def settings_info(self):
        return {"igdb": bool(self.settings.get("igdbClientId") and self.settings.get("igdbClientSecret")),
                "game": self.settings.get("currentGame", "Koto Battle"), "openAnki": self.settings.get("openAnki", True),
                "console": ntr.CONSOLE_IP,
                "ankiFound": bool(anki.find_anki()), "ankiStartup": anki.starts_with_windows()}

    def save_igdb_key(self, client_id, secret):
        """Stored only in user-data/settings.json, which git ignores."""
        client_id, secret = (client_id or "").strip(), (secret or "").strip()
        if not client_id or not secret:
            return {"error": "Paste both the client ID and the secret."}
        with self.lock:
            self.settings["igdbClientId"], self.settings["igdbClientSecret"] = client_id, secret
            write_json(SETTINGS_FILE, self.settings)
        self._library._token = None
        # Games that found no box art before get another try with the new key.
        self._library.data["games"] = {name: g for name, g in self._library.data["games"].items() if g.get("cover")}
        return self.settings_info()

    def set_game(self, name):
        """The game being played on the console. New boxes and cards are filed under it."""
        name = " ".join((name or "").split())
        if not name:
            return {"error": "Type the game's name."}
        with self.lock:
            self.settings["currentGame"] = name
            write_json(SETTINGS_FILE, self.settings)
        return {"game": name}

    def _picture_url(self, data, name=""):
        if not data:
            return None
        kind = "gif" if data[:4] == b"GIF8" else "jpeg" if data[:2] == b"\xff\xd8" else "png"
        return f"data:image/{kind};base64," + base64.b64encode(data).decode("ascii")

    def _capture_url(self, item, prefer_gif=False):
        name = item.get("gif") if prefer_gif and item.get("gif") else item["file"]
        path = CAPTURES / name
        return self._picture_url(path.read_bytes()) if path.exists() else None

    def _show_key(self, item):
        """Lines are grouped by AniList id, so one show never splits in two because its name was written differently."""
        if item.get("mediaId"):
            return f"anime:{int(item['mediaId'])}"
        found = self._library.anime_by_title(item.get("show") or "") if item.get("show") else None
        return f"anime:{found['id']}" if found else f"anime-title:{item.get('show')}"

    def _notes(self, query):
        if not anki.is_open():
            return []
        try:
            return anki.ask("notesInfo", notes=anki.ask("findNotes", query=query))
        except (OSError, RuntimeError):
            return []

    def _note_word(self, note):
        fields = note["fields"]
        clean = lambda name: html.unescape(re.sub(r"<[^>]+>", "", fields.get(name, {}).get("value", ""))).replace(" ", " ").strip()
        reading = re.sub(r"<rt>([^<]*)</rt>", r"[\1]", fields.get(anki.FIELDS["reading"], {}).get("value", ""))
        reading = re.sub(r"[^\[\]]*?\[([^\]]*)\]", r"\1", re.sub(r"<[^>]+>", "", reading)).strip()
        return {"note": note["noteId"], "word": clean(anki.FIELDS["word"]), "reading": reading if reading != clean(anki.FIELDS["word"]) else "",
                "meaning": short_meaning(fields.get(anki.FIELDS["meaning"], {}).get("value", ""))}

    def _tag_of(self, kind, key):
        if kind == "anime":
            return f'"tag:anilist::{key}"'
        return f'"tag:{self._game_tag(key)}"'

    def _game_tag(self, name):
        return anki.GAME_TAG if name == "Koto Battle" else "game::" + re.sub(r"[^\w]+", "_", name).strip("_")

    def _learn_next(self, items, limit=10):
        """Words met most often in saved lines that have no card yet and aren't marked as known."""
        counts, seen = {}, {}
        for item in items[:400]:
            if item["file"] not in self._line_words:
                text = item.get("plain") or item["sentence"]
                if item.get("source") == "anime":
                    text = subtitles.tidy(text)
                lines = [[c if c.strip() else None for c in line] for line in text.split("\n")]
                try:
                    _, _, words = analyse(self.dictionary, lines)
                except Exception:
                    words = []
                self._line_words[item["file"]] = [(w["entries"][0], w["text"]) for w in words if w["kind"] == "word" and w["entries"]]
            for entry, surface in self._line_words[item["file"]]:
                option = self._option(entry, surface)
                word = option["word"]
                if option["deck"] or option["known"] or option["grammar"] or word in self.dictionary.names:
                    continue
                if len(word) < 2 and not re.search(r"[一-鿿]", word):
                    continue  # one kana on its own is nearly always grammar
                if len(surface) <= 2 and not re.search(KANJI, surface) and re.search(KANJI, word):
                    continue  # a guess at kanji for one or two kana, often from a misread letter
                if is_grammar_word(word, option) or (len(word) <= 2 and not re.search(KANJI, word)):
                    continue  # particles, set phrases and short kana like か, かな, では and んだ
                if self.dictionary._frequency(word) >= VERY_COMMON:
                    continue  # words like この and する that you already know
                counts[word] = counts.get(word, 0) + 1
                seen.setdefault(word, {"file": item["file"], "option": option, "word": word, "reading": option["reading"] if option["reading"] != word else "",
                                       "meaning": "; ".join(option["senses"][0]["gloss"][:2]) if option["senses"] else ""})
        ranked = sorted(counts, key=lambda w: -counts[w])[:limit]
        return [{**seen[w], "count": counts[w]} for w in ranked]

    def today(self, most=6, days=30):
        """The most recent sessions, newest first, even if none were today: one per show episode or game per day,
        with their lines and the cards made from them."""
        with self.lock:
            all_items = list(self.history)
        since = time.time() - days * 86400
        items = [dict(item) for item in all_items if item.get("time", 0) >= since]
        added = self._notes(f'note:"{anki.NOTE_TYPE}" added:{days}')
        sessions = {}
        for item in items:
            day = time.strftime("%Y-%m-%d", time.localtime(item["time"]))
            if item.get("source") == "manga":
                key = ("manga:" + str(item.get("show")), item.get("chapter"), day)
                title, sub, kind = item.get("show") or "Manga", f"Chapter {item['chapter']}" if item.get("chapter") else "", "manga"
            elif item.get("source") == "discord":
                key = ("discord:" + str(item.get("channel")), None, day)
                title, sub, kind = "Discord", f"#{item['channel']}" if item.get("channel") else "", "discord"
            elif item.get("source") == "anime":
                key = (self._show_key(item), item.get("episode"), day)
                title, sub, kind = item.get("show") or "Anime", f"Episode {item['episode']}" if item.get("episode") else "", "anime"
            else:
                key = ("game:" + self._game_name(item), None, day)
                title, sub, kind = self._game_name(item), "New 2DS XL", "game"
            session = sessions.setdefault(key, {"title": title, "sub": sub, "kind": kind, "lines": [], "first": item["time"], "last": 0, "words": []})
            session["lines"].append(item)
            session["first"] = min(session["first"], item["time"])
            session["last"] = max(session["last"], item["time"])
        for (show_key, _, _), session in sessions.items():
            tag = show_key.split(":", 1)[1]
            for note in added:
                made = note["noteId"] / 1000  # a note's id is when it was made
                if not session["first"] - 3600 <= made <= session["last"] + 3 * 3600 or                         time.strftime("%Y-%m-%d", time.localtime(made)) != time.strftime("%Y-%m-%d", time.localtime(session["last"])):
                    continue  # each card belongs to the session it was made in
                tags = note["tags"]
                if session["kind"] == "anime" and (f"anilist::{tag}" in tags or anki.show_tag(session["title"]) in tags):
                    session["words"].append(self._note_word(note)["word"])
                elif session["kind"] == "game" and self._game_tag(session["title"]) in tags:
                    session["words"].append(self._note_word(note)["word"])
                elif session["kind"] == "manga" and anki.manga_tag(session["title"]) in tags:
                    session["words"].append(self._note_word(note)["word"])
                elif session["kind"] == "discord" and "yomicord" in tags:
                    session["words"].append(self._note_word(note)["word"])
        today, yesterday = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        out = []
        for session in sorted(sessions.values(), key=lambda s: -s["last"])[:most]:
            lines = session["lines"]
            day = time.strftime("%Y-%m-%d", time.localtime(session["last"]))
            day_label = "Today" if day == today else "Yesterday" if day == yesterday else time.strftime("%A %d %B", time.localtime(session["last"])).replace(" 0", " ")
            out.append({"title": session["title"], "sub": f"{session['sub']} · {len(lines)} line{'s' if len(lines) != 1 else ''}".strip(" ·"),
                        "kind": session["kind"], "day": day_label, "when": time.strftime("%H:%M", time.localtime(session["last"])),
                        "clips": [{"picture": self._capture_url(i, prefer_gif=True), "sentence": i["sentence"], "file": i["file"]} for i in lines[:3]],
                        "words": session["words"][:12]})
        return {"sessions": out, "stats": self.deck_stats(), "learnNext": self._learn_next(all_items)}

    def library_items(self):
        """The shelf: every show and game mined from, plus Discord and dictionary lookups."""
        with self.lock:
            items = list(self.history)
        playing = self._bridge.now_playing() or {}
        shows, games = {}, {}
        for item in items:
            if item.get("source") == "anime":
                key = self._show_key(item)
                show = shows.setdefault(key, {"lines": 0, "title": item.get("show"), "episode": 0})
                show["lines"] += 1
                show["episode"] = max(show["episode"], item.get("episode") or 0)
            elif item.get("source", "game") == "game":
                games.setdefault(self._game_name(item), {"lines": 0})["lines"] += 1
        games.setdefault(self.settings.get("currentGame", "Koto Battle"), {"lines": 0})
        # Shows that only have cards, such as ones mined before this app, come from their Anki tags.
        try:
            tags = anki.ask("getTags") if anki.is_open() else []
        except (OSError, RuntimeError):
            tags = []
        for tag in tags:
            if tag.startswith("anime::"):
                found = self._library.anime_by_title(tag[7:].replace("_", " "))
                if found:
                    shows.setdefault(f"anime:{found['id']}", {"lines": 0, "title": found["title"], "episode": 0}).setdefault("tags", []).append(tag)
        tiles = []
        for key, show in shows.items():
            entry = self._library.anime(key.split(":")[1]) if key.startswith("anime:") else None
            show_id = entry["id"] if entry else None
            tag_query = " or ".join([f'"tag:anilist::{show_id}"'] * bool(show_id) + [f'"tag:{t}"' for t in show.get("tags", [])]
                                    + [f'"tag:{anki.show_tag(show["title"])}"'] * bool(show.get("title")))
            cards = self._anki_count(f'note:"{anki.NOTE_TYPE}" ({tag_query})', notes=True) if tag_query else 0
            if not show["lines"] and cards == 0:
                continue  # a leftover tag with no cards or lines left, such as after cards were retagged
            tiles.append({"kind": "anime", "key": str(show_id or show.get("title")), "title": (entry or {}).get("title") or show.get("title"),
                          "cover": self._picture_url(self._library.picture((entry or {}).get("cover"))), "color": (entry or {}).get("color"),
                          "lines": show["lines"], "cards": cards or 0, "episode": show["episode"], "episodes": (entry or {}).get("episodes"),
                          "playing": bool(show_id and playing.get("mediaId") and int(playing["mediaId"]) == show_id)})
        for name, game in games.items():
            entry = self._library.game(name)
            tiles.append({"kind": "game", "key": name, "title": name, "cover": self._picture_url(self._library.picture(entry.get("cover"))),
                          "lines": game["lines"], "cards": self._anki_count(f'note:"{anki.NOTE_TYPE}" "tag:{self._game_tag(name)}"', notes=True) or 0,
                          "platform": "New 2DS XL"})
        mangas = {}
        for item in items:
            if item.get("source") == "manga" and item.get("show"):
                m = mangas.setdefault(item["show"], {"lines": 0, "cover": None, "chapter": 0})
                m["lines"] += 1
                m["cover"] = m["cover"] or item.get("cover")
                m["chapter"] = max(m["chapter"], item.get("chapter") or 0)
        for title, m in mangas.items():
            cover = CAPTURES / m["cover"] if m["cover"] else None
            tiles.append({"kind": "manga", "key": title, "title": title, "lines": m["lines"], "chapter": m["chapter"],
                          "cover": self._picture_url(cover.read_bytes()) if cover and cover.exists() else None,
                          "cards": self._anki_count(f'note:"{anki.NOTE_TYPE}" "tag:{anki.manga_tag(title)}"', notes=True) or 0})
        tiles.sort(key=lambda t: (not t.get("playing"), -(t["cards"] + t["lines"])))
        tiles.append({"kind": "discord", "key": "discord", "title": "Discord", "cards": self._anki_count('"tag:yomicord"', notes=True) or 0})
        tiles.append({"kind": "yomitan", "key": "yomitan", "title": "Yomitan and Yomichan",
                      "cards": self._anki_count("tag:yomitan or tag:yomichan", notes=True) or 0})
        return {"tiles": tiles, "igdb": bool(self.settings.get("igdbClientId"))}

    def library_page(self, kind, key):
        """One show's or game's page: its details, its lines grouped by episode or day, and its words in Anki."""
        with self.lock:
            items = list(self.history)
        if kind == "yomitan":
            notes = sorted(self._notes(f'note:"{anki.NOTE_TYPE}" (tag:yomitan or tag:yomichan)'), key=lambda n: -n["noteId"])
            return {"kind": "yomitan", "title": "Yomitan and Yomichan", "native": None,
                    "meta": "Cards made while reading with the Yomitan or Yomichan browser extension",
                    "color": "#3ecf8e", "cover": None, "banner": None, "groups": [], "lineCount": 0,
                    "cardCount": len(notes), "words": [{**self._note_word(n), "state": ""} for n in notes[:120]]}
        if kind == "anime":
            entry = self._library.anime(key) if str(key).isdigit() else self._library.anime_by_title(key)
            if not entry:
                return {"error": "Couldn't reach AniList for this show. Check the internet and try again."}
            mine = [i for i in items if i.get("source") == "anime" and self._show_key(i) == f"anime:{entry['id']}"]
            groups = {}
            for item in mine:
                groups.setdefault(item.get("episode") or 0, []).append(item)
            ordered = [(f"Episode {ep}" if ep else "Episode unknown", groups[ep]) for ep in sorted(groups, reverse=True)]
            tag_query = f'("tag:anilist::{entry["id"]}" or "tag:{anki.show_tag(entry["title"])}"' + \
                        "".join(f' or "tag:{t}"' for t, i in self._library.data["titles"].items() if i == entry["id"] and t) + ")"
            page = {"kind": "anime", "title": entry["title"], "native": entry.get("native"),
                    "meta": " · ".join(str(x) for x in [entry.get("year"), entry.get("studio"), f"{entry['episodes']} episodes" if entry.get("episodes") else None,
                                                        ", ".join(entry.get("genres", [])[:3]), f"★ {entry['score']}" if entry.get("score") else None] if x),
                    "color": entry.get("color"), "cover": self._picture_url(self._library.picture(entry.get("cover"))),
                    "banner": self._picture_url(self._library.picture(entry.get("banner")))}
        elif kind == "manga":
            mine = [i for i in items if i.get("source") == "manga" and i.get("show") == key]
            groups = {}
            for item in mine:
                groups.setdefault(item.get("chapter") or 0, []).append(item)
            ordered = [(f"Chapter {ch}" if ch else "Chapter unknown", groups[ch]) for ch in sorted(groups, reverse=True)]
            tag_query = f'"tag:{anki.manga_tag(key)}"'
            cover_file = next((i.get("cover") for i in mine if i.get("cover")), None)
            cover = CAPTURES / cover_file if cover_file else None
            page = {"kind": "manga", "title": key, "native": None,
                    "meta": f"{len(groups)} chapter{'s' if len(groups) != 1 else ''} mined in Kotatsu",
                    "color": None, "cover": self._picture_url(cover.read_bytes()) if cover and cover.exists() else None,
                    "banner": self._capture_url(mine[0]) if mine else None}
        else:
            entry = self._library.game(key)
            mine = [i for i in items if i.get("source", "game") == "game" and self._game_name(i) == key]
            groups = {}
            for item in mine:
                groups.setdefault(time.strftime("%Y-%m-%d", time.localtime(item["time"])), []).append(item)
            ordered = [(time.strftime("%d %B %Y", time.strptime(day, "%Y-%m-%d")).lstrip("0"), groups[day]) for day in sorted(groups, reverse=True)]
            tag_query = f'"tag:{self._game_tag(key)}"'
            page = {"kind": "game", "title": entry.get("title") or key, "native": None,
                    "meta": " · ".join(str(x) for x in [entry.get("year"), entry.get("developer"), ", ".join(entry.get("platforms", [])[:3])] if x),
                    "color": "#f0b64a", "cover": self._picture_url(self._library.picture(entry.get("cover"))),
                    "banner": self._capture_url(mine[0]) if mine else None}
        notes = self._notes(f'note:"{anki.NOTE_TYPE}" {tag_query}')
        cards = {}
        if notes:
            try:
                for card in anki.ask("cardsInfo", cards=[c for n in notes for c in n["cards"]]):
                    cards[card["note"]] = card
            except (OSError, RuntimeError):
                pass
        words = []
        for note in notes[:80]:
            word = self._note_word(note)
            card = cards.get(note["noteId"], {})
            word["state"] = "new card" if card.get("type") == 0 else f"{card.get('interval', 0)}d" if card else ""
            words.append(word)
        page.update({"groups": [{"label": label, "lines": [{"file": i["file"], "sentence": i["sentence"], "picture": self._capture_url(i, prefer_gif=True),
                                                            "label": f"{int((i.get('start') or 0) // 60)}:{int((i.get('start') or 0) % 60):02}" if kind == "anime"
                                                            else f"p {i.get('page')}" if kind == "manga" and i.get("page")
                                                            else time.strftime("%H:%M", time.localtime(i["time"]))} for i in lines]} for label, lines in ordered],
                     "words": words, "lineCount": len(mine), "cardCount": len(notes)})
        return page

    def anki_page(self):
        """The Anki tab: numbers, leeches, where cards come from, and one random card to look at."""
        stats = self.deck_stats()
        if not stats.get("connected"):
            return {"stats": stats}
        leeches = []
        try:
            infos = anki.ask("cardsInfo", cards=anki.ask("findCards", query=f'note:"{anki.NOTE_TYPE}" tag:leech'))
            for card in sorted(infos, key=lambda c: -c["lapses"])[:40]:
                word = self._note_word({"noteId": card["note"], "fields": card["fields"]})
                leeches.append({**word, "lapses": card["lapses"]})
        except (OSError, RuntimeError):
            pass
        sources = []
        for label, query, color in [("Yomitan, Yomichan", "tag:yomitan or tag:yomichan", "#3ecf8e"), ("Discord", '"tag:yomicord"', "#8a94ff")]:
            sources.append({"label": label, "count": self._anki_count(f'note:"{anki.NOTE_TYPE}" ({query})', notes=True) or 0, "color": color})
        for tile in self.library_items()["tiles"]:
            if tile["kind"] in ("anime", "game") and tile["cards"]:
                sources.append({"label": tile["title"], "count": tile["cards"], "color": tile.get("color") or ("#f0b64a" if tile["kind"] == "game" else "#fe286b")})
        sources.sort(key=lambda s: -s["count"])
        return {"stats": {**stats, **self._review_stats()}, "leeches": leeches, "sources": sources, "preview": self._random_card()}

    def _review_stats(self):
        """Reviews per day for the last two weeks, the streak of days with reviews, and how often answers were right."""
        if not anki.is_open():
            return {}
        try:
            days = dict(anki.ask("getNumCardsReviewedByDay"))
        except (OSError, RuntimeError, ValueError):
            return {}
        today = time.time()
        recent = []
        for back in range(13, -1, -1):
            day = time.strftime("%Y-%m-%d", time.localtime(today - back * 86400))
            recent.append({"day": day, "count": days.get(day, 0)})
        streak, back = 0, 0
        if not days.get(time.strftime("%Y-%m-%d", time.localtime(today)), 0):
            back = 1  # today doesn't break the streak until it's over
        while days.get(time.strftime("%Y-%m-%d", time.localtime(today - back * 86400)), 0):
            streak += 1
            back += 1
        base = f'note:"{anki.NOTE_TYPE}"'
        newest = sorted(self._notes(f"{base} added:14"), key=lambda n: -n["noteId"])[:8]
        return {"recent": recent, "streak": streak, "average": round(sum(d["count"] for d in recent) / 14),
                "retention": self._retention(),
                "dueTomorrow": self._anki_count(f"{base} prop:due=1") or 0,
                "dueWeek": self._anki_count(f"{base} prop:due>=1 prop:due<=7") or 0,
                "soonMature": self._anki_count(f"{base} prop:ivl>=14 prop:ivl<21") or 0,
                "newestWords": [self._note_word(n) for n in newest]}

    def _retention(self, days=30):
        """How often reviews of known cards were answered right, not Again, over the last month."""
        try:
            cards = anki.ask("findCards", query=f'note:"{anki.NOTE_TYPE}" rated:{days}')
            reviews = anki.ask("getReviewsOfCards", cards=cards) if cards else {}
        except (OSError, RuntimeError):
            return None
        since = (time.time() - days * 86400) * 1000
        # type 1 is a review of a card already learned; ease 1 is Again.
        answers = [r["ease"] for card in reviews.values() for r in card if r["id"] >= since and r.get("type") == 1]
        return round(sum(ease > 1 for ease in answers) / len(answers) * 100) if answers else None

    def _random_card(self):
        """A different card with a picture or GIF each time the Anki tab opens."""
        try:
            ids = anki.ask("findNotes", query=f'note:"{anki.NOTE_TYPE}" "{anki.FIELDS["image"]}:*<img*"')
        except (OSError, RuntimeError):
            return None
        if not ids:
            return None
        note = anki.ask("notesInfo", notes=[random.choice(ids)])[0]  # Anki answered findNotes, so it's open
        word = self._note_word(note)
        name = re.search(r'src="([^"]+)"', note["fields"].get(anki.FIELDS["image"], {}).get("value", ""))
        try:
            data = base64.b64decode(anki.ask("retrieveMediaFile", filename=name[1])) if name else None
        except (OSError, RuntimeError, ValueError):
            data = None
        sentence = note["fields"].get(anki.FIELDS["sentence"], {}).get("value", "")
        source = next((t[7:].replace("_", " ") for t in note["tags"] if t.startswith("anime::")), None) or \
            ("Koto Battle" if anki.GAME_TAG in note["tags"] else next((t[6:].replace("_", " ") for t in note["tags"] if t.startswith("game::")), ""))
        return {**word, "picture": self._picture_url(data), "sentence": sentence, "source": source}

    def _episode_example(self, word, reading):
        """Searches the subtitles of watched episodes, and the other episodes in their folders, for a line with this word.
        The line is cut like a saved one, with its GIF and voice."""
        # A word with kanji is searched by its spelling; a kana word by its kana. Short kana would match inside other words.
        form = word if re.search(KANJI, word) else (word if len(word) >= 3 else None)
        if not form:
            return None
        with self.lock:
            watched = [h for h in self.history if h.get("source") == "anime" and h.get("video")]
        folders = {}
        for item in watched:
            folders.setdefault(str(Path(item["video"]).parent), item)
        for folder, sample in folders.items():
            try:
                videos = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in (".mkv", ".mp4", ".webm", ".avi"))
            except OSError:
                continue
            for video in videos:
                number = re.search(r"S\d+E(\d+)|[ _-](\d{1,3})(?=\D*$)", video.stem, re.I)
                episode = int(number[1] or number[2]) if number else None
                found = self._subtitles_for({"path": str(video), "mediaId": sample.get("mediaId"), "episode": episode})
                for cue in found["japanese"]:
                    if form not in cue["text"].replace("\n", ""):
                        continue
                    offset = float(sample.get("offset", self.settings.get("subtitleOffset", 0)))
                    episode_info = {"show": sample.get("show"), "episode": episode, "mediaId": sample.get("mediaId")}
                    item = self._cut_line(str(video), found, cue, offset, episode_info)
                    if "error" in item:
                        continue
                    item["example"] = True  # removed again if it isn't used
                    with self.lock:
                        self.history.insert(0, item)
                        write_json(HISTORY_FILE, self.history)
                    where = f"{sample.get('show') or 'an episode'}{f', episode {episode}' if episode else ''}"
                    return {"file": item["file"], "sentence": item["sentence"], "picture": self._capture_url(item, prefer_gif=True),
                            "source": where, "temporary": True}
        return None

    def discard_example(self, file):
        """An episode line found for New example but not used is deleted again."""
        with self.lock:
            item = next((h for h in self.history if h["file"] == file), None)
        if item and item.get("example"):
            self.delete_capture(file)
        return {"ok": True}

    def find_example(self, note_id):
        """A saved line that uses a leech's word, to give the card a fresh scene."""
        notes = self._notes(f"nid:{int(note_id)}")
        if not notes:
            return {"error": "That card is gone from Anki."}
        word = self._note_word(notes[0])
        forms = [f for f in (word["word"], word["reading"]) if f]
        with self.lock:
            items = list(self.history)
        for item in items:
            text = (item.get("plain") or item["sentence"]).replace("\n", "")
            if any(form in text for form in forms):
                return {"file": item["file"], "sentence": item["sentence"], "picture": self._capture_url(item, prefer_gif=True),
                        "source": item.get("show") or self._game_name(item), "word": word["word"]}
        episode = self._episode_example(word["word"], word["reading"])
        if episode:
            return {**episode, "word": word["word"]}
        return {"none": True, "word": word["word"]}

    def use_example(self, note_id, file):
        """Puts a saved line's sentence, picture or GIF, audio and translation on the card."""
        with self.lock:
            item = next((h for h in self.history if h["file"] == file), None)
        notes = self._notes(f"nid:{int(note_id)}")
        if not item or not notes:
            return {"error": "That line or card is gone."}
        word = self._note_word(notes[0])
        sentence = item["sentence"]
        for form in (word["word"], word["reading"]):
            if form and form in sentence:
                sentence = sentence.replace(form, f"<b>{form}</b>", 1)
                break
        picture_name = item.get("gif") or item["file"]
        media = (CAPTURES / picture_name).read_bytes()
        stamp = hashlib.md5(media).hexdigest()[:12]
        f = anki.FIELDS
        update = {"id": int(note_id), "fields": {f["sentence"]: sentence, f["image"]: "",
                                                 f["translation"]: item.get("english") or self.translation_text(item) or ""},
                  "picture": [{"data": base64.b64encode(media).decode("ascii"), "filename": f"example_{stamp}{Path(picture_name).suffix}", "fields": [f["image"]]}]}
        if item.get("audio") and (CAPTURES / item["audio"]).exists() and f["audio"]:
            audio = (CAPTURES / item["audio"]).read_bytes()
            update["fields"][f["audio"]] = ""
            update["audio"] = [{"data": base64.b64encode(audio).decode("ascii"), "filename": f"example_{hashlib.md5(audio).hexdigest()[:12]}.mp3", "fields": [f["audio"]]}]
        update["fields"] = {name: value for name, value in update["fields"].items() if name}
        if not f["image"]:
            del update["picture"]
        try:
            anki.ask("updateNoteFields", note=update)
        except (OSError, RuntimeError) as problem:
            return {"error": f"Anki didn't take it: {problem}"}
        with self.lock:
            item.pop("example", None)  # it's kept now
            for saved in self.history:
                if saved["file"] == file:
                    saved.pop("example", None)
            write_json(HISTORY_FILE, self.history)
        return {"ok": True, "word": word["word"]}

    def translation_text(self, item):
        try:
            return translate(item["sentence"])
        except Exception:
            return None

    def delete_note(self, note_id):
        """Takes back a card just added, for Undo."""
        try:
            anki.ask("deleteNotes", notes=[int(note_id)])
        except (OSError, RuntimeError) as problem:
            return {"error": f"Couldn't remove it from Anki: {problem}"}
        with self.lock:
            self.deck.refresh()
            self.deck_refreshed = time.time()
            self._stats = None
        return {"ok": True}

    def view_note(self, note_id):
        return self.view_card(note_id)

    # ----- Adding cards from any saved line, without touching what's on screen -----

    def _tags_for(self, item):
        """A card's tags say where its line came from: the show and its AniList id, the game, or who said it on Discord."""
        safe = lambda value: re.sub(r"[^\w]+", "_", str(value)).strip("_")
        source = item.get("source", "game")
        if source == "discord":
            tags = ["yomicord", "discord"]
            if item.get("author"):
                tags.append(f"discord::from::{safe(item['author'])}")
            if item.get("channel") and item["channel"] != "Direct message":
                tags.append(f"discord::in::{safe(item['channel'])}")
            return tags
        if source == "anime":
            return [anki.show_tag(item.get("show"))] + ([f"anilist::{int(item['mediaId'])}"] if item.get("mediaId") else [])
        if source == "manga":
            return ["manga", anki.manga_tag(item.get("show"))] + ([f"anilist::{int(item['mediaId'])}"] if item.get("mediaId") else [])
        return [self._game_tag(self._game_name(item))]

    def _deck(self):
        return self.settings.get("deck") or anki.DECKS[0]

    def set_deck(self, name):
        with self.lock:
            self.settings["deck"] = name
            write_json(SETTINGS_FILE, self.settings)
        self._use_anki_setup()
        return {"deck": name}

    # ----- Note type, grammar deck and fields (Settings > Anki) -----

    def _use_anki_setup(self):
        """Uses the saved choices, then checks the decks again in the background."""
        anki.configure(self.settings)
        threading.Thread(target=self.reload_decks, daemon=True).start()

    def anki_setup(self):
        """Everything Settings > Anki and Card fields show: Anki's note types, decks and the chosen fields."""
        try:
            types = sorted(anki.ask("modelNames", _timeout=5), key=str.lower)
            fields = anki.ask("modelFieldNames", modelName=anki.NOTE_TYPE, _timeout=5) if anki.NOTE_TYPE in types else []
            self._load_deck_names()
        except (OSError, RuntimeError, ValueError):
            return {"connected": False, "noteType": anki.NOTE_TYPE, "grammarDeck": anki.GRAMMAR_DECK, "deck": anki.DECKS[0],
                    "fields": dict(anki.FIELDS)}
        return {"connected": True, "noteTypes": types, "decks": self.all_decks, "noteType": anki.NOTE_TYPE,
                "grammarDeck": anki.GRAMMAR_DECK, "deck": anki.DECKS[0], "fieldNames": fields, "fields": dict(anki.FIELDS)}

    def set_note_type(self, name):
        try:
            names = anki.ask("modelFieldNames", modelName=name, _timeout=5)
        except (OSError, RuntimeError, ValueError):
            return {"error": "Open Anki to change the note type."}
        with self.lock:
            self.settings["noteType"] = name
            self.settings["fields"] = anki.guess_fields(names, self.settings.get("fields"))
            write_json(SETTINGS_FILE, self.settings)
        self._use_anki_setup()
        return self.anki_setup()

    def set_card_field(self, key, name):
        if key not in anki.DEFAULT_FIELDS:
            return {"error": "Unknown field."}
        with self.lock:
            self.settings["fields"] = {**anki.FIELDS, **(self.settings.get("fields") or {}), key: name or ""}
            write_json(SETTINGS_FILE, self.settings)
        self._use_anki_setup()
        return {"fields": dict(anki.FIELDS)}

    def set_grammar_deck(self, name):
        with self.lock:
            self.settings["grammarDeck"] = name
            write_json(SETTINGS_FILE, self.settings)
        self._use_anki_setup()
        return {"grammarDeck": name}

    def set_console(self, address):
        """The New 2DS XL's address on your Wi-Fi, as NTR shows it."""
        address = (address or "").strip()
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}|[A-Za-z0-9.-]+", address):
            return {"error": "Type the console's address, like 192.168.x.x."}
        with self.lock:
            self.settings["consoleIp"] = address
            write_json(SETTINGS_FILE, self.settings)
        ntr.CONSOLE_IP = address
        self.last_start = 0  # try the new address straight away
        return {"console": address}

    def _translation_of(self, text):
        if text not in self.translations:
            try:
                result = translate(text)
            except Exception:
                result = None
            if result is None:
                return None
            self.translations[text] = result
        return self.translations[text]

    def add_from_capture(self, file, option, deck=None, grammar=False):
        """Makes a card for a word or grammar point from a saved line: its picture or GIF, sentence, audio and translation."""
        with self.lock:
            item = next((dict(h) for h in self.history if h["file"] == file), None)
        if not item:
            return {"error": "That line is gone."}
        deck = anki.GRAMMAR_DECK if grammar else (deck or self._deck())
        picture_path = CAPTURES / (item.get("gif") or item["file"])
        if not picture_path.exists():
            picture_path = CAPTURES / item["file"]
        picture = picture_path.read_bytes()
        choice = self.settings.get("cardAudio", "line")
        line_audio = None
        if item.get("source") == "anime" and item.get("audio") and choice in ("line", "both") and (CAPTURES / item["audio"]).exists():
            line_audio = (CAPTURES / item["audio"]).read_bytes()
        with_word = not grammar and (item.get("source") != "anime" or choice in ("word", "both"))
        audio = self._audio_for(option) if with_word else None
        sentence = item["sentence"]
        translation = item.get("english") or self._translation_of(sentence) or ""
        note = anki.build_note(deck, option["word"], option["reading"], option["senses"], sentence, option.get("surface", ""),
                               picture, audio, translation, line_audio, self._tags_for(item))
        try:
            note_id = anki.ask("addNote", note=note)
        except OSError:
            return {"error": "Can't reach Anki. Please open it and try again."}
        except RuntimeError as problem:
            return {"error": f"{option['word']} is already in {deck}." if "duplicate" in str(problem) else str(problem)}
        with self.lock:
            self.deck.refresh()
            self.deck_refreshed = time.time()
            self._stats = None
        return {"note": note_id, "word": option["word"], "deck": deck}

    def add_grammar_from_capture(self, file, point):
        senses = [{"gloss": [point["meaning"]]}, {"gloss": [f"In this line: {point['explanation']}"]},
                  {"gloss": [f"Example: {point['example_japanese']} ({point['example_english']})"]}]
        option = {"word": point["pattern"], "reading": point["pattern"], "kanji": [], "surface": point.get("in_line", ""), "senses": senses}
        return self.add_from_capture(file, option, grammar=True)

    def _rows_for_text(self, text):
        """The words of a sentence with their dictionary options and Anki labels, without changing the line on screen."""
        lines = [[letter if letter.strip() else None for letter in line] for line in text.split("\n")]
        _, _, words = analyse(self.dictionary, lines)
        return [self._row(word) for word in words if word["kind"] != "punctuation"]

    def grammar_for_capture(self, file):
        """Grammar points for a saved line, asked of Claude once and then remembered."""
        with self.lock:
            item = next((h for h in self.history if h["file"] == file), None)
        if not item:
            return {"error": "That line is gone."}
        sentence = item["sentence"]
        if sentence not in self.grammar:
            try:
                points = self._ask_grammar(sentence)
            except ai.AiError as problem:
                return {"error": str(problem)}
            with self.lock:
                self.grammar[sentence] = points
                write_json(GRAMMAR_FILE, self.grammar)
        return self._grammar_points(sentence)

    # ----- YomiCord, from Discord -----

    def discord_request(self, path, data):
        """YomiCord's requests. Looking up and adding both save the message, so it shows in the Discord tab."""
        if path == "/discord":
            return self.save_discord_line(data)
        if path == "/discord/lookup":
            saved = self.save_discord_line(data, reuse=True)
            if "error" in saved:
                return saved
            with self.lock:
                item = next((h for h in self.history if h["file"] == saved["file"]), None)
            return {"file": saved["file"], "sentence": item["sentence"], "rows": self._rows_for_text(item.get("plain") or item["sentence"]),
                    "translation": self._translation_of(item["sentence"]), "deck": self._deck()}
        if path == "/discord/add":
            if data.get("point"):
                return self.add_grammar_from_capture(data["file"], data["point"])
            return self.add_from_capture(data.get("file"), data.get("option") or {})
        if path == "/discord/grammar":
            return self.grammar_for_capture(data.get("file"))
        return {"error": "Unknown request."}

    # ----- History -----

    def get_history(self, query="", source="game"):
        """The newest captures from the game or from anime, or those matching a search. All of them are searched."""
        with self.lock:
            query = "".join(query.split())
            items = []
            for item in self.history:
                if item.get("source", "game") != source:
                    continue
                if query and query not in item["sentence"] and query not in item.get("english", ""):
                    continue
                path = CAPTURES / item["file"]
                if path.exists():
                    items.append({**item, "picture": data_url(path.read_bytes())})
                if len(items) >= HISTORY_SHOWN:
                    break
            return items

    def delete_capture(self, name):
        with self.lock:
            item = next((h for h in self.history if h["file"] == name), None)
            if item is None:
                return False
            self.history.remove(item)
            for file in {item["file"], *item.get("box_files", []), *filter(None, [item.get("audio"), item.get("gif")])}:
                (CAPTURES / file).unlink(missing_ok=True)
            write_json(HISTORY_FILE, self.history)
            # A chat goes with its capture, unless another capture has that same text.
            orphaned = [sentence for sentence in self.chats if sentence in item["sentence"]
                        and not any(sentence in other["sentence"] for other in self.history)]
            for sentence in orphaned:
                del self.chats[sentence]
            if orphaned:
                write_json(CHATS_FILE, self.chats)
            if self.current and self.current.get("file") == name:
                self.current["file"] = None
            return True

    def _tiles_for_capture(self, image, lines, other_images=None):
        """Reads saved pictures again, so an old capture can still teach letters.

        Older joined captures kept only their last box's picture, so earlier boxes have no squares.
        """
        typed = [letter for line in lines for letter in line if letter]
        flat = []
        images = other_images or []
        for number, picture in enumerate([*images, image]):
            box = find_dialogue_box(picture)
            if box is None:
                return []
            cells = read_text(picture, box, self.letters, self.squares)
            if number and len(cells) >= 2:
                # A later box's repeated speaker name isn't part of the joined sentence.
                first = "".join(cell[0] if cell else " " for cell in cells[0]).strip()
                second = "".join(cell[0] if cell else " " for cell in cells[1]).strip()
                if second.startswith("「") and not first.startswith("「"):
                    cells = cells[1:]
            flat += [cell for line in cells for cell in line if cell]
        if len(flat) > len(typed):
            return []
        padding = [None] * (len(typed) - len(flat))
        # Where the sentence was already corrected, the saved text is the right answer.
        kept = [(typed[len(padding) + i], cell[1] if typed[len(padding) + i] == cell[0] else 0.0, cell[2])
                for i, cell in enumerate(flat)]
        return padding + kept

    def _guess_box_starts(self, image, lines):
        """Older captures didn't record their boxes, but the picture shows the last one."""
        box = find_dialogue_box(image)
        if box is None:
            return [0]
        cells = read_text(image, box, self.letters, self.squares)
        counts = [sum(1 for cell in line if cell) for line in cells]
        saved = [sum(1 for letter in line if letter) for line in lines]
        # A later box's repeated speaker name isn't kept in the sentence, so try without it too.
        for shown in (counts, counts[1:]):
            start = len(saved) - len(shown)
            if shown and start > 0 and saved[start:] == shown:
                return [0, start]
        return [0]

    def open_capture(self, name):
        with self.lock:
            path = CAPTURES / name
            item = next((h for h in self.history if h["file"] == name), None)
            if item is None or not path.exists():
                return {"error": "That capture is gone."}
            picture = path.read_bytes()
            image = Image.open(io.BytesIO(picture)).convert("RGB")
            plain = item.get("plain")
            if plain:
                lines = [[letter if letter.strip() else None for letter in line] for line in plain.split("\n")]
            else:
                # Captures saved before spaces were kept.
                lines = [[letter for letter in item["sentence"]]]
                if item.get("speaker"):
                    lines.insert(0, [letter for letter in item["speaker"]])
            if item.get("source") in ("discord", "manga"):
                lines = [[letter if letter.strip() else None for letter in line] for line in (item.get("plain") or item["sentence"]).split("\n")]
                self.current = {"picture": picture, "file": name, "tiles": [], "lines": lines, "image": None, "box_starts": [0],
                                "box_pictures": [picture], "box_files": [name], "source": item.get("source"), "server": item.get("server"),
                                "channel": item.get("channel"), "author": item.get("author"),
                                "show": item.get("show"), "chapter": item.get("chapter"), "page": item.get("page")}
                self.pending = []
                result = self._analyse(lines, [])
                result["picture"] = data_url(picture)
                result["canArea"] = False
                return self._anime_parts(result)
            if item.get("source") == "anime":
                # Lines saved before readings like 復讐(ふくしゅう) were removed get tidied here.
                lines = [[letter if letter.strip() else None for letter in line]
                         for line in subtitles.tidy(item.get("plain") or item["sentence"]).split("\n")]
                # Subtitle text is exact, so there are no letters to check against the picture.
                self.current = {"picture": picture, "file": name, "tiles": [], "lines": lines, "image": None,
                                "box_starts": [0], "box_pictures": [picture], "box_files": [name], "source": "anime",
                                "english": item.get("english", ""), "audio": item.get("audio"), "show": item.get("show"),
                                "gif": item.get("gif"), "episode": item.get("episode"), "start": item.get("start"),
                                "mediaId": item.get("mediaId")}
                self.pending = []
                result = self._analyse(lines, [])
                if item["sentence"] != result["sentence"]:
                    item.update({"sentence": result["sentence"], "plain": result["plain"]})
                    write_json(HISTORY_FILE, self.history)
                result["picture"] = data_url(picture)
                result["canArea"] = False
                return self._anime_parts(result)
            if "box_starts" not in item:
                item["box_starts"] = self._guess_box_starts(image, lines)
                write_json(HISTORY_FILE, self.history)
            box_files = [file for file in item.get("box_files", [name]) if (CAPTURES / file).exists()]
            pictures = [(CAPTURES / file).read_bytes() for file in box_files] or [picture]
            earlier = [Image.open(io.BytesIO(data)).convert("RGB") for data in pictures[:-1]]
            self.current = {"picture": picture, "file": name, "tiles": self._tiles_for_capture(image, lines, earlier), "game": item.get("game"),
                            "lines": lines, "image": image, "box_starts": item["box_starts"],
                            "box_pictures": pictures, "box_files": box_files or [name]}
            self.pending = []
            result = self._analyse(lines, self._unsure_letters())
            result["picture"] = data_url(picture)
            result["canArea"] = can_read_area(image)
            return result


def use_own_taskbar_identity():
    """Without this, Windows groups the app under Python in the taskbar. Call before any window."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def set_window_icon(title):
    """Gives the title bar and taskbar the same icon as the desktop shortcut."""
    user32 = ctypes.windll.user32
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    for _ in range(40):
        hwnd = find_viewer_window(title)
        if hwnd:
            break
        time.sleep(0.25)
    else:
        return False
    for which, size in ((ICON_SMALL, 16), (ICON_BIG, 32)):
        icon = user32.LoadImageW(None, str(ICON_FILE), IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if not icon:
            return False
        user32.SendMessageW(hwnd, WM_SETICON, which, icon)
    return set_window_identity(hwnd)


def run_demo(window, path, shot):
    """Used by the tests: read a screenshot, optionally open a pop-up, then save a picture."""
    print("Window icon set:", set_window_icon(DEMO_TITLE), flush=True)
    time.sleep(2)
    if path:
        window.evaluate_js(f"window.demoRead({json.dumps(path)})")
    time.sleep(3)
    window.evaluate_js("window.demoPopup && window.demoPopup()")
    time.sleep(3)
    if len(sys.argv) >= 5:
        window.evaluate_js(sys.argv[4])
        time.sleep(4)  # long enough for a tab that asks Anki or AniList to fill in
    hwnd = find_viewer_window(DEMO_TITLE)
    grab_window(hwnd).save(shot)
    window.destroy()


def main():
    global CAPTURES, HISTORY_FILE
    demo = len(sys.argv) >= 4 and sys.argv[1] == "--demo"
    if demo:
        # A demo must never add to the player's real history, so it works on a copy.
        real = CAPTURES
        CAPTURES = Path(tempfile.mkdtemp()) / "captures"
        shutil.copytree(real, CAPTURES) if real.exists() else CAPTURES.mkdir()
        HISTORY_FILE = CAPTURES / "history.json"
    use_own_taskbar_identity()
    api = Api()
    title = DEMO_TITLE if demo else APP_TITLE
    window = webview.create_window(title, str(HERE / "index.html"), js_api=api, width=1440, height=880, background_color="#0d0f14")
    api._window = window
    if demo:
        webview.start(run_demo, (window, sys.argv[2], sys.argv[3]))
        shutil.rmtree(CAPTURES.parent, ignore_errors=True)
    else:
        threading.Thread(target=api.backup_today, daemon=True).start()
        threading.Thread(target=api.open_anki, daemon=True).start()
        api.start_auto_connect()
        api.start_seanime()
        webview.start(set_window_icon, (APP_TITLE,))


if __name__ == "__main__":
    main()

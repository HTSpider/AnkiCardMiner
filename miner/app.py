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
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import error_log
if __name__ == "__main__" and "--demo" not in sys.argv:
    error_log.install()  # before the rest, so a failed import is written down too

import webview
from PIL import Image

import ai
import anki
import backup
import books
import discord
import episode
import library
import manga_grammar
import manga_page
import seanime
import subtitles
from capture import crop_game, find_dialogue_box, find_viewer_window, grab_window
from manga_reader import MangaReader
from font_match import closest_letters, load_font, match_one, read_area, read_text, save_font, tile_picture
import ntr
from ntr import BOTTOM, TOP, LiveView, Stream, console_answers, send_start
import thor
import twice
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
BREAKDOWNS_FILE = USER_DATA / "breakdowns.json"
BACKUPS = USER_DATA / "backups"
SUBTITLE_CACHE = USER_DATA / "subtitles"
CLIPS = USER_DATA / "clips"  # a little of the episode around lines saved from streams, for Previous / Next line later
CLIP_AROUND = 20  # seconds kept either side of the saved line
CLIP_DAYS = 7  # clips are cleared after this long (or when their line is deleted)
KEPT_LINES = SUBTITLE_CACHE / "lines"  # each episode's lines as they were when a line was saved, for Previous / Next line
# Lines saved in Kotatsu or Seanime, and messages from YomiCord, while this app was closed wait here, and are added when it opens.
QUEUE = Path(os.environ.get("ANKI_CARD_MINER_QUEUE") or Path(os.environ.get("LOCALAPPDATA") or USER_DATA) / "AnkiCardMiner" / "queue")
CARD_AUDIO = ("line", "word", "both")  # what an anime card plays: the show's line, the word, or both
FONT_FILE = USER_DATA / "font.npz"
UNSURE_ABOVE = 0.02  # letters scoring worse than this are highlighted for checking
AREA_CHECK_FROM = 25  # a dragged area with at least this many letters...
AREA_CHECK_ROWS = 4  # ...or this many rows...
AREA_MOST_UNSURE = 0.7  # ...is refused if more than this share of them are unsure
MAX_OPTIONS = 12
BREAKDOWN_WAIT = 15  # seconds a new card waits for a breakdown that is on its way
READER_SECONDS, PAGE_SECONDS = 55, 60  # for the manga reader to load, then for one page: Kotatsu waits 120 for both
CHECK_EVERY = 3  # seconds between looks for the console while no pictures are arriving
RETRY_START_AFTER = 15  # seconds before asking NTR to start streaming again
STABLE_WAIT = 0.3  # seconds between looks while text is still appearing
STABLE_TRIES = 10
HIRAGANA = "あいうえおかがきぎくぐけげこごさざしじすずせぜそぞただちぢつづてでとどなにぬねのはばぱひびぴふぶぷへべぺほぼぽまみむめもやゆよらりるれろわをんぁぃぅぇぉっゃゅょ"
KATAKANA = "アイウエオカガキギクグケゲコゴサザシジスズセゼソゾタダチヂツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミムメモヤユヨラリルレロワヲンァィゥェォッャュョー"
SYMBOLS = "0123456789…。、！？「」『』【】ー・：♥"
MAX_SUGGESTIONS = 5
VERY_COMMON = 6.0  # word frequency (zipf) above which Learn next leaves a word out
EASY = 5.0  # word frequency above which a word is offered in "Words you already know"
# Words spelled the same are equally common in the frequency list, so it can't tell these readings apart.
USUAL_READINGS = {"市": "し", "出来": "でき", "代": "だい", "社": "しゃ", "面": "めん", "官": "かん", "街": "まち", "入る": "はいる", "笑": "わらい"}
NOT_ALONE = {"書", "出", "小"}  # common only as part of other words, like 辞書 and 小学校, so nobody knows them as words
SMALL_PICTURE = 1280  # the longest side of a picture in Settings
KANJI = "[\u4e00-\u9fff]"
GRAMMAR_LABELS = {"exp", "prt", "conj", "int", "aux", "aux-v", "aux-adj", "cop"}  # dictionary labels for grammar
GOAL_STALE = 45  # seconds without word from Kotatsu before it counts as closed
HISTORY_SHOWN = 60  # pictures are sent to the screen, so don't send thousands at once
WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG = 0, 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010


def data_url(png):
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def thor_text(text):
    """Tidies text read on the Thor: its reader gives half-width ! and ?, which the word splitter doesn't know."""
    text = str(text or "").translate(str.maketrans({"!": "！", "?": "？"}))
    return "\n".join(line.strip() for line in text.strip().splitlines() if line.strip())


def thor_speaker(text):
    """(speaker or None, sentence) for a line read on the Thor. Many games put the name alone on the first line,
    without the 「 the New 2DS XL's reader looks for: a short first line with no punctuation is taken as the name."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    speaker, rest = split_sentence([[c if c.strip() else None for c in line] for line in lines])
    if speaker is None and len(lines) >= 2 and len(lines[0]) <= 6 and not re.search(r"[。、！？!?「」『』…～〜0-9０-９]", lines[0]):
        speaker, rest = lines[0], lines[1:]
    if speaker is None:
        return None, text.replace("\n", "")
    return speaker, "".join(rest)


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
        self.settings = read_json(SETTINGS_FILE, {})
        self.thor = thor.Door(self.thor_request)
        self.ntr_stream = Stream()
        self.thor_stream = thor.ThorStream(self.thor)
        self.stream = self.thor_stream if self._on_thor() else self.ntr_stream
        self.live = LiveView(self.stream)
        self.link = "checking"
        self.start_lock = threading.Lock()
        self.last_start = 0
        self.notes = read_json(NOTES_FILE, {})
        self.audio_cache = {}
        anki.configure(self.settings)
        ntr.CONSOLE_IP = self.settings.get("consoleIp") or ntr.CONSOLE_IP
        self.all_decks = []  # every deck in Anki, for the deck menus
        self.meanings = read_json(MEANINGS_FILE, {})
        self.chats = read_json(CHATS_FILE, {})
        self.grammar = read_json(GRAMMAR_FILE, {})
        self.breakdowns = read_json(BREAKDOWNS_FILE, {})  # sentence -> its translation and how it is built
        self.breaking = {}  # sentence -> the breakdown Claude is working on
        self._breakers = ThreadPoolExecutor(2)
        self.break_new_lines = False  # on once the app itself is running, so tests never use the plan
        self.account = None
        self.picked_spellings = {}  # kana -> the kanji the AI chose for the line on screen
        self._window = None
        self._bridge = seanime.Bridge(self.save_anime_line, self.discord_request)
        self._bridge.on_japanese = self.japanese_subtitles
        self._bridge.on_manga = self.save_manga_line
        self._bridge.on_jimaku = self.jimaku_from_kotatsu
        self._bridge.on_words = self.words_request
        self._counting = threading.Lock()
        self._page_turn = threading.Lock()
        self._goal = (0, None)  # when Kotatsu last sent the goal, and the goal
        self._episode_cards = set()  # notes /word-card made since the app opened: the only ones Kotatsu can take back
        self._asked_claude = {}  # a chapter's grammar being looked at, until Kotatsu has had the answer
        self._bridge_working = False
        self._subtitles = {}  # episode path -> what subtitles.find returned
        self._subtitle_lock = threading.Lock()
        self._finding = None
        self._library = library.Library(USER_DATA, self.settings)
        self._small = {}  # (picture file, when it was written) -> its small picture, for Settings
        self._stats = None  # (when, deck numbers), so the tabs don't ask Anki every time
        self._line_words = {}  # capture file -> its words, for Learn next
        self._refreshing = False
        self.books = books.Books(USER_DATA / "books")
        self.manga_reader = MangaReader()
        self.open_page = None  # the book page whose bubble is open, for Back to page
        if any(not p.get("deleted") for p in self.books.pages.values()):
            self.manga_reader.start()  # ready before the first tap

    # ----- Backup -----

    def backup_today(self):
        """Makes today's backup if there isn't one yet."""
        files = [FONT_FILE, NAMES_FILE, CHOICES_FILE, NOTES_FILE, KNOWN_FILE, MEANINGS_FILE, CHATS_FILE, GRAMMAR_FILE,
                 BREAKDOWNS_FILE, SETTINGS_FILE]
        with self.lock, self.books.lock:
            media = {name for item in self.history if item.get("source") == "anime" or item.get("device") == "thor"
                     for name in (item["file"], item.get("gif"), item.get("audio")) if name}
            return backup.make_backup(USER_DATA, BACKUPS, files, CAPTURES, media=media, books=self.books.folder)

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
                "consoleKind": self.settings.get("consoleKind", "2ds"),
            }

    def _load_deck_names(self):
        try:
            self.all_decks = sorted(anki.ask("deckNames", _timeout=5), key=str.lower)
        except (OSError, RuntimeError, ValueError):
            pass

    def _catch_up_with_anki(self):
        try:
            self._load_deck_names()
            self.deck.refresh()  # takes 2 seconds, so nothing else waits for it
            with self.lock:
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

    def live_view(self, screen=TOP):
        """Where the smooth live picture is served, and how many pictures a second the console sends."""
        if self.live.port is None:
            self.live.start()
        return {"url": f"http://127.0.0.1:{self.live.port}/{screen}", "fps": self.stream.frames_per_second(screen)}

    def start_auto_connect(self):
        """Keeps the connection going in the background while the app is open."""
        threading.Thread(target=self._auto_connect, daemon=True).start()

    def _auto_connect(self):
        while True:
            self.check_connection()
            time.sleep(CHECK_EVERY)

    def _on_thor(self):
        return self.settings.get("consoleKind") == "thor"

    def check_connection(self):
        """One look at the console. Only asks it to stream if no pictures are arriving."""
        # The door stays open: the phone app sends book pages through it, and the Thor its lines.
        door_open = self.thor.open()
        if self._on_thor():
            # The Thor app gets in touch by itself; the door just has to be open.
            self.link = ("streaming" if self.thor.there() else "no_console") if door_open else "port_busy"
            return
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
        if self._on_thor():
            return self._read_thor()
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
        breaks = result["boxBreaks"]
        newest = result["sentence"][breaks[-1] if breaks else 0:]
        self._break_new_line({**self.history[0], "sentence": newest})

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
        breaks = self._box_breaks(lines, speaker)
        words = self._better_cut(words, breaks)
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
            text, words = self._box_part(box)
            if text in self.breakdowns:
                return self.breakdowns[text]["english"]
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
            "casual": entry.get("casual"),  # the standard spelling, when the line used a casual one (うっせえ: うるさい)
        }

    def _row(self, word, lead=True):
        """lead: what the word means in this line goes before the dictionary's other meanings, here and on its card."""
        options = [self._option(entry, word["text"]) for entry in word["entries"][:MAX_OPTIONS]]
        choice = self.choices.get(word["text"])
        if choice:
            # Put the word the player picked last time first.
            options.sort(key=lambda option: option["word"] != choice["word"])
        if lead and options and word["kind"] == "word":
            self._lead_with_here(options, word, choice)
        if not options and word["kind"] == "unknown" and word.get("here") and word.get("reading"):
            # Not in the dictionary, but Claude read it: 魔法帝, the Wizard King.
            options = [{"word": word["base"], "reading": word["reading"], "kanji": [], "surface": word["text"], "grammar": False,
                        "senses": [{"pos": [], "gloss": [word["here"]], "here": True}], "known": word["base"] in self.known, "casual": None,
                        "deck": self.deck.status([word["base"]])}]
        base = word["text"].rstrip("ー")
        return {"text": word["text"], "kind": word["kind"], "options": options, "note": self.notes.get(base, ""),
                "here": word.get("here", "")}

    def _lead_with_here(self, options, word, choice):
        here = word.get("here", "")
        if not here or options[0]["grammar"] or "misread" in here:
            return
        plain = lambda text: re.sub(r"\(.*?\)|^(to|a|an|the) ", "", text.strip().lower()).strip()
        meant = {plain(piece) for piece in re.split(r"[;,]", here)} - {""}
        fits = lambda option: next((sense for sense in option["senses"] if meant & {plain(gloss) for gloss in sense["gloss"]}), None)
        if not choice:  # 里 as a village is さと, not the old distance り
            best = next((option for option in options if option["reading"] == word.get("reading")), None) or next((option for option in options if fits(option)), options[0])
            options.insert(0, options.pop(options.index(best)))
        option, same = options[0], fits(options[0])
        senses = option["senses"]
        if same:
            senses.insert(0, senses.pop(senses.index(same)))
        elif word["text"] in (option["word"], option["reading"]):  # a conjugated one means something only in this line: "isn't there"
            senses.insert(0, {"pos": [], "gloss": [here], "here": True})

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
        self.set_known_words([word], known)
        return True

    def set_known_words(self, words, known):
        """Returns the words this changed, which are the ones an undo should change back."""
        with self.lock:
            changed = [word for word in words if (word in self.known) != known]
            if changed:
                (self.known.update if known else self.known.difference_update)(changed)
                write_json(KNOWN_FILE, sorted(self.known))
            return changed

    def easy_words(self):
        """Common words with no card that aren't marked as known, most common first, for ticking many at once."""
        if not self.deck.connected and not self.deck.index:
            return {"error": "Can't reach Anki. Please open it and try again."}
        rows = self.dictionary.rows(
            "SELECT form FROM frequency WHERE zipf >= ? AND zipf < ? ORDER BY zipf DESC", (EASY, VERY_COMMON))
        found = {}
        for form, in rows:
            if form in NOT_ALONE:
                continue
            for entry in self.dictionary.exact(form)[:1]:
                # The list has verbs cut short, such as 変え.
                verb = episode.verb_of(self.dictionary, entry, form) if re.search("[ぁ-ん]$", form) else None
                if set((verb or entry)["senses"][0]["pos"]) & {"suf", "pref", "ctr"}:
                    continue
                option = self._option(self._usual_entry(verb or {**entry, "matched": form}), form)
                if not re.search(KANJI, form) and re.search(KANJI, option["word"]):
                    continue  # a guess at which kanji: みえ isn't 見栄
                if episode.NUMERAL.fullmatch(option["word"]):
                    continue  # an episode's count leaves numbers out too
                if not self._why_not_new(option):
                    found.setdefault(option["word"], option)
        return {"words": list(found.values())}

    def _usual_entry(self, entry):
        """The entry people mean by this spelling on its own. The dictionary puts words spelled the same in the order of
        their numbers, so 前 came up as the prefix ぜん. A word that stands alone comes first, then one mainly spelled this
        way (本 is ほん, not another spelling of 元)."""
        form = entry["matched"]
        same = self.dictionary.exact(form)
        if not re.search(KANJI, form) or entry["id"] not in [e["id"] for e in same]:
            return entry
        usual = USUAL_READINGS.get(form)
        best = min(same, key=lambda e: (
            e["kana"][0] != usual, e["common"] != entry["common"],
            set(e["senses"][0]["pos"]) <= {"n-pref", "n-suf", "suf", "pref", "ctr"}, e["kanji"][:1] != [form], e["id"] != entry["id"]))
        return {**entry, **best}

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
            self.chats.pop(sentence, None)  # the newest goes last, for Settings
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
            self.chats.pop(sentence, None)  # the newest goes last, for Settings
            self.chats[sentence] = updated
            write_json(CHATS_FILE, self.chats)
        return {"answer": answer}

    def _fix_line(self, data):
        """The phone's "Ask Claude" when fixing misread letters: Claude compares the text with the picture it was read from."""
        text = str(data.get("text") or "").strip()[:500]
        if not text:
            return {"error": "There's no text to fix."}
        fixes = [(str(w)[:8], str(r)[:8]) for w, r in (data.get("fixes") or [])[:30] if isinstance(w, str) and isinstance(r, str)]
        folder = tempfile.mkdtemp(prefix="fix-")
        picture = None
        try:
            if data.get("picture"):
                try:
                    image = Image.open(io.BytesIO(base64.b64decode(str(data["picture"]).split(",")[-1]))).convert("RGB")
                    image.thumbnail((1200, 1200))
                    picture = os.path.join(folder, "bubble.png")
                    image.save(picture)
                except Exception:
                    picture = None
            try:
                fixed, changes = ai.fix_line(text, picture, str(data.get("book") or "")[:120], fixes, self._quick_model())
            except ai.AiError as problem:
                return {"error": str(problem)}
            return {"text": fixed, "changes": changes}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _ask_about_bubble(self, data):
        """The phone's Ask, about a bubble from a book page: Claude answers, keeping the conversation per bubble.
        An empty question just gives the conversation so far; again=True asks the last question once more, with the
        stronger model."""
        sentence = str(data.get("sentence") or "").strip()[:500]
        question = str(data.get("question") or "").strip()[:1000]
        if not sentence:
            return {"error": "There's no bubble text to ask about."}
        key = f"book:{sentence}"
        with self.lock:
            history = list(self.chats.get(key, []))
        shown = lambda h: [{"kind": "you" if who == "Learner" else "claude", "text": text} for who, text in h]
        again = bool(data.get("again"))
        if again:
            if len(history) < 2:
                return {"error": "There's no question to ask again."}
            question, history = history[-2][1], history[:-2]
        elif not question:
            return {"chat": shown(history)}
        rows = self._rows_for_text(sentence)
        guesses = []
        for row in rows:
            if row.get("kind") == "word" and row.get("options"):
                option = row["options"][0]
                glosses = "; ".join(g for sense in option["senses"][:4] for g in sense["gloss"][:2])
                guesses.append(f"{row['text']}: {option['word']} ({option['reading']}) {glosses}")
        context = (f"Manga: {str(data.get('book') or 'not named')[:120]}\nBubble: {sentence}\n"
                   f"The app's word guesses:\n" + "\n".join(guesses))
        try:
            answer, history = ai.chat(context, history, question, self._strong_model() if again else self._quick_model(),
                                      rules=ai.MANGA_CHAT_RULES)
        except ai.AiError as problem:
            return {"error": str(problem)}
        with self.lock:
            self.chats.pop(key, None)  # the newest goes last, for Settings
            self.chats[key] = history
            write_json(CHATS_FILE, self.chats)
        return {"answer": answer, "chat": shown(history)}

    def get_chats(self):
        """Saved conversations, in the form the screen shows them."""
        with self.lock:
            return {sentence: [{"kind": "you" if speaker == "Learner" else "claude", "text": text}
                               for speaker, text in history]
                    for sentence, history in self.chats.items()}

    # ----- Breakdown: a better translation, and how the line is built -----

    def _break_down(self, sentence, context):
        """Asks Claude once per line, however many places want it at the same time. Returns a Future."""
        def ask():
            try:
                answer = ai.break_down(sentence, context)
                with self.lock:
                    self.breakdowns[sentence] = answer
                    write_json(BREAKDOWNS_FILE, self.breakdowns)
            finally:
                with self.lock:
                    self.breaking.pop(sentence, None)
        with self.lock:
            if sentence not in self.breaking:
                self.breaking[sentence] = self._breakers.submit(ask)
            return self.breaking[sentence]

    def _break_context(self, item):
        """What helps Claude translate a line: where it's from, who says it, and the lines saved just before it."""
        title = item.get("show") or item.get("game") or ""
        about = [f"From: {title}"] if title else []
        if item.get("speaker"):
            about.append(f"Speaker: {item['speaker']}")
        if item.get("english"):
            about.append(f"The show's own English subtitle: {item['english']}")
        same = [old for old in self.history if old.get("time", 0) < item.get("time", 0) and title
                and (old.get("show") or old.get("game")) == title and old.get("sentence") != item.get("sentence")]
        if same:
            about.append("Lines read just before it, which may lead up to it: " + " / ".join(old["sentence"][:120] for old in same[:3][::-1]))
        return "\n".join(about)

    def _break_new_line(self, item):
        """A line has just been saved: get its breakdown ready before it's opened."""
        sentence = item["sentence"]
        if not self.break_new_lines or not self.settings.get("autoMeanings", True):
            return

        def start():
            if not re.search(r"[ぁ-んァ-ヶ一-龯]", sentence) or sentence in self.breakdowns or not self.ai_status()["available"]:
                return
            with self.lock:
                context = self._break_context(item)
            self._break_down(sentence, context)
        threading.Thread(target=start, daemon=True).start()

    def _break_saved_lines(self):
        """Manga and anime lines without a breakdown get one, newest first: those saved before there were any, and any
        that couldn't be reached when they were saved."""
        with self.lock:
            missing = [dict(item) for item in self.history if item.get("source") in ("manga", "anime")]
        tried = set()
        for item in missing:
            sentence = item["sentence"]
            if sentence in self.breakdowns or sentence in tried or not re.search(r"[ぁ-んァ-ヶ一-龯]", sentence):
                continue
            if not self.settings.get("autoMeanings", True) or not self.ai_status()["available"]:
                return
            if len(tried) % 10 == 0:  # leaves plenty of the plan for everything else
                usage = ai.usage_status()
                if any(part and part["percent"] >= most for part, most in ((usage["session"], 65), (usage["week"], 85))):
                    return
            tried.add(sentence)
            with self.lock:
                context = self._break_context(item)
            try:
                self._break_down(sentence, context).result()
            except ai.AiError:
                return  # offline, or the limit is reached: the rest wait for next time

    def breakdown(self, box=None, ask=False):
        """The breakdown of the box on screen. Without ask, only one that's saved or already on its way."""
        with self.lock:
            opened = self.current
            sentence, _ = self._box_part(box)
            was_ready = sentence in self.breakdowns
            working = self.breaking.get(sentence)
            item = next((dict(h) for h in self.history if opened and h["file"] == opened.get("file")), {})
        if not sentence:
            return {"none": True}
        if not was_ready:
            if working is None:
                if not ask:
                    return {"none": True}
                account = self.ai_status()
                if not account["available"]:
                    return {"error": account["problem"]}
                with self.lock:
                    working = self._break_down(sentence, self._break_context(item))
            try:
                working.result()
            except ai.AiError as problem:
                return {"error": str(problem)} if ask else {"none": True}
        with self.lock:
            if self.current is not opened or self._box_part(box)[0] != sentence:
                return {"none": True}  # another line was opened meanwhile
            result = dict(self.breakdowns[sentence])
            if not was_ready:
                cut = self._analyse(self.current["lines"], [])  # the words are cut better now
                result["words"], result["segments"] = cut["words"], cut["segments"]
            return result

    def _better_cut(self, words, breaks=()):
        """Swaps in Claude's cutting for each box that has a breakdown."""
        whole = "".join(word["text"] for word in words)
        edges = [0, *breaks, len(whole)]
        better, position = [], 0
        for start, end in zip(edges, edges[1:]):
            own = []
            while words and position < end:
                own.append(words[0])
                position += len(words[0]["text"])
                words = words[1:]
            known = self.breakdowns.get(whole[start:end])
            fits = "".join(word["text"] for word in own) == whole[start:end]
            cut = self._words_of(whole[start:end], known) if known and fits else None
            better += self._keep_corrections(cut, own) if cut else own
        return better + list(words)

    def _keep_corrections(self, cut, own):
        """A name or word the player set by hand stays whole where Claude cut it into smaller ones."""
        starts, position = {}, 0
        for word in own:
            if len(word["text"]) > 1 and (word["text"] in self.dictionary.names or word["text"] in self.choices):
                starts[position] = word
            position += len(word["text"])
        kept, position, index = [], 0, 0
        while index < len(cut):
            mine, last, covered = starts.get(position), index, 0
            while mine and last < len(cut) and covered < len(mine["text"]):
                covered += len(cut[last]["text"])
                last += 1
            if mine and covered == len(mine["text"]) and last > index + 1:
                kept.append(mine)
                index = last
            else:
                kept.append(cut[index])
                index += 1
            position += len(kept[-1]["text"])
        return kept

    def _words_of(self, sentence, known):
        """The breakdown's words as the splitter would give them, or None if they don't cover the line."""
        cut = [word for part in known["parts"] for word in part["words"]]
        if not known["parts"] or not all(part["words"] for part in known["parts"]):
            return None
        found, position = [], 0
        while position < len(sentence):
            if cut and sentence.startswith(cut[0]["text"], position):
                word = cut.pop(0)
                text, base = word["text"], word["base"]
                name = word["kind"] == "name" or text in self.dictionary.names
                entries = self.dictionary.lookup(text)
                meant = [entry for entry in entries if base in entry["kanji"] or base in entry["kana"]]
                if not meant:
                    meant = [{**entry, "matched": base} for entry in self.dictionary.exact(base)]
                entries = [] if name else meant + [entry for entry in entries if entry["id"] not in {m["id"] for m in meant}]
                if word["kind"] == "grammar":
                    entries = [{**entry, "grammar": True} for entry in entries]
                found.append({"text": text, "kind": "name" if name else "word" if entries else "unknown", "entries": entries,
                              "here": word["meaning"], "base": base, "reading": word.get("reading") or (base if re.fullmatch("[ぁ-ゖァ-ヺー]+", base) else "")})
                position += len(text)
            elif sentence[position] in PUNCTUATION or sentence[position] in ai.SKIPPABLE:
                found.append({"text": sentence[position], "kind": "punctuation", "entries": []})
                position += 1
            else:
                return None
        return None if cut else found

    def _best_english(self, sentence):
        """The breakdown's translation, waiting a little if it's nearly there."""
        working = self.breaking.get(sentence)
        if working:
            try:
                working.result(timeout=BREAKDOWN_WAIT)
            except Exception:
                pass
        return self.breakdowns.get(sentence, {}).get("english")

    def _card_english(self, translation, sentence, option):
        """The card's translation, with a line under it on what the word is doing in this sentence."""
        surface = option.get("surface")
        note = next((word["note"] for part in self.breakdowns.get(sentence, {}).get("parts", []) for word in part["words"]
                     if surface and word["text"] == surface and word["note"]), None)
        if not note:
            return translation or ""
        return (f'{html.escape(translation or "", quote=False)}<div style="margin-top:.6em;font-size:.85em;opacity:.75">'
                f'{html.escape(surface, quote=False)}: {html.escape(note, quote=False)}</div>')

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
                row = self._row(word, lead=False)
                candidates = [(option, sense) for option in row["options"][:6] for sense in option["senses"][:6]]
                if len(candidates) >= 2:
                    asked.append((rows_by_word[id(word)], word["text"], candidates))
            if not asked:
                return {"picks": []}
            key = "/".join(word["text"] for word in words) if sentence in self.breakdowns else sentence
            cached = self.meanings.get(key)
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
                self.meanings[key] = cached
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
            # A manga's ホント is recorded as ほんと.
            hiragana = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in option["reading"])
            for reading in dict.fromkeys([option["reading"], hiragana]):
                for spelling in dict.fromkeys([option["word"], *option.get("kanji", []), reading]):
                    audio = anki.fetch_audio(spelling, reading)
                    if audio:
                        self.audio_cache[key] = audio
                        return audio
            return None  # not kept: the internet may only have been away for a moment
        return self.audio_cache[key]

    def _sounds_ahead(self, opened):
        """Gets the sounds of an opened line's new words, so Add doesn't wait for them."""
        with self.lock:
            if "error" in opened or not self._card_audio(True)[1]:
                return opened
            new = [row["options"][0] for row in opened["words"] if row["kind"] == "word" and row["options"]]
            new = [option for option in new if not (option["deck"] or option["known"] or option["grammar"])][:12]

        def get():
            for option in new:
                try:
                    self._audio_for(option)
                except OSError:
                    return
        threading.Thread(target=get, daemon=True).start()
        return opened

    def _spoken(self, reading):
        """The word read out by Windows' own Japanese voice, for words nobody recorded. None if it isn't installed."""
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'ja-JP' } | Select-Object -First 1; "
                  "if (-not $v) { exit 1 }; $s.SelectVoice($v.VoiceInfo.Name); $s.SetOutputToWaveFile($env:WORD_WAV); $s.Speak($env:WORD_SAID); $s.Dispose()")
        folder = Path(tempfile.mkdtemp(prefix="word-"))
        try:
            done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20, capture_output=True,
                                  creationflags=subprocess.CREATE_NO_WINDOW,
                                  env={**os.environ, "WORD_WAV": str(folder / "word.wav"), "WORD_SAID": reading})
            if done.returncode or not (folder / "word.wav").exists():
                return None
            done = subtitles.run(["ffmpeg", "-y", "-v", "error", "-i", str(folder / "word.wav"), "-ac", "1", "-c:a", "libmp3lame",
                                  "-b:a", "96k", str(folder / "word.mp3")], timeout=20)
            return (folder / "word.mp3").read_bytes() if done.returncode == 0 else None
        except (OSError, subprocess.SubprocessError) as problem:
            error_log.note("Reading a word out", problem)
            return None
        finally:
            shutil.rmtree(folder, ignore_errors=True)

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
        translation = english or self._best_english(sentence) or self.translation(box_words)
        note = anki.build_note(deck, option["word"], option["reading"], option["senses"], sentence,
                               option["surface"], picture, audio, self._card_english(translation, sentence, option), line_audio, tag)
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
            self.deck.added(deck, option["word"], note_id)
            self._stats = None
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
        self.break_new_lines = True
        threading.Thread(target=self._break_saved_lines, daemon=True).start()
        self._bridge_working = self._bridge.start()
        if not self._bridge_working:
            threading.Thread(target=self._retry_bridge, daemon=True).start()
        threading.Thread(target=self._watch_episodes, daemon=True).start()
        threading.Thread(target=self._watch_queue, daemon=True).start()
        threading.Thread(target=self._clear_old_clips, daemon=True).start()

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
        elif playing and playing.get("playbackType") == "kotatsu" and playing.get("hasJapanese"):
            # Kotatsu is showing lines of its own for this episode: a saved line uses those.
            found = {**(found or {}), "japaneseFrom": "Kotatsu",
                     "englishFrom": (found or {}).get("englishFrom") or ("Kotatsu" if playing.get("hasEnglish") else None)}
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
            error_log.note("Save manga line", problem)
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
            self._break_new_line(item)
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
            error_log.note("Save anime line", problem)
            result = {"error": f"Couldn't save the line: {problem}"}
        self._bridge.tell(result.get("error") or f"Saved: {result['sentence']}")
        if self._window:
            self._window.evaluate_js(f"window.lineSaved && window.lineSaved({json.dumps(result)})")
        return result

    def _save_anime_line(self, playing=None):
        """Saves the line playing now, or the one in `playing` (saved in Seanime while this app was closed)."""
        playing = playing or self._bridge.now_playing()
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
        item["keptLines"] = self._keep_lines(path, found)
        with self.lock:
            self.history.insert(0, item)
            write_json(HISTORY_FILE, self.history)
            self._break_new_line(item)
        if str(path).startswith("http"):
            # The stream is gone once Kotatsu's player closes: keep a little of it either side for Previous / Next line.
            threading.Thread(target=self._keep_clip, args=(item, path, cue["start"] + offset, cue["end"] + offset), daemon=True).start()
        return {"sentence": item["sentence"], "audio": item["audio"] is not None, "english": bool(item["english"])}

    def _keep_clip(self, item, source, start, end):
        """Copies CLIP_AROUND seconds either side of a saved line into CLIPS, and notes it on the line."""
        begin = max(start - CLIP_AROUND, 0)
        length = min(end + CLIP_AROUND - begin, 120)
        name = f"{item['file'].rsplit('.', 1)[0]}.mkv"
        try:
            CLIPS.mkdir(parents=True, exist_ok=True)
            done = subtitles.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{begin:.3f}", "-i", str(source), "-t", f"{length:.3f}",
                                  "-map", "0:v:0", "-map", f"0:a:{seanime.japanese_audio(source)}?", "-vf", "scale='min(1280,iw)':-2",
                                  "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
                                  "-sn", "-dn", str(CLIPS / name)], timeout=300)
        except Exception:
            return
        if done.returncode != 0 or not (CLIPS / name).exists():
            (CLIPS / name).unlink(missing_ok=True)
            return
        with self.lock:
            if item in self.history:
                item.update({"clip": name, "clipFrom": begin, "clipLength": length})
                write_json(HISTORY_FILE, self.history)
            else:
                (CLIPS / name).unlink(missing_ok=True)  # deleted meanwhile

    def _clear_old_clips(self):
        try:
            old = [f for f in CLIPS.glob("*.mkv") if time.time() - f.stat().st_mtime > CLIP_DAYS * 86400] if CLIPS.is_dir() else []
        except OSError:
            return
        if not old:
            return
        gone = {f.name for f in old}
        for f in old:
            f.unlink(missing_ok=True)
        with self.lock:
            for item in self.history:
                if item.get("clip") in gone:
                    for key in ("clip", "clipFrom", "clipLength"):
                        item.pop(key, None)
            write_json(HISTORY_FILE, self.history)

    def _keep_lines(self, video, found):
        """Keeps the episode's lines as they were for this save, so Previous line and Next line still have them later
        (Kotatsu's lines are gone once its player closes). Returns the file's name, or None."""
        if not found.get("japanese"):
            return None
        name = hashlib.sha1(str(video).encode("utf-8")).hexdigest()[:16] + ".json"
        try:
            KEPT_LINES.mkdir(parents=True, exist_ok=True)
            write_json(KEPT_LINES / name, {"japanese": found["japanese"], "english": found.get("english") or []})
        except OSError:
            return None
        return name

    def _lines_of(self, item):
        """The episode's lines for a saved line: the ones kept with it, else Kotatsu's if it's playing this episode now,
        else whatever can be found for the file."""
        path = item.get("video")
        if item.get("keptLines"):
            try:
                kept = json.loads((KEPT_LINES / item["keptLines"]).read_text(encoding="utf-8"))
                if kept.get("japanese"):
                    return {"japanese": kept["japanese"], "english": kept.get("english") or []}
            except (OSError, ValueError):
                pass
        playing = self._bridge.now_playing()
        if playing and playing.get("subsUrl") and path in (playing.get("path"), playing.get("streamUrl")):
            found = self._stream_subtitles(playing["subsUrl"])
            if found["japanese"]:
                return found
        if str(path).startswith("http"):
            return {"japanese": [], "english": []}
        return self._subtitles_for({"path": path, "mediaId": item.get("mediaId"), "episode": item.get("episode")})

    # ----- Lines saved in Kotatsu or Seanime, and Discord messages, while this app was closed -----

    def _watch_queue(self):
        while True:
            try:
                waiting = sorted(QUEUE.glob("*.json")) if QUEUE.is_dir() else []
            except OSError:
                waiting = []
            for file in waiting:
                self._add_queued(file)
            time.sleep(3)

    def _add_queued(self, file):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # unreadable right now; looked at again next time
        try:
            if data.get("kind") == "manga":
                result = self._save_manga_line(data)
                shown = "mangaSaved"
            elif data.get("kind") == "discord":
                result = self._save_discord_line(data)
                shown = "discordSaved"
            elif data.get("kind") == "seanime":
                result = self._save_anime_line(data)
                shown = "lineSaved"
            else:
                result = self._add_queued_line(data)
                shown = "lineSaved"
        except Exception as problem:  # one bad save mustn't hold up the rest
            error_log.note("Add waiting line", problem)
            where = {"discord": "Discord", "seanime": "Seanime"}.get(data.get("kind"), "Kotatsu")
            result, shown = {"error": f"Couldn't add a line saved in {where}: {problem}"}, "discordSaved" if where == "Discord" else "lineSaved"
        clip = QUEUE / str(data.get("clip") or "-")
        if isinstance(result, dict) and result.get("clip") and clip.is_file():
            # Kept for Previous / Next line (the episode may be streaming, or binned after watching).
            try:
                CLIPS.mkdir(parents=True, exist_ok=True)
                shutil.move(str(clip), str(CLIPS / result["clip"]))
            except OSError:
                pass
        for leftover in (file, clip):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
        # The window may still be opening; wait for it so the line shows up.
        for _ in range(100):
            if self._window:
                break
            time.sleep(0.1)
        if self._window:
            try:
                self._window.evaluate_js(f"window.{shown} && window.{shown}({json.dumps(result)})")
            except Exception:
                pass

    def _add_queued_line(self, data):
        """A line saved in Kotatsu while this app was closed: Kotatsu kept a short clip of it and the lines around it."""
        clip = QUEUE / str(data.get("clip") or "-")
        cue = data.get("cue") or {}
        if not clip.is_file() or not cue.get("text"):
            return {"error": "A line saved in Kotatsu didn't come through."}
        start = float(data.get("start") or 0)
        video = data.get("video")
        with self.lock:
            for item in self.history[:50]:
                if item.get("source") == "anime" and item.get("show") == data.get("title") \
                        and item.get("episode") == data.get("episode") and abs(item.get("start", -1) - start) < 0.01:
                    return {"error": f"Already saved: {cue['text'].replace(chr(10), '')}"}
        cue = {"start": float(cue["start"]), "end": float(cue["end"]), "text": str(cue["text"])}
        around = []
        if data.get("previousEnd") is not None:
            around.append({"start": float(data["previousEnd"]) - 1, "end": float(data["previousEnd"]), "text": ""})
        around.append(cue)
        if data.get("nextStart") is not None:
            around.append({"start": float(data["nextStart"]), "end": float(data["nextStart"]) + 1, "text": ""})
        english = [{"start": cue["start"], "end": cue["end"], "text": str(data["english"])}] if data.get("english") else []
        episode = {"show": data.get("title"), "episode": data.get("episode"), "mediaId": data.get("mediaId")}
        self._library.link_title(data.get("title"), data.get("mediaId"))
        item = self._cut_line(str(clip), {"japanese": around, "english": english}, cue, 0.0, episode)
        if "error" in item:
            return item
        # The line remembers the episode itself; the clip is kept beside it for Previous / Next line.
        clip_from = float(data.get("clipFrom") or 0)
        kept_clip = f"{item['file'].rsplit('.', 1)[0]}.mkv"
        item.update({"video": video, "start": start, "offset": 0.0, "clip": kept_clip, "clipFrom": clip_from,
                     "clipLength": float(data.get("clipLength") or 0) or None,
                     "time": float(data.get("savedAt") or time.time() * 1000) / 1000,
                     "keptLines": self._keep_lines(video, {"japanese": data.get("japanese") or [], "english": data.get("englishLines") or []})})
        with self.lock:
            at = next((n for n, old in enumerate(self.history) if old.get("time", 0) <= item["time"]), len(self.history))
            self.history.insert(at, item)
            write_json(HISTORY_FILE, self.history)
            self._break_new_line(item)
        return {"sentence": item["sentence"], "audio": item["audio"] is not None, "english": bool(item["english"]), "clip": kept_clip}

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
        source, shift = path, 0.0  # where the new line is cut from, and how far its times move to fit that
        if str(path or "").startswith("http"):
            # Saved while streaming in Kotatsu: cut from the stream while Kotatsu still has it open, else from the clip.
            playing = self._bridge.now_playing()
            reachable = bool(playing and playing.get("streamUrl") == path)
        else:
            reachable = bool(path and Path(path).exists())
        if not reachable:
            clip = CLIPS / item["clip"] if item.get("clip") else None
            if not clip or not clip.exists():
                return {"error": "This episode was streaming and isn't open in Kotatsu any more, so its other lines can't be cut."
                        if str(path or "").startswith("http") else "The episode file has moved or been deleted, so its other lines can't be cut."}
            source, shift = str(clip), -float(item.get("clipFrom") or 0)
        found = self._lines_of(item)
        lines = found["japanese"]
        if not lines:
            return {"error": "No Japanese subtitles found for this episode any more."}
        # Lines saved before the timing was kept with them use today's setting.
        offset = item.get("offset", float(self.settings.get("subtitleOffset", 0)))
        at = min(range(len(lines)), key=lambda n: abs(lines[n]["start"] + offset - item.get("start", 0)))
        if not 0 <= at + step < len(lines):
            return {"error": "That's the first line of the episode." if step < 0 else "That's the last line of the episode."}
        episode = {"show": item.get("show"), "episode": item.get("episode"), "mediaId": item.get("mediaId")}
        wanted = lines[at + step]
        if shift and not (0 <= wanted["start"] + offset + shift and wanted["end"] + offset + shift <= (item.get("clipLength") or 1e9)):
            return {"error": f"The episode has closed, so only lines within {CLIP_AROUND} seconds of this one can be cut."}
        new = self._cut_line(source, found, wanted, offset + shift, episode)
        if "error" in new:
            return new
        if shift:  # cut from the clip: the line still belongs to the episode itself
            new.update({"video": path, "start": new["start"] - shift, "offset": offset})
        for key in ("clip", "clipFrom", "clipLength"):
            if key in item:
                new[key] = item[key]
        new["keptLines"] = item.get("keptLines") or self._keep_lines(path, found)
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
            error_log.note("Save Discord line", problem)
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
        item = {"file": name, "sentence": text.replace("\n", ""), "plain": text, "speaker": None, "time": float(data.get("savedAt") or time.time()),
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
                           "chapter": self.current.get("chapter"), "page": self.current.get("page"), "bookPage": self.current.get("bookPage")})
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
                "console": ntr.CONSOLE_IP, "consoleKind": self.settings.get("consoleKind", "2ds"),
                "ankiFound": bool(anki.find_anki()), "ankiStartup": anki.starts_with_windows()}

    def settings_pictures(self):
        """For Settings: the newest saved picture from anime, games and manga, and the latest question to Claude."""
        found = {}
        for source in ("anime", "game", "manga"):
            with self.lock:
                item = next((h for h in self.history if h.get("source", "game") == source and (CAPTURES / h["file"]).exists()), None)
            found[source] = item and (source == "manga" and self._whole_page(item) or {"picture": self._small_picture(item["file"])})
            sound = CAPTURES / item["audio"] if source == "anime" and item and item.get("audio") else None
            if sound and sound.exists():
                found[source].update({"audio": "data:audio/mpeg;base64," + base64.b64encode(sound.read_bytes()).decode("ascii"),
                                      "lead": [seanime.LEAD_IN, seanime.LEAD_OUT]})
        with self.lock:
            line, history = next(reversed(self.chats.items()), ("", []))
            line = line.removeprefix("book:")  # asked on the phone, about a bubble
            about = [h for h in self.history if line and line in h["sentence"] and (CAPTURES / h["file"]).exists()]
            newest = next((h for h in self.history if (CAPTURES / h["file"]).exists()), None)
        asked = next((n for n in range(len(history) - 2, -1, -1) if history[n][0] == "Learner"), None)
        about.sort(key=lambda h: h["sentence"] != line)  # the line itself before a longer one it's part of
        behind = (about[:1] if asked is not None else []) + ([newest] if newest else [])
        picture = next(filter(None, (self._small_picture(h["file"]) for h in behind)), None)
        found["claude"] = {"picture": picture} if picture else None
        if asked is not None:
            found["claude"] = {"picture": picture, "line": line, "question": history[asked][1], "answer": history[asked + 1][1]}
        return found

    def _whole_page(self, item):
        """The book page a manga line was read from and where its bubble is, if both are still there."""
        with self.books.lock:
            page = self.books.pages.get(item.get("bookPage")) or {}
            bubble = next((b for b in books.live_bubbles(page) if b["id"] == item.get("lineId")), None)
        if page.get("deleted") or not bubble:
            return None
        picture = self._small_picture(self.books.photo_path(page["id"]))
        return picture and {"picture": picture, "box": bubble["box"][:4]}

    def _small_picture(self, name):
        """A small copy of a saved picture. Pictures of a console's own screen are small already. The last few are remembered."""
        path = CAPTURES / name  # a book page's photo comes with its whole path
        try:
            name = (name, path.stat().st_mtime_ns)  # a page that was turned is a new picture
        except OSError:
            return None
        if name not in self._small:
            try:
                data = path.read_bytes()
                image = Image.open(io.BytesIO(data))
                if max(image.size) > 640:
                    image.thumbnail((SMALL_PICTURE, SMALL_PICTURE))
                    buffer = io.BytesIO()
                    image.convert("RGB").save(buffer, "JPEG", quality=85)
                    data = buffer.getvalue()
            except Exception:  # Pillow raises many kinds for a damaged picture
                return None
            self._small = {**dict(list(self._small.items())[-5:]), name: self._picture_url(data)}
        return self._small[name]

    def settings_card(self, note=None):
        """The card beside the settings. With a note, the same card again, after its fields were changed."""
        return self._random_card(note)

    def phone_app(self):
        """Settings > Manga Scanner: a QR code the phone scans to download the app from this PC over Wi-Fi."""
        address = thor.wifi_address()
        if not address:
            return {"error": "This PC isn't on a home Wi-Fi network right now."}
        if not os.path.exists(thor.PHONE_APK):
            return {"error": "The phone app hasn't been built yet."}
        if not self.thor.open():
            return {"error": "Something else on this PC is using the phone app's port. Restart the PC and try again."}
        import segno
        link = f"http://{address}:{thor.DOOR_PORT}/phone/app.apk"
        qr = segno.make(link, error="m").svg_inline(scale=5, border=2, dark="#0C0C0E", light="#FFFFFF")
        return {"link": link, "qr": qr}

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

    def _why_not_new(self, option):
        """Why a word isn't one to learn: "grammar" or "name" (not worth counting), "card", "known" or "common"
        (you know it), or None if it's new."""
        word, surface = option["word"], option["surface"]
        if option["grammar"]:
            return "grammar"
        if word in self.dictionary.names:
            return "name"
        if len(word) < 2 and not re.search(KANJI, word):
            return "grammar"  # one kana on its own is nearly always grammar
        if len(surface) <= 2 and not re.search(KANJI, surface) and re.search(KANJI, word):
            return "grammar"  # a guess at kanji for one or two kana, often from a misread letter
        if is_grammar_word(word, option) or (len(word) <= 2 and not re.search(KANJI, word)):
            return "grammar"  # particles, set phrases and short kana like か, かな, では and んだ
        if option["deck"]:
            return "card"
        if option["known"]:
            return "known"
        if self.dictionary._frequency(word) >= VERY_COMMON:
            return "common"  # words like この and する that you already know
        return None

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
                if self._why_not_new(option):
                    continue
                counts[word] = counts.get(word, 0) + 1
                seen.setdefault(word, {"file": item["file"], "option": option, "word": word, "reading": option["reading"] if option["reading"] != word else "",
                                       "meaning": "; ".join(option["senses"][0]["gloss"][:2]) if option["senses"] else ""})
        ranked = sorted(counts, key=lambda w: -counts[w])[:limit]
        return [{**seen[w], "count": counts[w]} for w in ranked]

    def today(self):
        """What's beside the saved lines: how Anki is doing, and the words worth learning next."""
        with self.lock:
            items = list(self.history)
        return {"stats": self.deck_stats(), "learnNext": self._learn_next(items)}

    # ----- The goal, set in Kotatsu -----

    def goal(self):
        """The manga whose words you're learning, as Kotatsu last sent it, and whether Kotatsu is open to add to it."""
        when, goal = self._goal
        return {"heard": when > 0, "open": time.time() - when < GOAL_STALE, "goal": {k: v for k, v in goal.items() if k != "add"} if goal else None}

    def _keep_goal(self, goal):
        """Kotatsu sends it every 20 seconds. Only its own address on this PC is ever asked to add the words."""
        if goal is not None and (not isinstance(goal, dict) or not re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/api/goal/add", str(goal.get("add")))
                                 or not isinstance(goal.get("next"), list) or not isinstance(goal.get("added"), list)):
            return {"error": "That isn't a goal."}
        if goal and not str(goal.get("cover") or "").startswith("https://"):
            goal["cover"] = None
        self._goal = (time.time(), goal)
        return {"ok": True}

    def goal_press(self, what, word="", known=True):
        """Adds today's words of the goal to Anki, takes them back, or marks one as known (know), so the next new word takes
        its place. Kotatsu does it, the same as with its own button."""
        goal = self._goal[1]
        if what not in ("add", "undo", "know") or not goal:
            return {"error": "There's no goal set in Kotatsu."}
        import urllib.request
        address = goal["add"][:-3] + what
        try:
            request = urllib.request.Request(address, data=json.dumps({"word": word, "known": known} if what == "know" else {}).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=300) as response:
                answer = json.loads(response.read())
        except (OSError, ValueError):
            return {"error": "Kotatsu didn't answer. Open it and try again."}
        if answer.get("goal"):
            self._goal = (time.time(), {**goal, **answer["goal"]})
        return {"error": answer["error"]} if answer.get("error") else {"ok": True, "changed": bool(answer.get("changed"))}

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

    def _random_card(self, note_id=None):
        """A different card with a picture or GIF each time the Anki tab opens, or the one asked for."""
        try:
            ids = [note_id] if note_id else anki.ask("findNotes", query=f'note:"{anki.NOTE_TYPE}" "{anki.FIELDS["image"]}:*<img*"')
            note = anki.ask("notesInfo", notes=[random.choice(ids)])[0] if ids else None
        except (OSError, RuntimeError):
            return None
        if not note:
            return None
        word = self._note_word(note)
        name = re.search(r'src="([^"]+)"', note["fields"].get(anki.FIELDS["image"], {}).get("value", ""))
        sound = re.search(r"\[sound:([^\]]+)\]", note["fields"].get(anki.FIELDS["audio"], {}).get("value", ""))
        try:  # a file that's missing comes back as false
            data = base64.b64decode(anki.ask("retrieveMediaFile", filename=name[1]) or "") if name else None
            audio = anki.ask("retrieveMediaFile", filename=sound[1]) if sound else None
        except (OSError, RuntimeError, ValueError):
            data = audio = None
        translation = html.unescape(re.sub(r"<[^>]+>", "", note["fields"].get(anki.FIELDS["translation"], {}).get("value", "")))
        sentence = note["fields"].get(anki.FIELDS["sentence"], {}).get("value", "")
        source = next((t[7:].replace("_", " ") for t in note["tags"] if t.startswith("anime::")), None) or \
            ("Koto Battle" if anki.GAME_TAG in note["tags"] else next((t[6:].replace("_", " ") for t in note["tags"] if t.startswith("game::")), ""))
        return {**word, "picture": self._picture_url(data), "sentence": sentence, "source": source, "translation": translation,
                "audio": f"data:audio/mpeg;base64,{audio}" if audio else None}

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
            self.deck.removed(int(note_id))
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
            return {"error": "Type the console's address as NTR shows it."}
        with self.lock:
            self.settings["consoleIp"] = address
            write_json(SETTINGS_FILE, self.settings)
        ntr.CONSOLE_IP = address
        self.last_start = 0  # try the new address straight away
        return {"console": address}

    def _translation_of(self, text):
        better = self._best_english(text)
        if better:
            return better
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
        # Anime lines and lines from the Thor have the line's own sound; both follow the card audio choice.
        if item.get("audio") and choice in ("line", "both") and (CAPTURES / item["audio"]).exists():
            line_audio = (CAPTURES / item["audio"]).read_bytes()
        with_word = not grammar and (not item.get("audio") or choice in ("word", "both"))
        audio = self._audio_for(option) if with_word else None
        sentence = item["sentence"]
        translation = item.get("english") or self._translation_of(sentence) or ""
        note = anki.build_note(deck, option["word"], option["reading"], option["senses"], sentence, option.get("surface", ""),
                               picture, audio, self._card_english(translation, sentence, option), line_audio, self._tags_for(item))
        return self._put_in_anki(note, option["word"], deck)

    def _put_in_anki(self, note, word, deck):
        try:
            note_id = anki.ask("addNote", note=note)
        except OSError:
            return {"error": "Can't reach Anki. Please open it and try again."}
        except RuntimeError as problem:
            return {"error": f"{word} is already in {deck}." if "duplicate" in str(problem) else str(problem)}
        with self.lock:
            self.deck.added(deck, word, note_id)
            self._stats = None
        return {"note": note_id, "word": word, "deck": deck}

    def add_grammar_from_capture(self, file, point):
        senses = [{"gloss": [point["meaning"]]}, {"gloss": [f"In this line: {point['explanation']}"]},
                  {"gloss": [f"Example: {point['example_japanese']} ({point['example_english']})"]}]
        option = {"word": point["pattern"], "reading": point["pattern"], "kanji": [], "surface": point.get("in_line", ""), "senses": senses}
        return self.add_from_capture(file, option, grammar=True)

    def _rows_for_text(self, text):
        """The words of a sentence with their dictionary options and Anki labels, without changing the line on screen."""
        lines = [[letter if letter.strip() else None for letter in line] for line in text.split("\n")]
        _, _, words = analyse(self.dictionary, lines)
        words = self._better_cut(words)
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

    # ----- The words of an episode, for Kotatsu -----

    def words_request(self, path, data, gone=lambda: False):
        """Kotatsu's requests about an episode's words."""
        try:
            if path == "/goal":
                return self._keep_goal(data.get("goal"))
            if path == "/words":
                with self._counting:  # one at a time: together they'd both be slower
                    return self._episode_words(data)
            if path == "/words-check":
                return self._check_words(data)
            if path == "/manga-read":
                return self._read_manga_page(data, gone)
            if path in ("/manga-grammar", "/manga-grammar-check"):
                return self._manga_grammar(path, data)
            if path == "/grammar-card":
                result = self._add_manga_grammar(data)
                if "note" in result:
                    self._episode_cards.add(result["note"])
                return result
            if path == "/word-known":
                word = data.get("word")
                if not isinstance(word, str) or not word.strip() or not isinstance(data.get("known"), bool):
                    return {"error": "No word came through."}
                changed = self.set_known_words([word], data["known"])
                return {"word": word, "known": data["known"], "changed": bool(changed)}
            if path == "/word-card-undo":
                return self._undo_episode_word(data.get("note"))
            if path == "/manga-cards":
                return {"cards": [{"note": note["noteId"], "word": anki.clean_word(note["fields"][anki.WORD_FIELD]["value"])}
                                  for note in self._cards_without_picture(data.get("mediaId"))]}
            if path == "/manga-card-picture":
                return self._picture_for_card(data)
            result = self._add_episode_word(data)
            if "note" in result:
                self._episode_cards.add(result["note"])
            return result
        except Exception as problem:  # a bad request must never take the listener down
            error_log.note(f"Episode words {path}", problem)
            return {"error": f"Couldn't finish that: {problem}", **({"code": "failed"} if path == "/manga-read" else {})}

    def _keep_word_lists(self):
        """Makes the first count quick. Without the lists, counts work the slower way."""
        if self.dictionary._forms is None:
            try:
                self.dictionary._keep_lists()
            except Exception as problem:
                error_log.note("Word lists", problem)

    def _let_reading_go_first(self):
        """A count stops here while the app is reading a line, which holds the lock, so it isn't slowed down."""
        with self.lock:
            pass

    def _manga_grammar(self, path, data):
        """Finding a chapter's grammar, and checking some of it, take Claude minutes. Each ask waits a while and is told it's still
        working; the same ask again gets the answer once it's there."""
        if not self.settings.get("autoMeanings", True) or not self.ai_status()["available"]:
            return {"off": True}
        if path == "/manga-grammar" and not anki.is_open():
            return {"error": "Can't reach Anki. Please open it and try again."}  # nothing to compare with
        title, key = str(data.get("title") or "")[:200], hashlib.md5(json.dumps([path, data], sort_keys=True).encode()).hexdigest()

        def find():
            return {"points": manga_grammar.find(title, data.get("chapter"), [str(text)[:500] for text in data.get("bubbles") or []][:3000], data.get("before") or [])}

        def check():
            points = [{**point, "picture": base64.b64decode(point["picture"])} for point in (data.get("points") or [])[:30]]
            return {"notes": manga_grammar.check(title, points)}

        def run(asked):
            try:
                asked["reply"] = (find if path == "/manga-grammar" else check)()
            except ai.AiError as problem:
                asked["reply"] = {"error": str(problem)}
            except Exception as problem:
                error_log.note(f"Manga grammar {path}", problem)
                asked["reply"] = {"error": f"Couldn't finish that: {problem}"}
            asked["done"].set()
        with self.lock:
            asked = self._asked_claude.get(key)
            if not asked:
                asked = self._asked_claude[key] = {"done": threading.Event()}
                threading.Thread(target=run, args=(asked,), daemon=True).start()
        if not asked["done"].wait(20):
            return {"working": True}
        with self.lock:
            self._asked_claude.pop(key, None)
        return asked["reply"]

    def _add_manga_grammar(self, data):
        """Only ever from a press of Add in Kotatsu: a card in the grammar deck, like the ones from Find grammar, with the bubble's picture."""
        point = {key: str(data.get(key) or "").strip()[:600] for key in ("pattern", "in_line", "meaning", "how", "explanation", "english", "text")}
        if not point["pattern"] or not point["meaning"] or not point["text"]:
            return {"error": "No grammar came through."}
        picture = base64.b64decode(str(data.get("picture") or ""))
        senses = [{"gloss": [point["meaning"]]}, {"gloss": [f"How it's made: {point['how']}"]}, {"gloss": [f"In this line: {point['explanation']}"]}]
        tags = self._tags_for({"source": "manga", "show": data.get("title"), "mediaId": data.get("mediaId")})
        return self._put_in_anki(anki.build_note(anki.GRAMMAR_DECK, point["pattern"], point["pattern"], senses, point["text"], point["in_line"],
                                                 picture, None, point["english"], None, tags), point["pattern"], anki.GRAMMAR_DECK)

    def _check_words(self, data):
        """Claude looks over words about to be added from a manga: their reading and meaning there, and which are only names. One seen
        on the page is then looked at a second time by itself (twice.py), and is only there if the two agree."""
        if not self.settings.get("autoMeanings", True) or not self.ai_status()["available"]:
            return {"off": True}
        words = [{**{key: str(w.get(key) or "")[:500] for key in ("word", "reading", "meaning", "text", "surface")},
                  "picture": base64.b64decode(str(w.get("picture") or "")) or None} for w in (data.get("words") or [])[:60]]
        try:
            title, words = str(data.get("title") or "")[:200], [word for word in words if word["word"]]
            checked = ai.check_words(title, words)
            again = [{**word, **checked[word["word"]], "own": "meaning" in checked[word["word"]], "entries": self.dictionary.exact(word["word"])} for word in words
                     if word["picture"] and checked.get(word["word"], {}).get("there") and not checked[word["word"]].get("skip")]
            for number, said in (twice.words(title, again)[0] if again else {}).items():
                about = checked[again[number]["word"]]
                if "out" in said:
                    about["there"] = False
                elif said.get("meaning"):
                    about.update(reading=again[number]["reading"], meaning=said["meaning"])
            return {"words": checked}
        except ai.AiError as problem:
            return {"error": str(problem)}

    def _listed_entry(self, line, entry, surface):
        """The very word a word list means, when the line is one word of a list with its dictionary number: 里 is さと there,
        not the old distance り. Otherwise the usual one."""
        listed = line.get("entry")
        if listed and surface == str(line["text"]).strip():
            same = next((e for e in [entry, *self.dictionary.lookup(surface)] if e["id"] == listed), None)
            if same:
                return same
        return self._usual_entry(entry)

    def _episode_words(self, data):
        """How many different words these lines have, how many you know, and the new ones, most used first."""
        if not self.deck.connected and not self.deck.index:
            return {"error": "Can't reach Anki. Please open it and try again."}  # every word would look new
        lines = [line for line in data.get("lines") or [] if str(line.get("text") or "").strip()]
        with self.lock:
            yours = set(self.dictionary.names)
        # The episode's own names are only for this count, and never saved.
        names = yours | episode.names_in([line["text"] for line in lines], self.dictionary)
        found, spelling = {}, {}  # a word is one word however it's spelled, and so are two entries spelled the same
        for line, entry, surface in episode.words_in(lines, self.dictionary, names, self._let_reading_go_first):
            entry = self._listed_entry(line, entry, surface)  # the same words as the easy list, so one ticked there is known here
            option = self._option(entry, surface)
            why = "name" if option["word"] in names else self._why_not_new(option)
            if why in ("grammar", "name"):
                continue
            word = found.setdefault(spelling.setdefault(entry["id"], option["word"]), {"option": option, "line": line, "count": 0, "known": False})
            word["count"] += 1
            word["known"] = word["known"] or why is not None
        new = sorted((word for word in found.values() if not word["known"]), key=lambda word: -word["count"])
        return {"total": len(found), "known": len(found) - len(new), "words": [
            {"word": word["option"]["word"], "reading": word["option"]["reading"],
             "meaning": "; ".join(word["option"]["senses"][0]["gloss"][:2]), "count": word["count"],
             "surface": word["option"]["surface"], "text": subtitles.tidy(word["line"]["text"]).replace("\n", ""),
             "start": word["line"].get("start"), "end": word["line"].get("end")} for word in new]}

    def _add_episode_word(self, data):
        """A card for a word from an episode's list: with the line's picture and sound if Kotatsu sent them,
        otherwise the word and its sentence."""
        word, reading = str(data.get("word") or ""), str(data.get("reading") or "")
        surface, sentence = str(data.get("surface") or ""), str(data.get("text") or "").replace("\n", "")
        options = [self._option(entry, surface) for entry in self.dictionary.lookup(word) if reading in entry["kana"]]
        option = next((option for option in options if option["word"] == word), None)
        # Its meaning in this manga, when the dictionary's isn't the one (/words-check).
        meaning = str(data.get("meaning") or "").strip()[:300]
        if meaning and word and re.fullmatch("[ぁ-ゖァ-ヺー・]+", reading):
            option = {**(option or {"word": word, "reading": reading, "kanji": [], "surface": surface}), "senses": [{"pos": [], "gloss": [meaning]}]}
        if not option or not sentence:
            return {"error": "No word came through."}
        option["reading"] = reading
        picture = base64.b64decode(str(data.get("picture") or "").split(",")[-1])
        if picture:
            try:
                Image.open(io.BytesIO(picture)).verify()
            except Exception:
                return {"error": "The line's picture didn't come through."}
        sound = base64.b64decode(str(data.get("audio") or "").split(",")[-1])
        manga = data.get("source") == "manga"
        # The same choice as other anime cards: the line, the word, or both. A manga card always has the word,
        # and so does one added from a show's page, where there is no line to hear.
        choice = self.settings.get("cardAudio", "line")
        line_audio = sound if sound and choice in ("line", "both") and not manga else None
        audio = (self._audio_for(option) or self._spoken(reading)) if manga or not line_audio or choice in ("word", "both") else None
        # A word from a list has no line round it, and a translation of the word alone only guesses.
        translation = str(data.get("english") or "") or ("" if sentence == surface else self._translation_of(sentence) or "")
        tags = self._tags_for({"source": "manga" if manga else "anime", "show": data.get("title"), "mediaId": data.get("mediaId")})
        deck = self._deck()
        return self._put_in_anki(anki.build_note(deck, word, reading, option["senses"], sentence, surface, picture, audio,
                                                 translation, line_audio, tags), word, deck)

    def _cards_without_picture(self, media_id):
        """The cards made from one manga's words before its pages were read, so they have no panel yet."""
        field = anki.FIELDS["image"]
        if type(media_id) is not int or not field:
            return []
        notes = anki.ask("notesInfo", notes=anki.ask("findNotes", query=f'deck:"{self._deck()}" tag:manga tag:anilist::{media_id}'))
        return [note for note in notes if anki.WORD_FIELD in note["fields"] and field in note["fields"]
                and not note["fields"][field]["value"].strip() and {"manga", f"anilist::{media_id}"} <= set(note["tags"])]

    def _picture_for_card(self, data):
        """Puts the panel on one of those cards. Nothing else on it changes, and a card with a picture is never touched."""
        note, picture = data.get("note"), base64.b64decode(str(data.get("picture") or "").split(",")[-1])
        try:
            Image.open(io.BytesIO(picture)).verify()
        except Exception:
            return {"error": "The panel's picture didn't come through."}
        if note not in [card["noteId"] for card in self._cards_without_picture(data.get("mediaId"))]:
            return {"error": "That card has a picture already, or isn't from this manga."}
        anki.ask("updateNoteFields", note={"id": note, "fields": {}, "picture": [anki.picture_for(picture, "game")]})
        return {"note": note}

    def _undo_episode_word(self, note):
        """Takes back a card /word-card made. Any other note is refused, so nothing else in Anki can be deleted this way."""
        with self.lock:  # taken off the list first, so of several undos at once only one does it
            if type(note) is not int or note not in self._episode_cards:
                return {"error": "That card wasn't just added from an episode."}
            self._episode_cards.discard(note)
        result = self.delete_note(note) if anki.is_open(remember=0) else {"error": "Can't reach Anki. Please open it and try again."}
        if "error" in result:
            self._episode_cards.add(note)
            return result
        return {"note": note, "removed": True}

    def _read_manga_page(self, data, gone):
        """The speech on one page of a chapter: each bubble's text and where it is, in reading order. Kotatsu hangs up when
        a game or video goes full screen, so that's looked for before every bubble."""
        def carry_on():
            if gone():
                raise manga_page.CantRead("stopped", "Stopped.")
            if time.monotonic() > end:
                raise manga_page.CantRead("slow", "That page took too long to read.")

        def ask(picture):
            carry_on()
            return self.manga_reader._read_sure(picture)

        try:
            page, end = manga_page.open_page(data.get("picture")), float("inf")
            while not self._page_turn.acquire(timeout=0.2):  # one page at a time
                carry_on()
            try:
                carry_on()  # before the reader's first load, which can't be stopped
                try:
                    self.manga_reader._wait(READER_SECONDS, download=False)
                except RuntimeError as problem:
                    if self.manga_reader.state == "loading":
                        raise manga_page.CantRead("loading", str(problem)) from None
                    raise manga_page.CantRead("reader", "The manga reader isn't ready on this PC. Read a bubble in Anki Card Miner once, then try again.") from None
                end = time.monotonic() + PAGE_SECONDS
                carry_on()
                bubbles = manga_page.read_page(page, ask, carry_on)
                carry_on()
                return {"bubbles": bubbles}
            finally:
                self._page_turn.release()
        except manga_page.CantRead as problem:
            return {"error": str(problem), "code": problem.code}

    # ----- AYN Thor -----

    def set_console_kind(self, kind):
        """Which console Save line reads: the New 2DS XL (through NTR) or the AYN Thor (through its own app)."""
        kind = "thor" if kind == "thor" else "2ds"
        with self.lock:
            self.settings["consoleKind"] = kind
            write_json(SETTINGS_FILE, self.settings)
        self.stream = self.thor_stream if kind == "thor" else self.ntr_stream
        self.live.stream = self.stream
        if kind == "thor":
            self.ntr_stream.stop()  # frees NTR's video port for other programs
        self.last_start = 0
        threading.Thread(target=self.check_connection, daemon=True).start()
        return {"consoleKind": kind}

    def _read_thor(self):
        """Save line on the PC: the Thor app reads its top screen and sends the line here."""
        if not self.thor.there():
            return {"error": "Can't find the Thor. Open Anki Card Miner on it, on the same Wi-Fi as this PC."}
        try:
            data = self.thor.ask("/read", timeout=10)
        except (OSError, ValueError) as problem:
            error_log.note("Thor read", problem)
            return {"error": "The Thor didn't answer. Try again in a moment."}
        saved = self._save_thor_line(data)
        if "error" not in saved:
            return self.open_capture(saved["file"])
        picture = self._thor_picture(data)
        if picture is None:
            return saved
        # Nothing Japanese was read, but keep the picture so the text can be typed in.
        with self.lock:
            self.current = {"picture": picture, "tiles": [], "lines": [], "image": None, "file": None}
            self.last_words, self.pending = [], []
        return {"speaker": None, "sentence": "", "unsure": [], "plain": "", "words": [], "segments": [],
                "picture": data_url(picture), "canArea": False, "notice": "No Japanese found on the Thor's screen. Type it below."}

    def _thor_picture(self, data):
        """The Thor's top screen as a PNG, made smaller for cards. None if it didn't come through."""
        try:
            image = Image.open(io.BytesIO(base64.b64decode(str(data.get("picture") or "").split(",")[-1]))).convert("RGB")
        except Exception as problem:
            error_log.note("Thor picture", problem)
            return None
        image.thumbnail((seanime.PICTURE_WIDTH, seanime.PICTURE_WIDTH))
        out = io.BytesIO()
        image.save(out, "PNG")
        return out.getvalue()

    def _save_thor_line(self, data):
        text = thor_text(data.get("text"))
        if not re.search(r"[぀-ヿ一-鿿]", text):
            return {"error": "No Japanese was read on the Thor's top screen."}
        line_id = str(data.get("lineId") or "")[:80]
        with self.lock:
            for item in self.history[:100]:
                if line_id and item.get("lineId") == line_id:
                    return {"file": item["file"], "sentence": item["sentence"], "again": True}
        picture = self._thor_picture(data)
        if picture is None:
            return {"error": "The Thor's picture didn't come through."}
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03}.png"
        (CAPTURES / name).write_bytes(picture)
        audio = self._thor_audio(data.get("audio"), name.rsplit(".", 1)[0] + ".mp3")
        game = " ".join(str(data.get("game") or "").split())[:120] or self._game_name()
        saved_at = float(data.get("savedAt") or time.time() * 1000) / 1000
        speaker, sentence = thor_speaker(text)
        item = {"file": name, "sentence": sentence, "plain": text, "speaker": speaker, "time": saved_at,
                "box_starts": [0], "box_files": [name], "source": "game", "device": "thor", "game": game,
                "audio": audio, "lineId": line_id or None}
        with self.lock:
            at = next((n for n, old in enumerate(self.history) if old.get("time", 0) <= saved_at), len(self.history))
            self.history.insert(at, item)
            write_json(HISTORY_FILE, self.history)
            self._break_new_line(item)
        return {"file": name, "sentence": item["sentence"], "audio": bool(audio)}

    def _thor_audio(self, wav, name):
        """The game's sound around the line, recorded by the Thor, kept as MP3 like anime lines."""
        if not wav:
            return None
        try:
            data = base64.b64decode(str(wav).split(",")[-1])
        except ValueError:
            return None
        folder = Path(tempfile.mkdtemp())
        try:
            (folder / "line.wav").write_bytes(data)
            done = subtitles.run(["ffmpeg", "-y", "-v", "error", "-i", str(folder / "line.wav"), "-ac", "1",
                                  "-c:a", "libmp3lame", "-b:a", "96k", str(CAPTURES / name)], timeout=60)
            return name if done.returncode == 0 and (CAPTURES / name).exists() else None
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def thor_request(self, path, data):
        """What the Thor app asks for. Its lines show up in the Game tab's Lines, filed under the game."""
        if path == "/thor/hello":
            # The Thor makes cards itself (through AnkiDroid), with the same note type, decks and fields as here.
            setup = {"noteType": anki.NOTE_TYPE, "deck": self._deck(), "grammarDeck": anki.GRAMMAR_DECK,
                     "fields": dict(anki.FIELDS), "cardAudio": self.settings.get("cardAudio", "line")}
            return {"app": "ankicardminer", "game": self._game_name(), "deck": self._deck(), "pc": socket.gethostname(),
                    "setup": setup, "names": sorted(self.dictionary.names), "books": self.books.version(),
                    "appVersion": thor.phone_apk_version()}  # newer than the phone's or Thor's: it updates itself
        if path.startswith("/book/"):
            return self.book_request(path, data)
        if path == "/thor/game":
            return self.set_game(data.get("name"))
        if path == "/thor/lookup":
            text = thor_text(data.get("text"))
            return {"rows": self._rows_for_text(text) if text else [], "deck": self._deck()}
        if path == "/thor/translation":
            text = str(data.get("text") or "").replace("\n", "").strip()
            return {"translation": self._translation_of(text) if text else None}
        if path == "/thor/line":
            result = self._save_thor_line(data)
            if "error" not in result and not result.get("again") and self._window:
                try:
                    self._window.evaluate_js(f"window.thorSaved && window.thorSaved({json.dumps(result)})")
                except Exception:
                    pass
            return result
        if path == "/thor/add":
            if data.get("point"):
                return self.add_grammar_from_capture(data.get("file"), data["point"])
            return self.add_from_capture(data.get("file"), data.get("option") or {})
        if path == "/thor/ask":
            return self._ask_about_bubble(data)
        if path == "/thor/fixline":
            return self._fix_line(data)
        if path == "/thor/grammar":
            if data.get("sentence"):  # a line kept on the Thor: Claude's points, which the Thor checks against AnkiDroid
                sentence = str(data["sentence"])[:500]
                if sentence not in self.grammar:
                    try:
                        points = self._ask_grammar(sentence)
                    except ai.AiError as problem:
                        return {"error": str(problem)}
                    with self.lock:
                        self.grammar[sentence] = points
                        write_json(GRAMMAR_FILE, self.grammar)
                return {"found": self.grammar[sentence]}
            return self.grammar_for_capture(data.get("file"))
        if path == "/thor/undo":
            return {"undone": self.delete_note(data.get("note"))}
        return None

    # ----- Book pages: photos of a physical manga -----

    def _books_changed(self):
        if self._window:
            try:
                self._window.evaluate_js("window.booksChanged && window.booksChanged()")
            except Exception:
                pass

    def book_shelf(self):
        """Every book with its pages (small pictures), and how many pages are still to mine."""
        shelf = self.books.shelf()
        for book in shelf:
            for page in book["pages"]:
                thumb = self.books.thumb(page["id"])
                page["thumb"] = "data:image/jpeg;base64," + base64.b64encode(thumb).decode("ascii") if thumb else None
                page["read"] = len(books.live_bubbles(page))
                page.pop("bubbles", None)
                page.pop("spots", None)
        self._fill_covers()
        return {"books": shelf, "toMine": self.books.to_mine(), "reader": self.manga_reader.state}

    def book_cards(self):
        """How many Anki cards each book has given (its manga:: tag), for the shelf. Asked after the shelf shows."""
        counts = {}
        for book in self.books.shelf():
            try:
                counts[book["id"]] = len(anki.ask("findNotes", query=f'"tag:{anki.manga_tag(book["title"])}"') or [])
            except Exception:
                return {}
        return counts

    def _fill_covers(self):
        """Looks up cover art for books that have none yet, in the background (once at a time)."""
        if getattr(self, "_covers_busy", False) or not self.books.books_without_cover():
            return
        self._covers_busy = True

        def work():
            changed = False
            try:
                for book in self.books.books_without_cover():
                    cover = books.find_cover(book["title"])
                    if cover is None:
                        break  # AniList can't be reached: tried again the next time the shelf shows
                    changed = bool(self.books.set_cover(book["id"], cover)) or changed
            finally:
                self._covers_busy = False
            if changed:
                self._books_changed()

        threading.Thread(target=work, name="book covers", daemon=True).start()

    def book_new(self, title):
        book = self.books.add_book(title)
        self._fill_covers()
        return book or {"error": "Type the book's name."}

    def book_rename(self, book_id, title):
        book = self.books.rename_book(book_id, title)
        self._fill_covers()
        return book or {"error": "Type the book's name."}

    def book_delete(self, book_id):
        return {"deleted": self.books.delete_book(book_id)}

    def book_add_photos(self, book_id):
        """Opens a file picker for photos of pages, and adds each one to the book in the order chosen."""
        if not self._window:
            return {"error": "No window."}
        chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                 file_types=("Photos (*.jpg;*.jpeg;*.png;*.webp)", "All files (*.*)"))
        return self._add_photo_files(book_id, chosen or [])

    def _add_photo_files(self, book_id, paths):
        added, refused = [], 0
        for path in sorted(paths):
            try:
                page = self.books.add_photo(book_id, Path(path).read_bytes(), taken=os.path.getmtime(path) * 1000)
            except Exception:
                page = None
            if page:
                added.append(page["id"])
            else:
                refused += 1
        if added:
            self.manga_reader.start()
        return {"added": added, "refused": refused}

    def book_page(self, page_id):
        with self.books.lock:
            page = dict(self.books.pages.get(page_id) or {})
        path = self.books.photo_path(page_id)
        if not page or page.get("deleted"):
            return {"error": "That page is gone."}
        if not path.exists():
            return {"error": "This page's photo hasn't arrived from the phone yet."}
        book = self.books.books.get(page["book"]) or {}
        self.manga_reader.start()
        page["bubbles"] = books.live_bubbles(page)
        return {**page, "title": book.get("title", ""), "photo": "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii"),
                "reader": self.manga_reader.state}

    def book_set_page(self, page_id, number=None, done=None):
        page = self.books.set_page(page_id, number, done)
        return page or {"error": "That page is gone."}

    def book_turn_page(self, page_id):
        """Turns a sideways photo a quarter turn clockwise (the phone follows when it next syncs)."""
        page = self.books.turn_page(page_id, 90)
        if not page:
            return {"error": "That page is gone."}
        self._books_changed()
        return self.book_page(page_id)

    def book_delete_page(self, page_id):
        return {"deleted": self.books.delete_page(page_id)}

    def book_read(self, page_id, left, top, right=None, bottom=None):
        """A tap on a bubble (left, top), or a box dragged around one: reads it and saves it as a manga line."""
        image = self.books.photo(page_id)
        with self.books.lock:
            page = dict(self.books.pages.get(page_id) or {})
        if image is None or not page:
            return {"error": "That page is gone."}
        if right is None:
            # Tapping a bubble that was read before opens that line again.
            for bubble in books.live_bubbles(page):
                l, t, r, b = bubble["box"]
                if l <= left <= r and t <= top <= b:
                    return self._open_bubble(page, bubble, image)
            box = books.find_bubble(image, left, top)
            if box is None:
                return {"error": "No speech bubble there. Drag a box around it instead."}
        else:
            box = [min(left, right), min(top, bottom), max(left, right), max(top, bottom)]
            if (box[2] - box[0]) * image.width < 12 or (box[3] - box[1]) * image.height < 12:
                return {"error": "Drag a bigger box around the bubble."}
        try:
            text = self.manga_reader.read(books.crop(image, box, pad=0.04))
        except RuntimeError as problem:
            return {"error": str(problem)}
        if not re.search(r"[぀-ヿ一-鿿]", text):
            return {"error": "No Japanese found there. Drag a box around just the bubble."}
        bubble = self.books.add_bubble(page_id, box, text)
        return self._open_bubble(page, bubble, image)

    def _open_bubble(self, page, bubble, image):
        book = self.books.books.get(page["book"]) or {}
        saved = self._save_book_line({"lineId": bubble["id"], "page": page["id"], "text": bubble["text"], "title": book.get("title", ""),
                                      "number": page.get("number"), "picture": books.card_picture(image, bubble["box"]),
                                      "savedAt": bubble.get("at")})
        if "error" in saved:
            return saved
        self.open_page = page["id"]
        result = self.open_capture(saved["file"])
        return {**result, "file": saved["file"], "bubble": bubble, "bookPage": page["id"]}

    def book_back(self):
        return {"page": self.open_page}

    def _book_cover(self, book_id):
        """The book's first page, kept once as its Library cover."""
        name = f"manga_cover_book_{re.sub(r'[^0-9A-Za-z]+', '_', book_id)}.jpg"
        if not (CAPTURES / name).exists():
            shelf = next((b for b in self.books.shelf() if b["id"] == book_id), None)
            thumb = self.books.thumb(shelf["pages"][0]["id"]) if shelf and shelf["pages"] else None
            if not thumb:
                return None
            (CAPTURES / name).write_bytes(thumb)
        return name

    def _save_book_line(self, data):
        """A bubble read from a book page, here or on the phone. It becomes a manga line, filed under the book."""
        text = "\n".join(line.strip() for line in str(data.get("text") or "").strip().splitlines() if line.strip())
        if not re.search(r"[぀-ヿ一-鿿]", text):
            return {"error": "No Japanese was found in that bubble."}
        line_id = str(data.get("lineId") or "")[:80]
        with self.lock:
            item = next((h for h in self.history if line_id and h.get("lineId") == line_id), None)
            if item:
                if data.get("fixed") and item.get("plain") != text:  # the text was fixed on the phone
                    item.update({"sentence": text.replace("\n", ""), "plain": text})
                    write_json(HISTORY_FILE, self.history)
                return {"file": item["file"], "sentence": item["sentence"], "again": True}
        picture = data.get("picture")
        if isinstance(picture, str):
            try:
                picture = base64.b64decode(picture.split(",")[-1])
                Image.open(io.BytesIO(picture)).verify()
            except Exception:
                return {"error": "The bubble's picture didn't come through."}
        if not picture:
            return {"error": "The bubble's picture didn't come through."}
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03}.png"
        (CAPTURES / name).write_bytes(picture)
        with self.books.lock:
            page = dict(self.books.pages.get(str(data.get("page") or "")) or {})
        cover = self._book_cover(page["book"]) if page.get("book") else None
        saved_at = float(data.get("savedAt") or time.time() * 1000) / 1000
        item = {"file": name, "sentence": text.replace("\n", ""), "plain": text, "speaker": None, "time": saved_at,
                "box_starts": [0], "box_files": [name], "source": "manga", "device": "book",
                "show": str(data.get("title") or "")[:120], "chapter": None, "page": data.get("number"),
                "bookPage": page.get("id"), "lineId": line_id or None, "cover": cover}
        with self.lock:
            at = next((n for n, old in enumerate(self.history) if old.get("time", 0) <= saved_at), len(self.history))
            self.history.insert(at, item)
            write_json(HISTORY_FILE, self.history)
            self._break_new_line(item)
        return {"file": name, "sentence": item["sentence"]}

    def book_request(self, path, data):
        """The phone app's book pages: swapping changes, photos, and bubbles read there."""
        if path == "/book/sync":
            if self.books.merge(data.get("books"), data.get("pages")):
                self._books_changed()
            mine_books, mine_pages = self.books.records()
            return {"books": mine_books, "pages": mine_pages, "version": self.books.version(), "need": self.books.missing_photos()}
        if path == "/book/photo":
            try:
                done = self.books.take_photo(str(data.get("id")), base64.b64decode(str(data.get("photo") or "")))
            except Exception as problem:
                error_log.note("Phone photo", problem)
                done = False
            if done:
                self.manga_reader.start()
                self._books_changed()
            return {"taken": done}
        if path == "/book/get-photo":
            photo = self.books.photo_base64(str(data.get("id")))
            return {"photo": photo} if photo else {"error": "No photo here."}
        if path == "/book/line":
            result = self._save_book_line(data)
            if "error" not in result and not result.get("again"):
                self._books_changed()
                if self._window:
                    try:
                        self._window.evaluate_js(f"window.mangaSaved && window.mangaSaved({json.dumps(result)})")
                    except Exception:
                        pass
            return result
        if path == "/book/read":
            # The phone asks for manga-ocr while the PC is on; it reads with its own reader otherwise.
            try:
                image = Image.open(io.BytesIO(base64.b64decode(str(data.get("picture") or "").split(",")[-1]))).convert("RGB")
            except Exception:
                return {"error": "The bubble's picture didn't come through."}
            try:
                return {"text": self.manga_reader.read(image, wait=20)}
            except RuntimeError as problem:
                return {"error": str(problem)}
        return None

    # ----- History -----

    def get_history(self, query="", source="game"):
        """The newest captures from one source or from "all", or those matching a search. All of them are searched."""
        with self.lock:
            query = "".join(query.split())
            items = []
            for item in self.history:
                if source not in ("all", item.get("source") or "game"):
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
            if item.get("clip") and not any(other.get("clip") == item["clip"] for other in self.history):
                (CLIPS / item["clip"]).unlink(missing_ok=True)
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
        return self._sounds_ahead(self._open_capture(name))

    def _open_capture(self, name):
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
            if item.get("source") in ("discord", "manga") or item.get("device") == "thor":
                # Exact text (or read on the Thor itself), so there are no letters to check against the picture.
                lines = [[letter if letter.strip() else None for letter in line] for line in (item.get("plain") or item["sentence"]).split("\n")]
                self.current = {"picture": picture, "file": name, "tiles": [], "lines": lines, "image": None, "box_starts": [0],
                                "box_pictures": [picture], "box_files": [name], "source": item.get("source"), "server": item.get("server"),
                                "channel": item.get("channel"), "author": item.get("author"),
                                "show": item.get("show"), "chapter": item.get("chapter"), "page": item.get("page"), "bookPage": item.get("bookPage")}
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
        # Once Set up AYN Thor.bat has run, a newer Thor app goes onto the Thor by itself over Wi-Fi.
        import thor_link
        threading.Thread(target=thor_link.keep_updated, name="thor updates", daemon=True).start()
        window.events.loaded += api._keep_word_lists  # on a thread of its own, and only now, so the window opens as fast
        webview.start(set_window_icon, (APP_TITLE,))


if __name__ == "__main__":
    main()

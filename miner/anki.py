"""Step 4: talks to Anki through AnkiConnect, and fetches pronunciation audio."""
import base64
import hashlib
import html
import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request

import error_log

ANKI_URL = "http://127.0.0.1:8765"
GAME_TAG = "koto-battle"
# The note type, decks and fields, chosen in Settings. These are the values used when nothing has been chosen.
DEFAULT_NOTE_TYPE = "Japaneese"
DEFAULT_WORD_DECK = "Words ive found"
DEFAULT_GRAMMAR_DECK = "Grammer"
DEFAULT_FIELDS = {"word": "Vocab (Front)", "meaning": "Meaning (Back)", "reading": "Reading", "sentence": "Source Sentence",
                  "translation": "Translation", "image": "Image", "audio": "Audio"}
NOTE_TYPE = DEFAULT_NOTE_TYPE
GRAMMAR_DECK = DEFAULT_GRAMMAR_DECK
DECKS = [DEFAULT_WORD_DECK, DEFAULT_GRAMMAR_DECK]  # the decks checked for words you already have
FIELDS = dict(DEFAULT_FIELDS)
WORD_FIELD = FIELDS["word"]
AUDIO_URL = "https://assets.languagepod101.com/dictionary/japanese/audiomp3.php?kanji={kanji}&kana={kana}"
# The source answers with this same "no recording" clip when it has no audio for a word.
NO_AUDIO_MD5 = "7e2c2f954ef6051373ba916f000168dc"


def configure(settings):
    """Uses the note type, decks and fields saved in Settings."""
    global NOTE_TYPE, GRAMMAR_DECK, DECKS, WORD_FIELD
    NOTE_TYPE = settings.get("noteType") or DEFAULT_NOTE_TYPE
    GRAMMAR_DECK = settings.get("grammarDeck") or DEFAULT_GRAMMAR_DECK
    DECKS = list(dict.fromkeys([settings.get("deck") or DEFAULT_WORD_DECK, GRAMMAR_DECK]))
    FIELDS.clear()
    FIELDS.update(DEFAULT_FIELDS)
    FIELDS.update({key: name for key, name in (settings.get("fields") or {}).items() if key in DEFAULT_FIELDS and name})
    WORD_FIELD = FIELDS["word"]


def guess_fields(names, keep=None):
    """Matches a note type's fields to what the app fills in, by name, keeping earlier choices that still exist."""
    words = {"word": ("vocab", "word", "expression", "front", "kanji"), "meaning": ("meaning", "definition", "gloss", "back", "english"),
             "reading": ("reading", "kana", "furigana"), "sentence": ("sentence", "example", "context"),
             "translation": ("translation", "sentence english", "sentence meaning"), "image": ("image", "picture", "screenshot"),
             "audio": ("audio", "sound")}
    chosen = {}
    for key, hints in words.items():
        previous = (keep or {}).get(key)
        if previous in names:
            chosen[key] = previous
        elif DEFAULT_FIELDS[key] in names:
            chosen[key] = DEFAULT_FIELDS[key]
        else:
            free = [n for n in names if n not in chosen.values()]
            chosen[key] = next((n for hint in hints for n in free if hint in n.lower()), "")
    return chosen


def ask(action, _timeout=20, **params):
    body = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    try:
        with urllib.request.urlopen(ANKI_URL, body, timeout=_timeout) as response:
            reply = json.load(response)
        if reply["error"]:
            raise RuntimeError(reply["error"])
        return reply["result"]
    except Exception as problem:
        # Anki being closed only matters when a card was being added; "version" is just the check that it's open.
        closed = isinstance(getattr(problem, "reason", problem), ConnectionRefusedError)
        if action != "version" and not (closed and action != "addNote") and "duplicate" not in str(problem):
            error_log.note(f"Anki {action}", problem)
        raise


_seen = [0.0, False]  # when Anki was last checked, and whether it answered


def is_open(remember=5):
    """A quick check that Anki is running, remembered for a few seconds, so nothing waits on a closed Anki."""
    if time.time() - _seen[0] > remember:
        try:
            ask("version", _timeout=1)
            _seen[1] = True
        except (OSError, RuntimeError, ValueError):
            _seen[1] = False
        _seen[0] = time.time()
    return _seen[1]


def find_anki():
    """Anki's program file, where Windows installs usually put it."""
    for folder in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
        for name in (("Programs", "Anki", "anki.exe"), ("Anki", "anki.exe")):
            path = os.path.join(folder, *name)
            if folder and os.path.exists(path):
                return path
    return None


def open_in_background():
    """Starts Anki minimised, so AnkiConnect is there for the app. Returns False if Anki can't be found."""
    path = find_anki()
    if not path:
        return False
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7  # minimised, without taking focus
    subprocess.Popen([path], startupinfo=info, cwd=os.path.dirname(path), creationflags=subprocess.DETACHED_PROCESS)
    return True


STARTUP_SHORTCUT = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
                                "Anki (minimised).lnk")


def starts_with_windows():
    return os.path.exists(STARTUP_SHORTCUT)


def set_start_with_windows(on):
    """Adds or removes a shortcut in Windows' Startup folder that opens Anki minimised when you sign in."""
    if not on:
        if os.path.exists(STARTUP_SHORTCUT):
            os.remove(STARTUP_SHORTCUT)
        return True
    path = find_anki()
    if not path:
        return False
    # Windows makes shortcuts through its scripting object; WindowStyle 7 opens the program minimised.
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = $env:TARGET; "
              "$s.WorkingDirectory = Split-Path $env:TARGET; $s.WindowStyle = 7; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], env={**os.environ, "LINK": STARTUP_SHORTCUT, "TARGET": path},
                   capture_output=True, timeout=30, creationflags=0x08000000)
    return os.path.exists(STARTUP_SHORTCUT)


def clean_word(value):
    return re.sub(r"<[^>]+>|&nbsp;|\s", "", value)


def spellings_on_card(word):
    """昔(むかし) and 使いかた/使い方 are written by hand, and each hold more than one spelling."""
    without_notes = re.sub(r"[(（][^)）]*[)）]", "", word)
    notes = re.findall(r"[(（]([^)）]*)[)）]", word)
    parts = re.split(r"/|／|or", without_notes)
    return {word, *(part for part in parts if part), *(note for note in notes if note)}


def plain_pattern(text):
    """Grammar is written many ways, so 〜ている, ～ている and ている all compare as the same."""
    return re.sub(r"[〜～~\-・…\s]", "", text)


class Deck:
    """What is already in Anki: spelling -> [(deck, interval in days)]."""

    def __init__(self):
        self.index = {}
        self.connected = False
        self.changes = 0  # cards made or taken back by this app

    def refresh(self):
        while True:
            changes = self.changes
            if not self._read() or changes == self.changes:  # a card made meanwhile may have been missed
                return self.connected

    def _read(self):
        index = {}
        if not is_open(remember=0):
            self.connected = False
            return False
        try:
            for deck in DECKS:
                notes = ask("findNotes", query=f'deck:"{deck}"')
                intervals = {}
                for card in ask("cardsInfo", cards=ask("findCards", query=f'deck:"{deck}"')):
                    intervals[card["note"]] = max(intervals.get(card["note"], 0), card["interval"])
                for note in ask("notesInfo", notes=notes):
                    if WORD_FIELD in note["fields"]:
                        word = clean_word(note["fields"][WORD_FIELD]["value"])
                        for spelling in spellings_on_card(word):
                            index.setdefault(spelling, []).append((deck, intervals.get(note["noteId"], 0), note["noteId"]))
        except (OSError, RuntimeError):
            self.connected = False
            return False
        self.index = index
        self.connected = True
        return True

    def added(self, deck, word, note):
        """Counts a card just made, without reading the whole deck again (2 seconds)."""
        for spelling in spellings_on_card(clean_word(word)):
            self.index.setdefault(spelling, []).append((deck, 0, note))
        self.changes += 1

    def removed(self, note):
        self.index = {spelling: kept for spelling, hits in self.index.items() if (kept := [hit for hit in hits if hit[2] != note])}
        self.changes += 1

    def status(self, spellings):
        """Returns {deck, interval, note, card} if any spelling of the word is in a deck."""
        hits = [(*hit, spelling) for spelling in spellings for hit in self.index.get(spelling, ())]
        if not hits:
            return None
        deck, interval, note, card = max(hits, key=lambda hit: hit[1])
        return {"deck": deck, "interval": interval, "note": note, "card": card}

    def word_status(self, kanji, kana, normally_kana):
        """A word usually written in kanji must match by kanji: はし on a card could be 橋 or 箸."""
        return self.status(kanji + kana if normally_kana or not kanji else kanji)

    def grammar_cards(self):
        """The grammar written on cards in the grammar deck, for telling Claude what's already known."""
        return sorted({spelling for spelling, hits in self.index.items()
                       if any(hit[0] == GRAMMAR_DECK for hit in hits) and plain_pattern(spelling)})

    def grammar_status(self, pattern):
        """Like status, but ignores the small differences in how grammar is written."""
        # "〜なんだ (〜なのだ)" and "〜なら／〜たら" each name more than one form.
        wanted = {plain_pattern(part) for part in re.split(r"/|／|[()（）]|、|,", pattern)} - {""}
        return self.status([spelling for spelling in self.index if plain_pattern(spelling) in wanted])


def fetch_audio(word, reading):
    """Returns mp3 bytes, or None if there's no recording or the download failed."""
    url = AUDIO_URL.format(kanji=urllib.parse.quote(word), kana=urllib.parse.quote(reading))
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            data = response.read()
    except OSError:
        return None
    if not data or hashlib.md5(data).hexdigest() == NO_AUDIO_MD5:
        return None
    return data


def ruby_reading(word, reading):
    """守る + まもる becomes <ruby>守<rt>まも</rt></ruby>る, matching the existing cards."""
    if word == reading:
        return reading
    end = 0
    while end < min(len(word), len(reading)) - 1 and word[-1 - end] == reading[-1 - end]:
        end += 1
    start = 0
    while start < min(len(word), len(reading)) - end - 1 and word[start] == reading[start]:
        start += 1
    tail = word[len(word) - end :] if end else ""
    head = word[:start]
    middle_word = word[start : len(word) - end]
    middle_reading = reading[start : len(reading) - end]
    return f"{head}<ruby>{middle_word}<rt>{middle_reading}</rt></ruby>{tail}"


def meaning_html(senses):
    items = "".join(f"<li>{html.escape('; '.join(sense['gloss']), quote=False)}</li>" for sense in senses)
    return f'<div style="text-align: left;"><ol>{items}</ol></div>'


def manga_tag(title):
    """A manga's own tag (not anime::), so a manga and its anime don't get mixed up: manga::Berserk."""
    name = re.sub(r"[^\w]+", "_", re.sub(r"['’]", "", title or "")).strip("_")
    return f"manga::{name}" if name else "manga"


def show_tag(title):
    """Anki tags can't hold spaces, so "Frieren: Beyond Journey's End" becomes anime::Frieren_Beyond_Journeys_End."""
    name = re.sub(r"[^\w]+", "_", re.sub(r"['’]", "", title or "")).strip("_")
    return f"anime::{name}" if name else "anime"


def picture_for(picture, prefix):
    stamp = hashlib.md5(picture).hexdigest()[:12]
    kind = "gif" if picture.startswith(b"GIF8") else "png"  # anime lines can bring a GIF instead
    return {"data": base64.b64encode(picture).decode("ascii"), "filename": f"{prefix}_{stamp}.{kind}", "fields": [FIELDS["image"]]}


def build_note(deck, word, reading, senses, sentence, surface, picture_png, audio, translation="", line_audio=None,
               tag=GAME_TAG):
    """line_audio is the show's own recording of the sentence. It plays before the word's audio."""
    highlighted = sentence.replace(surface, f"<b>{surface}</b>", 1) if surface else sentence
    note = {
        "deckName": deck,
        "modelName": NOTE_TYPE,
        "fields": {
            FIELDS["word"]: word,
            FIELDS["meaning"]: meaning_html(senses),
            FIELDS["reading"]: ruby_reading(word, reading),
            FIELDS["sentence"]: highlighted,
            FIELDS["translation"]: translation,
        },
        "options": {"allowDuplicate": False, "duplicateScope": "deck"},
        "tags": tag if isinstance(tag, list) else [tag],
    }
    note["fields"] = {name: value for name, value in note["fields"].items() if name}
    first = tag[0] if isinstance(tag, list) else tag
    prefix = "koto_battle" if first == GAME_TAG else "anime" if first.startswith("anime") else "game"
    if picture_png and FIELDS["image"]:  # a word added from an episode's list can come without one
        note["picture"] = [picture_for(picture_png, prefix)]
    sounds = [sound for sound in (line_audio, audio) if sound]
    if sounds and FIELDS["audio"]:
        note["audio"] = [{
            "data": base64.b64encode(sound).decode("ascii"),
            "filename": f"{prefix}_{hashlib.md5(sound).hexdigest()[:12]}.mp3",
            "fields": [FIELDS["audio"]],
        } for sound in sounds]
    return note

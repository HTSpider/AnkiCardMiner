"""Step 3: split kana text into words using JMdict, with readings and meanings."""
import json
import sqlite3
import threading
from pathlib import Path

from paths import DATA, USER_DATA
MAX_WORD_LENGTH = 14
PUNCTUATION = set("「」『』【】、。！？♥ー…・：～〜♪♫（）()＜＞≪≫")
# One-letter words are only trusted if they are common grammar words.
ONE_LETTER_WORDS = set("はがをにでとのもやへかねよなぞわさ")

ROW_I = dict(zip("うくぐすつぬぶむる", "いきぎしちにびみり"))
ROW_A = dict(zip("うくぐすつぬぶむる", "わかがさたなばまら"))
ROW_E = dict(zip("うくぐすつぬぶむる", "えけげせてねべめれ"))
ROW_O = dict(zip("うくぐすつぬぶむる", "おこごそとのぼもろ"))
TE = {"う": "って", "つ": "って", "る": "って", "く": "いて", "ぐ": "いで", "す": "して", "ぬ": "んで", "ぶ": "んで", "む": "んで"}

AFTER_TE = ["", "いる", "います", "いた", "いました", "いて", "いない", "いません", "る", "た", "ます", "ない",
            "ください", "しまう", "しまった", "おく", "みる", "みて", "ね"]
AFTER_TA = ["", "ら", "り", "ろう"]
AFTER_I = ["ます", "ました", "ません", "ませんでした", "ましょう", "まして", "たい", "たかった", "たくない", "ながら", "なさい", "そう"]
AFTER_A = ["ない", "なかった", "なくて", "なければ", "なきゃ", "ず", "れる", "れた", "せる", "せた"]
AFTER_E = ["ば", "る", "た", "て", "ない", "ます", ""]
ADJECTIVE = ["く", "かった", "かったら", "くない", "くて", "ければ", "くなかった", "さ", "そう"]
# These spellings nearly always mean the grammar word, not e.g. は "tooth".
GRAMMAR_WORDS = {"は", "が", "を", "に", "で", "と", "の", "も", "や", "へ", "か", "ね", "よ", "な", "ぞ", "さ", "わ",
                 "て", "から", "まで", "より", "だけ", "ほど", "など", "よね", "だ", "です", "なら", "にも", "だが",
                 "ねー", "よー", "なあ"}
# Common endings that should never be cut up, e.g. なんでしょ is なん + でしょ.
GRAMMAR_PHRASES = {"でしょ", "でしょう", "でした", "だった", "だろう", "ですか", "んだ", "のだ", "です", "ってば", "ってばよ"}
PHRASE_BASE = {"でした": "です", "ですか": "です", "だった": "だ", "だろう": "だ", "ってばよ": "ってば"}
# Casual speech (shonen manga is full of it): sounds bent the way people really talk, tried as the standard word.
# すげえ = すごい, うっせえ = うるさい, 知らねー = 知らない, わかんねえ = わからない, しちまった = してしまった.
E_ROW, A_ROW, O_ROW = "えけげせぜてでねへべぺめれ", "あかがさざただなはばぱまら", "おこごそぞとどのほぼぽもろ"
I_ROW, U_ROW = "いきぎしじちぢにひびぴみり", "うくぐすずつづぬふぶぷむる"
SMALL_VOWELS = str.maketrans("ぁぃぅぇぉ", "あいうえお")
CASUAL_PENALTY = 0.7  # a word that only fits as casual speech counts for a little less than one written plainly
SMALL_KANA = set("っゃゅょぁぃぅぇぉッャュョァィゥェォ")
# The game's spaces separate phrases, and a phrase is normally one main word and then
# grammar endings. These penalties make the splitter prefer that pattern.
GRAMMAR_FIRST_PENALTY = 6
WORD_AFTER_GRAMMAR_PENALTY = 6
WHOLE_PHRASE_BONUS = 40
COMMON_UNLISTED = 4.0  # frequency given to a common word the frequency list doesn't have
COMMON_ENOUGH = 3.5
GRAMMAR_TYPES = {"prt", "cop", "cop-da", "aux", "aux-v", "conj", "suf"}
# A one-letter word can't outscore a real longer word just by being very frequent.
ONE_LETTER_SCORE = 3


def _verb_endings():
    """Maps a conjugated ending to the dictionary ending and word type it comes from."""
    table = {}

    def add(ending, base, kinds):
        table.setdefault(ending, []).append((base, kinds))

    def te_forms(te, base, kinds):
        ta = te[:-1] + ("た" if te.endswith("て") else "だ")
        for extra in AFTER_TE:
            add(te + extra, base, kinds)
        for extra in AFTER_TA:
            add(ta + extra, base, kinds)

    for base in ROW_I:
        kinds = ("v5",)
        te_forms(TE[base], base, kinds)
        for extra in AFTER_I:
            add(ROW_I[base] + extra, base, kinds)
        for extra in AFTER_A:
            add(ROW_A[base] + extra, base, kinds)
        for extra in AFTER_E:
            add(ROW_E[base] + extra, base, kinds)
        add(ROW_O[base] + "う", base, kinds)
    # Ichidan verbs such as たべる.
    kinds = ("v1",)
    te_forms("て", "る", kinds)
    for extra in AFTER_I + AFTER_A + ["よう", "れば", "られる", "させる"]:
        add(extra, "る", kinds)
    # する (attached to nouns such as ごうかく) and くる.
    for stem, base, kinds in (("し", "する", ("vs",)), ("き", "くる", ("vk",))):
        te_forms(stem + "て", base, kinds)
        for extra in AFTER_I:
            add(stem + extra, base, kinds)
    for ending, extra in (("し", AFTER_A), ("こ", AFTER_A)):
        base, kinds = ("する", ("vs",)) if ending == "し" else ("くる", ("vk",))
        for item in extra:
            add(ending + item, base, kinds)
    for form in ("する", "すれば", "しよう"):
        add(form, "する", ("vs",))
    for extra in ADJECTIVE:
        add(extra, "い", ("adj-i",))
    return table


VERB_ENDINGS = _verb_endings()


class Dictionary:
    def __init__(self, path=DATA / "jmdict.sqlite", names_path=USER_DATA / "names.json"):
        self._path = path  # what's new here starts with _: the app's page can call everything else on the app
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.names = set(json.loads(Path(names_path).read_text(encoding="utf-8")))
        self._cache = {}
        self._asking = threading.Lock()
        self._zipf = None  # every spelling's frequency, and every spelling there is, once _keep_lists has read them
        self._forms = None

    def _keep_lists(self):
        """Reads both lists into memory, so a count doesn't ask the database about every piece of every line.
        Until it's done, or if it can't, the database is asked as before."""
        # Its own connection, so words can be looked up meanwhile.
        db = sqlite3.connect(f"{Path(self._path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            zipf = dict(db.execute("SELECT form, zipf FROM frequency"))
            forms = {form for form, in db.execute("SELECT DISTINCT form FROM forms")}
        finally:
            db.close()
        self._zipf, self._forms = zipf, forms

    def rows(self, question, values):
        """One question to the database at a time: threads asking the same one at once get each other's answers."""
        with self._asking:
            return self.db.execute(question, values).fetchall()

    def _frequency(self, form):
        if self._zipf is not None:
            return self._zipf.get(form, 0.0)
        rows = self.rows("SELECT zipf FROM frequency WHERE form = ?", (form,))
        return rows[0][0] if rows else 0.0

    def _how_common(self, entry):
        """A score of about 1 (very rare) to 8 (very common)."""
        kana = self._frequency(entry["kana"][0])
        if not entry["kanji"]:
            return kana
        kanji = max(self._frequency(form) for form in entry["kanji"])
        # Words normally written in kana are counted by their kana spelling too.
        if any("uk" in sense["misc"] for sense in entry["senses"]):
            return max(kanji, kana)
        return kanji

    def exact(self, form):
        """All dictionary entries with this exact spelling, most likely first."""
        if form in self._cache:
            return self._cache[form]
        if self._forms is not None and form not in self._forms:
            return []
        rows = self.rows(
            "SELECT e.data, f.common, f.is_kana FROM forms f JOIN entries e ON e.id = f.entry WHERE f.form = ?",
            (form,),
        )
        entries = []
        for data, common, is_kana in rows:
            entry = json.loads(data)
            entry["common"] = bool(common)
            how = self._how_common(entry)
            # Compounds like 晩御飯 are often missing from the frequency list, which counts 晩 and 御飯 apart.
            if not how and common:
                how = COMMON_UNLISTED
            entry["zipf"] = how + (0.5 if common else 0)
            is_grammar = form in GRAMMAR_WORDS and any(
                pos in GRAMMAR_TYPES for sense in entry["senses"] for pos in sense["pos"]
            )
            entry["grammar"] = is_grammar
            # A rare reading of a common kanji word must not win, e.g. 大人 read as うし.
            entry["rank"] = (not is_grammar, -(entry["zipf"] + (2 if common else 0)), entry["id"])
            entries.append(entry)
        entries.sort(key=lambda entry: entry["rank"])
        self._cache[form] = entries
        return entries

    def lookup(self, text, casual=True):
        """Everything text could be, including conjugated forms (and, with casual, slang spellings of them)."""
        found, seen = [], set()

        def add(entries, surface_form):
            for entry in entries:
                if entry["id"] not in seen:
                    seen.add(entry["id"])
                    found.append({**entry, "matched": surface_form})

        if casual:
            for standard, adjective_only in _casual_forms(text):
                for entry in self.lookup(standard, casual=False):
                    if entry["id"] not in seen and (not adjective_only or _has_type(entry, "adj-i")):
                        seen.add(entry["id"])
                        found.append({**entry, "casual": standard})

        add(self.exact(text), text)
        if text in PHRASE_BASE:
            add(self.exact(PHRASE_BASE[text]), PHRASE_BASE[text])
        if all("ァ" <= letter <= "ヶ" for letter in text):
            hiragana = "".join(chr(ord(letter) - 0x60) for letter in text)
            add(self.exact(hiragana), hiragana)
        for size in range(min(len(text), 8), 0, -1):
            ending = text[-size:]
            for base_ending, kinds in VERB_ENDINGS.get(ending, ()):
                base = text[:-size] + base_ending
                if kinds == ("vs",) and base.endswith("する") and len(base) > 2:
                    noun = base[:-2]
                    add([e for e in self.exact(noun) if _has_type(e, "vs")], noun + "する")
                    continue
                add([e for e in self.exact(base) if _has_type(e, *kinds)], base)
        if text.endswith("ー") and len(text) > 1 and text[:-1] in GRAMMAR_WORDS:
            add(self.exact(text[:-1]), text[:-1])
        for variant in _long_vowel_variants(text):
            add(self.exact(variant), variant)
        found.sort(key=lambda entry: entry["rank"])
        return found

    def split(self, chunk, spaced=True):
        """Choose the best way to cut one space-free piece of text into words.
        spaced: the text used spaces between phrases, like the 2DS games. Unspaced text (subtitles, manga, books)
        has whole sentences as one chunk, where a word after a particle is normal, so it isn't penalised there."""
        START, AFTER_WORD, AFTER_GRAMMAR = 0, 1, 2
        size = len(chunk) + 1
        # best[position][state] = (score, word, previous state)
        best = [[(float("-inf"), None, None) for _ in range(3)] for _ in range(size)]
        best[0][START] = (0, None, None)
        for start in range(len(chunk)):
            for state in (START, AFTER_WORD, AFTER_GRAMMAR):
                so_far = best[start][state][0]
                if so_far == float("-inf"):
                    continue
                for end in range(start + 1, min(len(chunk), start + MAX_WORD_LENGTH) + 1):
                    score, item = self._candidate(chunk[start:end])
                    if item is None:
                        continue
                    # The game put spaces around this, so one word filling it is very likely.
                    if start == 0 and end == len(chunk) and item["kind"] == "word" and not self._is_word_plus_particle(chunk):
                        score = max(score, 0) + WHOLE_PHRASE_BONUS
                    if item["kind"] == "punctuation":
                        next_state = START
                    elif item["text"] in GRAMMAR_WORDS or item["text"] in GRAMMAR_PHRASES:
                        next_state = AFTER_GRAMMAR
                        if state == START:
                            score -= GRAMMAR_FIRST_PENALTY
                    else:
                        next_state = AFTER_WORD
                        if state == AFTER_GRAMMAR and spaced:
                            score -= WORD_AFTER_GRAMMAR_PENALTY
                    if so_far + score > best[end][next_state][0]:
                        best[end][next_state] = (so_far + score, item, state)
        position = len(chunk)
        state = max((START, AFTER_WORD, AFTER_GRAMMAR), key=lambda s: best[position][s][0])
        words = []
        while position > 0:
            _, item, previous = best[position][state]
            words.append(item)
            position -= len(item["text"])
            state = previous
        return words[::-1]

    def _is_word_plus_particle(self, chunk):
        """きょうが is far more likely to be きょう + が than the rare word 恭賀."""
        if len(chunk) < 3:
            return True
        if chunk[-1] not in ONE_LETTER_WORDS:
            return False
        entries = self.lookup(chunk[:-1])
        return bool(entries) and entries[0]["zipf"] >= COMMON_ENOUGH

    def _candidate(self, text):
        if len(text) == 1 and text in PUNCTUATION:
            return 0, {"text": text, "kind": "punctuation", "entries": []}
        if text in self.names or (text.endswith("ー") and text[:-1] in self.names):
            return len(text) ** 2 * 8, {"text": text, "kind": "name", "entries": self.lookup(text)}
        if text.startswith("ー"):
            return 0, None
        # No word starts with a small っ/ゃ/ゅ/ょ (やったー is never や + ったー). A lone one stays possible as a leftover.
        if len(text) > 1 and text[0] in SMALL_KANA:
            return 0, None
        if text.isascii() and text.isdigit():
            # Digits stay together as one number, and aren't dictionary words.
            return len(text) ** 2 * 8, {"text": text, "kind": "number", "entries": []}
        entries = self.lookup(text)
        if text in GRAMMAR_PHRASES and entries:
            return len(text) ** 2 * 6, {"text": text, "kind": "word", "entries": entries}
        if not entries:
            if len(text) == 1:
                return -6, {"text": text, "kind": "unknown", "entries": []}
            # Sound words such as ぽわっと are often unlisted, but they should stay whole.
            if len(text) == 4 and text.endswith("っと") and all("ぁ" <= letter <= "ん" for letter in text):
                return 12, {"text": text, "kind": "unknown", "entries": []}
            # An unlisted katakana run is probably one new word, so keep it whole.
            if len(text) >= 3 and all("ァ" <= letter <= "ヶ" or letter == "ー" for letter in text):
                return len(text) * 3, {"text": text, "kind": "unknown", "entries": []}
            return 0, None
        item = {"text": text, "kind": "word", "entries": entries}
        if len(text) == 1:
            return (ONE_LETTER_SCORE if text in ONE_LETTER_WORDS else -3), item
        # A word that only fits as casual speech counts for a little less, even when a plain word with the same
        # spelling is also listed (いてん: 居る as a contraction of いている beat the plain 移転 at full strength).
        weight = max(entries[0]["zipf"] - 2, 0.5)
        if entries[0].get("casual"):
            plain = [max(entry["zipf"] - 2, 0.5) for entry in entries if not entry.get("casual")]
            weight = max([weight * CASUAL_PENALTY] + plain)
        score = len(text) ** 2 * weight
        # Katakana runs are normally one word, so don't chop them into smaller words.
        if len(text) >= 3 and all("ァ" <= letter <= "ヶ" or letter == "ー" for letter in text):
            score *= 2
        return score, item


def _has_type(entry, *kinds):
    for sense in entry["senses"]:
        for pos in sense["pos"]:
            if any(pos.startswith(kind) for kind in kinds):
                return True
    return False


def _casual_forms(text):
    """Standard spellings casual text could be, as (spelling, only an adjective fits). Empty for most text."""
    if len(text) < 2 or not any("ぁ" <= letter <= "ん" for letter in text):
        return []
    plain = text.translate(SMALL_VOWELS)  # やべぇ -> やべえ
    starts = {plain}
    if "っせ" in plain:
        starts.add(plain.replace("っせ", "るせ"))  # うっせえ -> うるせえ
    for start in list(starts):
        for after in ("な", "ね"):  # わかんない, すんな: ん for ら or る
            if "ん" + after in start[1:]:
                starts.add(start.replace("ん" + after, "ら" + after))
                starts.add(start.replace("ん" + after, "る" + after))
    out = {}
    for start in starts:
        if start != text:
            out.setdefault(start, False)
        # すげえ / やべー / うるせえ / 知らねえ: an "e" sound drawn out = "ai" or "oi" (ない, すごい, うるさい).
        body = start.rstrip("ーえ")
        drawn = len(body) < len(start)
        if len(body) >= 1 and body[-1] in E_ROW and (drawn or len(body) >= 2):
            n = E_ROW.index(body[-1])
            for row in (A_ROW, O_ROW):
                out.setdefault(body[:-1] + row[n] + "い", not drawn)  # a bare うっせ has to be an adjective
        # わりい / さみー: "ui" said as "ii" (わるい, さむい).
        body = start.rstrip("ーい")
        if len(body) >= 1 and len(body) < len(start) and body[-1] in I_ROW:
            out.setdefault(body[:-1] + U_ROW[I_ROW.index(body[-1])] + "い", True)
        # しちまう / しちゃった / 飲んじゃう: てしまう, でしまう.
        for short, full in (("ちま", "てしま"), ("じま", "でしま")):
            if short in start:
                out.setdefault(start.replace(short, full), False)
        for short, full in (("ちゃ", "てしま"), ("じゃ", "でしま")):
            at = start.find(short)
            if at > 0 and start[at + 2:at + 3] in ("う", "っ", "お", "え"):
                out.setdefault(start[:at] + full + start[at + 2:], False)
        # してん / やってん: ている said as てん.
        if start.endswith(("てん", "でん")) and len(start) > 2:
            out.setdefault(start[:-1] + "る", False)
    out.pop(text, None)
    return list(out.items())


def _long_vowel_variants(text):
    """そーだ can mean そうだ, and ねー can mean ね."""
    if "ー" not in text or not any("ぁ" <= letter <= "ん" for letter in text):
        return []
    variants = [text.replace("ー", "")]
    for vowel in "あいうえお":
        variants.append(text.replace("ー", vowel))
    return variants


def split_sentence(lines):
    """Lines of (letter or None for a space). Returns (speaker, sentence, words)."""
    # Lines begin with blank squares in the game's grid, so strip those first.
    texts = ["".join(letter if letter else " " for letter in line).strip() for line in lines]
    speaker = None
    if len(texts) >= 2 and texts[1].startswith("「") and not texts[0].startswith("「"):
        speaker, texts = texts[0].strip(), texts[1:]
    return speaker, texts


def analyse(dictionary, lines):
    speaker, texts = split_sentence(lines)
    words = []
    # Spaced between phrases (the 2DS games) or not (subtitles, manga, books, most Thor games): see split().
    spaced = any(len(text.split()) > 1 for text in texts)
    for text in texts:
        for chunk in text.split():
            words.extend(dictionary.split(chunk, spaced))
    # コ straight after a number is the counter: 20コ means "20 of something".
    for previous, word in zip(words, words[1:]):
        if previous["kind"] == "number" and word["text"] in ("コ", "こ"):
            word["entries"] = sorted(word["entries"], key=lambda entry: "個" not in entry["kanji"])
    return speaker, "".join(texts).replace(" ", ""), words


KANJI_SWAP_MIN_LENGTH = 3# short kana words are too ambiguous, e.g. なん could be 何 or 難


def with_kanji(words, chosen=None):
    """Kana-only text confuses translators, so swap in kanji for plain, unconjugated words."""
    chosen = chosen or {}
    parts = []
    for word in words:
        if word["text"] in chosen:
            parts.append(chosen[word["text"]])
            continue
        entry = word["entries"][0] if word["entries"] else None
        plain = (
            word["kind"] == "word"
            and entry is not None
            and entry["kanji"]
            and not entry.get("grammar")
            and "uk" not in entry["senses"][0]["misc"]
            and word["text"] in entry["kana"]
            and len(word["text"]) >= KANJI_SWAP_MIN_LENGTH
        )
        parts.append(entry["kanji"][0] if plain else word["text"])
    return "".join(parts)


def describe(entry):
    """A short word, reading and meaning for showing to the player."""
    reading = entry["kana"][0]
    normally_kana = entry.get("grammar") or "uk" in entry["senses"][0]["misc"]
    word = entry["kanji"][0] if entry["kanji"] and not normally_kana else reading
    meaning = "; ".join(entry["senses"][0]["gloss"][:3])
    return word, reading, meaning

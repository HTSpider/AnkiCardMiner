"""An episode's Japanese lines as words to count: names left out, and pieces of words put back together.

The splitting itself (words.py) is shared with the games, manga and the phone, so it stays as it is."""
import copy
import re

from subtitles import tidy
from words import GRAMMAR_PHRASES, GRAMMAR_WORDS, ROW_I, analyse

NAME = "[一-鿿々]{1,4}|[ァ-ヶー]{2,8}"
HONORIFIC = re.compile(f"({NAME})(さん|くん(?!だ|です|じゃ|の)|君|ちゃん|様|さま|先輩|先生)")
LABEL = re.compile(r"[(（]([^()（）]{1,12})[)）]")  # who is speaking, like （太郎）
RARE = 4.0  # a dictionary word less common than this (zipf) can still be somebody's name, like 早乙女
STEM_ENDS = {end: base for base, end in ROW_I.items()}
PARTICLES = ("を", "か", "も", "まで", "たち")  # 何を, 誰か and 今まで count as 何, 誰 and 今
NUMBER = re.compile(r"[0-9０-９]*")
NUMERAL = re.compile(r"[0-9０-９一二三四五六七八九十百千万億兆]+")
KANJI_NUMBER = re.compile(r"[二三四五六七八九十百千]+(?=[^日人])")  # 二日 and 二人 are words of their own


def names_in(texts, dictionary):
    """Speaker labels, and what comes before さん and the like, when they aren't words. A rare word is also a name when
    it's said with ちゃん or くん (雫ちゃん), or right beside a name (早乙女 in 早乙女芽亜里): 女将さん is just a word."""
    raw = "\n".join(texts)
    raw = re.sub(r"[(（][぀-ヿー・]+[)）]", lambda m: m[0] if re.search("[ァ-ヶ]", m[0]) else "", raw)  # readings
    labels = [re.sub(r"(たち|[Ａ-Ｚ０-９A-Z0-9])+$", "", part) for label in LABEL.findall(raw) for part in re.split("[･・、]", label)]
    labels = [part for part in labels if re.fullmatch(NAME, part)]
    called = HONORIFIC.findall(raw)
    unlisted = {name for name in labels + [name for name, _ in called] if not dictionary.exact(name) and not _described(dictionary, name)}
    names = set(unlisted)
    for word, honorific in set(called):
        entries = dictionary.exact(word)
        if entries and dictionary._frequency(word) < RARE:
            beside = any(len(name) > 1 and (word + name in raw or name + word in raw) for name in unlisted)
            familiar = honorific in ("ちゃん", "くん", "君") and not any(entry["common"] for entry in entries)
            if beside or familiar:
                names.add(word)
    return names


def _described(dictionary, text):
    """村人皆 and 常連患者 are words said together before さん, not somebody's name."""
    parts = [text[:-1], text[-1]] if text.endswith("皆") else [text[:2], text[2:]] if len(text) == 4 else []
    return bool(parts) and all(dictionary.exact(part) for part in parts) and dictionary._frequency(parts[1]) >= RARE


def words_in(lines, dictionary, names, between=lambda: None):
    """(line, entry, surface) for every dictionary word said. `names` are left out for this episode only.
    `between` is called before each piece of a line, so a long count can give way."""
    view = copy.copy(dictionary)
    view.names = names
    for line in lines:
        for piece in tidy(line["text"]).split():  # a space in subtitles is a pause, not the 2DS games' phrase break
            between()
            _, _, words = analyse(view, [list(piece)])
            for word, after in zip(words, words[1:] + [None]):
                if word["kind"] == "word":
                    entry = _whole(view, word, after)
                    if entry:
                        yield line, entry, word["text"]


def _whole(dictionary, word, after):
    """The entry to count for a word, or None if it isn't one worth counting."""
    entry, text = word["entries"][0], word["text"]
    pos = entry["senses"][0]["pos"]
    # ２枚 is 枚 with a number, and ２００ or 二百 is only a number.
    rest = text[NUMBER.match(text).end():]
    if not rest or NUMERAL.fullmatch(rest) or (entry["kanji"] and NUMERAL.fullmatch(entry["kanji"][0])):
        return None
    if rest != text:
        return _first(dictionary, rest)
    if dictionary._frequency(text) == 0:
        number = KANJI_NUMBER.match(text)
        counter = _first(dictionary, text[number.end():]) if number else None
        if counter and any("ctr" in sense["pos"] for sense in counter["senses"]):
            return counter
        for particle in PARTICLES:
            if text.endswith(particle) and re.search("[一-鿿]", text[:-len(particle)]):
                return _first(dictionary, text[:-len(particle)]) or entry
        if "exp" in pos and not re.search("[一-鿿]", text):
            return None  # じゃない and しかない, which the dictionary writes with 無い
    # 持ち in 持ち歩いて and 負け in 負けちゃった are the verb, cut off by what follows.
    if after and after["kind"] != "punctuation" and after["text"] not in GRAMMAR_WORDS | GRAMMAR_PHRASES:
        return verb_of(dictionary, entry, text) or entry
    return entry


def _first(dictionary, text):
    return next(iter(dictionary.lookup(text)), None) if text else None


def verb_of(dictionary, entry, stem):
    """The verb a noun like 分かり or 伝え is the stem of, or None."""
    pos = entry["senses"][0]["pos"]
    if "n" not in pos or "adj-na" in pos or stem not in entry["kanji"]:
        return None
    bases = [(stem + "る", "v1")] + ([(stem[:-1] + STEM_ENDS[stem[-1]], "v5")] if stem[-1] in STEM_ENDS else [])
    found = [{**entry, "matched": base} for base, kind in bases for entry in dictionary.exact(base)
             if any(pos.startswith(kind) for sense in entry["senses"] for pos in sense["pos"])]
    return min(found, key=lambda entry: entry["rank"], default=None)

"""How sentences are cut into words (miner/words.py; the phone's Words.java must agree, see test_parity.py).

Unspaced text (anime subtitles, manga, book pages, Thor lines) used to get the 2DS games' phrase rules, which punish
any word straight after a particle. With a casual reading at full strength on top, きょうはいいてんきです came out as
きょう|はい|いてん|き (いてん read as a contraction of いている). Found 2026-11-27.
Run: .venv\\Scripts\\python.exe tests\\test_splits.py
"""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import tempfile
from pathlib import Path

import words

names = Path(tempfile.mkdtemp()) / "names.json"
names.write_text("[]", encoding="utf-8")
dictionary = words.Dictionary(names_path=names)

CASES = [
    # Unspaced: a particle then a word is normal Japanese.
    ("きょうはいいてんきですね", "きょう|は|いい|てんき|です|ね"),
    ("ねこがいすのうえでねている", "ねこ|が|いす|の|うえ|で|ねている"),
    ("これはわたしのかさです", "これ|は|わたし|の|かさ|です"),
    ("ぼくはきのうほんをよんだ", "ぼく|は|きのう|ほん|を|よんだ"),
    # Casual speech still found when it's the only sensible reading.
    ("なにしてんの？はやくこいよ！", "なに|してん|の|？|はやく|こい|よ|！"),
    ("そんなことしらねえよ", "そんな|こと|しらねえ|よ"),
    # No word starts with a small っ/ゃ/ゅ/ょ.
    ("すごーい！ほんとうにやったー！", "すごーい|！|ほんとうに|やった|ー|！"),
    # Spaced like the 2DS games: each space-separated phrase keeps the phrase rules.
    ("よつばは きのう おとうさんと うみに いった。", "よつば|は|きのう|おとうさん|と|うみ|に|いった|。"),
    ("わたしはがっこうにいきました", "わたし|は|がっこう|に|いきました"),
]

failures = 0
for text, want in CASES:
    _, _, found = words.analyse(dictionary, [[c if c != " " else None for c in text]])
    got = "|".join(w["text"] for w in found)
    ok = got == want
    failures += not ok
    print(("OK   " if ok else "FAIL ") + text + ("" if ok else f"\n     got  {got}\n     want {want}"))
print(f"\n{len(CASES) - failures} of {len(CASES)} passed")
sys.exit(1 if failures else 0)

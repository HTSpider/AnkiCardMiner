"""Tests the second look at a manga's words and grammar, with Claude's answers made up. Nothing is asked and nothing goes to Anki."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner

import ai
import anki
import manga_grammar
import twice

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, "" if passed else detail)


asked = []
def answers(*replies):
    """Each question gets the next of these, by what it's for."""
    asked.clear()
    left = list(replies)
    def ask(system, prompt, model, extra=(), timeout=None):
        asked.append((system, prompt, extra))
        return {"structured_output": left.pop(0), "total_cost_usd": 1}
    ai._ask = ask


def entry(word, kana, *glosses):
    return {"kanji": [word], "kana": [kana], "senses": [{"gloss": [gloss]} for gloss in glosses]}


def word(text, kana, meaning, found, *glosses, **more):
    return {"word": text, "reading": kana, "meaning": meaning, "found": found, "printed": found, "picture": b"p", "entries": [entry(text, kana, *glosses)], **more}


words = [word("渡す", "わたす", "to hand over", "渡せ", "to hand over", "to build across"), word("高い", "たかい", "tall", "高い", "high", "expensive"), word("考", "こう", "filial piety", "考", "thought"),
         word("一途", "いっと", "single-minded", "一途", "single-minded"), word("木", "き", "tree", "木", "tree"), word("火影", "ほかげ", "the Hokage", "火影", "firelight", special=True), word("虫", "むし", "pest", "虫", "insect")]
def blind(number, printed, base, reading, **more):
    return {"number": number, "printed": printed, "clear": True, "alone": True, "misprint": False, "base": base, "reading": reading, "name": False, "meaning": "m", **more}
answers({"words": [blind(0, "巻物を 渡せ", "渡す", "ワタス"), blind(1, "値段が高い", "高い", "たかい"), blind(2, "考", "孝", "こう", misprint=True), blind(3, "一途", "一途", "いちず"),
                   blind(4, "木の葉", "木", "き", alone=False), blind(5, "火影", "火影", "ほかげ"), blind(6, "忠", "虫", "むし")]},
        {"words": [{"number": 0, "agree": True, "senses": [0], "meaning": "to hand over", "sure": True}, {"number": 1, "agree": False, "senses": [1], "meaning": "expensive", "sure": True},
                   {"number": 2, "agree": True, "senses": [], "meaning": "the Hokage, the village's leader", "sure": True}]})
out, cost = twice.words("Made up", words)
check("one both agree on stays, with the dictionary's meaning", out[0] == {}, out)
check("another sense, a misprint, another reading, a piece of a word and one that isn't printed are out", all("out" in out[n] for n in (1, 2, 3, 4, 6)), out)
check("the manga's own word keeps its own meaning", out[5] == {"meaning": "the Hokage, the village's leader"}, out)
check("the second look isn't told what the first said", "hand over" not in str(asked[0][1]) and "わたす" not in str(asked[0][1]), asked[0][1])
check("the third is told both", "to hand over" in str(asked[1][1]) and "わたす" in str(asked[1][1]))

def note(pattern, in_line, near=""):
    return {"pattern": pattern, "in_line": in_line, "meaning": "first meaning", "how": "h", "explanation": "x", "english": "e", "picture": b"p", "near": near}
def judged(number, **more):
    return {"number": number, "agree": True, "reference": "https://bunpro.jp/grammar_points/x", "right": True, "pattern": "〜ろ", "meaning": "a blunt command", "how": "h2", "explanation": "x2", "english": "e2", "card": "no", "why": "", **more}
point = {"pattern": "〜ろ", "meaning": "order", "how": "h", "does": "d"}
notes = [note("〜ろ", "やめろ"), note("〜だろ", "やめろ"), note("〜か", "知るか"), note("〜ぞ", "行くぞ"), note("〜な", "渡すな"), note("〜より", "里より"), note("〜さ", "いいさ")]
seen = [{"number": n, "printed": printed, "there": True, "points": points} for n, (printed, points) in enumerate((("やめろ！", [point]), ("やめろ", [point]), ("知るか", []), ("行く", [point]), ("渡すな", [point]), ("里より", [point]), ("いいさ", [point])))]
answers({"notes": seen}, {"notes": [judged(0), judged(1, agree=False, why="another point"), judged(2, reference="https://example.com/x"), judged(3), judged(4, right=False)]},
        {"notes": [{"number": 0, "wrong": False, "unclear": False, "what": "", "english": "e3"}, {"number": 1, "wrong": True, "unclear": False, "what": "the speaker", "english": ""}]})
out, cost = twice.grammar("Made up", notes)
check("a point all of them agree on is shown as it was put right", out[0].get("meaning") == "a blunt command" and out[0]["printed"] == "やめろ！" and out[0]["english"] == "e3", out)
check("not agreed, no grammar seen, not printed, no reference, failed the last look and not right are out", all("out" in out[n] for n in range(1, 7)), out)
check("the second teacher isn't told the note", "first meaning" not in str(asked[0][1]))
check("only the reference sites can be opened", "WebFetch(domain:bunpro.jp)" in str(asked[1][2]) and "--tools" in asked[1][2] and "--tools" not in asked[0][2])

def deck(action, **_):
    field = lambda value: {"value": value}
    return [1, 2] if action == "findNotes" else [{"noteId": n, "fields": {anki.FIELDS["word"]: field(front), anki.FIELDS["meaning"]: field("<b>m</b>"), anki.FIELDS["sentence"]: field("s")}} for n, front in ((11, "〜てしまう"), (12, "しか"))]
anki.ask = deck
found = {"in_line": "a", "meaning": "m", "how": "h", "explanation": "x", "english": "e"}
answers({"points": [{**found, "pattern": "〜しかない", "bubbles": [1], "have": [], "near": [1]}, {**found, "pattern": "〜ちゃう", "bubbles": [0, 2, 9], "have": [0, 2], "near": []}, {**found, "pattern": "x", "bubbles": [7], "have": [], "near": []}]})
points = manga_grammar.find("Made up", 2, ["a", "b", "c"], [{"pattern": "〜ちゃう", "meaning": "m"}])
check("most used first, with the card that has it or may have it", [(p["pattern"], p["uses"], p["card"]["note"], p["card"]["sure"], p["before"]) for p in points] == [("〜ちゃう", 2, 11, True, 0), ("〜しかない", 1, 12, False, None)], points)
twice.grammar = lambda title, items: ({0: {"pattern": "p", "card": "same"}, 1: {"pattern": "q", "card": "same"}}, 0)
check("with the bubbles around it", points[0]["around"] == "a / b / c", points)
check("sure only when both say it's the same card", [n["card"]["kind"] for n in manga_grammar.check("Made up", [{**p, "picture": b""} for p in points])] == ["have", "near"])

print("All passed." if not failures else f"{failures} failed.")
sys.exit(bool(failures))

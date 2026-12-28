"""The phone/Thor app's Words.java is a line-for-line copy of miner/words.py. This runs both on the same sentences
and checks they cut them into the same words with the same top dictionary entries, so the copies can't drift apart
without anyone noticing.

Words.java runs on the PC: it's compiled with small stand-ins for Android's database and JSON classes
(tests/parity/stubs), and its database questions are answered here from the same data/jmdict.sqlite.
Needs a JDK (javac); it looks in JAVA_HOME, then C:/Program Files/Microsoft/jdk-*.
Run: .venv\\Scripts\\python.exe tests\\test_parity.py
"""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import words

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent / "parity"
JAVA_SOURCE = ROOT / "thor-app/app/src/main/java/app/ankicardminer/thor/Words.java"

# Plain sentences, conjugations, casual speech, katakana, long vowels, numbers with コ, names-free speaker lines.
SENTENCES = [
    "きょうはいいてんきですね。",
    "わたしはがっこうにいきました。",
    "たべたくないけど、たべなきゃ。",
    "なにしてんの？はやくこいよ！",
    "すごーい！ほんとうにやったー！",
    "コンビニでアイスをかってきた",
    "りんごを20コください",
    "あした、ともだちとえいがをみにいくつもりだ",
    "そんなことしらねえよ",
    "べんきょうしなければならない",
    "かれはもうかえってしまったらしい",
    "ちょっとまってください",
    "よつばは きのう おとうさんと うみに いった。",
    "勉強しても、全然わからない。",
    "先生\n「宿題を忘れないでくださいね」",
    "ポケモンセンターへようこそ！",
    "おかあさん、ごはんまだ？",
    "これはおいしそうだな",
    "いっしょにあそぼうよ",
    "だいじょうぶだって、しんぱいすんな",
    "ねこがいすのうえでねている",
    "これはわたしのかさです",
    "ぼくはきのうほんをよんだ",
    "すごーい！ほんとうにやったー！",
]


def find_javac():
    names = ["javac.exe", "javac"]
    homes = [os.environ.get("JAVA_HOME", "")] + sorted(glob.glob("C:/Program Files/Microsoft/jdk-*"), reverse=True)
    for home in homes:
        for name in names:
            path = Path(home) / "bin" / name
            if home and path.exists():
                return path
    found = shutil.which("javac")
    return Path(found) if found else None


def pc_copy_of_words_java(target):
    """Words.java with its Android-only constructor (unpacking the dictionary from the app) swapped for one that takes
    a database. Everything that cuts sentences into words is left exactly as it is."""
    source = JAVA_SOURCE.read_text(encoding="utf-8")
    constructor = re.compile(r"    private Words\(Context context\) throws IOException \{.*?names\.addAll\(Local\.names\(context\)\);\n    \}", re.S)
    source, swapped = constructor.subn("    Words(SQLiteDatabase db) {\n        this.db = db;\n    }", source)
    if swapped != 1:
        raise SystemExit("Words.java's constructor changed shape; update pc_copy_of_words_java in this test.")
    source = source.replace("instance = new Words(context.getApplicationContext());", 'throw new IOException("PC test copy");')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")


def python_words(dictionary, text):
    lines = [[letter if letter != " " else None for letter in line] for line in text.split("\n")]
    _, _, found = words.analyse(dictionary, lines)
    return [{"text": w["text"], "kind": w["kind"], "ids": [e["id"] for e in w["entries"][:3]]} for w in found]


def main():
    javac = find_javac()
    if not javac:
        print("SKIP: no JDK found (set JAVA_HOME).")
        return 0
    java = javac.with_name(javac.name.replace("javac", "java"))
    work = Path(tempfile.mkdtemp(prefix="parity-"))
    try:
        pc_copy_of_words_java(work / "src/app/ankicardminer/thor/Words.java")
        sources = [str(p) for p in HERE.joinpath("stubs").rglob("*.java")] + [str(work / "src/app/ankicardminer/thor/Words.java"), str(HERE / "WordsRunner.java")]
        built = subprocess.run([str(javac), "-encoding", "UTF-8", "-nowarn", "-d", str(work / "out")] + sources, capture_output=True, text=True)
        if built.returncode:
            print(built.stdout + built.stderr)
            print("FAIL: Words.java didn't compile against the stand-ins")
            return 1

        db = sqlite3.connect(ROOT / "data/jmdict.sqlite")
        names = work / "names.json"
        names.write_text("[]", encoding="utf-8")  # no character names on either side, so both start equal
        dictionary = words.Dictionary(names_path=names)
        runner = subprocess.Popen([str(java), "-Dfile.encoding=UTF-8", "-cp", str(work / "out"), "app.ankicardminer.thor.WordsRunner"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)

        def java_words(text):
            runner.stdin.write("S\t" + text.replace("\n", "\u2028") + "\n")  # one line per sentence; WordsRunner puts the breaks back
            runner.stdin.flush()
            while True:
                line = runner.stdout.readline()
                if not line:
                    raise SystemExit("Words.java stopped: " + runner.stderr.read())
                kind, _, rest = line.rstrip("\n").partition("\t")
                if kind == "Q":
                    sql, _, args = rest.partition("\t")
                    rows = db.execute(json.loads(sql), json.loads(args)).fetchall()
                    runner.stdin.write(json.dumps([list(r) for r in rows], ensure_ascii=False) + "\n")
                    runner.stdin.flush()
                elif kind == "R":
                    return json.loads(rest)

        failures = 0
        for text in SENTENCES:
            py = python_words(dictionary, text)
            jv = java_words(text)
            if py == jv:
                print(f"OK   {text!r}: {' | '.join(w['text'] for w in py)}")
                continue
            failures += 1
            print(f"DIFF {text!r}")
            print("     PC    :", " | ".join(f"{w['text']}({w['kind']}){w['ids'][:1]}" for w in py))
            print("     phone :", " | ".join(f"{w['text']}({w['kind']}){w['ids'][:1]}" for w in jv))
        runner.stdin.close()
        runner.wait(timeout=10)
        print(f"\n{len(SENTENCES) - failures} of {len(SENTENCES)} sentences match")
        return 1 if failures else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

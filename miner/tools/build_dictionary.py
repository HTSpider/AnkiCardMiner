"""Turns the downloaded JMdict file into data/jmdict.sqlite for fast lookups."""
import json
import sqlite3
import sys
import zipfile
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[2] / "data" / "jmdict.sqlite"


def main(zip_path):
    with zipfile.ZipFile(zip_path) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".json"))
        data = json.loads(archive.read(name).decode("utf-8"))

    DATABASE.unlink(missing_ok=True)
    db = sqlite3.connect(DATABASE)
    db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, data TEXT)")
    db.execute("CREATE TABLE forms (form TEXT, entry INTEGER, common INTEGER, is_kana INTEGER)")
    for word in data["words"]:
        entry = int(word["id"])
        senses = [
            {
                "pos": sense["partOfSpeech"],
                "gloss": [gloss["text"] for gloss in sense["gloss"] if gloss["lang"] == "eng"],
                "misc": sense.get("misc", []),
            }
            for sense in word["sense"]
        ]
        kanji = [k["text"] for k in word["kanji"]]
        kana = [k["text"] for k in word["kana"]]
        db.execute(
            "INSERT INTO entries VALUES (?, ?)",
            (entry, json.dumps({"id": entry, "kanji": kanji, "kana": kana, "senses": senses}, ensure_ascii=False)),
        )
        for form in word["kanji"]:
            db.execute("INSERT INTO forms VALUES (?, ?, ?, 0)", (form["text"], entry, int(form["common"])))
        for form in word["kana"]:
            db.execute("INSERT INTO forms VALUES (?, ?, ?, 1)", (form["text"], entry, int(form["common"])))
    db.execute("CREATE INDEX forms_form ON forms (form)")
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    db.close()
    print(f"Built {DATABASE} with {count} words, version {data.get('version')}, dictionary date {data.get('dictDate')}")


main(sys.argv[1])

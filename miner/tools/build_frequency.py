"""Copies wordfreq's Japanese word list into data/jmdict.sqlite. Only needs running once."""
import math
import sqlite3
from pathlib import Path

from wordfreq import get_frequency_dict

db = sqlite3.connect(Path(__file__).resolve().parents[2] / "data" / "jmdict.sqlite")
db.execute("DROP TABLE IF EXISTS frequency")
db.execute("CREATE TABLE frequency (form TEXT PRIMARY KEY, zipf REAL)")
words = get_frequency_dict("ja", wordlist="best")
db.executemany(
    "INSERT OR REPLACE INTO frequency VALUES (?, ?)",
    ((word, math.log10(value) + 9) for word, value in words.items() if value > 0),
)
db.commit()
print("Frequency list:", db.execute("SELECT COUNT(*) FROM frequency").fetchone()[0], "words")
for form in ("試験", "私見", "先生", "先制", "今日", "京", "は", "おいで"):
    row = db.execute("SELECT zipf FROM frequency WHERE form = ?", (form,)).fetchone()
    print(f"  {form}: {row[0]:.2f}" if row else f"  {form}: not listed")
db.close()

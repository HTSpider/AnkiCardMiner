"""The real manga reader on drawn pages, with the internet cut off. Heavy: it loads the model.
Run: .venv\\Scripts\\python.exe tests\\test_manga_reader.py
"""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import socket
import time

tried = []


def cut_off(*args, **kwargs):
    tried.append(args[:1])
    raise OSError("no internet in this test")


socket.getaddrinfo = socket.create_connection = cut_off
socket.socket.connect = cut_off

import manga_page
from manga_drawing import draw_page
from manga_reader import MangaReader

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail if not passed else "")


reader = MangaReader()
began = time.monotonic()
reader._wait(180, download=False)
print(f"ready in {time.monotonic() - began:.1f} s")
check("it loads without going online", not tried, tried)

said = [["雨がじゃんじゃん", "降ってきた"], ["はい"], ["傘を忘れたから", "迎えに来て"], ["ねえねえねえ"]]
page, boxes = draw_page([(620, 60, said[0]), (150, 90, said[1]), (420, 500, said[2]), (640, 900, said[3])])
began = time.monotonic()
found = manga_page.read_page(page, reader._read_sure)
print(f"page read in {time.monotonic() - began:.1f} s")
check("every bubble is right, repeats too, and nothing is made up", [b["text"] for b in found] == ["".join(text) for text in said], [b["text"] for b in found])
check("a page with no speech has none", manga_page.read_page(draw_page([])[0], reader._read_sure) == [])

# A tap is read exactly as manga-ocr reads it by itself, before and after a page.
crops = [page.crop(tuple(v + pad for v, pad in zip(box, (-10, -10, 10, 10)))) for box in boxes]
alone = [reader.model(crop) for crop in crops]
tidy = lambda text: text.replace("!", "！").replace("?", "？").replace(".", "．").replace("．．．", "…").strip()
check("taps read as before", [reader.read(crop) for crop in crops] == [tidy(text) for text in alone])
check("and the reader's own settings are untouched", reader.model.model.generation_config.no_repeat_ngram_size == 3)

print("\nAll passed" if not failures else f"\n{failures} failed")
sys.exit(bool(failures))

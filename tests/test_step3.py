"""Step 3 test: screenshot to word list for every dialogue screenshot."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
from pathlib import Path

from PIL import Image

from capture import find_dialogue_box
from font_labels import ALL_LABELS
from font_match import load_font, read_text
from words import Dictionary, analyse, describe

HERE = Path(__file__).parent
letters, squares = load_font(_Path(__file__).resolve().parent.parent / "user-data" / "font.npz")
dictionary = Dictionary()

seen_lines = set()
for name, truth in ALL_LABELS.items():
    if truth in seen_lines:
        continue
    seen_lines.add(truth)
    image = Image.open(HERE / "test_images" / name)
    lines = read_text(image, find_dialogue_box(image), letters, squares)
    plain = [[cell[0] if cell else None for cell in line] for line in lines]
    speaker, sentence, words = analyse(dictionary, plain)
    print(f"\n{'[' + speaker + '] ' if speaker else ''}{sentence}")
    for word in words:
        if word["kind"] == "punctuation":
            continue
        if word["kind"] == "name":
            print(f"  {word['text']:<10} NAME")
        elif word["kind"] == "unknown" or not word["entries"]:
            print(f"  {word['text']:<10} UNKNOWN")
        else:
            base, reading, meaning = describe(word["entries"][0])
            others = len(word["entries"]) - 1
            print(f"  {word['text']:<10} {base} ({reading}) {meaning}  [+{others} other]")

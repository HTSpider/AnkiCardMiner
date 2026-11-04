"""Step 2b test: blind and hold-out accuracy of font matching, then saves the font."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
from collections import Counter
from pathlib import Path

from PIL import Image

from capture import find_dialogue_box
from font_labels import ALL_LABELS, FIRST_SET
from font_match import read_tiles, tile_difference

HERE = Path(__file__).parent

samples = []  # (letter, square, line text, is from the first set)
for name, truth in ALL_LABELS.items():
    image = Image.open(HERE / "test_images" / name)
    lines, _, _ = read_tiles(image, find_dialogue_box(image))
    expected = truth.split("/")
    counts = [sum(t is not None for t in line) for line in lines]
    if counts != [len(text) for text in expected]:
        print(f"COUNT MISMATCH {name}: found {counts}, expected {[len(t) for t in expected]}")
        continue
    for line, text in zip(lines, expected):
        squares = [t for t in line if t is not None]
        samples.extend((letter, square, truth, name in FIRST_SET) for letter, square in zip(text, squares))

print(f"Labelled: {len(samples)} letters, {len({s[0] for s in samples})} different")


def nearest(square, pool):
    return min(((tile_difference(square, s[1]), s[0]) for s in pool), key=lambda item: item[0])


def report(title, right, wrong, mistakes):
    total = right + wrong
    print(f"\n{title}: {right}/{total} right ({100 * right / max(total, 1):.1f}%)")
    for mistake, count in mistakes.most_common():
        print(f"  {mistake} x{count}")


# 1. Blind test: only the first 7 lines are known.
known_pool = [s for s in samples if s[3]]
known_letters = {s[0] for s in known_pool}
first_lines = {s[2] for s in known_pool}
right = wrong = 0
mistakes, unknown_guesses = Counter(), Counter()
known_scores, unknown_scores = [], []
for letter, square, line, _ in samples:
    if line in first_lines:
        continue
    score, guess = nearest(square, known_pool)
    if letter in known_letters:
        known_scores.append(score)
        right += guess == letter
        wrong += guess != letter
        if guess != letter:
            mistakes[f"{letter} read as {guess}"] += 1
    else:
        unknown_scores.append(score)
        unknown_guesses[f"{letter} (never seen) forced to {guess}"] += 1
report("BLIND, letters it had learned", right, wrong, mistakes)
print(f"\nBLIND, letters it had never seen: {sum(unknown_guesses.values())}")
for guess, count in unknown_guesses.most_common():
    print(f"  {guess} x{count}")
known_scores.sort()
unknown_scores.sort()
print(f"Difference scores, learned letters: typical {known_scores[len(known_scores) // 2]:.4f}, worst {known_scores[-1]:.4f}")
print(f"Difference scores, unseen letters : lowest {unknown_scores[0]:.4f}, typical {unknown_scores[len(unknown_scores) // 2]:.4f}")
for cutoff in sorted({round(known_scores[-1], 4), 0.02, 0.03, 0.04}):
    flagged_known = sum(s > cutoff for s in known_scores)
    caught = sum(s > cutoff for s in unknown_scores)
    print(f"  'not sure' above {cutoff:.4f}: catches {caught}/{len(unknown_scores)} unseen letters, wrongly doubts {flagged_known}/{len(known_scores)} good letters")

# 2. Hold-out test: every line is read using only OTHER lines.
right = wrong = untestable = 0
mistakes = Counter()
for letter, square, line, _ in samples:
    pool = [s for s in samples if s[2] != line]
    if letter not in {s[0] for s in pool}:
        untestable += 1
        continue
    guess = nearest(square, pool)[1]
    right += guess == letter
    wrong += guess != letter
    if guess != letter:
        mistakes[f"{letter} read as {guess}"] += 1
report("HOLD-OUT", right, wrong, mistakes)
print(f"Untestable, letter appears in only one line: {untestable}")

# 3. Report only. This must never write font.npz, which holds letters taught in the app.
seen = {s[0] for s in samples}
print(f"\nLabelled here: {len(seen)} different letters")
hiragana = "あいうえおかがきぎくぐけげこごさざしじすずせぜそぞただちぢつづてでとどなにぬねのはばぱひびぴふぶぷへべぺほぼぽまみむめもやゆよらりるれろわをんぁぃぅぇぉっゃゅょ"
katakana = "アイウエオカガキギクグケゲコゴサザシジスズセゼソゾタダチヂツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミムメモヤユヨラリルレロワヲンァィゥェォッャュョー"
print("Hiragana still missing:", "".join(c for c in hiragana if c not in seen))
print("Katakana still missing:", "".join(c for c in katakana if c not in seen))

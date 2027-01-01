"""Reads all the speech on a manga page, for Kotatsu's word count.

Windows finds lines of text, and the white shapes on the page say which lines share a bubble and where the bubbles are
that Windows missed. Each bubble is read alone, with the drawing round it painted white. The reader makes words up when it's
given a drawing, so only what it's sure of counts.
"""
import base64
import io
import re

import numpy as np
from PIL import Image, ImageOps

from windows_text import find_lines

LETTER = re.compile("[ぁ-んァ-ヶ一-鿿]")
FIND_LONGEST = 1000  # bubbles are looked for on a smaller copy
PAGE_LONGEST = 5000  # pixels; bigger pages are made smaller first
MOST_PIXELS = 80_000_000  # a page this big isn't opened at all
SMALLEST = 50  # pixels; less than this isn't a page
TOGETHER = 8  # bubbles read at once
SURE = 0.8  # speech is read at 0.82 or more, and drawings at 0.71 or less
CERTAIN, HOPELESS = 0.97, 0.5  # between these, a second look with more room round the letters can help


class CantRead(Exception):
    """Why a page wasn't read: a code for Kotatsu to go by, and the words to show."""

    def __init__(self, code, words):
        super().__init__(words)
        self.code = code


def open_page(packed):
    """The base64 page as a picture, with anything see-through white."""
    try:
        page = Image.open(io.BytesIO(base64.b64decode(str(packed or "").split(",")[-1])))
        fits = page.width * page.height <= MOST_PIXELS
        if fits:
            if page.has_transparency_data:
                page = page.convert("RGBA")
                page = Image.alpha_composite(Image.new("RGBA", page.size, "white"), page)
            page = page.convert("RGB")
    except Image.DecompressionBombError:
        fits = False
    except Exception:
        raise CantRead("picture", "The page's picture didn't come through.") from None
    if not fits:
        raise CantRead("big", "That page is too big to read.")
    page.thumbnail((PAGE_LONGEST, PAGE_LONGEST), Image.LANCZOS)
    return page


def read_page(page, ask, carry_on=lambda: None):
    """[{"box": [left, top, right, bottom] as fractions, "text"}] in reading order. ask(pictures) gives (text, how sure 0 to 1)
    for each, and is given a few at a time: together they're about twice as quick as one by one.
    carry_on is called between the steps of finding the text, and raises to stop."""
    def ask_all(crops):
        return [read for n in range(0, len(crops), TOGETHER) for read in ask(crops[n:n + TOGETHER])]

    pieces = find_text(page, carry_on) if min(page.size) >= SMALLEST else []
    pieces.sort(key=lambda piece: piece[1].width * piece[1].height)  # ones of a length together: each waits for the longest
    reads = ask_all([crop for _, crop in pieces])
    unsure = [n for n, (_, sure) in enumerate(reads) if HOPELESS <= sure < CERTAIN]
    crops = [pieces[n][1] for n in unsure]
    for n, again in zip(unsure, ask_all([ImageOps.expand(crop, max(10, min(crop.size) // 4), 255) for crop in crops])):
        reads[n] = max(reads[n], again, key=lambda read: read[1])
    found = [(box, text) for (box, _), (text, sure) in zip(pieces, reads) if sure >= SURE and LETTER.search(text)]
    w, h = page.size
    return [{"box": [round(min(1, max(0, v / size)), 4) for v, size in zip(box, (w, h, w, h))], "text": text}
            for box, text in in_reading_order(found, w, h)]


def in_reading_order(found, w, h):
    """The right page before the left one, then top to bottom, and right to left where bubbles are beside each other."""
    if w > h:
        middle = lambda item: (item[0][0] + item[0][2]) / 2 >= w / 2
        return _in_order([i for i in found if middle(i)]) + _in_order([i for i in found if not middle(i)])
    return _in_order(found)


def _in_order(found):
    if len(found) < 2:
        return found
    for low, high, backwards in ((1, 3, False), (0, 2, True)):  # a clear gap across first, then one down the page
        rows, end = [], None
        for item in sorted(found, key=lambda item: item[0][low]):
            if end is None or item[0][low] >= end:
                rows.append([])
            rows[-1].append(item)
            end = max(end or 0, item[0][high])
        if len(rows) > 1:
            return [item for row in (rows[::-1] if backwards else rows) for item in _in_order(row)]
    return sorted(found, key=lambda item: item[0][1] - item[0][2])  # no gap either way: from the top right corner


# ----- Finding the text -----

def _thin(line):
    return min(line[2] - line[0], line[3] - line[1])


def _cover(a, b):
    """How much of box a is inside box b, 0 to 1."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h) / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))


def _round(lines):
    return min(l[0] for l in lines), min(l[1] for l in lines), max(l[2] for l in lines), max(l[3] for l in lines)


def _group(lines, together):
    groups = []
    for line in sorted(lines, key=lambda line: -line[0]):
        for group in groups:
            if any(together(line, other) for other in group):
                group.append(line)
                break
        else:
            groups.append([line])
    return groups


def _neighbours(a, b):
    """Columns less than about a letter apart that run beside each other."""
    beside = min(a[3], b[3]) - max(a[1], b[1])
    return max(a[0], b[0]) - min(a[2], b[2]) < 1.1 * _thin(a) and beside > 0.3 * min(a[3] - a[1], b[3] - b[1])


def _same_speaker(a, b):
    """Two tall columns that never run beside each other are two people talking, even when their bubbles touch."""
    tall = all(line[3] - line[1] > 1.5 * (line[2] - line[0]) for line in (a, b))
    return not tall or min(a[3], b[3]) > max(a[1], b[1])


def _lines_on(page, carry_on):
    """Windows' lines from the page as it is, then from an enlarged copy for those it missed."""
    gray, out, longest = page.convert("L"), [], max(page.size)
    for k in (1, 2 if longest * 2 <= PAGE_LONGEST else 1.5):
        if k > 1 and longest * k > PAGE_LONGEST:
            break
        copy = gray if k == 1 else gray.resize((int(page.width * k), int(page.height * k)), Image.LANCZOS)
        carry_on()
        try:
            lines = find_lines(copy)
        except RuntimeError as problem:
            raise CantRead("windows", str(problem)) from None
        carry_on()
        for line in lines:
            line = (*(v / k for v in line[:4]), line[4])
            if LETTER.search(line[4]) and not any(_cover(line, other) > 0.4 or _cover(other, line) > 0.6 for other in out):
                out.append(line)
    smallest = 15 * max(1, min(page.size) / 1000)  # anything thinner is furigana
    return [line for line in out if _thin(line) >= smallest]


def find_text(page, carry_on=lambda: None):
    """[(box in pixels, picture of just that text)]"""
    bubbles, k = _bubbles(page)
    inside, loose, out = {}, [], []
    words = [tuple(v * k for v in box) for box, _, marks in bubbles if _looks_like_text(marks)]
    for line in _lines_on(page, carry_on):  # which looks whether to carry on first, straight after the bubbles
        if any(_cover(bubble, line) >= 0.999 for bubble in words):
            continue  # Windows took whole bubbles for letters, and this line would hide them
        x, y = int((line[0] + line[2]) / 2 / k), int((line[1] + line[3]) / 2 / k)
        around = [n for n, ((l, t, r, b), whole, _) in enumerate(bubbles) if l <= x < r and t <= y < b and whole[y - t, x - l]
                  and _cover(line, (l * k, t * k, r * k, b * k)) > 0.85]
        if around:
            smallest = min(around, key=lambda n: (bubbles[n][0][2] - bubbles[n][0][0]) * (bubbles[n][0][3] - bubbles[n][0][1]))
            inside.setdefault(smallest, []).append(line)
        else:
            loose.append(line)
    for n, lines in inside.items():
        speakers = _group(lines, _same_speaker)
        for part in speakers:
            near, box = _thin(part[0]), _round(part)
            only = (box[0] - near, box[1] - near, box[2] + near, box[3] + near) if len(speakers) > 1 else None
            read = _alone(page, bubbles[n], k, only, [_round(other) for other in speakers if other is not part])
            if read:
                out.append(read)
            else:
                loose += part
    in_bubbles = [box for box, _ in out]
    for lines in _group(loose, _neighbours):
        box = _round(lines)
        if not any(_cover(box, bubble) > 0.5 for bubble in in_bubbles):
            l, t, r, b = box
            out.append((box, page.crop((max(0, int(l - 6)), max(0, int(t - 6)), min(page.width, int(r + 6)), min(page.height, int(b + 6))))))
    for n, bubble in enumerate(bubbles):  # the ones Windows saw nothing in, often a single short word
        if n not in inside and _looks_like_text(bubble[2]):
            read = _alone(page, bubble, k)
            if read and not any(_cover(read[0], box) > 0.3 or _cover(box, read[0]) > 0.3 for box, _ in out):
                out.append(read)
    return out


def _patches(mask):
    """Numbers each joined-up patch of a mask. 0 = not in the mask."""
    out, parent, above = np.zeros(mask.shape, np.int32), [0], []

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for y, row in enumerate(mask):
        edges = np.flatnonzero(np.diff(np.concatenate(([0], row.view(np.int8), [0])))).tolist()
        runs, first = [], 0
        for start, end in zip(edges[::2], edges[1::2]):
            while first < len(above) and above[first][1] <= start:
                first += 1
            n, mine = first, 0
            while n < len(above) and above[n][0] < end:  # every run it touches in the row above is the same patch
                other = root(above[n][2])
                if mine and other != mine:
                    parent[max(mine, other)] = mine = min(mine, other)
                mine = mine or other
                n += 1
            if not mine:
                mine = len(parent)
                parent.append(mine)
            runs.append((start, end, mine))
            out[y, start:end] = mine
        above = runs
    return np.array([root(a) for a in range(len(parent))])[out]


def _bubbles(page):
    """White patches the size and shape of a bubble, as (box, the whole shape, the marks inside it) on a smaller copy, and
    how many times bigger the page is."""
    small = page.convert("L")
    small.thumbnail((FIND_LONGEST, FIND_LONGEST), Image.BILINEAR)
    gray = np.asarray(small)
    h, w = gray.shape
    patches = _patches(gray > max(150, np.percentile(gray, 90) * 0.72))
    ys, xs = np.nonzero(patches)
    ids, n = patches[ys, xs], int(patches.max()) + 1
    area = np.bincount(ids, minlength=n)
    left, top, right, bottom = np.full(n, w), np.full(n, h), np.zeros(n, int), np.zeros(n, int)
    np.minimum.at(left, ids, xs), np.minimum.at(top, ids, ys), np.maximum.at(right, ids, xs + 1), np.maximum.at(bottom, ids, ys + 1)
    out = []
    for i in np.flatnonzero(area > 0.0006 * w * h):
        l, t, r, b = int(left[i]), int(top[i]), int(right[i]), int(bottom[i])
        if not (0.025 * w <= r - l <= 0.5 * w and 0.025 * h <= b - t <= 0.5 * h and (r - l) * (b - t) <= 0.15 * w * h):
            continue
        white = patches[t:b, l:r] == i
        others = _patches(np.pad(~white, 1, constant_values=True))
        marks = ((others != others[0, 0]) & (others > 0))[1:-1, 1:-1]  # what the white goes all the way round
        if (white | marks).mean() >= 0.5 and marks.any():
            out.append(((l, t, r, b), white | marks, marks))
    return out, page.width / w


def _edges(mask):
    ys, xs = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    return int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1


def _looks_like_text(marks):
    """Letters are in the middle of a bubble, clear of its sides. A face or a drawing seldom is."""
    h, w = marks.shape
    l, t, r, b = _edges(marks)
    return (abs(l + r - w) < 0.3 * w and abs(t + b - h) < 0.3 * h and 0.012 < marks.mean() < 0.3
            and max(r - l, b - t) > 1.4 * min(r - l, b - t) and l > 0.06 * w and r < 0.94 * w)


def _alone(page, bubble, k, only=None, others=()):
    """(box, picture) of a bubble's letters with everything outside it white. `only` is the part to keep, and `others` the
    parts to paint over, when two people share it. None if there are no letters there."""
    (l, t, r, b), whole, marks = bubble
    if only:
        part = np.zeros_like(marks)
        x0, y0, x1, y1 = (max(0, int(v / k) - start) for v, start in zip(only, (l, t, l, t)))
        part[y0:y1, x0:x1] = True
        marks = marks & part
    if not marks.any():
        return None
    ml, mt, mr, mb = _edges(marks)
    box = [int(v * k) for v in (l + ml - 8, t + mt - 8, l + mr + 8, t + mb + 8)]
    x, y = int(l * k), int(t * k)
    cut = page.convert("L").crop((x, y, int(r * k), int(b * k)))
    shape = Image.fromarray((whole * 255).astype(np.uint8)).resize(cut.size, Image.BILINEAR).point(lambda v: 255 if v > 127 else 0)
    clean = Image.new("L", cut.size, 255)
    clean.paste(cut, (0, 0), shape)
    for other in others:
        clean.paste(255, tuple(int(v - start) for v, start in zip(other, (l * k, t * k, l * k, t * k))))
    picture = Image.new("L", (box[2] - box[0], box[3] - box[1]), 255)
    picture.paste(clean, (x - box[0], y - box[1]))
    return (max(0, box[0]), max(0, box[1]), min(page.width, box[2]), min(page.height, box[3])), picture

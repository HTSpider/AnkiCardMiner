"""Physical manga: photos of pages, kept in books. The phone app keeps the same books, and the two swap changes.

A book is {id, title, updated, cover}; cover is the address of its cover art ("" when none was found). A page is
{id, book, number, done, taken, updated, bubbles, spots}; each bubble read on it is {id, box, text, at, deleted?}, with box as
fractions of the photo (left, top, right, bottom), and spots are the boxes of the speech bubbles found on it by
themselves (the phone finds them), so they can be tapped. turn is how far the photo has been turned clockwise since it
was taken (0, 90, 180 or 270): when the other side's turn differs, this side turns its own photo and bubbles to match. Deleting keeps the record with
"deleted": True, so the delete reaches the other side. Merging: the newer record (by "updated") wins, and the bubbles of
both are kept. The phone's Books.java does exactly the same.
"""
import base64
import hashlib
import io
import json
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

PHOTO_LONGEST = 2400  # pixels; plenty for reading, small enough to send over Wi-Fi quickly
THUMB_LONGEST = 360
FIND_LONGEST = 700  # bubbles are found on a smaller copy, which is quicker and smooths out paper grain
CARD_LONGEST = 800


def now_ms():
    return int(time.time() * 1000)


def new_id(kind):
    return f"{kind}{now_ms():x}{uuid.uuid4().hex[:6]}"


def clean_title(title):
    return " ".join(str(title or "").split())[:120]


class Books:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.photos = self.folder / "pages"
        self.photos.mkdir(parents=True, exist_ok=True)
        self.file = self.folder / "books.json"
        self.lock = threading.RLock()
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.books = data.get("books") or {}
        self.pages = data.get("pages") or {}

    def save(self):
        with self.lock:
            text = json.dumps({"books": self.books, "pages": self.pages}, ensure_ascii=False, indent=0)
            temp = self.file.with_suffix(".tmp")
            temp.write_text(text, encoding="utf-8")
            temp.replace(self.file)

    def version(self):
        """Changes whenever anything does, so the phone knows when to ask for the books again."""
        with self.lock:
            text = json.dumps({"b": self.books, "p": self.pages}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]

    # ----- Books and pages -----

    def add_book(self, title):
        title = clean_title(title)
        if not title:
            return None
        with self.lock:
            for book in self.books.values():
                if not book.get("deleted") and book["title"].lower() == title.lower():
                    return book
            book = {"id": new_id("b"), "title": title, "updated": now_ms()}
            self.books[book["id"]] = book
            self.save()
            return book

    def rename_book(self, book_id, title):
        title = clean_title(title)
        with self.lock:
            book = self.books.get(book_id)
            if not book or book.get("deleted") or not title:
                return None
            book.update({"title": title, "updated": now_ms()})
            book.pop("cover", None)  # a new name may be a different series: its cover is looked for again
            self._join_same_names()
            self.save()
            return self.books[book_id] if not book.get("deleted") else next(
                b for b in self.books.values() if not b.get("deleted") and b["title"].lower() == title.lower())

    def delete_book(self, book_id):
        with self.lock:
            book = self.books.get(book_id)
            if not book:
                return False
            book.update({"deleted": True, "updated": now_ms()})
            for page in self.pages.values():
                if page.get("book") == book_id and not page.get("deleted"):
                    self._forget_page(page)
            self.save()
            return True

    def _forget_page(self, page):
        page.update({"deleted": True, "updated": now_ms(), "bubbles": []})
        for path in (self.photo_path(page["id"]), self.thumb_path(page["id"])):
            path.unlink(missing_ok=True)

    def delete_page(self, page_id):
        with self.lock:
            page = self.pages.get(page_id)
            if not page:
                return False
            self._forget_page(page)
            self.save()
            return True

    def set_page(self, page_id, number=None, done=None):
        with self.lock:
            page = self.pages.get(page_id)
            if not page or page.get("deleted"):
                return None
            if number is not None:
                page["number"] = str(number).strip()[:8] or None
            if done is not None:
                page["done"] = bool(done)
            page["updated"] = now_ms()
            self.save()
            return page

    def set_cover(self, book_id, url):
        """The book's cover art, found online ("" when there's none)."""
        with self.lock:
            book = self.books.get(book_id)
            if not book or book.get("deleted") or book.get("cover") == url:
                return None
            book.update({"cover": str(url or "")[:500], "updated": now_ms()})
            self.save()
            return book

    def books_without_cover(self):
        with self.lock:
            return [dict(b) for b in self.books.values() if not b.get("deleted") and "cover" not in b]

    def set_spots(self, page_id, spots):
        """The speech bubbles found on a page by themselves: boxes as fractions of the photo."""
        with self.lock:
            page = self.pages.get(page_id)
            if not page or page.get("deleted"):
                return None
            page["spots"] = [[round(float(v), 4) for v in box[:4]] for box in spots if len(box) >= 4]
            page["updated"] = now_ms()
            self.save()
            return page

    def turn_page(self, page_id, degrees=90):
        """Turns a page's photo clockwise (a photo of a book lying flat often comes out sideways), with its bubbles."""
        with self.lock:
            page = self.pages.get(page_id)
            if not page or page.get("deleted"):
                return None
            self._turn(page, degrees)
            page["turn"] = (int(page.get("turn") or 0) + degrees) % 360
            page["updated"] = now_ms()
            self.save()
            return page

    def _turn(self, page, degrees, spots=True):
        """Turns the photo file and the boxes kept here (not the turn number)."""
        degrees %= 360
        if not degrees:
            return
        path = self.photo_path(page["id"])
        if path.exists():
            Image.open(path).convert("RGB").rotate(-degrees, expand=True).save(path, "JPEG", quality=88)
        self.thumb_path(page["id"]).unlink(missing_ok=True)
        for bubble in page.get("bubbles") or []:
            bubble["box"] = turn_box(bubble["box"], degrees)
        if spots and page.get("spots"):
            page["spots"] = [turn_box(box, degrees) for box in page["spots"]]

    def add_photo(self, book_id, data, taken=None):
        """A photo of a page: turned upright, made smaller, kept as a new page of the book. Returns the page."""
        image = Image.open(io.BytesIO(data))
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((PHOTO_LONGEST, PHOTO_LONGEST), Image.LANCZOS)
        with self.lock:
            if book_id not in self.books or self.books[book_id].get("deleted"):
                return None
            page = {"id": new_id("p"), "book": book_id, "number": self._next_number(book_id), "done": False,
                    "taken": int(taken or now_ms()), "updated": now_ms(), "bubbles": []}
            image.save(self.photo_path(page["id"]), "JPEG", quality=88)
            self.pages[page["id"]] = page
            self.save()
            return page

    def _next_number(self, book_id):
        """One after the book's highest page number, so photos taken in order are numbered by themselves."""
        numbers = [int(p["number"]) for p in self.pages.values()
                   if p.get("book") == book_id and not p.get("deleted") and str(p.get("number") or "").isdigit()]
        return str(max(numbers) + 1) if numbers else None

    def add_bubble(self, page_id, box, text, bubble_id=None):
        with self.lock:
            page = self.pages.get(page_id)
            if not page or page.get("deleted"):
                return None
            bubbles = page.setdefault("bubbles", [])
            bubble = next((b for b in bubbles if bubble_id and b["id"] == bubble_id), None)
            if bubble:
                bubble["text"] = text
            else:
                bubble = {"id": bubble_id or new_id("u"), "box": [round(v, 4) for v in box], "text": text, "at": now_ms()}
                bubbles.append(bubble)
            self.save()
            return bubble

    def delete_bubble(self, page_id, bubble_id):
        """A bubble taken off the page (joined into another, or read wrongly). Kept marked, so the other side hears."""
        with self.lock:
            page = self.pages.get(page_id)
            for bubble in (page or {}).get("bubbles") or []:
                if bubble["id"] == bubble_id and not bubble.get("deleted"):
                    bubble["deleted"] = True
                    page["updated"] = now_ms()
                    self.save()
                    return True
            return False

    def photo_path(self, page_id):
        return self.photos / f"{page_id}.jpg"

    def thumb_path(self, page_id):
        return self.photos / f"{page_id}_t.jpg"

    def photo(self, page_id):
        path = self.photo_path(page_id)
        return Image.open(path).convert("RGB") if path.exists() else None

    def thumb(self, page_id):
        path = self.thumb_path(page_id)
        if not path.exists():
            image = self.photo(page_id)
            if image is None:
                return None
            image.thumbnail((THUMB_LONGEST, THUMB_LONGEST), Image.LANCZOS)
            image.save(path, "JPEG", quality=80)
        return path.read_bytes()

    def shelf(self):
        """The books that aren't deleted, newest first, each with its pages in order."""
        with self.lock:
            books = [dict(b) for b in self.books.values() if not b.get("deleted")]
            pages = [dict(p) for p in self.pages.values() if not p.get("deleted")]
        for book in books:
            mine = [p for p in pages if p.get("book") == book["id"]]
            mine.sort(key=lambda p: (page_order(p.get("number")), p.get("taken", 0)))
            book["pages"] = mine
            book["toMine"] = sum(1 for p in mine if not p.get("done"))
            book["done"] = len(mine) - book["toMine"]
            book["read"] = sum(len(live_bubbles(p)) for p in mine)
            # Where you left off: the page of the bubble read last, else the page photographed last.
            last = max(mine, key=lambda p: max([0] + [b.get("at", 0) for b in live_bubbles(p)]), default=None)
            if last is not None and not any(b.get("at") for b in live_bubbles(last)):
                last = max(mine, key=lambda p: p.get("taken", 0))
            book["lastPage"] = last.get("number") if last else None
            book["latest"] = max([book.get("updated", 0)] + [p.get("taken", 0) for p in mine])
        books.sort(key=lambda b: -b["latest"])
        return books

    def to_mine(self):
        with self.lock:
            live = {i for i, b in self.books.items() if not b.get("deleted")}
            return sum(1 for p in self.pages.values() if not p.get("deleted") and not p.get("done") and p.get("book") in live)

    # ----- Swapping changes with the phone -----

    def merge(self, books, pages):
        """Takes the phone's records. Returns True if anything here changed."""
        changed = False
        with self.lock:
            for book in books or []:
                if not isinstance(book, dict) or not book.get("id"):
                    continue
                mine = self.books.get(book["id"])
                if mine is None or book.get("updated", 0) > mine.get("updated", 0):
                    self.books[book["id"]] = {k: book[k] for k in ("id", "title", "updated", "deleted", "cover") if k in book}
                    changed = True
            for page in pages or []:
                if not isinstance(page, dict) or not page.get("id"):
                    continue
                mine = self.pages.get(page["id"])
                theirs = {k: page[k] for k in ("id", "book", "number", "done", "taken", "updated", "deleted", "spots", "turn") if k in page}
                bubbles = [b for b in page.get("bubbles") or [] if isinstance(b, dict) and b.get("id")]
                if mine is None:
                    self.pages[page["id"]] = {**theirs, "bubbles": [] if page.get("deleted") else bubbles}
                    changed = True
                    continue
                if page.get("updated", 0) > mine.get("updated", 0):
                    # Turned over there: this photo and the bubbles known here turn the same way. Its spots come
                    # already turned with the record.
                    self._turn(mine, int(page.get("turn") or 0) - int(mine.get("turn") or 0), spots=False)
                    was_deleted = mine.get("deleted")
                    mine.update(theirs)
                    if page.get("deleted") and not was_deleted:
                        self._forget_page(mine)
                        mine["updated"] = page["updated"]
                    changed = True
                if not mine.get("deleted"):
                    known = {b["id"]: b for b in mine.setdefault("bubbles", [])}
                    for bubble in bubbles:
                        if bubble["id"] not in known:
                            mine["bubbles"].append(bubble)
                            changed = True
                        elif bubble.get("deleted") and not known[bubble["id"]].get("deleted"):  # taken off over there
                            known[bubble["id"]]["deleted"] = True
                            changed = True
            changed = self._join_same_names() or changed
            if changed:
                self.save()
        return changed

    def _join_same_names(self):
        """A book made on both sides under the same name before they met is one book: the one with the smaller id stays,
        and gets the other's pages. The phone does the same, so both end up alike."""
        changed = False
        keep = {}
        for book_id in sorted(self.books):
            book = self.books[book_id]
            if book.get("deleted"):
                continue
            name = book["title"].lower()
            if name not in keep:
                keep[name] = book_id
                continue
            book.update({"deleted": True, "updated": now_ms()})
            for page in self.pages.values():
                if page.get("book") == book_id and not page.get("deleted"):
                    page.update({"book": keep[name], "updated": now_ms()})
            changed = True
        return changed

    def records(self):
        with self.lock:
            return list(self.books.values()), list(self.pages.values())

    def missing_photos(self):
        with self.lock:
            return [i for i, p in self.pages.items() if not p.get("deleted") and not self.photo_path(i).exists()]

    def take_photo(self, page_id, data):
        """A page's photo sent by the phone."""
        with self.lock:
            page = self.pages.get(page_id)
            if not page or page.get("deleted"):
                return False
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        image.thumbnail((PHOTO_LONGEST, PHOTO_LONGEST), Image.LANCZOS)
        image.save(self.photo_path(page_id), "JPEG", quality=88)
        self.thumb_path(page_id).unlink(missing_ok=True)
        return True

    def photo_base64(self, page_id):
        path = self.photo_path(page_id)
        return base64.b64encode(path.read_bytes()).decode("ascii") if path.exists() else None


def series_name(title):
    """The series a book belongs to, from its name: "Yotsuba&! 1" and "Chainsaw Man Vol. 3" give the series alone."""
    name = re.sub(r"(?i)[\s,.\-#]*(vol(ume)?\.?|v\.?|book|第)?\s*\d+\s*(巻)?\s*$", "", clean_title(title)).strip()
    return name or clean_title(title)


def find_cover(title):
    """The cover art of a book's series from AniList (free, no key). "" when nothing fits, None when AniList can't be
    reached (try again later). The whole name is tried first ("Kaiju No. 8"), then the series without its volume."""
    names = [clean_title(title)]
    if series_name(title) != names[0]:
        names.append(series_name(title))
    for name in names:
        query = "query ($s: String) { Media(search: $s, type: MANGA) { coverImage { large } } }"
        body = json.dumps({"query": query, "variables": {"s": name}}).encode("utf-8")
        request = urllib.request.Request("https://graphql.anilist.co", data=body, headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "AnkiCardMiner"})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                media = (json.loads(reply.read()).get("data") or {}).get("Media") or {}
        except urllib.error.HTTPError as problem:
            if problem.code == 404:  # no manga by that name
                continue
            return None
        except (OSError, ValueError):
            return None
        cover = (media.get("coverImage") or {}).get("large")
        if cover:
            return cover
    return ""


def live_bubbles(page):
    """A page's bubbles that haven't been taken off."""
    return [b for b in page.get("bubbles") or [] if not b.get("deleted")]


def turn_box(box, degrees):
    """A box (fractions of the photo) after the photo is turned clockwise by 90, 180 or 270 degrees."""
    l, t, r, b = box[:4]
    degrees %= 360
    if degrees == 90:
        return [round(1 - b, 4), round(l, 4), round(1 - t, 4), round(r, 4)]
    if degrees == 180:
        return [round(1 - r, 4), round(1 - b, 4), round(1 - l, 4), round(1 - t, 4)]
    if degrees == 270:
        return [round(t, 4), round(1 - r, 4), round(b, 4), round(1 - l, 4)]
    return list(box[:4])


def page_order(number):
    text = str(number or "")
    return (0, int(text), "") if text.isdigit() else (1, 0, text) if text else (2, 0, "")


# ----- Finding a speech bubble -----

def _grow(region, allowed, most):
    """Spreads the region through neighbouring allowed pixels. Returns None if it passes `most` pixels."""
    while True:
        grown = region.copy()
        grown[1:, :] |= region[:-1, :]
        grown[:-1, :] |= region[1:, :]
        grown[:, 1:] |= region[:, :-1]
        grown[:, :-1] |= region[:, 1:]
        grown &= allowed
        count = int(grown.sum())
        if count > most:
            return None
        if count == int(region.sum()):
            return region
        region = grown


def _box_of(mask):
    rows = np.where(mask.any(axis=1))[0]
    cols = np.where(mask.any(axis=0))[0]
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def _dilate(mask, size):
    """Thickens dark pixels by `size` each way (a quick square dilation using running sums)."""
    if size <= 0:
        return mask
    total = np.pad(mask.astype(np.int32), size).cumsum(0).cumsum(1)
    total = np.pad(total, ((1, 0), (1, 0)))
    k = 2 * size + 1
    window = total[k:, k:] - total[:-k, k:] - total[k:, :-k] + total[:-k, :-k]
    return window > 0


def find_bubble(image, x, y):
    """The box (fractions of the picture) around the speech bubble at x, y (fractions). None if nothing is there.

    Tapping inside a bubble fills its white inside; the box is where the fill reached. Text with no bubble around it
    (narration, or a fill that leaks out) falls back to the block of letters nearest the tap.
    """
    small = image.convert("L")
    small.thumbnail((FIND_LONGEST, FIND_LONGEST), Image.BILINEAR)
    gray = np.asarray(small, dtype=np.float32)
    h, w = gray.shape
    px, py = min(w - 1, max(0, int(x * w))), min(h - 1, max(0, int(y * h)))
    # Paper in photos is lit unevenly, so "white" is judged against the paper near the tap.
    r = max(20, int(0.12 * max(w, h)))
    near = gray[max(0, py - r):py + r, max(0, px - r):px + r]
    paper = float(np.percentile(near, 92))
    light = gray > paper * 0.72
    dark = gray < paper * 0.55
    if not dark[max(0, py - r):py + r, max(0, px - r):px + r].any():
        return None
    box = _fill_box(light, dark, px, py, w, h)
    if box is None:
        box = _text_box(dark, px, py, w, h)
    if box is None:
        return None
    l, t, rr, b = box
    pad = 0.012 * max(w, h)
    return [max(0.0, (l - pad) / w), max(0.0, (t - pad) / h), min(1.0, (rr + pad) / w), min(1.0, (b + pad) / h)]


def _fill_box(light, dark, px, py, w, h):
    seed = None
    for radius in range(0, 14):
        ys, xs = np.nonzero(light[max(0, py - radius):py + radius + 1, max(0, px - radius):px + radius + 1])
        if len(xs):
            seed = (max(0, py - radius) + ys[0], max(0, px - radius) + xs[0])
            break
    if seed is None:
        return None
    region = np.zeros_like(light)
    region[seed] = True
    filled = _grow(region, light, most=int(0.3 * w * h))
    if filled is None:
        return None
    l, t, r, b = _box_of(filled)
    if (r - l) < 0.03 * w or (b - t) < 0.03 * h:
        return None  # inside a letter's loop, not a bubble
    if not _bubble_sized(l, t, r, b, w, h):
        return None  # the inside of a whole panel
    inside = dark[t:b, l:r] & ~filled[t:b, l:r]
    if inside.sum() < 0.002 * (r - l) * (b - t) or inside.sum() < 12:
        return None  # a white gap between panels, with no letters in it
    # A real bubble is mostly the white it was filled with plus its letters.
    if filled[t:b, l:r].mean() < 0.3:
        return None
    return l, t, r, b


def _text_box(dark, px, py, w, h):
    """The letters near the tap, joined into a block (letters closer than about a letter's width belong together)."""
    joined = _dilate(dark, max(2, int(0.012 * max(w, h))))
    r = max(10, int(0.04 * max(w, h)))
    ys, xs = np.nonzero(joined[max(0, py - r):py + r + 1, max(0, px - r):px + r + 1])
    if not len(xs):
        return None
    nearest = np.argmin((ys + max(0, py - r) - py) ** 2 + (xs + max(0, px - r) - px) ** 2)
    seed = (max(0, py - r) + ys[nearest], max(0, px - r) + xs[nearest])
    region = np.zeros_like(joined)
    region[seed] = True
    block = _grow(region, joined, most=int(0.2 * w * h))
    if block is None:
        return None
    l, t, rr, b = _box_of(block & dark) if (block & dark).any() else _box_of(block)
    if not _bubble_sized(l, t, rr, b, w, h) or dark[t:b, l:rr].mean() < 0.04:
        return None  # a panel's border, not letters
    return l, t, rr, b


def _bubble_sized(l, t, r, b, w, h):
    """Even big bubbles are well under half the page each way."""
    return (r - l) <= 0.5 * w and (b - t) <= 0.5 * h and (r - l) * (b - t) <= 0.15 * w * h


def crop(image, box, pad=0.0):
    l, t, r, b = box
    pw, ph = (r - l) * pad, (b - t) * pad
    area = (max(0, (l - pw)) * image.width, max(0, (t - ph)) * image.height,
            min(1, (r + pw)) * image.width, min(1, (b + ph)) * image.height)
    return image.crop(tuple(int(round(v)) for v in area))


def card_picture(image, box):
    """The bubble with some of the panel around it, for the card."""
    l, t, r, b = box
    grow = max(r - l, b - t) * 0.6
    area = [max(0, l - grow), max(0, t - grow), min(1, r + grow), min(1, b + grow)]
    picture = crop(image, area)
    picture.thumbnail((CARD_LONGEST, CARD_LONGEST), Image.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()

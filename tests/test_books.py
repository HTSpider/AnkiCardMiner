"""Tests book pages: finding speech bubbles on a photo of a page, reading them, and swapping changes with the phone."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import base64
import io
import json
import random
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import books
import thor
thor.DOOR_PORT, thor.FIND_PORT = 18772, 18771  # spare ports, so the test never meets a copy of the app that's open
import app

failures = 0
HERE = Path(__file__).resolve().parent
FONT = "C:/Windows/Fonts/msgothic.ttc"


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


def vertical(draw, x, y, text, size):
    """Japanese written top to bottom, columns right to left, like manga."""
    font = ImageFont.truetype(FONT, size)
    for column, part in enumerate(text.split("\n")):
        for row, letter in enumerate(part):
            draw.text((x - column * (size + 6), y + row * (size + 2)), letter, font=font, fill=(20, 20, 20))


def make_page():
    """A phone photo of a manga page: lit unevenly, three panels, two bubbles, a narration box and some screen tone.
    Returns the photo and where each bubble is (fractions)."""
    w, h = 1500, 2100
    page = Image.new("RGB", (w, h), (238, 236, 230))
    d = ImageDraw.Draw(page)
    # Panels
    for box in ((60, 60, 1440, 900), (60, 940, 720, 2040), (760, 940, 1440, 2040)):
        d.rectangle(box, outline=(15, 15, 15), width=7)
    # Screen tone in the first panel's background
    for yy in range(70, 890, 14):
        for xx in range(70, 1430, 14):
            d.ellipse((xx, yy, xx + 6, yy + 6), fill=(120, 120, 120))
    # A person-ish shape
    d.ellipse((200, 300, 500, 700), fill=(200, 200, 200), outline=(10, 10, 10), width=6)
    # Bubble 1 (over the tone) with two columns
    d.ellipse((900, 120, 1300, 820), fill=(250, 250, 250), outline=(10, 10, 10), width=6)
    vertical(d, 1120, 240, "こんにちは\n元気ですか", 58)
    # Bubble 2 in panel 3
    d.ellipse((900, 1050, 1300, 1700), fill=(250, 250, 250), outline=(10, 10, 10), width=6)
    vertical(d, 1090, 1170, "行こう\nよ", 64)
    # Narration: plain text in a rectangle at the top of panel 2, no bubble
    d.rectangle((90, 970, 330, 1500), fill=(255, 255, 255), outline=(10, 10, 10), width=4)
    vertical(d, 240, 1000, "その日\n雨だった", 56)
    # Uneven light, a slight blur and grain, like a phone camera
    shade = np.linspace(1.0, 0.72, w)[None, :] * np.linspace(1.0, 0.85, h)[:, None]
    pixels = np.asarray(page, dtype=np.float32) * shade[..., None]
    pixels += np.random.default_rng(1).normal(0, 6, pixels.shape)
    photo = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
    where = {"bubble1": (900 / w, 120 / h, 1300 / w, 820 / h), "bubble2": (900 / w, 1050 / h, 1300 / w, 1700 / h),
             "narration": (90 / w, 970 / h, 330 / w, 1500 / h)}
    return photo, where


def inside(box, area, slack=0.03):
    return box[0] >= area[0] - slack and box[1] >= area[1] - slack and box[2] <= area[2] + slack and box[3] <= area[3] + slack


def covers(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


photo, where = make_page()
(HERE / "test_images").mkdir(exist_ok=True)
photo.save(HERE / "test_images" / "book_page.jpg", quality=90)  # also used to test the phone app

# ----- Finding bubbles -----
started = time.time()
box1 = books.find_bubble(photo, 0.73, 0.2)  # between the two columns of bubble 1
took = time.time() - started
check("Tapping inside a bubble finds that bubble", box1 and inside(box1, where["bubble1"]) and box1[3] - box1[1] > 0.15, box1)
check("Finding a bubble is quick", took < 1.0, f"{took:.2f}s")
box1b = books.find_bubble(photo, 0.7467, 0.135)  # right on a letter
check("Tapping right on a letter finds its bubble too", box1b and inside(box1b, where["bubble1"]) and covers(box1b, 0.75, 0.3), box1b)
box2 = books.find_bubble(photo, 0.72, 0.6)
check("The other bubble is found on its own", box2 and inside(box2, where["bubble2"]), box2)
box3 = books.find_bubble(photo, 0.14, 0.55)
check("Narration in a plain box is found", box3 and inside(box3, where["narration"]) and covers(box3, 0.155, 0.5), box3)
check("Tapping blank paper with nothing near finds nothing", books.find_bubble(photo, 0.3, 0.97) is None)
check("Tapping an empty part of a panel finds nothing", books.find_bubble(photo, 0.3, 0.75) is None)

# ----- Reading them -----
reader = app.MangaReader()
text1 = reader.read(books.crop(photo, box1, pad=0.04))
check("manga-ocr reads the bubble's columns in order", text1.startswith("こんにちは") and "元気" in text1, text1)
text3 = reader.read(books.crop(photo, box3, pad=0.04))
check("And the narration", "その日" in text3 and "雨" in text3, text3)

# ----- Books and swapping changes, on their own -----
temp = Path(tempfile.mkdtemp())
pc = books.Books(temp / "pc")
phone = books.Books(temp / "phone")
book = pc.add_book("  Yotsuba&!   Vol 1 ")
check("A new book's name is tidied", book["title"] == "Yotsuba&! Vol 1")
check("The same name twice is the same book", pc.add_book("yotsuba&! vol 1")["id"] == book["id"])
out = io.BytesIO()
photo.rotate(90, expand=True).save(out, "JPEG")
p1 = pc.add_photo(book["id"], out.getvalue())
check("A photo becomes a page, made smaller", p1 and max(pc.photo(p1["id"]).size) <= books.PHOTO_LONGEST)
pc.set_page(p1["id"], number="12")
p2 = pc.add_photo(book["id"], out.getvalue())
check("The next photo is numbered after the last", p2["number"] == "13", p2["number"])
version = pc.version()
phone.merge(*pc.records())
check("The phone gets the books and pages", phone.shelf()[0]["title"] == "Yotsuba&! Vol 1" and len(phone.shelf()[0]["pages"]) == 2)
check("...and knows it lacks the photos", set(phone.missing_photos()) == {p1["id"], p2["id"]})
time.sleep(0.01)
phone.set_page(p1["id"], done=True)
phone.add_bubble(p1["id"], [0.1, 0.1, 0.2, 0.3], "行こうよ", "u_phone")
pc.add_bubble(p1["id"], [0.5, 0.1, 0.6, 0.3], "こんにちは", "u_pc")
check("A change on the phone reaches the PC", pc.merge(*phone.records()) and pc.pages[p1["id"]]["done"])
check("Bubbles read on both are all kept", {b["id"] for b in pc.pages[p1["id"]]["bubbles"]} == {"u_phone", "u_pc"})
check("The version changes when something does", pc.version() != version)
check("Merging the same again changes nothing", not pc.merge(*phone.records()))
time.sleep(0.01)
phone.delete_page(p2["id"])
pc.merge(*phone.records())
check("A page deleted on the phone is deleted here, photo too", pc.pages[p2["id"]].get("deleted") and not pc.photo_path(p2["id"]).exists())
time.sleep(0.01)
pc.rename_book(book["id"], "Yotsuba 1")
phone.merge(*pc.records())
check("A book renamed here is renamed on the phone", phone.shelf()[0]["title"] == "Yotsuba 1")
same_pc = pc.add_book("Same Name")
same_phone = phone.add_book("same name")
phone.add_photo(same_phone["id"], out.getvalue())
pc.add_photo(same_pc["id"], out.getvalue())
pc.merge(*phone.records())
phone.merge(*pc.records())
pc_same = [b for b in pc.shelf() if b["title"].lower() == "same name"]
phone_same = [b for b in phone.shelf() if b["title"].lower() == "same name"]
check("A book made on both under the same name becomes one, with both pages",
      len(pc_same) == 1 and len(phone_same) == 1 and pc_same[0]["id"] == phone_same[0]["id"] and len(pc_same[0]["pages"]) == 2)
check("...and swapping again changes nothing", not pc.merge(*phone.records()) and not phone.merge(*pc.records()))
pc.delete_book(pc_same[0]["id"])
pc.delete_book(book["id"])
phone.merge(*pc.records())
check("A deleted book goes from both", not phone.shelf() and not pc.shelf())

# ----- The app: reading a bubble on a page, and the phone's requests through the door -----
for name in ("KNOWN_FILE", "CHATS_FILE", "SETTINGS_FILE", "MEANINGS_FILE", "CHOICES_FILE", "NOTES_FILE", "GRAMMAR_FILE"):
    setattr(app, name, temp / Path(getattr(app, name)).name)
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
app.USER_DATA = temp
api = app.Api()
api.history = []
api.manga_reader = reader
book = api.book_new("Test Manga")
photo_file = temp / "page.jpg"
photo.save(photo_file, quality=90)
added = api._add_photo_files(book["id"], [str(photo_file)])
page_id = added["added"][0]
shelf = api.book_shelf()
check("The shelf shows the book with one page to mine", shelf["toMine"] == 1 and shelf["books"][0]["pages"][0]["thumb"].startswith("data:image/jpeg"))
result = api.book_read(page_id, 0.73, 0.2)
check("Tapping a bubble opens it as a line with its words", result.get("sentence", "").startswith("こんにちは") and result.get("words"), result.get("sentence"))
item = api.history[0]
check("It's saved as a manga line, filed under the book", item["source"] == "manga" and item["show"] == "Test Manga" and item["bookPage"] == page_id)
check("Its card picture is the bubble with the panel around it", max(Image.open(app.CAPTURES / item["file"]).size) <= books.CARD_LONGEST)
check("Cards from it are tagged with the book", "manga::Test_Manga" in api._tags_for(item))
check("The page remembers the bubble", len(api.books.pages[page_id]["bubbles"]) == 1)
again = api.book_read(page_id, 0.75, 0.3)
check("Tapping the same bubble again opens the same line", again.get("file") == result["file"] and len(api.history) == 1)
dragged = api.book_read(page_id, 0.59, 0.495, 0.88, 0.82)
check("Dragging a box reads what's in it", "行こう" in dragged.get("sentence", ""), dragged.get("sentence"))
check("Back to page knows the page", api.book_back()["page"] == page_id)

api.thor.open()
def post(path, body):
    request = urllib.request.Request(f"http://127.0.0.1:{thor.DOOR_PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.load(reply)

hello = post("/thor/hello", {"kind": "phone"})
check("Hello tells the phone the books' version", hello.get("books") == api.books.version())
check("A phone saying hello isn't taken for the Thor", not api.thor.there())
phone = books.Books(temp / "phone2")
reply = post("/book/sync", {"kind": "phone", "books": [], "pages": []})
phone.merge(reply["books"], reply["pages"])
check("The phone gets the PC's book and page", phone.shelf()[0]["title"] == "Test Manga" and phone.shelf()[0]["pages"][0]["id"] == page_id)
got = post("/book/get-photo", {"kind": "phone", "id": page_id})
check("...and can fetch the page's photo", phone.take_photo(page_id, base64.b64decode(got["photo"])))
new_book = phone.add_book("Phone Book")
out = io.BytesIO()
photo.save(out, "JPEG")
phone_page = phone.add_photo(new_book["id"], out.getvalue())
reply = post("/book/sync", {"kind": "phone", "books": list(phone.books.values()), "pages": list(phone.pages.values())})
check("A book made on the phone reaches the PC", any(b["title"] == "Phone Book" for b in api.books.shelf()))
check("The PC asks for its photo", phone_page["id"] in reply["need"])
post("/book/photo", {"kind": "phone", "id": phone_page["id"], "photo": phone.photo_base64(phone_page["id"])})
check("The photo arrives", api.books.photo_path(phone_page["id"]).exists() and phone_page["id"] not in api.books.missing_photos())
crop = io.BytesIO()
books.crop(photo, box1, pad=0.04).save(crop, "PNG")
read = post("/book/read", {"kind": "phone", "picture": base64.b64encode(crop.getvalue()).decode()})
check("The phone can ask the PC to read a bubble", read.get("text", "").startswith("こんにちは"), read)
line = post("/book/line", {"kind": "phone", "lineId": "u_phone_1", "page": phone_page["id"], "text": "行こうよ", "title": "Phone Book",
                           "number": "3", "picture": base64.b64encode(books.card_picture(photo, box2)).decode(), "savedAt": time.time() * 1000})
saved = next((h for h in api.history if h.get("lineId") == "u_phone_1"), None)
check("A bubble read on the phone shows in the Manga tab", saved and saved["show"] == "Phone Book" and saved["page"] == "3", line)
post("/book/line", {"kind": "phone", "lineId": "u_phone_1", "text": "行こうよ！", "fixed": True})
check("Fixing its text on the phone fixes it here", saved["sentence"] == "行こうよ！" and sum(h.get("lineId") == "u_phone_1" for h in api.history) == 1)
api.thor.close()

print("\nAll passed" if not failures else f"\n{failures} failed")
sys.exit(1 if failures else 0)

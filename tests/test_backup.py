"""Tests that photos of book pages are backed up and can be put back. Uses made-up books in a temporary folder."""
import shutil
import sys
import tempfile
import threading
import types
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "miner"))
import app
import backup
import books
from PIL import Image

failed = []


def check(name, passed, detail=""):
    print(("PASS " if passed else "FAIL ") + name, "" if passed else detail)
    if not passed:
        failed.append(name)


store = Path(tempfile.mkdtemp())
app.USER_DATA, app.BACKUPS, app.CAPTURES = store, store / "backups", store / "captures"
app.CAPTURES.mkdir()
(app.CAPTURES / "line.mp3").write_bytes(b"x" * 100)
(app.CAPTURES / "game.png").write_bytes(b"x" * 100)
for name in ("FONT_FILE", "NAMES_FILE", "CHOICES_FILE", "NOTES_FILE", "KNOWN_FILE", "MEANINGS_FILE", "CHATS_FILE", "GRAMMAR_FILE", "BREAKDOWNS_FILE", "SETTINGS_FILE"):
    setattr(app, name, store / Path(getattr(app, name)).name)
app.NOTES_FILE.write_text("{}", encoding="utf-8")

shelf = books.Books(store / "books")
book = shelf.add_book("Test book")
pages = []
for shade in ("red", "blue"):
    Image.new("RGB", (300, 400), shade).save(store / f"{shade}.jpg")
    pages.append(shelf.add_photo(book["id"], (store / f"{shade}.jpg").read_bytes())["id"])
red, blue = pages
shelf.thumb(red)
photos = app.BACKUPS / "books"
player = types.SimpleNamespace(lock=threading.RLock(), books=shelf, history=[{"source": "anime", "file": "line.mp3"}])


def back_up():
    """A new day's backup, made by the app's own daily step."""
    for old in app.BACKUPS.glob("backup_*.zip"):
        old.unlink()
    return app.Api.backup_today(player)


names = zipfile.ZipFile(back_up()).namelist()
check("the zip holds the rest as before, and the books' list", sorted(names) == ["books/books.json", "captures/game.png", app.NOTES_FILE.name], names)
check("book photos are copied, without the small ones", sorted(p.name for p in photos.iterdir()) == sorted([f"{red}.jpg", f"{blue}.jpg"]))
check("only one backup a day", app.Api.backup_today(player) is None)

shelf.turn_page(red)
shelf.photo_path(blue).unlink()  # lost, not deleted in the app
made = back_up()
check("a turned photo is copied again", (photos / f"{red}.jpg").read_bytes() == shelf.photo_path(red).read_bytes())
check("a lost photo keeps its copy", (photos / f"{blue}.jpg").exists())

# A real restore, as the README says.
again = store / "again"
zipfile.ZipFile(made).extractall(again)
shutil.copytree(photos, again / "books" / "pages")
restored = books.Books(again / "books")
check("restored books have their pages and photos", restored.books[book["id"]]["title"] == "Test book" and all(restored.thumb(p) for p in pages))

shelf.delete_page(red)
back_up()
check("a page deleted in the app loses its copy", [p.name for p in photos.iterdir()] == [f"{blue}.jpg"])

shelf.file.unlink()  # the list itself is lost
back_up()
check("no copies go when the books' list is lost", (photos / f"{blue}.jpg").exists())

shutil.rmtree(store, ignore_errors=True)
print("\nAll backup tests passed." if not failed else f"\n{len(failed)} failed: {failed}")
sys.exit(1 if failed else 0)

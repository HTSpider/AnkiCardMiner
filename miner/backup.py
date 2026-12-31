"""Daily zip backups of what can't be downloaded again: learned letters, choices and captures.

Anime pictures, GIFs and audio are big, so they're copied once into a media folder instead of into every zip.
Photos of book pages are copied once into a books folder the same way.
"""
import json
import re
import shutil
import time
import zipfile
from pathlib import Path

KEEP = 7
NAME_PATTERN = re.compile(r"^backup_\d{4}-\d{2}-\d{2}\.zip$")


def make_backup(project, destination, files, captures, day=None, media=(), books=None):
    """Makes today's backup unless it exists. Returns its path, or None if it already existed.

    media names files in captures that go to the media folder rather than the zip. books is the folder of book pages.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    day = day or time.strftime("%Y-%m-%d")
    target = destination / f"backup_{day}.zip"
    if target.exists():
        return None
    media = set(media)
    copy_media(Path(captures), destination / "media", media)
    if books:
        copy_photos(Path(books), destination / "books")
    # Written under another name first, so a crash can't leave a half-made backup looking finished.
    partial = destination / f"unfinished_{day}.tmp"
    with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            path = Path(path)
            if path.exists():
                archive.write(path, path.name)
        captures = Path(captures)
        if captures.exists():
            for path in captures.iterdir():
                if path.is_file() and path.name not in media:
                    archive.write(path, f"captures/{path.name}")
        if books and (Path(books) / "books.json").exists():
            archive.write(Path(books) / "books.json", "books/books.json")
    partial.replace(target)
    remove_old(destination)
    return target


def copy_media(captures, folder, names):
    """Copies media that isn't backed up yet, and drops copies of lines that were deleted."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        source, copy = captures / name, folder / name
        if source.exists() and not copy.exists():
            shutil.copy2(source, copy)
    for copy in folder.iterdir():
        if copy.name not in names:
            copy.unlink()


def copy_photos(books, folder):
    """Copies page photos that are new or were turned since. A copy only goes when its page was deleted in the app, so
    a photo that is lost some other way is still here. The small pictures (_t.jpg) are left out: the app makes them again."""
    folder.mkdir(parents=True, exist_ok=True)
    for source in (books / "pages").glob("*.jpg"):
        if source.stem.endswith("_t"):
            continue
        copy, now = folder / source.name, source.stat()
        if not copy.exists() or (copy.stat().st_size, copy.stat().st_mtime_ns) != (now.st_size, now.st_mtime_ns):
            shutil.copy2(source, copy)
    try:
        pages = json.loads((books / "books.json").read_text(encoding="utf-8")).get("pages") or {}
    except (OSError, ValueError):
        return
    for page_id, page in pages.items():
        if page.get("deleted"):
            (folder / f"{page_id}.jpg").unlink(missing_ok=True)


def remove_old(destination):
    backups = sorted(p for p in Path(destination).iterdir() if NAME_PATTERN.match(p.name))
    for old in backups[:-KEEP]:
        old.unlink()


def latest(destination):
    destination = Path(destination)
    if not destination.exists():
        return None
    backups = sorted(p.name for p in destination.iterdir() if NAME_PATTERN.match(p.name))
    return backups[-1] if backups else None

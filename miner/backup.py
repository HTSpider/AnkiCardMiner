"""Daily zip backups of what can't be downloaded again: learned letters, choices and captures.

Anime pictures, GIFs and audio are big, so they're copied once into a media folder instead of into every zip.
"""
import re
import shutil
import time
import zipfile
from pathlib import Path

KEEP = 7
NAME_PATTERN = re.compile(r"^backup_\d{4}-\d{2}-\d{2}\.zip$")


def make_backup(project, destination, files, captures, day=None, media=()):
    """Makes today's backup unless it exists. Returns its path, or None if it already existed.

    media names files in captures that go to the media folder rather than the zip.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    day = day or time.strftime("%Y-%m-%d")
    target = destination / f"backup_{day}.zip"
    if target.exists():
        return None
    media = set(media)
    copy_media(Path(captures), destination / "media", media)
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

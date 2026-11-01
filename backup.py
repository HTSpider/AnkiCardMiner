"""Daily zip backups of what can't be downloaded again: learned letters, choices and captures."""
import re
import time
import zipfile
from pathlib import Path

KEEP = 7
NAME_PATTERN = re.compile(r"^backup_\d{4}-\d{2}-\d{2}\.zip$")


def make_backup(project, destination, files, captures, day=None):
    """Makes today's backup unless it exists. Returns its path, or None if it already existed."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    day = day or time.strftime("%Y-%m-%d")
    target = destination / f"backup_{day}.zip"
    if target.exists():
        return None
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
                if path.is_file():
                    archive.write(path, f"captures/{path.name}")
    partial.replace(target)
    remove_old(destination)
    return target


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

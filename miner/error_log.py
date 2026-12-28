"""Writes failures to user-data/errors.log, because the app runs without a console and they'd be lost.

A line says what failed and where in the code. The error's own message is never written: it can hold card text,
addresses or paths. Nothing is written until install() is called, so tests and Thor Hub leave the log alone.
"""
import logging
import os
import sys
import threading
import time
import traceback

from paths import CODE, USER_DATA

KEEP_LINES = 500
HOLD = 3600  # seconds before the same failure is written again
# The only words taken from an error's message, so Anki's reasons can be told apart.
REASONS = ("model was not found", "deck was not found", "cannot create note because it is empty",
           "collection is not available", "unsupported action", "timed out")
_file = None
_lock = threading.Lock()
_held = {}  # failure -> [when it was last written, how many times it was held back since]


def install(file=USER_DATA / "errors.log"):
    """Starts the log, and catches crashes on the main thread, in other threads and in calls from the screen."""
    global _file
    _file = file
    main_hook, thread_hook = sys.excepthook, threading.excepthook

    def on_main(kind, problem, trace):
        if issubclass(kind, Exception):
            note("Crash", problem)
        main_hook(kind, problem, trace)

    def on_thread(args):
        if issubclass(args.exc_type, Exception):
            note("Thread crash", args.exc_value)
        thread_hook(args)

    sys.excepthook, threading.excepthook = on_main, on_thread
    logging.getLogger("pywebview").addHandler(_ScreenCalls())


class _ScreenCalls(logging.Handler):
    """pywebview catches what the Api's methods raise, and only tells its own logger."""

    def emit(self, record):
        if record.funcName == "_call" and sys.exc_info()[1]:
            note("Screen call", sys.exc_info()[1])


def note(what, problem=None):
    """Adds a line, unless the same failure was written in the last hour. `what` must be fixed words, never data."""
    if _file is None:
        return
    try:
        line = f"{what}: {_describe(problem)}" if problem is not None else what
        if not _lock.acquire(timeout=0.5):
            return
        try:
            now = time.monotonic()
            last = _held.get(line)
            if last and now - last[0] < HOLD:
                last[1] += 1
                return
            _held[line] = [now, 0]
            _write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} ERROR {line}" + (f" (+{last[1]} held back)" if last and last[1] else ""))
        finally:
            _lock.release()
    except Exception:  # the log must never cause a failure of its own
        pass


def note_request():
    """For a server's handle_error: notes what a request raised, unless the other side just went away."""
    problem = sys.exc_info()[1]
    if not isinstance(problem, (ConnectionError, TimeoutError)):
        note("Request crash", problem)


def _describe(problem):
    cause = getattr(problem, "reason", None)
    if isinstance(cause, BaseException):  # urllib wraps the real one
        name = type(cause).__name__
    else:
        name, cause = type(problem).__name__, problem
    code = getattr(cause, "winerror", None) or getattr(cause, "errno", None) or getattr(cause, "code", None)
    message = str(cause).lower()
    details = [str(code)] * isinstance(code, int) + [reason for reason in REASONS if reason in message]
    # Where it was raised, then the app's own code that led there.
    frames = traceback.extract_tb(problem.__traceback__)[::-1]
    frames = frames[:1] + [f for f in frames[1:] if os.path.dirname(f.filename) == str(CODE)][:3]
    where = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in frames)
    return name + (f" ({', '.join(details)})" if details else "") + (f" at {where}" if where else "")


def _write(line):
    _file.parent.mkdir(parents=True, exist_ok=True)
    with open(_file, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    lines = _file.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) > KEEP_LINES:
        shorter = _file.with_suffix(".tmp")
        shorter.write_text("\n".join(lines[-KEEP_LINES:]) + "\n", encoding="utf-8")
        os.replace(shorter, _file)

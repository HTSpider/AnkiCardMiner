"""Tests the error log on a temporary file. Opens no window and never reaches the real Anki."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import json
import logging
import re
import socket
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import anki
import error_log
import thor

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


SECRET = "秘密の文 203.0.113.7 D:\\films\\someone"
temp = Path(tempfile.mkdtemp())
log = temp / "user-data" / "errors.log"


def lines():
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def fail(kind=ValueError):
    raise kind(SECRET)


def noted(what):
    try:
        fail()
    except ValueError as problem:
        error_log.note(what, problem)


# ----- Nothing is written before the app switches it on -----
noted("Too early")
check("quiet until installed", not (_Path(__file__).resolve().parent.parent / "user-data" / "errors.log").exists())

# ----- A crash on the main thread, in a process of its own without a console, like pythonw -----
crash = f"""
import sys
sys.path.insert(0, {str(Path(error_log.__file__).parent)!r})
import pathlib, error_log
sys.stdout = sys.stderr = None
error_log.install(pathlib.Path({str(log)!r}))
raise ValueError({SECRET!r})
"""
done = subprocess.run([sys.executable, "-c", crash], capture_output=True, creationflags=0x08000000)
check("main-thread crash leaves a line", done.returncode == 1 and len(lines()) == 1 and " ERROR Crash: ValueError at " in lines()[0], lines())

error_log.install(log)
thread = threading.Thread(target=fail)
thread.start()
thread.join()
check("thread crash leaves a line", "ERROR Thread crash: ValueError at test_error_log.py:" in lines()[-1], lines()[-1])


# ----- What a method called from the screen raises, as pywebview reports it -----
def _call():
    try:
        fail(KeyError)
    except Exception:
        logging.getLogger("pywebview").error("caught")


_call()
check("screen call leaves a line", "ERROR Screen call: KeyError at " in lines()[-1], lines()[-1])


# ----- A pretend Anki -----
class Anki(BaseHTTPRequestHandler):
    says = SECRET

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"result": None, "error": self.says}).encode())

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Anki)
threading.Thread(target=server.serve_forever, daemon=True).start()
anki.ANKI_URL = f"http://127.0.0.1:{server.server_port}"


def ask(action):
    try:
        anki.ask(action, _timeout=5)
    except (OSError, RuntimeError) as problem:
        return problem


Anki.says = "model was not found: " + SECRET
problem = ask("addNote")
check("failed card save leaves a line", "ERROR Anki addNote: RuntimeError (model was not found) at anki.py:" in lines()[-1], lines()[-1])
check("the app still gets Anki's own error", str(problem) == Anki.says)
before = len(lines())
Anki.says = "cannot create note because it is a duplicate"
ask("addNote")
check("a card you already have isn't a failure", len(lines()) == before)
server.shutdown()
server.server_close()
for _ in range(3):
    ask("findNotes")
    ask("version")
check("closed Anki stays quiet while polling", len(lines()) == before, lines()[before:])
ask("addNote")
check("a card save with Anki closed leaves a line", len(lines()) == before + 1 and "ConnectionRefusedError (10061)" in lines()[-1]
      and lines()[-1].endswith(" ask"), lines()[-1])

# ----- The phone and Thor link, on spare ports -----
with socket.socket() as spare, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as spare_udp:
    spare.bind(("127.0.0.1", 0))
    spare_udp.bind(("127.0.0.1", 0))
    thor.DOOR_PORT, thor.FIND_PORT = spare.getsockname()[1], spare_udp.getsockname()[1]
thor.LISTEN_ON = "127.0.0.1"
door = thor.Door(lambda path, body: fail() if path == "/bad" else None)
door.open()
with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{thor.DOOR_PORT}/bad", b"{}"), timeout=5) as reply:
    check("the phone still gets its answer", "error" in json.load(reply))
check("failed phone request leaves a line", "ERROR Phone or Thor request: ValueError at " in lines()[-1], lines()[-1])
before = len(lines())
second = thor.Door(None)
for _ in range(5):  # check_connection tries again every few seconds
    second.open()
check("a taken port leaves one line, not one a try", len(lines()) == before + 1 and "link didn't open" in lines()[-1], lines()[before:])
door.close()

# ----- Repeats, the trim, and what's never written -----
before = len(lines())
for _ in range(50):
    noted("Again")
check("repeats are held back", len(lines()) == before + 1)
error_log.HOLD = 0
noted("Again")
check("and counted when written again", lines()[-1].endswith("(+49 held back)"), lines()[-1])
check("every line has the same shape", all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ERROR \S", line) for line in lines()))
check("no text, address or path is written", not re.search(r"秘|\d+\.\d+\.\d+\.\d+|[\\/]|someone", log.read_text(encoding="utf-8")))

log.write_text("".join(f"old {n}\n" for n in range(700)), encoding="utf-8")
noted("Newest")
check("only the newest 500 lines stay", len(lines()) == 500 and lines()[0] == "old 201" and "Newest" in lines()[-1], (len(lines()), lines()[0]))

error_log._file = temp  # a folder, so it can't be written
noted("Unwritable")
check("a log that can't be written never raises", True)

print("\nAll passed." if not failures else f"\n{failures} failed.")
sys.exit(1 if failures else 0)

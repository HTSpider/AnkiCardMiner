"""Tests the automatic connection logic with a pretend console. Sends nothing to the real one."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import time

import app
from ntr import Stream

TEST_PORT = 18002
JPEG_PACKET = bytes([1, 0x11, 2, 0]) + b"\xff\xd8 picture \xff\xd9"
failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


api = app.Api()
api.stream = Stream(TEST_PORT)
fake = {"viewer": None, "answers": False, "starts": 0, "sends_pictures": False}


def fake_start():
    fake["starts"] += 1
    if fake["sends_pictures"]:
        api.stream.latest[app.TOP] = (time.time(), b"picture")


app.find_viewer_window = lambda title=None: fake["viewer"]
app.console_answers = lambda: fake["answers"]
app.send_start = fake_start

api.check_connection()
check("console off: says not found, sends nothing", api.status()["link"] == "no_console" and fake["starts"] == 0)

fake["answers"] = True
started = time.time()
api.check_connection()
check("NTR answers without pictures: sends start once", fake["starts"] == 1 and api.status()["link"] == "no_pictures", f"({time.time() - started:.1f}s)")
api.check_connection()
check("doesn't repeat the start within 15 seconds", fake["starts"] == 1 and api.status()["link"] == "no_pictures")

api.last_start = 0
fake["sends_pictures"] = True
api.check_connection()
check("retries later, and shows streaming", fake["starts"] == 2 and api.status()["link"] == "streaming")
api.check_connection()
check("no start while pictures arrive", fake["starts"] == 2)

api.stream.latest[app.TOP] = (time.time() - 10, b"picture")
fake["answers"] = False
api.check_connection()
check("console turned off: label changes", api.status()["link"] == "no_console")

fake["viewer"] = 123
api.check_connection()
check("viewer opens: steps aside", api.status()["link"] == "viewer")
freed = Stream(TEST_PORT)
check("video port is really free for the viewer", freed.listen())
freed.stop()
fake["viewer"] = None
fake["answers"] = True
fake["sends_pictures"] = True
api.last_start = 0
api.check_connection()
check("viewer closes: takes over again", api.stream.running and api.status()["link"] == "streaming")
api.stream.stop()
print("\nFailures:", failures)

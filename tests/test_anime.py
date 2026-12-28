"""Tests the anime miner on a made-up episode. Creates no Anki cards and leaves Seanime alone."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import anki
import app
import seanime
import subtitles

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


temp = Path(tempfile.mkdtemp())
for name in ("KNOWN_FILE", "CHATS_FILE", "SETTINGS_FILE", "MEANINGS_FILE", "CHOICES_FILE", "NOTES_FILE", "GRAMMAR_FILE"):
    setattr(app, name, temp / Path(getattr(app, name)).name)
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
app.SUBTITLE_CACHE = temp / "subtitles"
app.KEPT_LINES = app.SUBTITLE_CACHE / "lines"
app.QUEUE = temp / "queue"
app.CLIPS = temp / "clips"

JAPANESE = """1
00:00:01,000 --> 00:00:03,000
今日はいい天気ですね。

2
00:00:04,000 --> 00:00:06,500
<i>一緒に</i>行こうよ！
"""
ENGLISH = """1
00:00:01,000 --> 00:00:03,000
Nice weather today.

2
00:00:04,000 --> 00:00:06,500
Let's go together!
"""
ASS = """[Script Info]
Title: test

[V4+ Styles]
Format: Name, Fontname
Style: Default,Arial

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\an8}今日は、\\Nいい天気。
Dialogue: 0,0:00:02.00,0:00:02.50,Sign,,0,0,0,,{\\p1}m 0 0 l 10 10{\\p0}
"""

# ----- Reading subtitle files -----
(temp / "ja.srt").write_text(JAPANESE, encoding="utf-8")
(temp / "en.srt").write_text(ENGLISH, encoding="utf-8")
(temp / "sjis.srt").write_bytes(JAPANESE.encode("cp932"))
(temp / "test.ass").write_text(ASS, encoding="utf-8")
ja = subtitles.parse(temp / "ja.srt")
check("SRT lines read", len(ja) == 2 and ja[1]["text"] == "一緒に行こうよ！", ja)
check("Shift-JIS file read", subtitles.parse(temp / "sjis.srt") == ja)
ass = subtitles.parse(temp / "test.ass")
check("ASS styling and drawings removed", [cue["text"] for cue in ass] == ["今日は、\nいい天気。"], ass)
check("Japanese told apart from English", subtitles.is_japanese(ja) and not subtitles.is_japanese(subtitles.parse(temp / "en.srt")))
check("Line showing is found", subtitles.line_at(ja, 2.0)["start"] == 1.0)
check("Line just ended is found", subtitles.line_at(ja, 3.8)["start"] == 1.0)
check("Silence gives no line", subtitles.line_at(ja, 9.5) is None)
check("English for the same moment", subtitles.lines_between(subtitles.parse(temp / "en.srt"), 4.0, 6.5) == "Let's go together!")
check("Readings after kanji are removed", subtitles.tidy("俺の復讐(ふくしゅう)が終わったら") == "俺の復讐が終わったら")
check("Readings after letters are removed", subtitles.tidy("でかいＰＲ(ピーアール)会社") == "でかいＰＲ会社")
_, _, tilde_words = app.analyse(app.Dictionary(), [list("やっててさ～")])
check("～ counts as punctuation", tilde_words[-1]["kind"] == "punctuation", tilde_words[-1])
check("Speaker names in brackets are removed", subtitles.tidy("（エスター）今日は") == "今日は")
check("Anime tag has no spaces", anki.show_tag("Frieren: Beyond Journey's End") == "anime::Frieren_Beyond_Journeys_End")

# ----- A made-up episode with both subtitle tracks inside -----
episode = temp / "Show - 01.mkv"
made = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=24:duration=8",
                       "-f", "lavfi", "-i", "sine=frequency=440:duration=8", "-i", str(temp / "en.srt"), "-i", str(temp / "ja.srt"),
                       "-map", "0:v", "-map", "1:a", "-map", "2:s", "-map", "3:s", "-metadata:s:a:0", "language=jpn",
                       "-metadata:s:s:0", "language=eng", "-metadata:s:s:1", "language=jpn",
                       "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-c:s", "srt", str(episode)],
                      capture_output=True)
check("Test episode made", made.returncode == 0, made.stderr.decode(errors="replace")[-300:])

found = subtitles.find(episode, app.SUBTITLE_CACHE)
# The container can shift times by a few milliseconds, which nobody can hear.
same_lines = [cue["text"] for cue in found["japanese"]] == [cue["text"] for cue in ja] and all(
    abs(a["start"] - b["start"]) < 0.1 for a, b in zip(found["japanese"], ja))
check("Japanese track found inside the video", same_lines, (found["japaneseFrom"], found["japanese"]))
check("English track found inside the video", len(found["english"]) == 2, found["englishFrom"])

beside = temp / "Show - 01.ja.srt"
shutil.copy(temp / "ja.srt", beside)
check("File beside the episode comes first", subtitles.find(episode, app.SUBTITLE_CACHE)["japaneseFrom"] == f"file: {beside.name}")

# Like many releases: a signs-only English track and other languages listed before the full English.
(temp / "signs.srt").write_text("1\n00:00:02,000 --> 00:00:02,500\nNIGHT CITY\n", encoding="utf-8")
(temp / "ar.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nطقس جميل اليوم\n", encoding="utf-8")
many = temp / "Many - 01.mkv"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=8", "-i", str(temp / "signs.srt"),
                "-i", str(temp / "ar.srt"), "-i", str(temp / "en.srt"), "-i", str(temp / "ja.srt"),
                "-map", "0", "-map", "1", "-map", "2", "-map", "3", "-map", "4",
                "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=English [Signs]",
                "-metadata:s:s:1", "language=ara", "-metadata:s:s:1", "title=Arabic",
                "-metadata:s:s:2", "language=eng", "-metadata:s:s:2", "title=English [CC]",
                "-metadata:s:s:3", "language=jpn", "-metadata:s:s:3", "title=Japanese",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:s", "srt", str(many)], capture_output=True)
picked = subtitles.find(many, app.SUBTITLE_CACHE)
check("Signs-only and Arabic tracks are skipped for English", "English [CC]" in (picked["englishFrom"] or ""), picked["englishFrom"])
check("Japanese track picked among many", "Japanese" in (picked["japaneseFrom"] or ""), picked["japaneseFrom"])
check("Other languages are left out", subtitles.claimed_side("fre", "French") is None and subtitles.claimed_side("", "") == "english")
check("SDH ranks after plain", sorted(["Japanese [SDH]", "Japanese"], key=subtitles.track_rank) == ["Japanese", "Japanese [SDH]"])

picture, clip = temp / "frame.png", temp / "clip.mp3"
check("Picture cut from the episode", seanime.cut_picture(episode, 2.0, picture, "今日は\nいい天気") and picture.stat().st_size > 1000)
gif = temp / "line.gif"
started = time.time()
check("A clip doesn't run into the next line", [round(t, 3) for t in seanime.clip_span(1.0, 3.0, None, 3.2)] == [0.7, 3.15])
check("A clip doesn't start inside the line before", seanime.clip_span(4.0, 6.5, 3.9, None) == (3.9, 7.0))
check("A clip is never cut shorter than its line", seanime.clip_span(4.0, 6.5, 4.5, 6.0) == (4.0, 6.5))
check("GIF cut from the episode", seanime.cut_gif(episode, *seanime.clip_span(1.0, 3.0), gif, "今日は")
      and gif.read_bytes()[:4] == b"GIF8")
gif_length = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(gif)],
                            capture_output=True, text=True).stdout.strip()
check("GIF starts before the line and ends after it", 2.6 < float(gif_length or 0) < 3.0, gif_length)
check("GIF is quick to make", time.time() - started < 10, round(time.time() - started, 1))
check("Audio cut from the episode", seanime.cut_audio(episode, *seanime.clip_span(1.0, 3.0), clip) and clip.stat().st_size > 1000)
length = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(clip)],
                        capture_output=True, text=True).stdout.strip()
check("Audio covers the line plus a little either side", 2.6 < float(length or 0) < 3.0, length)

# ----- The whole save, as if Seanime pressed the button -----
seanime.PORT = 8771  # Seanime's real plugin may be talking to 8770 while this runs
api = app.Api()
assert api._bridge.start(), "port 8770 is busy, so close Anki Card Miner before testing"


def post(path, body):
    request = urllib.request.Request(f"http://127.0.0.1:{seanime.PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


check("Nothing playing gives a clear message", "Nothing is playing" in api.save_anime_line()["error"])
playing = {"currentTime": 4.5, "paused": True, "path": str(episode), "mediaId": None, "title": "Test Show", "episode": 1}
post("/status", playing)
result = api.save_anime_line()
check("Line saved while playing", result.get("sentence") == "一緒に行こうよ！", result)
check("Seanime is told it was saved", post("/status", playing)["messages"] == ["Saved: 一緒に行こうよ！"])
check("Same line isn't saved twice", "Already saved" in api.save_anime_line().get("error", ""))

post("/status", {**playing, "currentTime": 1.2, "paused": False})
time.sleep(1.0)
check("Time keeps counting between updates", 2.1 < api._bridge.now_playing()["currentTime"] < 2.5)

history = api.get_history("", "anime")
check("Saved line listed under anime only", len(history) == 1 and api.get_history("", "game") == [])
opened = api.open_capture(history[0]["file"])
check("Saved line opens with its words", opened["sentence"] == "一緒に行こうよ！" and len(opened["words"]) >= 2, opened.get("sentence"))
check("English shown for the line", opened["english"] == "Let's go together!" and api.translation_for() == "Let's go together!")
check("Line audio plays", api.play_line()["url"].startswith("data:audio/mpeg"))
check("Cards play only the show's line by default", api._card_audio(True)[0] is not None and api._card_audio(True)[1] is False)
api.save_anime_settings(None, 0, "word")
check("Cards can play only the word", api._card_audio(True)[0] is None and api._card_audio(True)[1] is True)
api.save_anime_settings(None, 0, "both")
check("Cards can play both", api._card_audio(True)[0] is not None and api._card_audio(True)[1] is True)
check("Grammar cards never fetch word audio", api._card_audio(False)[1] is False)
api.save_anime_settings(None, 0, "line")
check("The GIF and the audio come with the line", opened["gif"].startswith("data:image/gif")
      and opened["lineAudio"].startswith("data:audio/mpeg") and opened["picture"].startswith("data:image/png"))
shifted = api.shift_anime_line(history[0]["file"], -1)
check("Line before replaces the saved line", shifted.get("sentence") == "今日はいい天気ですね。" and shifted["english"] == "Nice weather today.",
      shifted.get("error") or shifted.get("sentence"))
check("Old line's files are removed", not (app.CAPTURES / history[0]["file"]).exists() and len(api.get_history("", "anime")) == 1)
check("There's no line before the first", "first line" in api.shift_anime_line(shifted["file"], -1).get("error", ""))
back = api.shift_anime_line(shifted["file"], 1)
check("Line after brings it back", back.get("sentence") == "一緒に行こうよ！", back.get("error"))
history = api.get_history("", "anime")
opened = api.open_capture(history[0]["file"])
check("Fixing the text keeps the English", api.read_text("一緒に行こう！")["english"] == "Let's go together!")

note = anki.build_note("Words ive found", "一緒", "いっしょ", [{"gloss": ["together"]}], "一緒に行こうよ！", "一緒",
                       b"png", b"word", "Let's go together!", b"line", "anime::Test_Show")
check("Card holds the line audio first, then the word", [a["data"] for a in note["audio"]] == ["bGluZQ==", "d29yZA=="])
check("Card tagged with the show", note["tags"] == ["anime::Test_Show"])
gif_note = anki.build_note("Words ive found", "一緒", "いっしょ", [{"gloss": ["together"]}], "一緒に", "一緒", b"GIF89a...", None)
check("A GIF goes on the card as a .gif", gif_note["picture"][0]["filename"].endswith(".gif"))

api.delete_capture(history[0]["file"])
check("Deleting a line removes its picture, GIF and audio", not any(app.CAPTURES.glob("*.*g*")) and not any(app.CAPTURES.glob("*.mp3")),
      [f.name for f in app.CAPTURES.iterdir()])

# ----- Previous / Next line with lines that only Kotatsu had -----
api._subtitles.clear()
for beside in episode.parent.glob(episode.stem + ".*"):
    if beside.suffix == ".srt":
        beside.unlink()
kotatsu_lines = {"japanese": subtitles.parse_timed(JAPANESE), "english": subtitles.parse_timed(ENGLISH)}
api._stream_subtitles = lambda url: {**kotatsu_lines, "japaneseFrom": "Kotatsu", "englishFrom": "Kotatsu"}
post("/status", {**playing, "playbackType": "kotatsu", "subsUrl": "http://kotatsu/subs", "hasJapanese": True, "subtitleShift": 0})
check("Kotatsu's own lines count as found", api.anime_status()["japaneseFrom"] == "Kotatsu", api.anime_status())
result = api.save_anime_line()
check("Line saved with Kotatsu's lines", result.get("sentence") == "一緒に行こうよ！", result)
api._bridge.status = None  # Kotatsu's player has closed
api._stream_subtitles = lambda url: {"japanese": [], "english": [], "japaneseFrom": None, "englishFrom": None}
history = api.get_history("", "anime")
shifted = api.shift_anime_line(history[0]["file"], -1)
check("Previous line works after Kotatsu closes", shifted.get("sentence") == "今日はいい天気ですね。", shifted.get("error"))
again = api.shift_anime_line(shifted["file"], 1)
check("Next line works after Kotatsu closes", again.get("sentence") == "一緒に行こうよ！", again.get("error"))
api.delete_capture(again["file"])

# ----- A line saved in Kotatsu while the app was closed -----
app.QUEUE.mkdir()
shutil.copy(episode, app.QUEUE / "one.mkv")
(app.QUEUE / "one.json").write_text(json.dumps({
    "kind": "line", "clip": "one.mkv", "cue": {"start": 4.0, "end": 6.5, "text": "一緒に行こうよ！"}, "previousEnd": 3.0,
    "nextStart": None, "english": "Let's go together!", "englishLines": kotatsu_lines["english"],
    "japanese": [{**c, "start": c["start"] + 900, "end": c["end"] + 900} for c in kotatsu_lines["japanese"]],
    "video": "http://127.0.0.1:1/raw/gone", "start": 904.0, "title": "Test Show", "episode": 3, "mediaId": None, "savedAt": 1700000000000,
    "clipFrom": 900.0, "clipLength": 10.0}), encoding="utf-8")
api._add_queued(app.QUEUE / "one.json")
history = api.get_history("", "anime")
check("Waiting line is added", len(history) == 1 and history[0]["sentence"] == "一緒に行こうよ！", history)
check("Waiting files are cleared", not any(app.QUEUE.iterdir()), [f.name for f in app.QUEUE.iterdir()])
item = next(h for h in api.history if h["file"] == history[0]["file"])
check("It keeps its episode, time and audio", item["start"] == 904.0 and item["episode"] == 3 and item["audio"] and item["gif"]
      and item["english"] == "Let's go together!" and item["time"] == 1700000000, item)
(app.QUEUE / "two.json").write_text(json.dumps({"kind": "line", "clip": "gone.mkv", "cue": {"start": 1, "end": 2, "text": "あ"}}), encoding="utf-8")
api._add_queued(app.QUEUE / "two.json")
check("A waiting line without its clip is dropped", not any(app.QUEUE.iterdir()) and len(api.get_history("", "anime")) == 1)
check("The waiting line's clip is kept", item.get("clip") and (app.CLIPS / item["clip"]).exists(), item.get("clip"))
moved = api.shift_anime_line(item["file"], -1)
check("Previous line is cut from the clip once the episode has gone", moved.get("sentence") == "今日はいい天気ですね。", moved.get("error"))
item = api.history[0]
check("It still belongs to the episode", item["video"] == "http://127.0.0.1:1/raw/gone" and abs(item["start"] - 901.0) < 0.01 and item.get("clip"), item)
clip_name = item["clip"]
api.delete_capture(item["file"])
check("Deleting the line removes its clip", not (app.CLIPS / clip_name).exists())

# ----- A line saved in Seanime while the app was closed -----
api._subtitles.clear()
(app.QUEUE / "1_seanime.json").write_text(json.dumps({"kind": "seanime", "path": str(episode), "currentTime": 5.0, "paused": True,
                                                       "playbackType": "localfile", "title": "Test Show", "episode": 1, "mediaId": None,
                                                       "savedAt": 1700000100}), encoding="utf-8")
api._add_queued(app.QUEUE / "1_seanime.json")
history = api.get_history("", "anime")
check("A Seanime line saved while closed is added", history and history[0]["sentence"] == "一緒に行こうよ！", history[:1])
check("Its waiting file is cleared", not any(app.QUEUE.iterdir()), [f.name for f in app.QUEUE.iterdir()])
if history:
    api.delete_capture(history[0]["file"])

# ----- A line saved from a stream keeps a clip -----
streamed = {"file": "stream_line.png", "source": "anime", "sentence": "一緒に行こうよ！", "video": "http://127.0.0.1:1/raw/s",
            "start": 4.0, "offset": 0.0, "show": "Test Show", "episode": 1, "mediaId": None, "time": time.time(),
            "keptLines": api._keep_lines("http://127.0.0.1:1/raw/s", kotatsu_lines)}
(app.CAPTURES / "stream_line.png").write_bytes((app.CAPTURES.parent / "x").read_bytes() if (app.CAPTURES.parent / "x").exists() else b"")
api.history.insert(0, streamed)
api._keep_clip(streamed, str(episode), 4.0, 6.5)
check("A clip around the streamed line is kept", streamed.get("clip") and (app.CLIPS / streamed["clip"]).exists()
      and streamed["clipFrom"] == 0 and streamed["clipLength"] > 6, streamed)
moved = api.shift_anime_line("stream_line.png", -1)
check("Previous line works after the stream has closed", moved.get("sentence") == "今日はいい天気ですね。", moved.get("error"))
api.delete_capture(api.history[0]["file"])

# ----- Backups keep anime media out of the daily zips -----
import backup
import zipfile
store = temp / "backup_test"
(store / "captures").mkdir(parents=True)
for name in ("line.gif", "line.mp3", "line.png", "game.png"):
    (store / "captures" / name).write_bytes(b"x" * 100)
made = backup.make_backup(store, store / "backups", [], store / "captures", day="2026-11-04",
                          media={"line.gif", "line.mp3", "line.png"})
zipped = zipfile.ZipFile(made).namelist()
check("Daily zip keeps game captures but not anime media", zipped == ["captures/game.png"], zipped)
check("Anime media is copied once to the media folder",
      sorted(p.name for p in (store / "backups" / "media").iterdir()) == ["line.gif", "line.mp3", "line.png"])
backup.make_backup(store, store / "backups", [], store / "captures", day="2026-11-05", media={"line.png"})
check("Copies of deleted lines are dropped", [p.name for p in (store / "backups" / "media").iterdir()] == ["line.png"])

api._bridge.server.shutdown()
shutil.rmtree(temp, ignore_errors=True)
print("All passed" if not failures else f"{failures} failed")

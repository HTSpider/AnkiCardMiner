"""Talks to the Seanime plugin, and cuts pictures and audio from episodes."""
import json
import select
import shutil
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import error_log
from subtitles import run

PORT = 8770  # the plugin's network permission names this port, so keep them the same
WORD_PATHS = ("/goal", "/words", "/words-check", "/word-known", "/word-card", "/word-card-undo", "/manga-cards", "/manga-card-picture", "/manga-read",
              "/manga-grammar", "/manga-grammar-check", "/grammar-card")
STALE_AFTER = 6 # seconds without word from Seanime before it counts as closed
LEAD_IN, LEAD_OUT = 0.3, 0.5  # seconds kept before and after a line, the same for the audio and the GIF
NEXT_LINE_GAP = 0.05  # a clip stops this long before the next line starts, so nobody else is heard
PICTURE_WIDTH = 960
GIF_WIDTH, GIF_FPS, GIF_LONGEST = 480, 12, 8  # seconds; a long line's GIF is a few MB
FONTS = Path(__file__).parent / "fonts"  # Noto Sans JP, so Japanese drawn on pictures isn't boxes
# HDR video looks dark and grey unless its colours are converted to normal ones first.
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


class OnlyServer(ThreadingHTTPServer):
    # On Windows, reusing the address lets a second copy share the port silently, so refuse instead.
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        error_log.note_request()
        super().handle_error(request, client_address)


class Bridge:
    """Remembers what Seanime last said, and passes "save" presses from it to the app."""

    def __init__(self, on_save, on_discord=None):
        self.on_save = on_save
        self.on_discord = on_discord  # YomiCord sends Discord messages here too
        self.on_japanese = None  # the plugin asks here for Japanese subtitles to show on hover
        self.on_manga = None  # Kotatsu's manga reader sends saved speech bubbles here
        self.on_jimaku = None  # Kotatsu shares the Jimaku key you saved there
        self.on_words = None  # Kotatsu asks which words of an episode you know, marks them known and adds cards
        self.lock = threading.Lock()
        self.status = None
        self.received = 0
        self.messages = []  # shown as toasts in Seanime on the plugin's next update
        self.server = None

    def start(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def gone(self):
                """Whether whoever asked has hung up. An open connection has nothing more to read; a closed one reads as empty."""
                try:
                    return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
                except OSError:
                    return True

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    body = {}
                if self.path == "/status":
                    bridge.update(body)
                    reply = {"messages": bridge.take_messages()}
                elif self.path == "/japanese" and bridge.on_japanese:
                    reply = bridge.on_japanese(body)
                elif self.path == "/manga" and bridge.on_manga:
                    reply = bridge.on_manga(body)
                elif self.path == "/jimaku" and bridge.on_jimaku:
                    reply = bridge.on_jimaku(body)
                elif self.path in WORD_PATHS and bridge.on_words:
                    if self.headers.get("Origin"):  # a web page in a browser; Kotatsu itself never sends one
                        self.send_error(403)
                        return
                    reply = bridge.on_words(self.path, body, self.gone)
                    if self.path == "/manga-read" and self.gone():
                        return  # nobody to answer
                elif self.path.startswith("/discord") and bridge.on_discord:
                    reply = bridge.on_discord(self.path, body)
                elif self.path == "/save":
                    bridge.update(body)
                    threading.Thread(target=bridge.on_save, daemon=True).start()
                    reply = {"messages": []}
                else:
                    self.send_error(404)
                    return
                data = json.dumps(reply).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        try:
            self.server = OnlyServer(("127.0.0.1", PORT), Handler)
        except OSError:
            return False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return True

    def update(self, status):
        if "currentTime" not in status:
            return
        with self.lock:
            self.status = status
            self.received = time.time()

    def tell(self, text):
        with self.lock:
            self.messages = (self.messages + [text])[-3:]

    def take_messages(self):
        with self.lock:
            messages, self.messages = self.messages, []
            return messages

    def now_playing(self):
        """What's playing and where it is now, or None if Seanime isn't playing a file."""
        with self.lock:
            if not self.status or time.time() - self.received > STALE_AFTER:
                return None
            status = dict(self.status)
            # Updates come about once a second, so add the time since the last one.
            if not status.get("paused"):
                status["currentTime"] += time.time() - self.received
            return status


_audio_choice = {}
_is_hdr = {}


def is_hdr(video):
    if video not in _is_hdr:
        probe = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer",
                     "-of", "csv=p=0", str(video)])
        _is_hdr[video] = probe.stdout.strip() in (b"smpte2084", b"arib-std-b67")
    return _is_hdr[video]


def _subtitle_file(folder, text, width):
    """One line of Japanese at the bottom of the picture, shown from start to end."""
    height = width * 9 // 16
    words = text.replace("{", "｛").replace("}", "｝").replace("\n", "\\N")
    # A long line gets smaller letters, so it stays on one or two rows instead of covering the picture.
    longest = max(len(row) for row in text.split("\n"))
    size = max(min(height // 15, int(width * 0.9 / max(longest, 1))), height // 24)
    (folder / "line.ass").write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Line,Noto Sans JP,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{max(height // 150, 2)},1,2,{width // 20},{width // 20},{height // 22},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,9:59:59.00,Line,,0,0,0,,{words}
""", encoding="utf-8")


def _cut_with_line(video, start, text, width, out, picture_args, filters_before="", filters_after="", length=None):
    """Runs ffmpeg in a folder of its own, because file paths inside ffmpeg filters are hard to quote on Windows."""
    folder = Path(tempfile.mkdtemp())
    try:
        # Shrinking first means the slow HDR conversion only works on small pictures.
        filters = filters_before + f"scale={width}:-2,"
        filters += TONEMAP if is_hdr(video) else ""
        filters += f"scale={width}:-2"
        if text:
            _subtitle_file(folder, text, width)
            shutil.copytree(FONTS, folder / "fonts")
            filters += ",subtitles=line.ass:fontsdir=fonts"
        # The length goes before the input, or the GIF's colour step waits for ffmpeg to read on past it.
        span = ["-t", f"{length:.3f}"] if length else []
        result = run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(start, 0):.3f}", *span, "-i", str(video), *picture_args,
                      "-vf", filters + filters_after, str(Path(out).resolve())], timeout=120, cwd=folder)
        return result.returncode == 0 and Path(out).exists()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def japanese_audio(video):
    """Which audio track to cut from. Dual-audio releases often put English first."""
    if video not in _audio_choice:
        probe = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                     "stream=index:stream_tags=language", "-of", "json", str(video)])
        try:
            streams = json.loads(probe.stdout or b"{}").get("streams", [])
        except ValueError:
            streams = []
        japanese = [n for n, stream in enumerate(streams) if stream.get("tags", {}).get("language") in ("jpn", "ja")]
        _audio_choice[video] = japanese[0] if japanese else 0
    return _audio_choice[video]


def cut_picture(video, seconds, out, text=""):
    """A still from the episode, with the Japanese line drawn on it."""
    return _cut_with_line(video, seconds, text, PICTURE_WIDTH, out, ["-frames:v", "1"])


def clip_span(start, end, previous_end=None, next_start=None):
    """From a little before the line to a little after, without running into the lines either side."""
    begin, finish = start - LEAD_IN, end + LEAD_OUT
    if previous_end is not None:
        begin = max(begin, min(previous_end, start))
    if next_start is not None:
        finish = min(finish, max(next_start - NEXT_LINE_GAP, end))
    return max(begin, 0), finish


def cut_gif(video, start, end, out, text=""):
    """The line as a moving picture, from start to end in seconds. Anki shows GIFs on desktop and phones."""
    length = min(end - start, GIF_LONGEST)
    palette = ",split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4"
    return _cut_with_line(video, start, text, GIF_WIDTH, out, [], f"fps={GIF_FPS},", palette, length)


def cut_audio(video, start, end, out):
    """The voice from start to end in seconds."""
    length = end - start
    result = run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video), "-t", f"{length:.3f}",
                  "-map", f"0:a:{japanese_audio(video)}", "-vn", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "96k",
                  str(out)], timeout=60)
    return result.returncode == 0 and Path(out).exists()

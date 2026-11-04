"""Finds and reads an episode's Japanese and English subtitles."""
import json
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

SUBTITLE_TYPES = (".srt", ".ass", ".ssa", ".vtt")
JIMAKU_URL = "https://jimaku.cc/api"
NO_WINDOW = 0x08000000  # keeps ffmpeg from flashing a console window
# Pictures of text can't be read as text, so these tracks are skipped.
PICTURE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}
JAPANESE_SHARE = 0.3  # a track is Japanese if this share of its letters are kana or kanji
ARCHIVES = (".zip", ".rar", ".7z")


def run(command, timeout=120, cwd=None):
    return subprocess.run(command, capture_output=True, timeout=timeout, creationflags=NO_WINDOW, cwd=cwd)


# ----- Reading files -----

def decode(data):
    """Japanese subtitles are often saved as Shift-JIS rather than UTF-8."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def _seconds(stamp):
    parts = stamp.strip().replace(",", ".").split(":")
    value = 0.0
    for part in parts:
        value = value * 60 + float(part)
    return value


def _clean(text):
    text = re.sub(r"\{[^}]*\}", "", text)  # ASS styling such as {\an8}
    text = re.sub(r"<[^>]+>", "", text)  # SRT and VTT styling such as <i>
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    # Some Japanese tracks write readings after kanji, like 復讐(ふくしゅう), and the speaker first, like （太郎）.
    # Letters and numbers get readings too, like ＰＲ(ピーアール).
    text = re.sub(r"([\u4e00-\u9fff々〆ヵヶＡ-Ｚａ-ｚ０-９A-Za-z0-9]+)\s*[(（][\u3040-\u30ffー・]+[)）]", r"\1", text)
    lines = [re.sub(r"^[(（][^)）]{1,12}[)）]\s*", "", line.strip()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def tidy(text):
    """The same clean-up for text saved before it existed."""
    return _clean(text)


def parse_timed(text):
    """SRT and VTT: a time line, then the text until a blank line."""
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        lines = block.strip().split("\n")
        for at, line in enumerate(lines):
            match = re.match(r"\s*([\d:.,]+)\s*-->\s*([\d:.,]+)", line)
            if match:
                words = _clean("\n".join(lines[at + 1:]))
                if words:
                    cues.append({"start": _seconds(match[1]), "end": _seconds(match[2]), "text": words})
                break
    return cues


def parse_ass(text):
    cues, fields = [], None
    for line in text.replace("\r", "").split("\n"):
        if line.startswith("Format:") and fields is None:
            fields = [field.strip().lower() for field in line[7:].split(",")]
        elif line.startswith("Dialogue:") and fields:
            values = line[9:].split(",", len(fields) - 1)
            if len(values) < len(fields):
                continue
            row = dict(zip(fields, values))
            raw = row.get("text", "")
            if re.search(r"\\p[1-9]", raw):
                continue  # a drawing, not words
            words = _clean(raw)
            if words:
                cues.append({"start": _seconds(row["start"]), "end": _seconds(row["end"]), "text": words})
        elif line.strip().lower() == "[events]":
            fields = None  # the Format line that matters comes after this heading
    return cues


def parse(path):
    text = decode(Path(path).read_bytes())
    cues = parse_ass(text) if Path(path).suffix.lower() in (".ass", ".ssa") else parse_timed(text)
    return sorted(cues, key=lambda cue: cue["start"])


def is_japanese(cues):
    letters = "".join(cue["text"] for cue in cues)
    letters = re.sub(r"\s", "", letters)
    if not letters:
        return False
    japanese = len(re.findall(r"[぀-ヿ一-鿿]", letters))
    return japanese / len(letters) >= JAPANESE_SHARE


# ----- Finding lines -----

def line_at(cues, seconds, grace=2.5):
    """The line showing at this moment, or the one that has just ended."""
    showing = [cue for cue in cues if cue["start"] <= seconds <= cue["end"]]
    if showing:
        # Signs and dialogue can overlap. The newest is the one just spoken.
        return max(showing, key=lambda cue: cue["start"])
    ended = [cue for cue in cues if cue["end"] < seconds <= cue["end"] + grace]
    return max(ended, key=lambda cue: cue["end"]) if ended else None


def lines_between(cues, start, end):
    """Every line overlapping the time span, joined, for the English side."""
    overlap = [cue for cue in cues if cue["start"] < end and cue["end"] > start
               and min(end, cue["end"]) - max(start, cue["start"]) >= 0.2]
    texts = list(dict.fromkeys(cue["text"].replace("\n", " ") for cue in overlap))
    return " ".join(texts)


# ----- Looking for subtitles -----

def is_extra(title):
    """Tracks with only signs or song lyrics, which miss most of the dialogue."""
    return bool(re.search(r"sign|song|forced|karaoke", title, re.I))


def track_rank(title):
    """Full dialogue first, then captions, then tracks with sound notes like [door opens]."""
    lowered = title.lower()
    return (is_extra(title), "sdh" in lowered or "hearing" in lowered, "cc" in lowered)


def claimed_side(language, name):
    """Which side a track's tag or a file's name says it is: "japanese", "english", or None for another language.

    Untagged tracks and plain names count as English, unless their letters turn out to be Japanese.
    """
    words = set(re.split(r"[^a-z]+", f"{language} {name}".lower())) - {""}
    if words & {"jpn", "ja", "jp", "japanese"} or "日本語" in name:
        return "japanese"
    if words & {"eng", "en", "english"}:
        return "english"
    other = re.compile(r"^(ara|cat|cze|ces|dan|ger|deu|de|gre|ell|spa|es|baq|eus|fin|fil|fre|fra|fr|glg|heb|hrv|hun|ind|"
                       r"ita|it|kor|ko|may|msa|nob|nor|dut|nld|pol|pl|por|pt|rum|ron|rus|ru|swe|sv|tha|th|tur|tr|ukr|vie|"
                       r"vi|chi|zho|zh|chs|cht|arabic|spanish|french|german|italian|portuguese|russian|korean|chinese)$")
    if any(other.match(word) for word in words):
        return None
    return "english"

def files_beside(video):
    """Subtitle files whose names start with the episode's name, e.g. Episode 01.ja.srt."""
    video = Path(video)
    places = [video.parent, video.parent / "subs", video.parent / "Subs"]
    found = []
    for folder in places:
        if folder.is_dir():
            for item in folder.iterdir():
                if item.suffix.lower() in SUBTITLE_TYPES and item.name.lower().startswith(video.stem.lower()):
                    found.append(item)
    return found


def embedded_tracks(video):
    """Text subtitle tracks inside the video: [(stream index, language, title)]."""
    probe = run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                 "stream=index,codec_name:stream_tags=language,title", "-of", "json", str(video)])
    try:
        streams = json.loads(probe.stdout or b"{}").get("streams", [])
    except ValueError:
        return []
    return [(stream["index"], stream.get("tags", {}).get("language", ""), stream.get("tags", {}).get("title", ""))
            for stream in streams if stream.get("codec_name") not in PICTURE_CODECS]


def extract_track(video, index, out):
    """Copies one subtitle track out of the video. Reads the whole file, so it can take a few seconds."""
    result = run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-map", f"0:{index}", "-f", "srt", str(out)], timeout=300)
    return result.returncode == 0 and Path(out).exists()


def jimaku_files(api_key, anilist_id, episode):
    """Japanese subtitle files Jimaku has for this episode: [(name, url)]."""
    def get(path):
        request = urllib.request.Request(JIMAKU_URL + path, headers={"Authorization": api_key})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    entries = get(f"/entries/search?anilist_id={int(anilist_id)}&anime=true")
    for entry in entries:
        files = get(f"/entries/{entry['id']}/files?episode={int(episode)}")
        usable = [(item["name"], item["url"]) for item in files
                  if item["name"].lower().endswith(SUBTITLE_TYPES) and not item["name"].lower().endswith(ARCHIVES)]
        if usable:
            # SRT has the fewest signs and effects mixed in.
            return sorted(usable, key=lambda item: not item[0].lower().endswith(".srt"))
    return []


def download(url, out):
    with urllib.request.urlopen(url, timeout=30) as response:
        Path(out).write_bytes(response.read())


def find(video, cache, anilist_id=None, episode=None, jimaku_key=""):
    """Returns {"japanese": cues, "english": cues, "japaneseFrom": ..., "englishFrom": ...}.

    Tries files beside the episode, then tracks inside it, then Jimaku. Each source is checked by
    its letters, so a mislabelled track still lands on the right side.
    """
    video = Path(video)
    cache = Path(cache)
    cache.mkdir(exist_ok=True)
    found = {"japanese": [], "english": [], "japaneseFrom": None, "englishFrom": None}

    def consider(cues, where, side):
        """side is the language a name or tag claims. The letters have the final say for Japanese."""
        if not cues:
            return
        if is_japanese(cues):
            side = "japanese"
        elif side == "japanese":
            return  # tagged Japanese but isn't, so it can't be trusted as English either
        if side and not found[side]:
            found[side], found[side + "From"] = cues, where

    for item in sorted(files_beside(video), key=lambda item: track_rank(item.name)):
        try:
            consider(parse(item), f"file: {item.name}", claimed_side("", item.name[len(video.stem):]))
        except OSError:
            pass
    if not (found["japanese"] and found["english"]):
        stamp = re.sub(r"[^\w]+", "_", video.stem)[:80]
        tracks = sorted(embedded_tracks(video), key=lambda track: track_rank(track[2]))
        for index, language, title in tracks:
            side = claimed_side(language, title)
            # Only open tracks that could fill a side that's still empty.
            if side is None or found[side] or (side == "english" and is_extra(title)):
                continue
            out = cache / f"{stamp}_track{index}.srt"
            if out.exists() or extract_track(video, index, out):
                consider(parse(out), f"inside the video (track {index}{', ' + title if title else ''})", side)
            if found["japanese"] and found["english"]:
                break
    if not found["japanese"] and jimaku_key and anilist_id and episode:
        out = cache / f"jimaku_{int(anilist_id)}_{int(episode)}"
        saved = next(iter(sorted(cache.glob(out.name + ".*"))), None)
        try:
            if saved is None:
                files = jimaku_files(jimaku_key, anilist_id, episode)
                if files:
                    name, url = files[0]
                    saved = out.with_suffix(Path(name).suffix.lower())
                    download(url, saved)
            if saved:
                cues = parse(saved)
                if is_japanese(cues):
                    found["japanese"], found["japaneseFrom"] = cues, f"Jimaku: {saved.name}"
        except (OSError, ValueError, KeyError):
            found["jimakuProblem"] = True
    return found

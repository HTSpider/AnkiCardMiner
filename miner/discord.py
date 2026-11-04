"""Turns a Discord message sent from YomiCord into a card picture, since messages come without a screenshot."""
import io
import urllib.request

from PIL import Image, ImageDraw, ImageFont

from paths import CODE

FONT = CODE / "fonts" / "Noto Sans JP.otf"
WIDTH, HEIGHT = 960, 540
BACKGROUND, BUBBLE, TEXT, MUTED, BLURPLE = (30, 31, 34), (43, 45, 49), (242, 243, 245), (148, 155, 164), (88, 101, 242)


def avatar(url):
    """The author's picture from Discord, or None if it can't be fetched."""
    if not url:
        return None
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=8) as response:
            return Image.open(io.BytesIO(response.read())).convert("RGBA")
    except (OSError, ValueError):
        return None


def _wrap(draw, text, font, width):
    """Splits Japanese text into lines that fit, letter by letter, since it has no spaces to break at."""
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for letter in paragraph:
            if draw.textlength(line + letter, font=font) > width and line:
                lines.append(line)
                line = letter
            else:
                line += letter
        lines.append(line)
    return lines


def picture(text, author="", channel="", server="", avatar_image=None):
    """A message as it looks in Discord: the author's picture and name, where it was said, and the text, large."""
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)
    small = ImageFont.truetype(str(FONT), 24)
    name_font = ImageFont.truetype(str(FONT), 30)
    draw.rectangle((0, 0, WIDTH, 8), fill=BLURPLE)
    # A DM shows only who sent it; a server message also says where.
    where = " · ".join(part for part in (server, f"#{channel}") if part) if channel and channel != "Direct message" else ""
    draw.text((48, 34), where or "Discord", font=small, fill=MUTED)

    # The text gets smaller for long messages, so it always fits on the picture.
    size, lines = 52, []
    while size >= 26:
        font = ImageFont.truetype(str(FONT), size)
        lines = _wrap(draw, text, font, WIDTH - 200)
        if len(lines) * size * 1.45 <= HEIGHT - 210:
            break
        size -= 4
    lines = lines[:8]
    bubble_height = int(len(lines) * size * 1.45) + 110
    top = max(90, (HEIGHT - bubble_height) // 2 + 20)
    draw.rounded_rectangle((32, top, WIDTH - 32, top + bubble_height), radius=24, fill=BUBBLE)
    face = avatar_image.resize((64, 64)) if avatar_image else None
    if face:
        mask = Image.new("L", (64, 64), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 64, 64), fill=255)
        image.paste(face, (56, top + 24), mask)
    else:
        draw.ellipse((56, top + 24, 120, top + 88), fill=BLURPLE)
        draw.text((88, top + 56), (author or "?")[:1].upper(), font=name_font, fill=TEXT, anchor="mm")
    draw.text((140, top + 30), author or "Someone", font=name_font, fill=TEXT)
    y = top + 84
    for line in lines:
        draw.text((140, y), line, font=font, fill=TEXT)
        y += int(size * 1.45)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()

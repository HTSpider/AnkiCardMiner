"""Made-up manga pages for the tests: bubbles with one or more columns of text, and drawing that isn't text."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT = Path(__file__).resolve().parent.parent / "miner" / "fonts" / "Noto Sans JP.otf"


def draw_page(bubbles, size=(960, 1400), letter=30, colour="black"):
    """bubbles: [(x, y, [columns, right to left])], x and y being the bubble's top left. Returns (page, [text boxes in pixels])."""
    page = Image.new("RGB", size, "white")
    pen, font, boxes = ImageDraw.Draw(page), ImageFont.truetype(str(FONT), letter), []
    pen.rectangle((8, 8, size[0] - 8, size[1] - 8), outline="black", width=4)
    for n in range(40):  # hatching, bottom left
        pen.line((20 + n * 6, size[1] - 160, 60 + n * 6, size[1] - 20), fill="black")
    for x, y, columns in bubbles:
        w, h = int(len(columns) * letter * 1.4), max(map(len, columns)) * letter
        pen.ellipse((x, y, x + w + 80, y + h + 100), fill="white", outline="black", width=3)
        for c, column in enumerate(columns):
            for n, mark in enumerate(column):
                pen.text((x + 40 + w - (c + 0.5) * letter * 1.4, y + 50 + (n + 0.5) * letter), mark, font=font, fill=colour, anchor="mm")
        boxes.append((x + 40, y + 50, x + 40 + w, y + 50 + h))
    return page, boxes

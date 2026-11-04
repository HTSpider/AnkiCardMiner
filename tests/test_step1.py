"""Runs step 1 on the test screenshots and on the live viewer window."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
from pathlib import Path

from PIL import Image, ImageDraw

from capture import find_dialogue_box, find_viewer_window, grab_window, prepare_box

HERE = Path(__file__).parent
OUTPUT = HERE / "output" / "step1"
OUTPUT.mkdir(parents=True, exist_ok=True)

results = []


def process(name, image):
    box = find_dialogue_box(image)
    if box is None:
        print(f"{name}: picture {image.size}, NO BOX FOUND")
        image.save(OUTPUT / f"{name}_nobox.png")
        return
    enlarged, factor = prepare_box(image, box)
    enlarged.save(OUTPUT / f"{name}_box.png")
    print(f"{name}: picture {image.size}, box {box}, enlarged x{factor} to {enlarged.size}")
    results.append((name, enlarged))


for path in sorted((HERE / "test_images").glob("*.png")):
    process(path.stem, Image.open(path))

hwnd = find_viewer_window()
if hwnd is None:
    print("live: viewer window not open")
else:
    frame = grab_window(hwnd)
    frame.save(OUTPUT / "live_full_window.png")
    process("live", frame)

width = 1200
rows = []
for name, picture in results:
    scaled = picture.resize((width, picture.height * width // picture.width), Image.NEAREST)
    rows.append((name, scaled))
sheet = Image.new("RGB", (width, sum(p.height + 24 for _, p in rows)), "white")
y = 0
for name, picture in rows:
    ImageDraw.Draw(sheet).text((6, y + 6), name, fill="black")
    sheet.paste(picture, (0, y + 24))
    y += picture.height + 24
sheet.save(OUTPUT / "comparison.png")
print("Saved", OUTPUT / "comparison.png")

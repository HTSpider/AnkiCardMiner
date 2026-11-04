"""Draws the app's icon. The desktop shortcut that uses it is made from PowerShell."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = 256
image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=52, fill=(122, 162, 255, 255))
font = ImageFont.truetype(r"C:\Windows\Fonts\YuGothB.ttc", 170)
draw.text((SIZE / 2, SIZE / 2 - 4), "語", font=font, fill=(11, 16, 32, 255), anchor="mm")
image.save(Path(__file__).resolve().parents[1] / "icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon.ico written")

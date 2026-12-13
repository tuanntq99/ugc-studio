"""Vẽ icon chữ U trên nền hồng (giống logo sidebar) → packaging/ugc-studio.ico."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).with_name("ugc-studio.ico")
S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(240, 69, 122, 255))
try:
    font = ImageFont.truetype("segoeuib.ttf", 170)
except OSError:
    font = ImageFont.load_default()
d.text((S / 2, S / 2 + 4), "U", font=font, fill="white", anchor="mm")
img.save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(OUT)

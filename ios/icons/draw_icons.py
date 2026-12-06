# Draws the two candidate 1024x1024 app icons for M02 Print (A is in use).
# Usage: python draw_icons.py OUTDIR  (needs Pillow and macOS Arial Bold)
import sys
from PIL import Image, ImageDraw, ImageFont

S = 1024
out = sys.argv[1]


def gradient(top, bottom):
    img = Image.new("RGB", (S, S))
    d = ImageDraw.Draw(img)
    for y in range(S):
        t = y / (S - 1)
        d.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return img


def font(size):
    return ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", size)


def checker_heart(d, cx, cy, size):
    # a dithered-looking heart made of square "dots", like the printer's output
    dot = size // 12
    for gy in range(-6, 7):
        for gx in range(-7, 8):
            x, y = gx / 6.0, -gy / 6.0
            if (x * x + y * y - 0.6) ** 3 - x * x * y ** 3 * 1.2 <= 0 and (gx + gy) % 2 == 0:
                px, py = cx + gx * dot, cy + gy * dot
                d.rectangle([px, py, px + dot - 4, py + dot - 4], fill=(20, 20, 20))


# A: printer body with a label strip coming out, dithered heart on the label
a = gradient((52, 199, 189), (20, 120, 160))
d = ImageDraw.Draw(a)
d.rounded_rectangle([300, 130, 724, 560], 24, fill=(255, 255, 255))  # label strip
checker_heart(d, 500, 330, 300)
d.rounded_rectangle([170, 500, 854, 880], 120, fill=(245, 245, 240))  # printer body
d.rounded_rectangle([260, 540, 764, 580], 20, fill=(60, 60, 60))  # paper slot
d.text((512, 735), "M02", font=font(190), fill=(20, 120, 160), anchor="mm")
a.save(f"{out}/icon_a.png")

# B: a sticker label curling off, with dithered "M02" banner text
b = gradient((255, 159, 67), (238, 82, 83))
d = ImageDraw.Draw(b)
d.rounded_rectangle([120, 300, 904, 724], 60, fill=(255, 255, 255))
d.polygon([(904, 600), (904, 724), (780, 724)], fill=(220, 220, 220))  # curled corner
d.text((512, 512), "M02", font=font(300), fill=(20, 20, 20), anchor="mm")
for x in range(140, 885, 24):  # dotted tear line
    d.rectangle([x, 270, x + 12, 282], fill=(255, 255, 255))
    d.rectangle([x, 742, x + 12, 754], fill=(255, 255, 255))
b.save(f"{out}/icon_b.png")

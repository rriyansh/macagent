"""Render the README's animated architecture (optional authoring tool).

Install Pillow separately. Set ARCHITECTURE_FONT_DIR to a directory with
DejaVuSans.ttf and DejaVuSans-Bold.ttf if they are not on the Linux default path.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT_DIR = Path(os.getenv("ARCHITECTURE_FONT_DIR", "/usr/share/fonts/truetype/dejavu"))
SIZE = (1040, 480)
BG, PANEL, LINE, MUTED, INK = 14, 24, 66, 182, 246
BOX_WIDTH = 235
X = (45, 403, 761)
Y = (131, 268)
ROUTES = (
    ("PHONE / PRIVATE HTTPS", ("Phone PWA", "Paired browser UI"),
     ("Tailscale Serve", "Forwards phone port only"),
     ("Phone service", "Loopback :8766 · paired")),
    ("DESKTOP / SAME MAC", ("Desktop UI", "Local browser"),
     ("Desktop service", "Loopback :8765 · agent"),
     ("Ollama + tools", "Approval for state changes")),
)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    take = FONT_DIR / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    return ImageFont.truetype(str(take), size)


TINY, SMALL, CARD, LARGE = font(13, True), font(15), font(21, True), font(38, True)


def base() -> Image.Image:
    image = Image.new("L", SIZE, BG)
    draw = ImageDraw.Draw(image)
    draw.text((45, 24), "MAC AGENT   /   SYSTEM ARCHITECTURE", font=TINY, fill=MUTED)
    draw.text((43, 50), "Two services. One Mac.", font=LARGE, fill=INK)
    draw.line((45, 105, 995, 105), fill=LINE)
    for (label, *cards), top in zip(ROUTES, Y, strict=True):
        draw.text((45, top), label, font=TINY, fill=MUTED)
        for pos, (heading, caption) in zip(X, cards, strict=True):
            draw.rounded_rectangle((pos, top+29, pos+BOX_WIDTH, top+110), 9, fill=PANEL, outline=LINE)
            if draw.textlength(heading, font=CARD) > BOX_WIDTH-30 or draw.textlength(caption, font=SMALL) > BOX_WIDTH-30:
                raise ValueError("Architecture label exceeds card width")
            draw.text((pos+15, top+44), heading, font=CARD, fill=INK)
            draw.text((pos+15, top+77), caption, font=SMALL, fill=MUTED)
        for left, right in zip(X, X[1:]):
            first, last = left+BOX_WIDTH+12, right-12
            center = top+70
            draw.line((first, center, last, center), fill=LINE, width=2)
            draw.line([(last-7, center-5), (last, center), (last-7, center+5)], fill=MUTED, width=2)
    draw.line((45, 408, 995, 408), fill=LINE)
    return image


def footer(draw: ImageDraw.ImageDraw, active: str) -> None:
    draw.text((45, 431), active, font=TINY, fill=INK)
    draw.text((248, 429), "Native preview: off by default; one window, locally approved.", font=SMALL, fill=MUTED)


def main() -> None:
    fixed = base()
    palette = Image.new("P", (1, 1))
    shades = [round(index * 255 / 31) for index in range(32)]
    palette.putpalette([shade for shade in shades for _ in range(3)] + [0] * (768-32*3))
    frames = []
    for index in range(72):
        phase = index // 36
        progress = (index % 36) / 36
        frame = fixed.copy()
        draw = ImageDraw.Draw(frame)
        label = ("PHONE REQUEST", "DESKTOP REQUEST")[phase]
        footer(draw, label)
        y = Y[phase]+70
        for segment, (left, right) in enumerate(zip(X, X[1:])):
            local = (progress - segment*0.47) / 0.48
            if not 0 <= local <= 1:
                continue
            eased = 0.5-0.5*math.cos(math.pi*local)
            x = left+BOX_WIDTH+12 + (right-left-BOX_WIDTH-24)*eased
            draw.ellipse((x-5, y-5, x+5, y+5), fill=INK)
        frames.append(frame.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE))
    frames[0].save(ROOT / "docs" / "architecture.gif", save_all=True, append_images=frames[1:],
                   duration=80, loop=0, optimize=True)


if __name__ == "__main__":
    main()

"""1200x630 link-preview images for route pages (build_pages.py), in the site's colours and font.

Same look as web/og/og.html (the generic og.png), drawn with Pillow so CI needs no browser.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parent / "fonts"  # Atkinson Hyperlegible, SIL OFL (OFL.txt)
W, H, PAD = 1200, 630, 80
BG, PRIMARY, INK_SOFT = "#eff6ff", "#1e3a8a", "#475569"
BELOW, ACCENT, BORDER = "#15803d", "#c2410c", "#bfdbfe"


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"AtkinsonHyperlegible-{'Bold' if bold else 'Regular'}.ttf"), size)


def _fit(draw: ImageDraw.ImageDraw, text: str, max_w: int, start: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    """Largest font size from `start` down at which `text` fits in `max_w` pixels."""
    size = start
    while size > 28 and draw.textlength(text, font=_font(size, bold)) > max_w:
        size -= 4
    return _font(size, bold)


def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # brand: the site's mark (a price dropping below a line) + name
    d.rounded_rectangle((PAD, 56, PAD + 48, 104), radius=7, fill=PRIMARY)
    d.rectangle((PAD, 81, PAD + 48, 84), fill="#ffffff")
    d.ellipse((PAD + 27, 87, PAD + 41, 101), fill=BELOW)
    d.text((PAD + 64, 80), "Czarterowe okazje", font=_font(34, True), fill=PRIMARY, anchor="lm")
    return img, d


def best_image(rows: list[tuple[str, str, str, str]], title: str) -> Image.Image:
    """Up to five lines of (route, dates, price, discount) for /najlepsze-okazje."""
    img, d = _canvas()
    d.text((PAD, 134), title, font=_fit(d, title, W - 2 * PAD, 48), fill=PRIMARY)
    for i, (route, dates, price, off) in enumerate(rows):
        y = 214 + i * 80
        d.line((PAD, y, W - PAD, y), fill=BORDER, width=2)
        d.text((PAD, y + 10), route, font=_fit(d, route, 660, 34), fill=PRIMARY)
        d.text((PAD, y + 48), dates, font=_font(22), fill=INK_SOFT)
        d.text((W - PAD - 120, y + 41), price, font=_font(44, True), fill=BELOW, anchor="rm")
        d.text((W - PAD, y + 41), off, font=_font(32, True), fill=ACCENT, anchor="rm")
    return img


def route_image(title: str, kicker: str, price: str, details: str, badge: str | None,
                footer: str) -> Image.Image:
    img, d = _canvas()

    d.text((PAD, 140), kicker.upper(), font=_font(24, True), fill="#1d4ed8")
    title_font = _fit(d, title, W - 2 * PAD, 84)
    d.text((PAD, 174), title, font=title_font, fill=PRIMARY)

    # price block
    y = 392
    d.text((PAD, y), "od", font=_font(40, True), fill=INK_SOFT, anchor="ls")
    x = PAD + d.textlength("od ", font=_font(40, True))
    d.text((x, y), price, font=_font(96, True), fill=BELOW, anchor="ls")
    d.text((PAD, y + 22), details, font=_fit(d, details, W - 2 * PAD, 30, bold=False), fill=INK_SOFT)

    if badge:
        f = _font(30, True)
        bw = d.textlength(badge, font=f) + 40
        d.rounded_rectangle((PAD, 470, PAD + bw, 526), radius=8, fill="#fbe9e1")
        d.text((PAD + 20, 498), badge, font=f, fill=ACCENT, anchor="lm")

    d.line((PAD, H - 72, W - PAD, H - 72), fill=BORDER, width=2)
    d.text((PAD, H - 40), footer, font=_font(24), fill=INK_SOFT, anchor="lm")
    return img

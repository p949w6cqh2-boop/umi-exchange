"""Draw the site's icon (option 302, 2026-12-12).

The mark is the band along the foot of the link-preview card (static/img/og-card.png) made
small: the serif "r" of the reciprocalaid.network wordmark, in stone on evergreen. The colours
are DESIGN.md's tokens and the letter is drawn in the site's own Newsreader, so the icon adds no
new brand element. To change the mark, change the constants below and run, from the repo root:

    .venv/bin/python scripts/make_favicon.py

It writes static/img/favicon-32.png, static/img/apple-touch-icon.png and root_files/favicon.ico.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "static" / "fonts" / "newsreader-var.woff2"
EVERGREEN = "#275D4C"  # --umi-primary
STONE = "#F6F4EE"  # --umi-bg
LETTER = "r"
WEIGHT, OPTICAL_SIZE = 700, 12  # the font's two axes; a small optical size has sturdier serifs
INK_HEIGHT = 0.62  # the letter's inked height, as a share of the square
SUPERSAMPLE = 8  # draw large, then shrink, so the edges are smooth


def draw(size: int, corner: float) -> Image.Image:
    """One icon, `size` pixels square, corners rounded by `corner` (a share of the side)."""
    side = size * SUPERSAMPLE
    image = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, side - 1, side - 1), radius=round(side * corner), fill=EVERGREEN)

    font = ImageFont.truetype(str(FONT), side)
    font.set_variation_by_axes([WEIGHT, OPTICAL_SIZE])
    left, top, right, bottom = pen.textbbox((0, 0), LETTER, font=font)
    font = ImageFont.truetype(str(FONT), round(side * side * INK_HEIGHT / (bottom - top)))
    font.set_variation_by_axes([WEIGHT, OPTICAL_SIZE])
    left, top, right, bottom = pen.textbbox((0, 0), LETTER, font=font)
    origin = ((side - (right - left)) / 2 - left, (side - (bottom - top)) / 2 - top)
    pen.text(origin, LETTER, font=font, fill=STONE)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    draw(32, corner=0.22).save(ROOT / "static" / "img" / "favicon-32.png", optimize=True)
    # iOS rounds the corners itself and paints transparency black, so this one is full-bleed.
    draw(180, corner=0).convert("RGB").save(ROOT / "static" / "img" / "apple-touch-icon.png", optimize=True)
    (ROOT / "root_files").mkdir(exist_ok=True)
    # Each size drawn at its own size, so the 16px one is not a blurred copy of the 48px one.
    small = [draw(16, corner=0.22), draw(32, corner=0.22)]
    draw(48, corner=0.22).save(
        ROOT / "root_files" / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)], append_images=small
    )


if __name__ == "__main__":
    main()

#!/usr/bin/env python
"""Stamp static/img/og-card.png with the sha256 of its source, docs/assets/og-card.html.

Run after re-rendering the picture (the steps are in the source file's header). The stamp lives in a
PNG text chunk; tests/test_og_card_current.py fails when the source changes and the picture does not.
"""

import hashlib
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "assets" / "og-card.html"
PICTURE = ROOT / "static" / "img" / "og-card.png"


def main():
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    with Image.open(PICTURE) as img:
        img.load()
        if img.size != (1200, 630):
            raise SystemExit(f"refusing: {PICTURE} is {img.size}, not 1200x630")
        info = PngInfo()
        info.add_text("og-card-source-sha256", digest)
        img.convert("RGB").save(PICTURE, "PNG", pnginfo=info, optimize=True)
    print(f"stamped {PICTURE.relative_to(ROOT)} with source sha256 {digest[:12]}…")


if __name__ == "__main__":
    main()

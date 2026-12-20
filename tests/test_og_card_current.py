"""The link-preview picture is rendered from its source, and must not drift from it (2026-12-15).

The spelling change fixed docs/assets/og-card.html, but static/img/og-card.png kept the old words in
its pixels, because nothing tied the picture to its source. The picture now carries the source's
sha256 in a PNG text chunk, the same way the /protocol/ fragment carries its spec's hash.
"""

import hashlib
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "assets" / "og-card.html"
PICTURE = ROOT / "static" / "img" / "og-card.png"


def test_og_card_is_the_open_graph_size():
    with Image.open(PICTURE) as img:
        assert img.size == (1200, 630)


def test_og_card_is_current_with_its_source():
    with Image.open(PICTURE) as img:
        stamp = img.text.get("og-card-source-sha256")
    assert stamp, "static/img/og-card.png carries no source hash: re-render it, then run scripts/stamp_og_card.py"
    assert stamp == hashlib.sha256(SOURCE.read_bytes()).hexdigest(), (
        "static/img/og-card.png is stale: re-render docs/assets/og-card.html, then run scripts/stamp_og_card.py"
    )

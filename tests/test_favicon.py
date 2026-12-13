"""The site's icon (site scan 2026-12-12, finding 4; option 302).

Browser tabs showed a blank icon: no page declared one and /favicon.ico was 404. Every page now
declares a 32px PNG and an Apple touch icon, and /favicon.ico is served from WHITENOISE_ROOT for
the browsers and tools that ask for it by that name.
"""

from pathlib import Path

import pytest
from django.conf import settings
from django.templatetags.static import static
from PIL import Image

STATIC_IMG = Path(__file__).resolve().parent.parent / "static" / "img"


@pytest.mark.django_db
def test_pages_declare_the_icon(client):
    html = client.get("/auth/login/").content.decode()
    icon = f'<link rel="icon" href="{static("img/favicon-32.png")}" type="image/png" sizes="32x32">'
    touch = f'<link rel="apple-touch-icon" href="{static("img/apple-touch-icon.png")}">'
    assert icon in html
    assert touch in html


@pytest.mark.django_db
def test_favicon_ico_is_served_at_the_site_root(client):
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    body = b"".join(response.streaming_content) if response.streaming else response.content
    assert body[:4] == b"\x00\x00\x01\x00"  # an ICO file's header


def test_icon_files_are_the_sizes_the_pages_declare():
    assert Image.open(STATIC_IMG / "favicon-32.png").size == (32, 32)
    assert Image.open(STATIC_IMG / "apple-touch-icon.png").size == (180, 180)
    ico = Image.open(Path(settings.WHITENOISE_ROOT) / "favicon.ico")
    assert {(16, 16), (32, 32), (48, 48)} <= set(ico.info["sizes"])

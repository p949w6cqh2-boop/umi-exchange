"""Realistic pictures (2026-12-23, the founder's word). A picture that looks like a photograph has to
say that it is not one, hold its own shape while it loads, and stay light enough for a phone."""

import re
import struct
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from apps.communities.identity import SCENE_SLUGS

ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / "static/img/scenes"
MADE_WITH_AI = "The pictures here are made with AI. The people in them are not real."
# IPTC's own words, in a file, for "this picture was made by AI": search engines and photo tools read it.
AI_LABEL = b"http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"


def _webp_size(data):
    """Width and height from a WebP file's own header: lossy, lossless or extended."""
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    kind = data[12:16]
    if kind == b"VP8 ":
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if kind == b"VP8L":
        bits = struct.unpack("<I", data[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    assert kind == b"VP8X"
    return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1


@pytest.mark.parametrize("slug", SCENE_SLUGS)
def test_each_picture_has_the_shape_its_tag_says(slug):
    # The tag's width and height hold the space while the file is on its way. A new file with
    # another shape makes the words under it jump when it arrives.
    tag = (ROOT / f"templates/illustrations/_{slug}.html").read_text()
    said = tuple(int(re.search(rf'{side}="(\d+)"', tag).group(1)) for side in ("width", "height"))
    assert _webp_size((SCENES / f"{slug}.webp").read_bytes()) == said


@pytest.mark.parametrize("slug", SCENE_SLUGS)
def test_each_picture_is_light_enough_for_a_phone(slug):
    assert (SCENES / f"{slug}.webp").stat().st_size <= 400_000


@pytest.mark.parametrize("slug", SCENE_SLUGS)
def test_each_picture_file_carries_the_standard_ai_label(slug):
    # The footer tells whoever reads the page. A file that is saved or shared leaves the page behind.
    assert AI_LABEL in (SCENES / f"{slug}.webp").read_bytes()


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["landing", "about", "beliefs", "why-umi", "login"])
def test_every_page_says_the_pictures_are_made_with_ai(name):
    assert Client().get(reverse(name)).content.decode().count(MADE_WITH_AI) == 1


def test_the_home_page_picture_sits_behind_the_words_and_buttons():
    # It was painted over the quick buttons on a computer: faint enough for a block print, not for this.
    header = (ROOT / "templates/hub/_hub_body.html").read_text().split("<header", 1)[1].split(">", 1)[0]
    assert "isolate" in header, "without its own layer, 'behind' would mean behind the whole page"
    for sheet in ("static/css/input.css", "static/css/output.css"):
        rule = re.search(r"\.umi-scene-wash\s*\{([^}]*)\}", (ROOT / sheet).read_text()).group(1)
        assert re.search(r"z-index:\s*-1", rule), sheet

"""A shared link carries a preview (option 269, the steward's key 2026-12-09).

Before this, no page had a description, an Open Graph block or a Twitter card, so a link to the
site pasted into a post or a message showed a bare title. Every page that extends base.html now
carries the site's own line as its description and one preview card, with the image addressed
absolutely from SITE_URL (a scraper does not resolve a relative path)."""

import re

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.urls import reverse

pytestmark = pytest.mark.django_db

PUBLIC = ["landing", "about", "beliefs", "why-umi", "privacy"]


def _meta(body, attr, key):
    m = re.search(rf'<meta {attr}="{re.escape(key)}" content="([^"]*)"', body)
    return m.group(1) if m else None


@pytest.mark.parametrize("name", PUBLIC)
def test_public_pages_carry_a_link_preview(client, name):
    body = client.get(reverse(name)).content.decode()
    assert _meta(body, "name", "description")
    assert _meta(body, "property", "og:title")
    assert _meta(body, "property", "og:description")
    assert _meta(body, "property", "og:type") == "website"
    assert _meta(body, "property", "og:site_name") == "Reciprocal Aid Network"
    assert _meta(body, "name", "twitter:card") == "summary_large_image"


def test_preview_image_is_absolute_and_ships(client):
    body = client.get(reverse("landing")).content.decode()
    img = _meta(body, "property", "og:image")
    assert img and img.startswith(settings.SITE_URL.rstrip("/") + "/static/")
    assert "og-card" in img
    assert "//static/" not in img  # SITE_URL joined once, not doubled
    assert _meta(body, "name", "twitter:image") == img
    assert _meta(body, "property", "og:image:width") == "1200"
    assert _meta(body, "property", "og:image:height") == "630"
    assert _meta(body, "property", "og:image:alt")
    assert finders.find("img/og-card.png"), "the preview image must ship in static/"


def test_description_is_the_sites_own_line(client):
    body = client.get(reverse("landing")).content.decode()
    line = "A quiet notice-board where neighbors ask and neighbors answer."
    assert _meta(body, "name", "description") == line
    assert _meta(body, "property", "og:description") == line
    # The same line, on the page a shared link opens: a preview must not promise what the page does not.
    assert line in re.sub(r"\s+", " ", body.split("</head>", 1)[1])

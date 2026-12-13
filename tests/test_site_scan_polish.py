"""Two small things the 2026-12-12 site scan found (findings 3 and 5).

The sign-in pages' titles dropped the site name every other page carries, and
www.reciprocalaid.network served the whole site instead of forwarding to the main address.
"""

from pathlib import Path

import pytest

pytestmark = pytest.mark.django_db

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("url", ["/auth/login/", "/auth/register/", "/auth/password/reset/"])
def test_sign_in_page_titles_name_the_site(client, url):
    body = client.get(url).content.decode()
    title = body.split("<title>", 1)[1].split("</title>", 1)[0].strip()
    assert title.endswith(" · Reciprocal Aid Network"), title


def test_www_forwards_to_the_main_address():
    caddy = (REPO_ROOT / "docker" / "Caddyfile.prod").read_text()
    sites = [line.rstrip("{ ").strip() for line in caddy.splitlines() if line.rstrip().endswith("{")]
    assert "www.reciprocalaid.network" in sites
    assert "reciprocalaid.network" in sites
    assert "redir https://reciprocalaid.network{uri} permanent" in caddy

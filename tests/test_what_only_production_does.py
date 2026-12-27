"""The suite runs with a plain file store and a cache inside each process. The real site has neither, so two
ways to break it passed every test here and would have shown on the live site first (key 697, 2026-12-26):

* there, a page that names a file that isn't there is an error page, not a missing picture;
* there, the sign-in limit counts in Redis.
"""

import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.template import Context, Template

from apps.accounts.ratelimit import check
from apps.communities.identity import SCENE_SLUGS
from config.settings import base

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
NAMED = re.compile(r"""\{%\s*static\s+(?:'([^']+)'|"([^"]+)"|(\S+))""")


def _every_file_a_page_names():
    names = {f"img/scenes/{slug}.webp" for slug in SCENE_SLUGS}  # these are put together in the view
    for page in TEMPLATES.rglob("*"):
        if page.is_file():
            for single, double, worked_out in NAMED.findall(page.read_text(encoding="utf-8")):
                assert not worked_out, f"{page.name} works a file name out, so nothing here can check it"
                names.add(single or double)
    return names


def test_every_file_a_page_names_is_one_the_live_site_can_find(settings, tmp_path):
    settings.STATIC_ROOT = tmp_path
    settings.STORAGES = base.STORAGES
    call_command("collectstatic", interactive=False, verbosity=0)  # what a release does with them
    names = _every_file_a_page_names()
    assert len(names) > 20, "it read the pages"

    def answer(name):
        try:
            return Template("{% load static %}{% static '" + name + "' %}").render(Context())
        except ValueError:
            return "an error page"

    assert answer("css/no-such-file.css") == "an error page", "this is the live site's store"
    assert answer("css/output.css").startswith("/static/css/output.")
    assert sorted(name for name in names if answer(name) == "an error page") == []


@pytest.mark.parametrize("where", ["in this process", "in Redis"])
def test_the_sign_in_limit_counts(settings, monkeypatch, where):
    if where == "in Redis":
        if not base.REDIS_URL:
            pytest.skip("needs REDIS_URL. The run on GitHub has one")
        settings.CACHES = {"default": {**base.CACHES["default"], "KEY_PREFIX": uuid.uuid4().hex}}
        assert "redis" in settings.CACHES["default"]["BACKEND"], "this is the live site's cache"
    monkeypatch.setattr("apps.accounts.ratelimit.time", SimpleNamespace(time=lambda: 1_000_000.0))
    somebody = uuid.uuid4().hex
    assert [check(somebody, 2, 3600)[0] for _ in range(4)] == [True, True, False, False]
    assert check(uuid.uuid4().hex, 2, 3600)[0], "and somebody else is not stopped"

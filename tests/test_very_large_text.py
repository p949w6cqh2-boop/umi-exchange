"""Key 693 (2026-12-26): a phone set to very large text. At 200% it shows the page in half its width, 160 to 215 pixels,
and the bar at the top fell apart there: the site's name ran down the screen one letter at a time and covered the page.

A test can't measure a page. These hold what the pages were measured with, in two browsers, down to 160 pixels wide (the
smallest iPhone at 200%).
"""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from tests.conftest import MemberFactory, UserFactory

pytestmark = pytest.mark.django_db

ROOT = Path(settings.BASE_DIR)
OUTPUT_CSS = (ROOT / "static/css/output.css").read_text()
TINY = "max-[319.98px]:hidden"  # Tailwind's way to say: under 320 pixels wide, leave it out


def _page(user, path):
    client = Client()
    if user:
        client.force_login(user)
    return client.get(path).content.decode()


def _bar(html):
    return re.search(r"<header[^>]*umi-topbar.*?</header>", html, re.S).group(0)


def _home(member):
    return _page(member.user, reverse("hub:community", args=[member.community.slug]))


def _left_out(bar, label):
    """Is the door with this name left out of a tiny screen's bar, by itself or with the box it sits in?"""
    before, found, _ = bar.partition(label)
    assert found, f"{label!r} isn't in the bar"
    tag = before[before.rindex("<a " if "<a " in before[before.rindex("<") :] else "<button") :]
    around = before[: before.rindex(tag)].rsplit("<div", 2)
    return (
        "hidden sm:flex" in tag
        or TINY in tag
        or TINY in around[-1].split(">", 1)[0]
        or TINY in around[-2].split(">", 1)[0]
    )


# ── The bar ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_bar_scrolls_away_on_a_short_screen():
    """It stays in view only where it leaves room for the page. It is never `static`: the alerts hang from it."""
    header = re.search(r"<header[^>]*>", _page(None, "/")).group(0)
    assert "umi-topbar" in header and "sticky" not in header
    assert re.search(r"\.umi-topbar\{[^}]*position:relative", OUTPUT_CSS)
    assert re.search(r"@media \(min-height:480px\)\{\.umi-topbar\{position:sticky;top:0", OUTPUT_CSS)


def test_so_does_the_strip_of_filters_on_the_board():
    member = MemberFactory()
    board = _page(member.user, reverse("community-feed", args=[member.community.slug]))
    strip = re.search(r'<div class="[^"]*umi-filterbar[^"]*">', board).group(0)
    assert "sticky" not in strip
    room = r"@media \(min-width:360px\) and \(min-height:480px\)"
    assert re.search(room + r"\{\.umi-filterbar\{position:sticky", OUTPUT_CSS)


def test_the_names_words_stay_whole():
    """When the longest one can't fit beside the buttons, the buttons go under the name."""
    bar = _bar(_page(None, "/"))
    assert "umi-topbar__row" in bar and "umi-topbar__name" in bar
    assert re.search(r"\.umi-topbar__row\{[^}]*flex-wrap:wrap", OUTPUT_CSS)
    name = re.search(r"\.umi-topbar__name\{([^}]*)\}", OUTPUT_CSS).group(1)
    assert "min-width:min-content" in name and "overflow-wrap:break-word" in name


@pytest.mark.parametrize("role", ["member", "coordinator", "admin"])
def test_a_tiny_screens_bar_is_the_name_and_sign_out(role):
    """Everything left out of it is in the bar at the bottom, or on the home page."""
    bar = _bar(_home(MemberFactory(role=role)))
    assert not _left_out(bar, "Sign out")
    for door in ("Notifications", "Account settings", "My tags"):
        assert _left_out(bar, door), door
    if role != "member":
        assert _left_out(bar, "Community Settings")


def test_someone_who_vouches_keeps_that_door():
    """No other page leads to it."""
    assert not _left_out(_bar(_home(MemberFactory(role="intake"))), "Vouch for a neighbor")


def test_someone_with_no_community_keeps_every_door():
    """There is no bar at the bottom for them."""
    page = _page(UserFactory(), reverse("account-settings"))
    assert "umi-bottomnav" not in page, "control"
    bar = _bar(page)
    for door in ("Notifications", "Account settings", "Sign out"):
        assert not _left_out(bar, door), door


def test_each_button_in_the_bar_is_as_wide_as_a_finger():
    bar = _bar(_home(MemberFactory()))
    for door in ("Notifications", "Account settings", "Sign out"):
        tag = bar[: bar.index(f'aria-label="{door}"')].rsplit("<", 1)[1]
        has = set(re.search(r'class="([^"]*)"', tag).group(1).split())
        assert {"min-h-[44px]", "min-w-[44px]", "justify-center"} <= has, door


# ── What was only in the bar ─────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("role, leads", [("coordinator", True), ("admin", True), ("member", False), ("intake", False)])
def test_a_coordinators_home_page_leads_to_settings(role, leads):
    member = MemberFactory(role=role)
    main = _home(member).split("<main", 1)[1].split("</main>", 1)[0]
    assert (f'href="{reverse("community-settings", args=[member.community.slug])}"' in main) is leads


# ── Room for the words ───────────────────────────────────────────────────────────────────────────────────────────


def test_the_space_around_the_words_goes_back_to_them():
    at = OUTPUT_CSS.index("@media (max-width:319.98px){.umi-container{")
    for box in (".umi-card{", ".btn-primary,", ".btn-secondary{"):
        assert box in OUTPUT_CSS[at:].split("}}", 1)[0], box
    assert at > OUTPUT_CSS.index(r".\!p-7{"), "it has to come later, or the padding a page gives its own card would win"


def test_the_ways_back_in_may_wrap():
    """ "Have a recovery code?" on one line is 153 pixels wide. It pushed the sign-in page sideways."""
    page = _page(None, reverse("login"))
    for name in ("password_reset", "username_recovery", "recovery-code-redeem"):
        link = re.search(rf'<a href="{reverse(name)}" class="([^"]*)"', page).group(1).split()
        assert "min-[320px]:whitespace-nowrap" in link and "whitespace-nowrap" not in link, name


def test_i_will_explore_on_my_own_has_room():
    steps = _home(MemberFactory()).split('id="hub-first-steps-h"', 1)
    assert "flex-wrap" in steps[0].rsplit("<div", 1)[1], "it goes under the title when it can't sit beside it"
    assert "shrink-0" not in steps[1].split("on my own", 1)[0].rsplit("<button", 1)[1].split(">", 1)[0]

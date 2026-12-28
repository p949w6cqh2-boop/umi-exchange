"""Key 647 (2026-12-25): on a phone, words stay whole and the alerts are all on the screen.

Any word may break anywhere (static/css/input.css, `body`), so a long one never runs off the page. In a box too
narrow for its words that broke ordinary ones too: "Communit / y Settings" on every page a coordinator opened. And
the bell's panel hung from the middle of the bar, so a quarter of it or more was off the left edge.

A test can't measure a page. These hold what the pages were measured with, at 390, 360 and 320 pixels.
"""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.casework.tests.conftest import _encryption_key, auth, world  # noqa: F401
from apps.needs.models import Need
from apps.tags.models import MemberTag, Tag
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory

ROOT = Path(settings.BASE_DIR)
OUTPUT_CSS = (ROOT / "static/css/output.css").read_text()


def _page(member, name, *args):
    client = Client()
    client.force_login(member.user)
    return client.get(reverse(name, args=args)).content.decode()


def _bar(member):
    return _page(member, "hub:community", member.community.slug).split("<header", 1)[1].split("</header>", 1)[0]


def _link(html, name, *args):
    """The whole <a> that goes to this page, as (its opening tag, what is in it)."""
    where = re.escape(reverse(name, args=args))
    found = re.search(rf'(<a href="{where}"[^>]*>)(.*?)</a>', html, re.S)
    return found.groups() if found else ("", "")


def test_a_box_beside_a_button_leaves_the_button_its_words():
    """A text box won't go under its own width unless it's told it may, so on a small phone the button beside it
    was squeezed to a letter a line and pushed off the page."""
    rows = []
    for path in (ROOT / "templates").rglob("*.html"):
        for form in re.findall(r'<form[^>]*class="flex items-center[^"]*"[^>]*>.*?</form>', path.read_text(), re.S):
            boxes = re.findall(r'<input type="text"[^>]*class="([^"]*)"', form, re.S)
            buttons = re.findall(r'<button[^>]*class="([^"]*)"', form, re.S)
            if boxes and buttons:
                rows.append(path.name)
                assert all("min-w-0" in box.split() for box in boxes), (path, boxes)
                assert all("shrink-0" in button.split() for button in buttons), (path, buttons)
    assert rows.count("settings.html") >= 2, rows


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["coordinator", "admin"])
def test_a_coordinators_bar_has_room_for_its_words(role):
    member = MemberFactory(role=role)
    slug = member.community.slug
    tag, words = _link(_bar(member), "community-settings", slug)
    assert 'aria-label="Community Settings"' in tag and "whitespace-nowrap" in tag
    assert '<span class="sm:hidden">Settings</span>' in words
    assert '<span class="hidden sm:inline">Community Settings</span>' in words
    assert "hidden sm:flex" in _link(_bar(member), "tags:my-tags", slug)[0], "no room for both on a phone"


@pytest.mark.django_db
def test_someone_who_only_vouches_has_room_too():
    member = MemberFactory(role="intake")
    tag, words = _link(_bar(member), "member-vouch-page", member.community.slug)
    assert 'aria-label="Vouch for a neighbor"' in tag and "whitespace-nowrap" in tag
    assert '<span class="sm:hidden">Vouch</span>' in words
    assert "hidden sm:flex" in _link(_bar(member), "tags:my-tags", member.community.slug)[0]


@pytest.mark.django_db
def test_a_members_bar_still_says_my_tags():
    member = MemberFactory()
    tag, words = _link(_bar(member), "tags:my-tags", member.community.slug)
    assert "My tags" in words and "whitespace-nowrap" in tag
    # Only a screen under 320 pixels leaves it out, and the home page has it there (test_very_large_text.py).
    assert "hidden" not in tag.replace("max-[319.98px]:hidden", "")


@pytest.mark.django_db
def test_a_visitors_way_in_stays_on_one_line():
    """It is on every page somebody without an account opens. The name beside it gives way, and on the
    smallest screens, where that would cut the name's own words, the button says it in one."""
    tag, words = _link(Client().get("/").content.decode().split("</header>", 1)[0], "register")
    assert "whitespace-nowrap" in tag and 'aria-label="Join a community"' in tag
    assert '<span class="min-[360px]:hidden">Join</span>' in words
    assert '<span class="hidden min-[360px]:inline">Join a community</span>' in words


@pytest.mark.django_db
def test_a_join_code_is_never_cut_in_two():
    admin = MemberFactory(role="admin")
    code = re.search(r'<code class="([^"]+)"\s+x-text="code"', _page(admin, "community-settings", admin.community.slug))
    assert "whitespace-nowrap" in code.group(1).split()


@pytest.mark.django_db
@pytest.mark.parametrize("has_one", [True, False])
def test_the_home_page_always_leads_to_your_tags(has_one):
    """On a phone a coordinator's bar leaves "My tags" out, and somebody who had a tag had no other way there."""
    member = MemberFactory(role="coordinator")
    if has_one:
        tag = Tag.objects.create(community=member.community, label="Safe driver", slug="safe-driver")
        MemberTag.objects.create(member=member, tag=tag, status="self_claimed")
    home = _page(member, "hub:community", member.community.slug)
    corner = home.split("Your tags</h3>", 1)[1].split("</section>", 1)[0]
    assert reverse("tags:my-tags", args=[member.community.slug]) in corner


@pytest.mark.django_db
def test_the_alerts_panel_is_as_wide_as_the_phone():
    """It hangs from the bar on a phone, edge to edge, and from the bell on a wider screen."""
    bar = _bar(MemberFactory())
    bell = bar.split('x-data="disclosure"', 1)[1]
    assert bell.startswith(' class="sm:relative"'), "or the panel is placed by the bell, in the middle of the bar"
    panel = re.search(r'<div x-show="open"[^>]*class="([^"]+)"', bell, re.S).group(1).split()
    assert {"absolute", "left-4", "right-4", "top-full", "sm:left-auto", "sm:right-0", "sm:w-80"} <= set(panel)
    assert "w-80" not in panel


@pytest.mark.django_db
def test_the_waiting_list_says_everything_in_fewer_columns():
    community = CommunityFactory()
    coordinator = MemberFactory(community=community, role="coordinator")
    category = CategoryFactory(community=community, name="Groceries and meals")
    need = NeedFactory(community=community, category=category, requester=MemberFactory(community=community))
    Need.objects.filter(pk=need.pk).update(created_at=timezone.now() - timedelta(days=9), urgency="high")
    need.refresh_from_db()
    table = _page(coordinator, "community-dashboard", community.slug).split("<table", 1)[1].split("</table>", 1)[0]
    first, *others = re.findall(r"<td([^>]*)>(.*?)</td>", table.split("<tbody>", 1)[1], re.S)
    on_a_phone = re.search(r'<span class="sm:hidden[^"]*">(.*?)</span>', first[1], re.S).group(1)
    assert category.name in on_a_phone and need.get_urgency_display() in on_a_phone
    hidden = [cell for attrs, cell in others if "hidden sm:table-cell" in attrs]
    assert len(hidden) == 2 and category.name in hidden[0] and need.get_urgency_display() in hidden[1]
    assert table.count("hidden sm:table-cell") == 4, "the two columns go with their headings"


@pytest.mark.django_db
@pytest.mark.parametrize("name, whose", [("privacy", "anyone"), ("community-dashboard", "a coordinator")])
def test_a_table_never_breaks_an_ordinary_word(name, whose):
    if whose == "anyone":
        html = Client().get(reverse(name)).content.decode()
    else:
        coordinator = MemberFactory(role="coordinator")
        need = NeedFactory(community=coordinator.community, requester=MemberFactory(community=coordinator.community))
        Need.objects.filter(pk=need.pk).update(created_at=timezone.now() - timedelta(days=9))
        html = _page(coordinator, name, coordinator.community.slug)
    box, table = re.search(r'<div class="([^"]+)"[^>]*>\s*<table class="([^"]+)"', html).groups()
    assert "break-words" in table.split(), "a column is at least as wide as its longest word"
    assert "overflow-x-auto" in box.split(), "and if they don't all fit, the table moves sideways, not the page"


def test_every_screen_size_class_a_page_uses_is_in_the_stylesheet():
    """output.css is compiled from the pages. A class it hasn't got does nothing, and nothing says so."""
    missing = {}
    for page in (ROOT / "templates").rglob("*.html"):
        for classes in re.findall(r'class="([^"]*)"', page.read_text()):
            for name in re.findall(r"(?<![\w:!-])!?(?:sm|md|lg|xl|min-\[\d+px\]):[\w:!./\[\]#%()-]+", classes):
                in_css = "." + re.sub(r"([^\w-])", r"\\\1", name)
                if not re.search(re.escape(in_css) + r"(?![\w-])", OUTPUT_CSS):
                    missing.setdefault(name, page.name)
    assert missing == {}


# ── The case pages: every box fits, and the day and the hour are never cut off ──

WIDE_AS_ITS_ROW = {"min-[360px]:col-span-2", "sm:col-span-1"}


def _around(html, name):
    """The classes on the box's own space, and on the row it stands in."""
    before = html[: re.search(rf'<(?:input|select|textarea)[^>]* name="{name}"', html).start()]
    spaces = re.findall(r'<div(?: class="([^"]*)")?>', before)
    rows = re.findall(r'<div class="(grid [^"]*)"', before)
    return set(spaces[-1].split()), set(rows[-1].split())


def test_a_box_is_as_wide_as_its_space_and_never_wider():
    assert re.search(r"\.umi-input\{[^}]*width:100%", OUTPUT_CSS)


@pytest.mark.django_db
@pytest.mark.parametrize("which", ["visit", "case"])
def test_when_it_happened_has_a_row_to_itself_on_a_phone(world, auth, which):  # noqa: F811
    client = auth(world.coord_u)
    page = {
        "visit": reverse("casework:visit", args=[world.community.slug]),
        "case": reverse("casework:detail", args=[world.community.slug, world.case.pk]),
    }[which]
    html = client.get(page).content.decode()
    for name in ("kind", "occurred_at"):
        space, row = _around(html, name)
        assert WIDE_AS_ITS_ROW <= space, name
        assert {"grid-cols-1", "min-[360px]:grid-cols-2"} <= row, name
    space, row = _around(html, "duration_minutes")
    assert not space and "min-[360px]:grid-cols-2" in row, "these two still share a row"
    assert {"grid-cols-1", "sm:grid-cols-2"} <= _around(html, "co_visitor")[1], "a name is never cut short"


@pytest.mark.django_db
def test_who_can_open_a_new_case_is_said_in_full(world, auth):  # noqa: F811
    page = auth(world.coord_u).get(reverse("casework:create", args=[world.community.slug])).content.decode()
    space, row = _around(page, "sensitivity")
    assert "sm:col-span-2" in space and "sm:grid-cols-2" in row

"""The pictures on a phone (2026-12-23). The front page kept its only picture for wide screens. On
"You're connected" the picture stood between a person and the contact details they had come for.
On the match timeline each circle sat on the first letter of its own word."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
)

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parents[1]


class _Pictures(HTMLParser):
    """Each picture on a page, with the class names of everything it sits inside."""

    VOID = {"img", "input", "br", "hr", "meta", "link", "path", "source"}

    def __init__(self):
        super().__init__()
        self.open, self.found = [], {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img" and attrs.get("data-scene"):
            around = [name for _tag, names in self.open for name in names]
            self.found[attrs["data-scene"]] = around + (attrs.get("class") or "").split()
        if tag not in self.VOID:
            self.open.append((tag, (attrs.get("class") or "").split()))

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass


def _pictures(body):
    parser = _Pictures()
    parser.feed(body)
    return parser.found


def _page(member, match):
    client = Client()
    client.force_login(member.user)
    url = reverse("match-detail", kwargs={"slug": match.need.community.slug, "pk": match.pk})
    return client.get(url).content.decode()


@pytest.fixture
def match():
    community = CommunityFactory()
    asker = MemberFactory(community=community, role="member", display_name="Maria")
    helper = MemberFactory(community=community, role="member", display_name="Ben")
    helper.user.email, helper.user.email_confirmed_at = "ben@example.org", timezone.now()
    helper.user.save()
    category = CategoryFactory(community=community)
    need = NeedFactory(community=community, requester=asker, category=category, contact_pref="any")
    offer = OfferFactory(community=community, offerer=helper, category=category, contact_pref="any")
    return MatchFactory(need=need, offer=offer, proposed_by=helper, status="accepted")


def test_the_front_page_shows_its_picture_at_every_width():
    around = _pictures(Client().get(reverse("landing")).content.decode())["carrying"]
    assert "hidden" not in around


def test_the_front_page_waits_to_fetch_the_picture_until_it_is_near():
    # It sits well below the first screen, and a phone may be paying for the data.
    body = Client().get(reverse("landing")).content.decode()
    tag = re.search(r'<img[^>]*data-scene="carrying"[^>]*>', body).group(0)
    assert 'loading="lazy"' in tag


def test_contact_details_come_before_the_picture(match):
    body = _page(match.need.requester, match)
    assert body.index("You&rsquo;re connected.") < body.index("ben@example.org") < body.index('data-scene="exchange"')


def test_contact_details_are_shown_once(match):
    assert _page(match.need.requester, match).count("Contact Information") == 1


def test_a_match_still_waiting_shows_the_locked_box_and_no_picture(match):
    type(match).objects.filter(pk=match.pk).update(status="proposed")
    body = _page(match.need.requester, match)
    assert body.count("contact details until both have said yes.") == 1
    assert 'data-scene="exchange"' not in body
    assert "ben@example.org" not in body


def test_a_coordinator_who_is_not_in_the_match_sees_the_details_once_and_no_picture(match):
    coordinator = MemberFactory(community=match.need.community, role="coordinator")
    body = _page(coordinator, match)
    assert body.count("Contact Information") == 1
    assert 'data-scene="exchange"' not in body


def test_timeline_circles_sit_on_the_line_not_on_the_words():
    # The list is indented 24px (pl-6) inside a 2px line (border-l-2), and a circle is 24px wide (w-6).
    # Centered on the line, it starts 24 + 1 + 12 = 37px left of the words and ends 13px short of them.
    page = (ROOT / "templates/components/_match_timeline.html").read_text()
    assert "border-l-2" in page and " pl-6 " in page
    circles = re.findall(r"absolute (-left-\[\d+px\]) w-6 h-6", page)
    assert len(circles) == 7
    assert set(circles) == {"-left-[37px]"}


def test_the_built_stylesheet_knows_where_the_circles_go():
    # A class the build never saw does nothing, and every other check would still pass.
    css = (ROOT / "static/css/output.css").read_text()
    assert r".-left-\[37px\]{left:-37px}" in css


def test_the_ways_back_in_keep_clear_of_the_next_link():
    """Side by side on a phone, "Have a recovery code?" ran into "Create an account". It is the only way
    back in for someone with no email (2026-12-23)."""
    html = Client().get(reverse("login")).content.decode()
    for name in ("password_reset", "username_recovery", "recovery-code-redeem"):
        link = re.search(rf'<a href="{reverse(name)}" class="([^"]*)"', html)
        assert "whitespace-nowrap" in link.group(1), name
    rows = html[: html.index("Forgot password?")].rsplit("<div", 1)[1]
    assert "flex-col" in rows, "the links and the sign-up line each get their own row"

"""A newcomer's first click lands on sign-up, not on "Welcome back" (option 270, the steward's key
2026-12-09).

"Join a community" and "Start one" pointed at pages that need an account, so a signed-out visitor
met the sign-in page first, with sign-up as a small link under it. Signed out, those links now
point at sign-up. Sign-up already lands on the join page (RegisterView.success_url), and the join
page offers both doors: enter a code, or start a community. Signed in, nothing changes. No
`next` handling was added, so no new redirect needs guarding."""

import re

import pytest
from django.urls import reverse

from apps.accounts.views import RegisterView
from tests.conftest import MemberFactory

pytestmark = pytest.mark.django_db

PAGES_WITH_A_JOIN_LINK = ["landing", "why-umi"]


def _hrefs(body):
    return set(re.findall(r'href="([^"]+)"', body))


@pytest.mark.parametrize("name", PAGES_WITH_A_JOIN_LINK)
def test_signed_out_join_links_go_to_sign_up(client, name):
    hrefs = _hrefs(client.get(reverse(name)).content.decode())
    assert reverse("register") in hrefs
    assert reverse("community-join") not in hrefs
    assert reverse("community-create") not in hrefs


def test_signed_in_join_links_are_unchanged(client):
    member = MemberFactory()
    client.force_login(member.user)
    hrefs = _hrefs(client.get(reverse("landing")).content.decode())
    assert reverse("community-join") in hrefs
    assert reverse("community-create") in hrefs


def test_sign_up_still_lands_on_the_join_page():
    # The change above relies on this: a newcomer who signs up arrives where "Join" pointed.
    assert str(RegisterView.success_url) == reverse("community-join")


def test_the_join_page_still_offers_starting_a_community():
    # ...and from there "Start one" is one click: the join page links to community-create.
    with open("templates/communities/join.html", encoding="utf-8") as f:
        assert "{% url 'community-create' %}" in f.read()

"""A community's description reaches its members (options 290 and 291, the steward's keys 2026-12-09).

A coordinator writes the description when creating the community, or later in Settings, but
the only template that ever read it was the Settings form itself, so nobody else saw it. The
board (the first page a new member sees after joining, 290) and the members' home page (where
a returning member lands, 291) now show it as text: escaped, with its line breaks kept. (The
setup guide was named too, but it is admin-only by design, so it could never show members
anything.)"""

import pytest
from django.urls import reverse

from tests.conftest import CommunityFactory, MemberFactory

pytestmark = pytest.mark.django_db

PAGES = ["community-feed", "hub:community"]
DESCRIPTION = "A notice-board for our parish.\nOffer what you can."


def _page_for_a_member(client, url_name, description):
    community = CommunityFactory(description=description)
    member = MemberFactory(community=community)
    client.force_login(member.user)
    response = client.get(reverse(url_name, kwargs={"slug": community.slug}))
    assert response.status_code == 200
    return response.content.decode()


@pytest.mark.parametrize("url_name", PAGES)
def test_members_see_the_description(client, url_name):
    body = _page_for_a_member(client, url_name, DESCRIPTION)
    assert "data-community-description" in body
    assert "A notice-board for our parish.<br>Offer what you can." in body


@pytest.mark.parametrize("url_name", PAGES)
def test_the_description_is_text_not_markup(client, url_name):
    body = _page_for_a_member(client, url_name, "<script>alert(1)</script><b>bold</b>")
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;&lt;b&gt;bold&lt;/b&gt;" in body


@pytest.mark.parametrize("url_name", PAGES)
def test_no_description_leaves_no_empty_block(client, url_name):
    body = _page_for_a_member(client, url_name, "")
    assert "data-community-description" not in body

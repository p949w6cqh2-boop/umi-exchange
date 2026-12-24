"""
A block between a member and a coordinator (the founder's call, 2026-10-13, bug hunt L1).

A block is symmetric: the two people stop seeing each other's posts and are never matched. It
had no coordinator exemption, so a member could take themselves out of one coordinator's
oversight: their posts left that coordinator's feed and the post pages 404ed, while the dashboard
still linked to them. The call: coordinators keep oversight. A coordinator still sees every post
in a community they coordinate, the way they already see posts hidden by moderation. The two are
still never matched, the member still never sees the coordinator's posts, and the coordinator gets
no contact reveal for the person they share a block with (another coordinator still does).

Since 2026-12-24 nothing on those pages tells the coordinator that a block is why
(tests/test_a_block_is_never_told.py).
"""

import pytest
from django.test import Client
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.moderation.models import Block
from apps.notifications.models import Notification
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def board():
    community = CommunityFactory()
    cat = CategoryFactory(community=community)
    coord = MemberFactory(community=community, role="coordinator", display_name="Cora")
    other_coord = MemberFactory(community=community, role="coordinator", display_name="Otto")
    member = MemberFactory(community=community, display_name="Mabel")
    need = NeedFactory(community=community, requester=member, category=cat, title="Mabel needs a lift on Tuesday")
    offer = OfferFactory(community=community, offerer=member, category=cat, title="Mabel can mend coats")
    coord_offer = OfferFactory(community=community, offerer=coord, category=cat, title="Cora drives on Tuesdays")
    return community, cat, coord, other_coord, member, need, offer, coord_offer


def _client(member):
    c = Client()
    c.force_login(member.user)
    return c


def _block(community, blocker, blocked):
    return Block.objects.create(community=community, blocker=blocker, blocked=blocked, reason="")


@pytest.mark.parametrize("member_blocks", [True, False], ids=["member-blocks-coordinator", "coordinator-blocks-member"])
def test_coordinator_still_sees_the_members_posts(board, member_blocks):
    community, _cat, coord, _other, member, need, offer, _coord_offer = board
    if member_blocks:
        _block(community, member, coord)
    else:
        _block(community, coord, member)
    c = _client(coord)

    feed = c.get(reverse("community-feed", kwargs={"slug": community.slug})).content.decode()
    assert need.title in feed
    assert offer.title in feed
    assert c.get(reverse("need-detail", kwargs={"slug": community.slug, "pk": need.pk})).status_code == 200
    assert c.get(reverse("offer-detail", kwargs={"slug": community.slug, "pk": offer.pk})).status_code == 200


def test_member_still_does_not_see_the_coordinators_posts(board):
    community, _cat, coord, _other, member, _need, _offer, coord_offer = board
    _block(community, member, coord)
    m = _client(member)

    feed = m.get(reverse("community-feed", kwargs={"slug": community.slug})).content.decode()
    assert coord_offer.title not in feed
    assert m.get(reverse("offer-detail", kwargs={"slug": community.slug, "pk": coord_offer.pk})).status_code == 404


def test_a_plain_neighbor_block_is_unchanged(board):
    community, cat, _coord, _other, member, need, _offer, _coord_offer = board
    neighbor = MemberFactory(community=community, display_name="Ned")
    _block(community, member, neighbor)
    n = _client(neighbor)

    feed = n.get(reverse("community-feed", kwargs={"slug": community.slug})).content.decode()
    assert need.title not in feed
    assert n.get(reverse("need-detail", kwargs={"slug": community.slug, "pk": need.pk})).status_code == 404


def test_blocked_coordinator_gets_no_contact_reveal(board):
    community, _cat, coord, _other, member, need, offer, coord_offer = board
    _block(community, member, coord)
    c = _client(coord)

    only_a_name = {"display_name": "Mabel", "preference": "in_app"}
    r = c.get(reverse("need-detail", kwargs={"slug": community.slug, "pk": need.pk}))
    assert r.context["contact_info"] == only_a_name
    # Reversed 2026-12-24: the page reads as it does without a block, offer buttons included.
    assert coord_offer.title in r.content.decode()

    r = c.get(reverse("offer-detail", kwargs={"slug": community.slug, "pk": offer.pk}))
    assert r.context["contact_info"] == only_a_name
    assert not AuditLog.objects.filter(action__in=("need.contact_disclosed", "offer.contact_disclosed")).exists()


def test_another_coordinator_keeps_the_contact_reveal(board):
    community, _cat, coord, other, member, need, _offer, _coord_offer = board
    _block(community, member, coord)
    o = _client(other)

    r = o.get(reverse("need-detail", kwargs={"slug": community.slug, "pk": need.pk}))
    assert r.status_code == 200
    assert r.context["show_contact"] is True


def test_the_pair_is_still_never_matched(board):
    community, _cat, coord, _other, member, need, _offer, coord_offer = board
    _block(community, member, coord)
    c = _client(coord)

    r = c.post(
        reverse("match-propose", kwargs={"slug": community.slug}),
        {"need_id": str(need.pk), "offer_id": str(coord_offer.pk)},
    )
    assert r.status_code == 302 and r["Location"] == need.get_absolute_url()
    assert not need.matches.exists()


@pytest.fixture
def match(board):
    """Mabel's ask, answered by Hal. Each shares a phone number, and both have said yes."""
    community, cat, _coord, _other, member, need, _offer, _coord_offer = board
    type(member.user).objects.filter(pk=member.user.pk).update(phone="555-0100")
    helper = MemberFactory(community=community, display_name="Hal", user=UserFactory(phone="555-0199"))
    type(need).objects.filter(pk=need.pk).update(contact_pref="phone")
    lift = OfferFactory(community=community, offerer=helper, category=cat, contact_pref="phone")
    return MatchFactory(need=need, offer=lift, proposed_by=helper, status="proposed")


@pytest.mark.parametrize("blocked", ["asker", "helper"])
def test_the_match_page_keeps_to_it_too(board, match, blocked):
    """The ask and offer pages held the contact back and the match page, one tap further, gave it."""
    community, _cat, coord, other, member, _need, _offer, _coord_offer = board
    person, number = (member, "555-0100") if blocked == "asker" else (match.offer.offerer, "555-0199")
    neighbor = "555-0199" if blocked == "asker" else "555-0100"
    type(match).objects.filter(pk=match.pk).update(status="accepted")
    page = reverse("match-detail", kwargs={"slug": community.slug, "pk": match.pk})
    assert number in _client(coord).get(page).content.decode(), "the control: before the block"

    _block(community, person, coord)
    body = _client(coord).get(page).content.decode()
    assert number not in body and neighbor in body
    assert "block" not in body.split("Contact Information")[1].split("</div>")[0].lower(), "never why"
    seen_by_other = _client(other).get(page).content.decode()
    assert number in seen_by_other and neighbor in seen_by_other


def test_a_blocked_coordinator_is_not_asked_to_connect_them(board, match):
    community, _cat, coord, other, member, need, _offer, _coord_offer = board
    type(need).objects.filter(pk=need.pk).update(contact_pref="in_app")
    _block(community, match.offer.offerer, coord)
    _client(member).post(
        reverse("match-update", kwargs={"slug": community.slug, "pk": match.pk}), {"status": "accepted"}
    )
    asked = Notification.objects.filter(title="Two neighbors need you to connect them")
    assert [n.recipient for n in asked] == [other.user]

"""A post its owner takes down is gone for everyone else, on every page.

An ask that connected two neighbors is closed and kept when it is deleted, and an offer that was
ever matched is withdrawn and kept: either neighbor can still report the other from the match page.
For everyone else it is off the board, off the home page, and its page is no longer available.
"""

import pytest
from django.test import Client
from django.urls import reverse

from apps.matches.models import Match
from apps.needs.models import Need
from apps.offers.models import Offer
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db
ASK, ASK_WORDS = "A ride to my appointment", "The clinic on the hill, second door"
OFFER, OFFER_WORDS = "Rides on weekday mornings", "I drive a small blue car"


def _c(member):
    c = Client()
    c.force_login(member.user)
    return c


@pytest.fixture
def w():
    class World:
        pass

    w = World()
    w.community = CommunityFactory()
    w.slug = w.community.slug
    w.cat = CategoryFactory(community=w.community)
    w.cora = MemberFactory(community=w.community, role="coordinator", display_name="Cora")
    w.ann = MemberFactory(community=w.community, display_name="Ann")
    w.bob = MemberFactory(community=w.community, display_name="Bob")
    w.dan = MemberFactory(community=w.community, display_name="Dan")
    w.need = NeedFactory(community=w.community, category=w.cat, requester=w.ann, title=ASK, description=ASK_WORDS)
    w.offer = OfferFactory(
        community=w.community, category=w.cat, offerer=w.bob, title=OFFER, description=OFFER_WORDS, status="active"
    )
    return w


def _match(w, ends):
    """Bob offers, Ann says yes, and it ends: through the pages, as they would."""
    _c(w.bob).post(reverse("match-propose", args=[w.slug]), {"need_id": str(w.need.pk), "offer_id": str(w.offer.pk)})
    match = Match.objects.get(need=w.need)
    assert match.offer_id == w.offer.pk, "setup"
    for status in ("accepted", ends):
        _c(w.ann).post(reverse("match-update", args=[w.slug, match.pk]), {"status": status})
    match.refresh_from_db()
    assert match.status == ends and match.accepted_at, "setup"
    return match


def _home(w, member):
    return _c(member).get(reverse("hub:community", args=[w.slug])).content.decode()


def _take_down(w, kind):
    owner, post = (w.ann, w.need) if kind == "need" else (w.bob, w.offer)
    page = _c(owner).post(reverse(f"{kind}-delete", args=[w.slug, post.pk]), follow=True).content.decode()
    assert "off the board" in page, "setup: this is what the owner is told"


@pytest.mark.parametrize("ends", ["cancelled", "fulfilled"])
def test_a_deleted_ask_leaves_the_home_page(w, ends):
    _match(w, ends)
    assert ASK in _home(w, w.dan), "setup: it was there"
    _take_down(w, "need")
    assert Need.objects.get(pk=w.need.pk).status == "closed", "setup: kept, because two neighbors were connected"
    for member in (w.dan, w.cora):  # not Bob: his own alerts still name the ask he helped with
        assert ASK not in _home(w, member)


def test_an_ask_that_was_met_and_kept_is_still_celebrated(w):
    """The control: only taking it down takes it off the home page."""
    _match(w, "fulfilled")
    assert _home(w, w.dan).count(ASK) >= 2  # it was asked, and it was met


def test_a_withdrawn_offer_leaves_the_home_page(w):
    _match(w, "cancelled")
    assert OFFER in _home(w, w.dan), "setup: it was there"
    _take_down(w, "offer")
    assert Offer.objects.get(pk=w.offer.pk).status == "withdrawn", "setup"
    assert OFFER not in _home(w, w.dan)


@pytest.mark.parametrize("kind, words", [("need", ASK_WORDS), ("offer", OFFER_WORDS)])
def test_a_post_taken_down_opens_only_for_the_people_it_was_kept_for(w, kind, words):
    _match(w, "cancelled")
    where = reverse(f"{kind}-detail", args=[w.slug, (w.need if kind == "need" else w.offer).pk])
    assert words in _c(w.dan).get(where).content.decode(), "setup: any member could read it"
    _take_down(w, kind)
    assert _c(w.dan).get(where).status_code == 404
    for kept_for in (w.ann, w.bob, w.cora):  # the two who were matched, and a coordinator
        page = _c(kept_for).get(where)
        assert page.status_code == 200 and words in page.content.decode()


def test_a_deleted_ask_is_kept_for_a_helper_a_coordinator_put_forward(w):
    """Cora pairs the two of them with Bob's offer, so the match carries her name as the one who
    proposed it. Bob is still the neighbor Ann was matched with."""
    _c(w.cora).post(reverse("match-propose", args=[w.slug]), {"need_id": str(w.need.pk), "offer_id": str(w.offer.pk)})
    match = Match.objects.get(need=w.need)
    assert match.proposed_by == w.cora and match.offer.offerer == w.bob, "setup"
    for member, status in ((w.bob, "accepted"), (w.ann, "accepted"), (w.ann, "cancelled")):  # both say yes
        _c(member).post(reverse("match-update", args=[w.slug, match.pk]), {"status": status})
    match.refresh_from_db()
    assert match.status == "cancelled" and match.accepted_at, "setup"
    _take_down(w, "need")
    where = reverse("need-detail", args=[w.slug, w.need.pk])
    assert _c(w.bob).get(where).status_code == 200
    assert _c(w.dan).get(where).status_code == 404  # the control


@pytest.mark.parametrize("kind", ["need", "offer"])
def test_the_match_page_shows_a_post_taken_down_to_nobody_new(w, kind):
    match = _match(w, "cancelled")
    where = reverse("match-detail", args=[w.slug, match.pk])
    _take_down(w, kind)
    assert _c(w.dan).get(where).status_code == 404
    for kept_for in (w.ann, w.bob, w.cora):
        assert _c(kept_for).get(where).status_code == 200


@pytest.mark.parametrize("who_ended_it", ["ann", "dan"], ids=["she said no", "he took it back"])
def test_an_ask_taken_down_does_not_open_for_someone_it_never_connected(w, who_ended_it):
    """Bob and Ann were connected through it. Dan only offered, and it went no further."""
    _match(w, "cancelled")
    _c(w.dan).post(reverse("match-propose", args=[w.slug]), {"need_id": str(w.need.pk), "contact_pref": "in_app"})
    dans = Match.objects.get(need=w.need, proposed_by=w.dan)
    _c(getattr(w, who_ended_it)).post(reverse("match-update", args=[w.slug, dans.pk]), {"status": "cancelled"})
    dans.refresh_from_db()
    assert (dans.status, dans.accepted_at) == ("cancelled", None), "setup"
    page = reverse("need-detail", args=[w.slug, w.need.pk])
    assert _c(w.dan).get(page).status_code == 200, "setup: while it is on the board"
    _take_down(w, "need")
    assert _c(w.bob).get(page).status_code == 200
    assert _c(w.dan).get(page).status_code == 404


def test_an_offer_taken_back_does_not_open_for_someone_it_never_connected(w):
    _match(w, "cancelled")
    need = NeedFactory(community=w.community, category=w.cat, requester=w.dan, title="Dan needs a ride too")
    _c(w.bob).post(reverse("match-propose", args=[w.slug]), {"need_id": str(need.pk), "offer_id": str(w.offer.pk)})
    dans = Match.objects.get(need=need)
    _c(w.dan).post(reverse("match-update", args=[w.slug, dans.pk]), {"status": "cancelled"})
    dans.refresh_from_db()
    assert (dans.status, dans.accepted_at) == ("cancelled", None), "setup"
    page = reverse("offer-detail", args=[w.slug, w.offer.pk])
    assert _c(w.dan).get(page).status_code == 200, "setup: while it is on the board"
    _take_down(w, "offer")
    assert _c(w.ann).get(page).status_code == 200
    assert _c(w.dan).get(page).status_code == 404

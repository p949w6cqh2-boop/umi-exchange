"""Key 635 (2026-12-25): when a match both people had said yes to falls through, each of them hears what it means.

The asker may be counting on it today. "Was cancelled. Open the match to see where things stand" told them nothing,
and the match page didn't either: not that this neighbor can't come, and not that their ask is in front of people
again. Cancelling, leaving and being removed by a coordinator read the same, so that a removal is never told."""

import re
from html import unescape
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse
from django.utils.html import strip_tags

from apps.moderation.models import Block
from apps.moderation.services import leave_community, remove_member
from apps.needs.models import Need
from apps.notifications.models import Notification
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

ASK = "A ride to the clinic"
TITLE = f"Match on '{ASK}' was cancelled"
CANT = "Your neighbor can't help with this one after all."
BACK_UP = f"{CANT} Your ask is back on the board."
NOTHING_MORE = "This match has ended, so there is nothing more to do. Thank you for being ready to help."
UP_AGAIN = "Your ask is on the board, so others can still offer."


@pytest.fixture
def world():
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    people = {
        name.lower(): MemberFactory(community=community, display_name=name, role=role)
        for name, role in (("Cora", "coordinator"), ("Ada", "member"), ("Ben", "member"), ("Dee", "member"))
    }
    return SimpleNamespace(community=community, category=category, **people)


def _match(w, asker=None, helper=None, status="accepted"):
    need = NeedFactory(community=w.community, category=w.category, requester=asker or w.ada, title=ASK)
    offer = OfferFactory(community=w.community, category=w.category, offerer=helper or w.ben)
    match = MatchFactory(need=need, offer=offer, proposed_by=helper or w.ben, status="proposed")
    if status == "accepted":
        match.transition_to("accepted")
    Notification.objects.all().delete()
    return match


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _where(match):
    return reverse("match-detail", args=[match.need.community.slug, match.pk])


def _page(member, match):
    return _as(member).get(_where(match)).content.decode()


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


def _heard(member):
    return [(n.title, n.body, n.link) for n in Notification.objects.filter(recipient=member.user)]


def _cancels(w, who, match):
    url = reverse("match-update", args=[w.community.slug, match.pk])
    assert _as(who).post(url, {"status": "cancelled"}).status_code == 302


def _leaves(w, who, match):
    leave_community(who)


def _is_removed(w, who, match):
    remove_member(who, by=w.cora)


WAYS = [_cancels, _leaves, _is_removed]


# ── the notice ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("goes", WAYS)
def test_the_asker_hears_that_it_fell_through_and_that_their_ask_is_back(world, goes):
    match = _match(world)
    goes(world, world.ben, match)
    assert _heard(world.ada) == [(TITLE, BACK_UP, _where(match))]
    assert _heard(world.ben) == []


@pytest.mark.parametrize("goes", WAYS)
def test_the_helper_hears_there_is_nothing_more_to_do(world, goes):
    match = _match(world)
    goes(world, world.ada, match)
    assert _heard(world.ben) == [(TITLE, NOTHING_MORE, _where(match))]
    assert _heard(world.ada) == []


@pytest.mark.parametrize("goes", WAYS)
@pytest.mark.parametrize(("who", "other"), [("ada", "ben"), ("ben", "ada")])
def test_before_both_said_yes_every_way_reads_the_same_too(world, goes, who, other):
    match = _match(world, status="proposed")
    goes(world, getattr(world, who), match)
    ((title, body, link),) = _heard(getattr(world, other))
    assert title == TITLE and body.startswith("This one won't go ahead.")
    assert link != _where(match), "an ask nobody was connected through can be deleted, and the match with it"


def _hidden(need):
    Need.objects.filter(pk=need.pk).update(moderation_hidden=True)


def test_an_ask_that_is_not_back_up_is_not_said_to_be(world):
    match = _match(world)
    _hidden(match.need)
    _cancels(world, world.ben, match)
    assert _heard(world.ada) == [(TITLE, f"{CANT} Ask a coordinator what comes next.", _where(match))]


def test_nobody_is_sent_to_a_coordinator_who_is_not_there(world):
    """The only coordinator was the one helping."""
    match = _match(world, helper=world.cora)
    _hidden(match.need)
    _cancels(world, world.cora, match)
    assert _heard(world.ada) == [(TITLE, CANT, _where(match))]


def test_someone_who_has_left_is_not_told(world):
    match = _match(world)
    type(world.ada).objects.filter(pk=world.ada.pk).update(is_active=False)
    _cancels(world, world.ben, match)
    assert _heard(world.ada) == []


# ── the match page, afterwards ────────────────────────────────────────────


@pytest.mark.parametrize("status", ["accepted", "proposed"])
def test_the_match_page_says_their_ask_is_up_and_opens_it(world, status):
    match = _match(world, status=status)
    assert UP_AGAIN not in _words(_page(world.ada, match)), "not while the match is still on"
    _cancels(world, world.ben, match)
    page = _page(world.ada, match)
    assert UP_AGAIN in _words(page)
    link = re.search(r'<a href="([^"]+)"[^>]*>Open your ask</a>', page)
    assert link and link.group(1) == match.need.get_absolute_url()
    assert UP_AGAIN not in _words(_page(world.ben, match)), "it isn't the helper's ask"
    assert UP_AGAIN not in _words(_page(world.cora, match))


@pytest.mark.parametrize("now", [{"status": "matched"}, {"status": "closed"}, {"moderation_hidden": True}])
def test_it_never_says_so_when_the_ask_is_not_up(world, now):
    match = _match(world)
    _cancels(world, world.ben, match)
    Need.objects.filter(pk=match.need_id).update(**now)
    assert UP_AGAIN not in _words(_page(world.ada, match))


# ── before the tap ────────────────────────────────────────────────────────

TELL_THEM = "If you can, tell them yourself first"


def test_the_cancel_box_says_to_tell_them_first(world):
    words = _words(_page(world.ben, _match(world)))
    assert "Ada gets a notice, but may not see it right away." in words
    assert TELL_THEM in words


def test_whoever_made_a_block_is_not_told_to_reach_out(world):
    """Only for them. The other person's page reads as it always does."""
    match = _match(world)
    Block.objects.create(community=world.community, blocker=world.ada, blocked=world.ben)
    ada, ben = _words(_page(world.ada, match)), _words(_page(world.ben, match))
    assert "Ben gets a notice" in ada and TELL_THEM not in ada
    assert TELL_THEM in ben


def test_the_leave_question_says_it_too(world):
    page = _as(world.ben).get(reverse("community-feed", args=[world.community.slug])).content.decode()
    asked = unescape(re.search(r'data-confirm="(Leave [^"]+)"', page).group(1))
    assert "If someone is counting on you, tell them first." in asked

"""An ask counts as answered only while somebody could still say yes on it (key 600).

One offer was enough to take an ask off the home page and off the coordinators' list, even an offer that could
no longer go ahead: its helper was busy with someone else, it had been taken down, or its tag had been taken
back. Nobody was pointed to the ask, and the person who asked read that nothing was waiting.
"""

import re
from datetime import timedelta
from html import unescape
from types import SimpleNamespace

import pytest
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.matches.models import Match
from apps.moderation.models import Block
from apps.needs.models import Need
from apps.notifications.models import Notification
from apps.tags.models import MemberTag, Tag
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

ASK = "A ride to the clinic"
NOTHING = "Nothing is waiting for you right now."
FIRST = "Nobody has asked for anything yet."


@pytest.fixture
def world():
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    people = {
        name.lower(): MemberFactory(community=community, display_name=name, role=role)
        for name, role in (("Cora", "coordinator"), ("Ada", "member"), ("Ben", "member"), ("Dee", "member"))
    }
    return SimpleNamespace(community=community, category=category, **people)


def _ask(w, who=None, title=ASK, days=0, **fields):
    need = NeedFactory(community=w.community, category=w.category, requester=who or w.ada, title=title, **fields)
    if days:
        Need.objects.filter(pk=need.pk).update(created_at=timezone.now() - timedelta(days=days))
    return need


def _offered(w, need, helper=None, by=None, **fields):
    """`helper` offered on this ask with an offer of theirs, or `by` set the two of them up."""
    helper = helper or w.ben
    offer = OfferFactory(community=w.community, category=w.category, offerer=helper, title=f"Rides from {helper}")
    return MatchFactory(need=need, offer=offer, proposed_by=by or helper, **fields)


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


OTHER_CARDS = r'<section[^>]*aria-labelledby="hub-(?:coordinating|first-steps|pages)-h".*?</section>'


def _home(member):
    return _as(member).get(reverse("hub:community", args=[member.community.slug])).content.decode()


def _card(member, path=None):
    """What somebody's home page puts in front of them: what waits for their answer, then one ask."""
    if path:
        body = _as(member).get(path).content.decode()
    else:
        body = _home(member).split("</header>")[-1].split('id="hub-pulse-h"', 1)[0]
        body = re.sub(OTHER_CARDS, "", body, flags=re.S)
    return " ".join(unescape(strip_tags(body)).split())


def _waiting_a_week(w):
    """The coordinators' list of asks nobody is on after 7 days."""
    page = _as(w.cora).get(reverse("community-dashboard", args=[w.community.slug]))
    return [need.title for need in page.context["stale_needs"]]


def _went_elsewhere(w, match):
    type(match.offer).objects.filter(pk=match.offer_id).update(status="matched")


def _taken_down(w, match):
    type(match.offer).objects.filter(pk=match.offer_id).update(status="withdrawn")


def _hidden(w, match):
    type(match.offer).objects.filter(pk=match.offer_id).update(moderation_hidden=True)


def _tag_taken_back(w, match):
    tag = Tag.objects.create(community=w.community, label="Safe driver", slug="safe-driver")
    type(w.category).objects.filter(pk=w.category.pk).update(required_tag=tag)
    MemberTag.objects.create(member=match.helper_member, tag=tag, status="revoked")


DEAD = [_went_elsewhere, _taken_down, _hidden, _tag_taken_back]


# ── An offer that can't go ahead isn't an answer ────────────────────────────


@pytest.mark.parametrize("gone", DEAD)
def test_an_offer_that_cant_go_ahead_is_not_an_answer(world, gone):
    match = _offered(world, _ask(world, days=8))
    assert ASK not in _card(world.dee), "control: while it could still go ahead, nobody else is sent"
    assert _waiting_a_week(world) == [], "control"

    gone(world, match)

    assert ASK in _card(world.dee) and "I can help" in _card(world.dee)
    assert "Your ask is on the board." in _card(world.ada)
    assert _waiting_a_week(world) == [ASK]


def test_an_offer_with_the_tag_it_needs_is_an_answer(world):
    match = _offered(world, _ask(world, days=8))
    tag = Tag.objects.create(community=world.community, label="Safe driver", slug="safe-driver")
    type(world.category).objects.filter(pk=world.category.pk).update(required_tag=tag)
    MemberTag.objects.create(member=match.helper_member, tag=tag, status="verified")
    assert ASK not in _card(world.dee)
    assert _waiting_a_week(world) == []


def test_two_offers_and_one_of_them_can_still_go_ahead(world):
    need = _ask(world, days=8)
    _went_elsewhere(world, _offered(world, need))
    _offered(world, need, helper=world.dee)
    assert ASK not in _card(world.cora)
    assert _waiting_a_week(world) == []


def test_two_neighbors_who_agreed_are_an_answer(world):
    match = _offered(world, _ask(world, days=8))
    now = timezone.now()
    Match.objects.filter(pk=match.pk).update(status="accepted", accepted_at=now, asker_yes_at=now, helper_yes_at=now)
    assert ASK not in _card(world.dee)
    assert _waiting_a_week(world) == []


def test_somebody_who_already_offered_is_not_asked_again(world):
    """Their offer went to someone else, so the ask is waiting again. The button would only tell them they offered."""
    match = _offered(world, _ask(world))
    _went_elsewhere(world, match)
    assert ASK not in _card(world.ben)
    assert NOTHING in _card(world.ben)
    assert ASK in _card(world.dee), "control: it is waiting for the others"


# ── The one who asked, coming back ──────────────────────────────────────────


def test_an_offer_waiting_for_your_answer_comes_first(world):
    match = _offered(world, _ask(world))
    page = _home(world.ada)
    card = _card(world.ada)
    assert "Ben offered to help you." in card
    assert ASK in card
    link = page.index(reverse("match-detail", args=[world.community.slug, match.pk]))
    assert link < page.index("Your first steps"), "that card is a whole phone screen"
    assert "waiting for you right now" not in card and "Every ask has an answer" not in card


def test_it_comes_first_even_when_someone_else_is_asking_too(world):
    _offered(world, _ask(world))
    _ask(world, who=world.dee, title="Boxes to carry")
    card = _card(world.ada)
    assert card.index("Ben offered to help you.") < card.index("Boxes to carry")


def test_a_coordinators_own_answer_comes_before_their_other_work(world):
    _offered(world, _ask(world, who=world.cora))
    page = _home(world.cora)
    assert page.index("Ben offered to help you.") < page.index("For coordinators")


def test_show_me_another_leaves_it_where_it_is(world):
    """Only the ask below changes. With the card in the answer too, it would be on the page twice."""
    _offered(world, _ask(world))
    _ask(world, who=world.dee, title="Boxes to carry")
    assert _home(world.ada).count("Ben offered to help you.") == 1
    again = _card(world.ada, path=reverse("hub:spotlight", args=[world.community.slug]) + "?cycle=1")
    assert "Boxes to carry" in again and "offered to help you" not in again


def test_the_steps_point_at_the_ask_right_under_them(world):
    """Ada's own answer used to stand between "the ask just below these steps" and the ask."""
    _offered(world, _ask(world))
    _ask(world, who=world.dee, title="Boxes to carry")
    page = _home(world.ada)
    after = page.split("just below these steps", 1)[1]
    assert "offered to help you" not in after and "Boxes to carry" in after


@pytest.mark.parametrize("answer", ["accepted", "cancelled"])
def test_it_goes_once_you_have_answered(world, answer):
    match = _offered(world, _ask(world))
    pressed = _as(world.ada).post(reverse("match-update", args=[world.community.slug, match.pk]), {"status": answer})
    assert pressed.status_code == 302, "setup"
    assert "offered to help you" not in _card(world.ada)


@pytest.mark.parametrize("gone", DEAD)
def test_an_offer_that_cant_go_ahead_is_not_waiting_for_your_answer(world, gone):
    gone(world, _offered(world, _ask(world)))
    assert "offered to help you" not in _card(world.ada)


def test_two_people_a_coordinator_set_up_are_each_asked(world):
    """Ben never offered, so nobody says that he did. Cora set it up, and has nothing to answer."""
    _offered(world, _ask(world), by=world.cora)
    for person in (world.ada, world.ben):
        assert "A match needs your answer." in _card(person)
        assert "offered to help you" not in _card(person)
    assert "needs your answer" not in _card(world.cora)


def test_the_helper_who_offered_has_nothing_to_answer(world):
    _offered(world, _ask(world))
    assert "answer" not in _card(world.ben)


# ── A board with nothing on it ──────────────────────────────────────────────


def test_a_board_nobody_has_used_says_so(world):
    card = _card(world.dee)
    assert FIRST in card
    assert "answer" not in card


@pytest.mark.parametrize("state", [{"status": "closed"}, {"status": "fulfilled"}, {"moderation_hidden": True}])
def test_it_never_says_nobody_has_asked_once_somebody_has(world, state):
    """Counted over every ask there ever was, so an ask one person can't see never changes the words."""
    _ask(world, **state)
    card = _card(world.dee)
    assert FIRST not in card
    assert NOTHING in card


def test_the_words_are_the_same_with_a_block_and_without(world):
    """Dee can't see Ada's ask after a block. She reads what somebody who already offered on it reads."""
    _offered(world, _ask(world))
    plain = _card(world.dee)
    Block.objects.create(community=world.community, blocker=world.ada, blocked=world.dee)
    assert _card(world.dee) == plain
    assert NOTHING in plain


def test_your_own_waiting_ask_makes_no_claim_about_the_others(world):
    """It said "No one else is waiting right now", which was not so when a block hid the one who was."""
    _ask(world)
    Block.objects.create(community=world.community, blocker=world.dee, blocked=world.ada)
    _ask(world, who=world.dee, title="Boxes to carry")
    card = _card(world.ada)
    assert "Your ask is on the board." in card
    assert "No one else" not in card and "Boxes to carry" not in card


# ── A block ends what was still waiting between the two ─────────────────────


def _block(who, whom):
    client = _as(who)
    done = client.post(reverse("moderation:block", args=[who.community.slug]), {"blocked_id": str(whom.pk)})
    assert done.status_code == 302, "setup"
    assert Block.objects.filter(blocker=who, blocked=whom).exists(), "setup"
    return " ".join(str(message) for message in get_messages(done.wsgi_request))


def _notices(member):
    return list(Notification.objects.filter(recipient=member.user).values_list("type", "title", "body", "link"))


def test_blocking_someone_says_no_to_their_waiting_offer(world):
    match = _offered(world, _ask(world, days=8))
    _block(world.ada, world.ben)
    match.refresh_from_db()
    assert match.status == "cancelled"
    assert ASK in _card(world.dee), "the ask is waiting again, and the others are pointed to it"
    assert _waiting_a_week(world) == [ASK]


@pytest.mark.parametrize("blocker, other", [("ada", "ben"), ("ben", "ada")])
def test_the_other_person_reads_what_a_plain_no_says(world, blocker, other):
    """The block is never told. Their notice is the one a Decline sends, to the letter."""
    blocker, other = getattr(world, blocker), getattr(world, other)
    declined = _offered(world, _ask(world))
    _as(blocker).post(reverse("match-update", args=[world.community.slug, declined.pk]), {"status": "cancelled"})
    a_plain_no = _notices(other)
    assert len(a_plain_no) == 1, "setup"
    Notification.objects.all().delete()
    Need.objects.all().delete()

    match = _offered(world, _ask(world))
    _block(blocker, other)
    told = _notices(other)
    assert [notice[:3] for notice in told] == [notice[:3] for notice in a_plain_no]
    ask_page = match.need.get_absolute_url()
    assert told[0][3] == (ask_page if other == world.ada else reverse("community-feed", args=[world.community.slug]))
    assert _notices(blocker) == []


def test_a_match_both_agreed_on_is_theirs_to_end(world):
    match = _offered(world, _ask(world))
    now = timezone.now()
    Match.objects.filter(pk=match.pk).update(status="accepted", accepted_at=now, asker_yes_at=now, helper_yes_at=now)
    _block(world.ada, world.ben)
    match.refresh_from_db()
    assert match.status == "accepted"
    assert _notices(world.ben) == []


def test_a_block_ends_nothing_between_other_people(world):
    """Each of the two keeps what they have with everyone else: asks of theirs, and offers they made."""
    still_waiting = {
        "someone else on the blocker's ask": _offered(world, _ask(world), helper=world.dee),
        "someone else on the other's ask": _offered(world, _ask(world, who=world.ben), helper=world.dee),
        "the blocker's offer to someone else": _offered(world, _ask(world, who=world.dee), helper=world.ada),
        "the other's offer to someone else": _offered(world, _ask(world, who=world.dee), helper=world.ben),
        "one the other only set up": _offered(world, _ask(world), helper=world.dee, by=world.ben),
    }
    _block(world.ada, world.ben)
    for match in still_waiting.values():
        match.refresh_from_db()
    assert {what: match.status for what, match in still_waiting.items()} == dict.fromkeys(still_waiting, "proposed")


def test_a_block_ends_one_a_coordinator_set_up_for_the_two(world):
    match = _offered(world, _ask(world), by=world.cora)
    _block(world.ben, world.ada)
    match.refresh_from_db()
    assert match.status == "cancelled"


def test_the_one_who_blocks_reads_it_before_and_after(world):
    match = _offered(world, _ask(world))
    page = _as(world.ada).get(reverse("match-detail", args=[world.community.slug, match.pk])).content.decode()
    words = " ".join(unescape(strip_tags(page)).split())
    assert "An offer still waiting between the two of you ends, as if you had said no." in words
    assert "They aren't told about the block." in words
    assert "The offer waiting between you has ended." in _block(world.ada, world.ben)
    assert "has ended" not in _block(world.ada, world.dee), "nothing was waiting between them"


def test_ending_it_is_written_down_the_way_a_no_is(world):
    """A row that said why would tell whoever reads the log about the block."""
    from apps.audit.models import AuditLog

    match = _offered(world, _ask(world))
    _block(world.ada, world.ben)
    row = AuditLog.objects.get(resource_type="match", resource_id=str(match.pk), action="update")
    assert row.user == world.ada.user
    assert row.details == {"status": "cancelled"}


@pytest.mark.parametrize("blocker, blocked", [("ada", "ben"), ("ben", "ada")])
def test_no_page_changes_its_words_for_a_block_that_left_an_offer_standing(world, blocker, blocked):
    """An older one, or two taps in the same second. A page that said "nobody is on this" would tell on it."""
    _offered(world, _ask(world, days=8))
    before = [_card(world.ada), _card(world.dee), _card(world.cora), _waiting_a_week(world)]
    Block.objects.create(community=world.community, blocker=getattr(world, blocker), blocked=getattr(world, blocked))
    assert [_card(world.ada), _card(world.dee), _card(world.cora), _waiting_a_week(world)] == before


# ── The coordinators' list says only what it knows ──────────────────────────


def test_the_empty_list_says_what_it_checked(world):
    page = _as(world.cora).get(reverse("community-dashboard", args=[world.community.slug])).content.decode()
    assert "Every ask has movement" not in page
    assert "No ask has waited 7 days without someone on it." in re.sub(r"\s+", " ", page)

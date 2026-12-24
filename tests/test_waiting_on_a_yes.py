"""When someone answers an ask and we cannot email the neighbor who has to say yes, nobody told them.

Coordinators heard about a match only once both people had said yes (matches/views.py), so a neighbor
with an old phone and no email could have help waiting in Alerts for weeks. The founder keyed one
list for coordinators, oldest first, with "I told them" (option 586, 2026-12-23), and not one alert
per offer. Nothing here is sent to anyone: the list is built when the page opens.
"""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.matches.models import Match
from apps.matches.waiting import waiting_on_a_yes
from apps.moderation.models import Block
from apps.notifications.models import Notification
from apps.tags.models import MemberTag, Tag

from .conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def _client(member):
    client = Client()
    client.force_login(member.user)
    return client


def _no_email(community, name, **kw):
    return MemberFactory(community=community, display_name=name, user=UserFactory(email=None), **kw)


def _with_email(community, name, **kw):
    user = kw.pop("user", None) or UserFactory(email=f"{name.lower()}@example.org")
    return MemberFactory(community=community, display_name=name, user=user, **kw)


@pytest.fixture
def world():
    """Martha has no email. Dan offered. Cora runs the board."""

    class World:
        pass

    w = World()
    w.community = CommunityFactory()
    w.category = CategoryFactory(community=w.community)
    w.martha = _no_email(w.community, "Martha")
    w.dan = _with_email(w.community, "Dan")
    w.cora = _with_email(w.community, "Cora", role="coordinator")
    w.need = NeedFactory(
        community=w.community, category=w.category, requester=w.martha, title="A ride to the clinic", contact_pref="any"
    )
    w.match = MatchFactory(need=w.need, offer=None, proposed_by=w.dan)
    return w


def _dashboard(member):
    resp = _client(member).get(reverse("community-dashboard", args=[member.community.slug]))
    assert resp.status_code == 200
    return resp.content.decode()


def _the_list(member):
    """The list itself, in plain words: not the rest of the dashboard, which names asks too."""
    html = _dashboard(member)
    section = re.search(r'<section id="waiting".*?</section>', html, re.S)
    assert section, "the list is not on the dashboard"
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", section.group(0))).strip()


def _tell(member, match, who="asker", community=None):
    slug = (community or member.community).slug
    return _client(member).post(reverse("match-told", args=[slug, match.pk]), {"who": who})


# ── who is on the list ───────


def test_a_neighbor_with_no_email_is_on_the_list_with_what_a_coordinator_needs(world):
    words = _the_list(world.cora)
    assert "Martha" in words
    assert "A ride to the clinic" in words
    assert "I told Martha" in words
    # Only she can say yes, and an ask read out in a church doorway is heard by others.
    assert "in private" in words
    assert "Only they can say yes" in words
    # Often there is no number at all, so it never says "call".
    assert not re.search(r"\bcall\b", words, re.I)


@pytest.mark.parametrize(
    "account, listed",
    [
        ({"email": "martha@example.org"}, False),
        ({"email": "martha@example.org", "email_notifications": False}, True),
        ({"email": "martha@example.org", "email_confirmed_at": None}, True),
        ({"email": None, "phone": "555-0100"}, True),
    ],
)
def test_only_when_no_email_would_reach_them(world, account, listed):
    MemberFactory(community=world.community, display_name="Rosa", user=UserFactory(**account))
    rosa = world.community.members.get(display_name="Rosa")
    need = NeedFactory(community=world.community, category=world.category, requester=rosa)
    MatchFactory(need=need, offer=None, proposed_by=world.dan)
    assert ("Rosa" in _the_list(world.cora)) is listed


def test_the_list_never_shows_a_phone_or_an_email(world):
    world.martha.user.phone = "555-0177"
    world.martha.user.save()
    words = _dashboard(world.cora)
    assert "555-0177" not in words
    assert "dan@example.org" not in words


def test_someone_who_already_said_yes_is_not_waited_on(world):
    world.match.asker_yes_at = timezone.now()
    world.match.save()
    assert "Martha" not in _the_list(world.cora)


@pytest.mark.parametrize("status", ["accepted", "fulfilled", "unfulfilled", "cancelled", "expired"])
def test_a_match_that_is_settled_leaves_the_list(world, status):
    Match.objects.filter(pk=world.match.pk).update(status=status)
    assert "Martha" not in _the_list(world.cora)


def test_a_helper_who_was_picked_and_has_no_email_is_waited_on_too(world):
    """A coordinator can pair two people. Then both have to say yes, and either may be out of reach."""
    ben = _no_email(world.community, "Ben")
    offer = OfferFactory(community=world.community, category=world.category, offerer=ben)
    MatchFactory(need=world.need, offer=offer, proposed_by=world.cora)
    rows = [(row.member.display_name, row.who) for row in waiting_on_a_yes(world.cora).to_tell]
    assert rows == [("Martha", "asker"), ("Martha", "asker"), ("Ben", "helper")]


@pytest.mark.parametrize("gone", ["ask taken", "offer taken", "offer hidden"])
def test_an_offer_nobody_can_say_yes_to_any_more_is_not_carried(world, gone):
    """Saying yes to one offer leaves the others "proposed". Told about one of those, she would sign in
    for it and be turned away."""
    ben = _with_email(world.community, "Ben")
    offer = OfferFactory(community=world.community, category=world.category, offerer=ben)
    world.match.delete()
    match = MatchFactory(need=world.need, offer=offer, proposed_by=ben)
    assert "Martha" in _the_list(world.cora)

    if gone == "ask taken":
        world.need.status = "matched"
        world.need.save()
    elif gone == "offer taken":
        offer.status = "matched"
        offer.save()
    else:
        offer.moderation_hidden = True
        offer.save()
    assert "Martha" not in _the_list(world.cora)
    _tell(world.cora, match)
    match.refresh_from_db()
    assert match.asker_told_at is None


@pytest.mark.parametrize("martha_did_it", [True, False])
def test_nobody_carries_word_between_two_neighbors_with_a_block(world, martha_did_it):
    """Blocking someone leaves their offer standing. A coordinator must not walk up to her with it."""
    pair = (world.martha, world.dan) if martha_did_it else (world.dan, world.martha)
    Block.objects.create(community=world.community, blocker=pair[0], blocked=pair[1])
    assert "Martha" not in _the_list(world.cora)
    resp = _client(world.cora).post(
        reverse("match-told", args=[world.community.slug, world.match.pk]), {"who": "asker"}, follow=True
    )
    # The same words as any other closed one: the coordinator learns nothing about a block.
    assert "That one has already been answered or closed." in resp.content.decode()
    world.match.refresh_from_db()
    assert world.match.asker_told_at is None


def test_a_helper_who_may_no_longer_help_there_is_not_carried(world):
    """The category asks for a verified tag, and theirs was taken back since: a yes would be refused."""
    tag = Tag.objects.create(
        community=world.community, slug="safe", label="Safe with children", tier="coordinator_verified"
    )
    world.category.required_tag = tag
    world.category.save()
    assert "Martha" not in _the_list(world.cora)
    MemberTag.objects.create(member=world.dan, tag=tag, status="verified")
    assert "Martha" in _the_list(world.cora)


def test_each_row_says_what_to_tell_them(world):
    """Two offers to one neighbor read as two different things, and a match somebody else arranged is
    never called an offer from the helper, who may not have said yes either."""
    assert "Dan offered to help with" in _the_list(world.cora)
    ben = _no_email(world.community, "Ben")
    offer = OfferFactory(community=world.community, category=world.category, offerer=ben)
    MatchFactory(need=world.need, offer=offer, proposed_by=world.cora)
    words = _the_list(world.cora)
    assert "Ben offered to help" not in words
    assert words.count("A coordinator matched Ben's offer with Martha's ask") == 2


def test_the_longest_wait_comes_first(world):
    rosa = _no_email(world.community, "Rosa")
    need = NeedFactory(community=world.community, category=world.category, requester=rosa)
    older = MatchFactory(need=need, offer=None, proposed_by=world.dan)
    Match.objects.filter(pk=older.pk).update(proposed_at=timezone.now() - timedelta(days=5))
    words = _the_list(world.cora)
    assert words.index("Rosa") < words.index("Martha")


# ── who must not see it ───────


@pytest.mark.parametrize("party", ["martha", "dan"])
@pytest.mark.parametrize("coordinator_blocked_them", [True, False])
def test_a_block_with_either_person_keeps_that_coordinator_out(world, party, coordinator_blocked_them):
    ana = _with_email(world.community, "Ana", role="coordinator")
    person = getattr(world, party)
    blocker, blocked = (ana, person) if coordinator_blocked_them else (person, ana)
    Block.objects.create(community=world.community, blocker=blocker, blocked=blocked)

    words = _the_list(ana)
    assert "Martha" not in words
    # The empty words are the same for everyone, so they never hint at a block.
    assert "Nobody on your list right now." in words
    assert _tell(ana, world.match).status_code == 404
    world.match.refresh_from_db()
    assert world.match.asker_told_at is None
    # Another coordinator still has it.
    assert "Martha" in _the_list(world.cora)


def test_a_coordinator_who_is_one_of_the_two_does_not_see_their_own_match(world):
    asking = _no_email(world.community, "Ines", role="coordinator")
    need = NeedFactory(community=world.community, category=world.category, requester=asking)
    match = MatchFactory(need=need, offer=None, proposed_by=world.dan)
    assert "Ines" not in _the_list(asking)
    assert _tell(asking, match).status_code == 404
    assert "Ines" in _the_list(world.cora)


def test_a_member_and_a_coordinator_elsewhere_cannot_use_it(world):
    assert _tell(world.dan, world.match).status_code == 403
    elsewhere = MemberFactory(community=CommunityFactory(), role="coordinator")
    assert _tell(elsewhere, world.match).status_code == 404
    assert _tell(elsewhere, world.match, community=world.community).status_code == 404
    assert Client().post(reverse("match-told", args=[world.community.slug, world.match.pk])).status_code == 302
    world.match.refresh_from_db()
    assert world.match.asker_told_at is None


def test_an_ask_hidden_from_the_board_is_not_on_the_list(world):
    world.need.moderation_hidden = True
    world.need.save()
    assert "Martha" not in _the_list(world.cora)


# ── "I told them" ───────


def test_i_told_them_moves_the_row_and_sends_nothing(world):
    before = Notification.objects.count()
    resp = _tell(world.cora, world.match)
    assert resp.status_code == 302
    assert resp["Location"].endswith("/dashboard/#waiting")

    world.match.refresh_from_db()
    assert world.match.asker_told_at is not None
    assert world.match.status == "proposed", "telling someone is not their yes"
    assert world.match.asker_yes_at is None
    assert Notification.objects.count() == before
    assert mail.outbox == []

    words = _the_list(world.cora)
    assert "I told Martha" not in words
    # Told is not answered: the row stays in sight, so it cannot quietly be forgotten.
    assert "Told, still waiting" in words
    assert "Martha" in words


def test_telling_someone_who_has_since_said_yes_changes_nothing(world):
    ben = _no_email(world.community, "Ben")
    offer = OfferFactory(community=world.community, category=world.category, offerer=ben)
    match = MatchFactory(need=world.need, offer=offer, proposed_by=world.cora, asker_yes_at=timezone.now())
    resp = _client(world.cora).post(
        reverse("match-told", args=[world.community.slug, match.pk]), {"who": "asker"}, follow=True
    )
    assert "That one has already been answered or closed." in resp.content.decode()
    match.refresh_from_db()
    assert match.asker_told_at is None


def test_the_other_coordinators_can_see_who_told_someone_but_not_whom(world):
    _tell(world.cora, world.match)
    page = _client(world.cora).get(reverse("community-activity", args=[world.community.slug])).content.decode()
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    assert "Cora told a neighbor that an offer is waiting" in words
    assert "Martha" not in words

    elsewhere = MemberFactory(community=CommunityFactory(), role="coordinator")
    other_page = _client(elsewhere).get(reverse("community-activity", args=[elsewhere.community.slug]))
    assert "told a neighbor" not in other_page.content.decode()


def test_who_told_them_is_written_down_without_a_name(world):
    _tell(world.cora, world.match)
    row = AuditLog.objects.get(action="match.told")
    assert row.user == world.cora.user
    assert row.resource_id == world.match.pk
    assert row.details == {"who": "asker"}


def test_a_second_tap_changes_nothing(world):
    ana = _with_email(world.community, "Ana", role="admin")
    _tell(world.cora, world.match)
    world.match.refresh_from_db()
    first = world.match.asker_told_at
    assert _tell(ana, world.match).status_code == 302
    world.match.refresh_from_db()
    assert world.match.asker_told_at == first
    assert AuditLog.objects.filter(action="match.told").count() == 1


def test_telling_one_of_two_leaves_the_other(world):
    ben = _no_email(world.community, "Ben")
    offer = OfferFactory(community=world.community, category=world.category, offerer=ben)
    match = MatchFactory(need=world.need, offer=offer, proposed_by=world.cora)
    _tell(world.cora, match, who="helper")
    match.refresh_from_db()
    assert match.helper_told_at is not None
    assert match.asker_told_at is None


def test_a_match_that_closed_meanwhile_says_so(world):
    Match.objects.filter(pk=world.match.pk).update(status="cancelled")
    resp = _client(world.cora).post(
        reverse("match-told", args=[world.community.slug, world.match.pk]), {"who": "asker"}, follow=True
    )
    assert "That one has already been answered or closed." in resp.content.decode()
    world.match.refresh_from_db()
    assert world.match.asker_told_at is None


@pytest.mark.parametrize("who", ["", "someone", "asker_told_at"])
def test_a_made_up_person_is_refused(world, who):
    assert _tell(world.cora, world.match, who=who).status_code == 400


def test_opening_the_address_changes_nothing(world):
    resp = _client(world.cora).get(reverse("match-told", args=[world.community.slug, world.match.pk]))
    assert resp.status_code == 405


# ── finding it ───────


def _home(member):
    resp = _client(member).get(reverse("hub:community", kwargs={"slug": member.community.slug}))
    assert resp.status_code == 200
    return resp.content.decode()


def test_a_coordinator_s_home_page_says_someone_is_waiting(world):
    html = _home(world.cora)
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "1 neighbor is waiting to hear about an offer" in words
    dashboard = reverse("community-dashboard", args=[world.community.slug])
    assert f'href="{dashboard}#waiting"' in html

    _tell(world.cora, world.match)
    assert "waiting to hear about an offer" not in _home(world.cora)


def test_the_dashboard_and_the_reports_have_a_standing_door(world):
    """No page linked to the dashboard, and the only standing link to neighbors' reports was on it."""
    dashboard = reverse("community-dashboard", args=[world.community.slug])
    reports = reverse("moderation:queue", args=[world.community.slug])
    html = _home(world.cora)
    assert f'href="{dashboard}"' in html
    assert f'href="{reports}"' in html
    for member in (world.martha, world.dan, _with_email(world.community, "Ivy", role="intake")):
        html = _home(member)
        assert dashboard not in html
        assert reports not in html


def test_changing_the_period_does_not_put_a_page_inside_the_page(world):
    """The answer is a whole page, so the list has to take only its own part of it."""
    select = re.search(r"<select name=\"period\"[^>]*>", _dashboard(world.cora)).group(0)
    assert 'hx-select="#dashboard-content"' in select
    assert 'hx-swap="outerHTML"' in select


def test_the_home_page_counts_people_not_offers(world):
    MatchFactory(need=world.need, offer=None, proposed_by=_with_email(world.community, "Ben"))
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _home(world.cora)))
    assert "1 neighbor is waiting to hear about an offer" in words
    rosa = _no_email(world.community, "Rosa")
    need = NeedFactory(community=world.community, category=world.category, requester=rosa)
    MatchFactory(need=need, offer=None, proposed_by=world.dan)
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _home(world.cora)))
    assert "2 neighbors are waiting to hear about an offer" in words


def test_the_privacy_page_says_coordinators_get_this_list():
    page = Client().get(reverse("privacy")).content.decode()
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    assert "If someone offers to help you and our email cannot reach you, coordinators see your name" in words


def test_the_asker_is_told_a_coordinator_can_see_it_and_promised_nothing(world):
    html = (
        _client(world.martha).get(reverse("need-detail", args=[world.community.slug, world.need.pk])).content.decode()
    )
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    # "When", not "that": right after posting there is no offer yet.
    assert "Coordinators can see when an offer is waiting for you, and one may tell you." in words
    assert "Sign in again soon" in words
    assert "will tell you" not in words

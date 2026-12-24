"""When a post, a match or an offer ends, everybody it touches lands somewhere real (key 608).

Each of these was a dead end: one bare line of text naming a button that wasn't there, a notice whose link had
gone, an offer that ran out without a word to the person it was waiting for, and a promise that a coordinator
would connect two people when no coordinator had been told.
"""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.communities.models import Vouch
from apps.matches.endings import tell_it_closed_early
from apps.matches.models import Match, OfferAsk
from apps.matches.tasks import expire_stale_proposals
from apps.moderation.models import Block
from apps.moderation.services import leave_community
from apps.needs.models import Need
from apps.needs.tasks import expire_stale_needs
from apps.notifications.adapter import NotificationAdapter
from apps.notifications.models import Notification
from apps.offers.models import Offer
from apps.offers.tasks import expire_stale_offers

from .conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
)

pytestmark = pytest.mark.django_db


def _client(member):
    client = Client()
    client.force_login(member.user)
    return client


def _main(response):
    return re.search(r"<main.*?</main>", response.content.decode(), re.S).group(0)


def _words(response):
    text = re.sub(r"<[^>]+>", " ", _main(response))
    for entity, char in (("&#x27;", "'"), ("&rsquo;", "'"), ("&quot;", '"'), ("&amp;", "&")):
        text = text.replace(entity, char)
    return " ".join(text.split())


def _links(response):
    """Every link on the page, by its words."""
    found = re.findall(r'<a [^>]*?href="([^"]*)"[^>]*>(.*?)</a>', _main(response), re.S)
    return {" ".join(re.sub(r"<[^>]+>", " ", text).split()): url for url, text in found}


class World:
    """Ada asked for a ride, Ben offers rides, Cora coordinates."""

    def __init__(self, **community):
        self.community = CommunityFactory(**community)
        self.category = CategoryFactory(community=self.community)
        self.ada = self.member("Ada", phone="555-0100")
        self.ben = self.member("Ben", phone="555-0200")
        self.cora = self.member("Cora", role="coordinator")
        self.ask = self.need(self.ada, title="Ride to the clinic")
        self.rides = self.offer(self.ben, title="Rides most mornings")

    def member(self, name, *, phone="", role="member", **kwargs):
        return MemberFactory(community=self.community, display_name=name, role=role, user__phone=phone, **kwargs)

    def need(self, owner, **kwargs):
        return NeedFactory(
            community=self.community, requester=owner, category=self.category, contact_pref="any", **kwargs
        )

    def offer(self, owner, **kwargs):
        return OfferFactory(
            community=self.community, offerer=owner, category=self.category, contact_pref="any", **kwargs
        )

    def match(self, need=None, offer=None, by=None, status="proposed"):
        need, offer = need or self.ask, offer or self.rides
        made = MatchFactory(need=need, offer=offer, proposed_by=by or offer.offerer, status="proposed")
        if status != "proposed":
            made.transition_to("accepted")
        if status == "fulfilled":
            made.transition_to("fulfilled")
        return made

    def url(self, name, pk=None):
        return reverse(name, kwargs={"slug": self.community.slug, **({"pk": pk} if pk else {})})

    def press(self, member, match, status):
        return _client(member).post(self.url("match-update", match.pk), {"status": status})

    def delete(self, member, post):
        name = "need-delete" if isinstance(post, Need) else "offer-delete"
        return _client(member).post(self.url(name, post.pk))

    @property
    def board(self):
        return self.url("community-feed")


@pytest.fixture
def world():
    return World()


def _notice(member, **kwargs):
    return Notification.objects.get(recipient=member.user, **kwargs)


# ── taking a post down while a match on it is still open ──────────


@pytest.mark.parametrize("which", ["ask", "offer"])
def test_a_post_with_somebody_waiting_answers_with_a_page_that_opens_the_match(world, which):
    match = world.match()
    owner, other, post = (world.ada, "Ben", world.ask) if which == "ask" else (world.ben, "Ada", world.rides)

    answer = world.delete(owner, post)

    assert answer.status_code == 409
    assert (
        f"There's a match waiting on this, with {other}. Open it and tap Decline first. Then you can take this down."
        in _words(answer)
    )
    links = _links(answer)
    assert links[f"Open the match with {other}"] == world.url("match-detail", match.pk)
    assert links[f"Back to the {which}"] == post.get_absolute_url()
    assert links["See the board"] == world.board
    assert type(post).objects.filter(pk=post.pk).exists()
    # The button it names is there, and pressing it clears the way.
    assert "Decline" in _words(_client(owner).get(links[f"Open the match with {other}"]))
    world.press(owner, match, "cancelled")
    assert world.delete(owner, post).status_code == 302


@pytest.mark.parametrize("which", ["ask", "offer"])
def test_a_post_two_people_are_matched_on_says_how_to_end_it(world, which):
    match = world.match(status="accepted")
    owner, other, post = (world.ada, "Ben", world.ask) if which == "ask" else (world.ben, "Ada", world.rides)
    # Somebody else is still waiting. That can be answered once this match is settled.
    waiting = (
        world.match(offer=world.offer(world.member("Dan")))
        if which == "ask"
        else world.match(need=world.need(world.member("Dan")))
    )

    answer = world.delete(owner, post)

    assert answer.status_code == 409
    assert (
        f"You and {other} are matched on this. Open the match to cancel it, or to mark it fulfilled if the help "
        "happened. Then you can take this down." in _words(answer)
    )
    assert _links(answer)[f"Open the match with {other}"] == world.url("match-detail", match.pk)
    assert str(waiting.pk) not in answer.content.decode()
    page = _words(_client(owner).get(world.url("match-detail", match.pk)))
    assert "Cancel this match" in page and "Mark fulfilled" in page


def test_several_waiting_matches_each_get_their_own_link(world):
    dan, eve = world.member("Dan"), world.member("Eve")
    matches = {
        "Ben": world.match(),
        "Dan": world.match(offer=world.offer(dan)),
        "Eve": world.match(offer=world.offer(eve)),
    }

    answer = world.delete(world.ada, world.ask)

    assert "3 matches are waiting on this. Open each one and tap Decline first. Then you can take this down." in _words(
        answer
    )
    links = _links(answer)
    for name, match in matches.items():
        assert links[f"Open the match with {name}"] == world.url("match-detail", match.pk)


@pytest.mark.parametrize("status", ["proposed", "accepted"])
def test_a_coordinator_is_not_told_to_press_a_button_they_do_not_have(world, status):
    match = world.match(status=status)
    for post, other in ((world.ask, "Ben"), (world.rides, "Ada")):
        answer = world.delete(world.cora, post)
        words = _words(answer)
        assert answer.status_code == 409
        assert "Two neighbors have a match on this. It can't be deleted until they finish it or end it." in words
        assert "Decline" not in words and "cancel" not in words.lower()
        assert _links(answer)[f"Open the match with {other}"] == world.url("match-detail", match.pk)
    world.match(offer=world.offer(world.member("Dan")))
    if status == "proposed":
        many = _words(world.delete(world.cora, world.ask))
        assert "Neighbors have matches on this. It can't be deleted until they finish them or end them." in many


def test_a_coordinator_who_is_the_helper_has_the_button_and_is_told_so(world):
    match = world.match(offer=world.offer(world.cora))
    answer = world.delete(world.cora, world.ask)
    assert "There's a match waiting on this, with Ada. Open it and tap Decline first." in _words(answer)
    assert "Decline" in _words(_client(world.cora).get(world.url("match-detail", match.pk)))


def test_an_ask_under_a_legal_hold_answers_with_a_way_back_too(world, monkeypatch):
    monkeypatch.setattr("apps.holds.services.need_is_held", lambda need: True)
    answer = world.delete(world.ada, world.ask)
    assert answer.status_code == 409 and Need.objects.filter(pk=world.ask.pk).exists()
    assert "This need is under a legal hold and can't be deleted." in _words(answer)
    assert _links(answer)["Back to the ask"] == world.ask.get_absolute_url()


# ── the way back to a match ───────────────────────────────────────


@pytest.mark.parametrize("status", ["proposed", "accepted"])
def test_the_home_page_opens_the_match_itself_even_after_a_block(world, status):
    match = world.match(status=status)
    Block.objects.create(community=world.community, blocker=world.ben, blocked=world.ada)
    for member in (world.ada, world.ben):
        home = _client(member).get(reverse("hub:community", kwargs={"slug": world.community.slug}))
        link = _links(home)["Ride to the clinic"]
        assert link == world.url("match-detail", match.pk)
        assert _client(member).get(link).status_code == 200


def _nothing(world):
    pass


def _block(world):
    Block.objects.create(community=world.community, blocker=world.ada, blocked=world.ben)


def _hide_ask(world):
    Need.objects.filter(pk=world.ask.pk).update(moderation_hidden=True)


def _hide_offer(world):
    Offer.objects.filter(pk=world.rides.pk).update(moderation_hidden=True)


def _take_ask_down(world):
    Need.objects.filter(pk=world.ask.pk).update(status="closed")


def _take_offer_down(world):
    Offer.objects.filter(pk=world.rides.pk).update(status="withdrawn")


@pytest.mark.parametrize("change", [_nothing, _block, _hide_ask, _hide_offer, _take_ask_down, _take_offer_down])
@pytest.mark.parametrize("status", ["proposed", "accepted"])
def test_the_match_page_links_a_post_only_for_someone_it_opens_for(world, status, change):
    match = world.match(status=status)
    dan = world.member("Dan")
    change(world)
    opened = {}
    for member in (world.ada, world.ben, world.cora, dan):
        page = _client(member).get(world.url("match-detail", match.pk))
        if page.status_code == 404:
            assert member == dan, "only somebody outside the match may be turned away"
            continue
        for post in (world.ask, world.rides):
            opens = _client(member).get(post.get_absolute_url()).status_code == 200
            assert post.title in _words(page), "its name stays either way"
            assert (post.get_absolute_url() in _links(page).values()) == opens, (member.display_name, post.title)
            opened[member.display_name, post.title] = opens
    assert opened["Cora", "Ride to the clinic"], "the control: a coordinator keeps every link"
    if change is _block:
        assert not opened["Ben", "Ride to the clinic"] and not opened["Ada", "Rides most mornings"]


# ── what each person is told, and where it takes them ─────────────


def test_a_helper_who_is_turned_down_can_still_open_what_they_were_sent(world):
    match = world.match()
    world.press(world.ada, match, "cancelled")
    told = _notice(world.ben)
    assert told.title == "Match on 'Ride to the clinic' was cancelled"
    assert told.body == "This one won't go ahead. Thank you for being ready to help."

    assert world.delete(world.ada, world.ask).status_code == 302
    assert not Match.objects.filter(pk=match.pk).exists(), "setup: the match went with the ask"
    assert told.link == world.board and _client(world.ben).get(told.link).status_code == 200


def test_an_asker_whose_helper_takes_it_back_is_sent_to_their_ask(world):
    match = world.match(by=world.cora)
    world.press(world.ben, match, "cancelled")
    told = _notice(world.ada)
    assert told.body == "This one won't go ahead. Your ask is still on the board."
    assert told.link == world.ask.get_absolute_url() and _client(world.ada).get(told.link).status_code == 200


def test_an_ask_that_is_not_on_the_board_is_not_said_to_be(world):
    """The asker has said yes to somebody else, or a coordinator took the ask off the board."""
    first, second = world.match(), world.match(offer=world.offer(world.member("Dan")))
    second.transition_to("accepted")
    world.press(world.ben, first, "cancelled")
    told = _notice(world.ada)
    assert told.body == "This one won't go ahead." and told.link == world.ask.get_absolute_url()

    hidden = world.need(world.ada, title="A second ask", moderation_hidden=True)
    third = world.match(need=hidden, offer=world.offer(world.ben))
    world.press(world.ben, third, "cancelled")
    told = _notice(world.ada, title__contains="A second ask")
    assert told.body == "This one won't go ahead." and told.link == world.board

    # A coordinator still opens their own hidden ask, and nobody else can see it.
    hers = world.need(world.cora, title="A third ask", moderation_hidden=True)
    fourth = world.match(need=hers, offer=world.offer(world.ben))
    world.press(world.ben, fourth, "cancelled")
    told = _notice(world.cora, title__contains="A third ask")
    assert told.body == "This one won't go ahead." and told.link == hers.get_absolute_url()


def test_the_notice_goes_by_the_ask_as_it_is_now(world):
    """A sweep sends one notice after another, so the match in hand can be minutes old."""
    in_hand = Match.objects.select_related("need__requester__user", "offer__offerer__user").get(pk=world.match().pk)
    Need.objects.filter(pk=world.ask.pk).update(status="matched")  # somebody else's yes, a moment ago
    tell_it_closed_early(in_hand, world.ada, "The first", "This one won't go ahead.")
    assert _notice(world.ada, title="The first").body == "This one won't go ahead."

    Need.objects.filter(pk=world.ask.pk).delete()
    tell_it_closed_early(in_hand, world.ada, "The second", "This one won't go ahead.")
    assert _notice(world.ada, title="The second").link == world.board


def test_a_match_both_said_yes_to_keeps_its_own_page(world):
    match = world.match(status="accepted")
    world.press(world.ada, match, "cancelled")
    told = _notice(world.ben)
    assert told.link == world.url("match-detail", match.pk)
    world.delete(world.ada, world.ask)  # closed and kept, because the two of them were connected
    assert _client(world.ben).get(told.link).status_code == 200


@pytest.mark.parametrize("who_leaves", ["asker", "helper"])
def test_someone_leaving_says_the_same(world, who_leaves):
    match = world.match()
    leaver, other = (world.ada, world.ben) if who_leaves == "asker" else (world.ben, world.ada)
    leave_community(leaver)
    match.refresh_from_db()
    assert match.status == "cancelled"
    told = _notice(other)
    if who_leaves == "asker":
        assert told.body == "This one won't go ahead. Thank you for being ready to help."
        assert told.link == world.board
    else:
        assert told.body == "This one won't go ahead. Your ask is still on the board."
        assert told.link == world.ask.get_absolute_url()
    assert _client(other).get(told.link).status_code == 200


def test_a_link_to_something_that_has_gone_ends_on_a_page_with_the_board_on_it(world):
    """An email can't be taken back, so its link opens long after the ask has gone."""
    OfferAsk.objects.create(need=world.ask, offer=world.rides)
    match = world.match()
    places = [world.ask.get_absolute_url(), world.url("match-detail", match.pk), world.rides.get_absolute_url()]
    world.ask.delete()
    Offer.objects.filter(pk=world.rides.pk).update(moderation_hidden=True)
    for place in places:
        gone = _client(world.member("Dan")).get(place)
        assert gone.status_code == 404
        assert "This one isn't on the board" in _words(gone)
        assert _links(gone)["See the board"] == world.board
    # Any other address keeps the page it had.
    assert "This page isn't on the board" in _words(_client(world.ada).get("/nowhere/"))


def test_a_page_that_is_gone_reads_the_same_whatever_the_reason(world):
    """Blocked, hidden, taken down or never there: one page, word for word."""
    dan, address = world.member("Dan"), world.ask.get_absolute_url()
    seen = set()

    def look():
        page = _client(dan).get(address)
        assert page.status_code == 404
        seen.add(_words(page))

    block = Block.objects.create(community=world.community, blocker=world.ada, blocked=dan)
    look()
    block.delete()
    _hide_ask(world)
    look()
    Need.objects.filter(pk=world.ask.pk).update(moderation_hidden=False, status="closed")
    look()
    world.ask.delete()
    look()
    assert len(seen) == 1


# ── an offer that comes back ──────────────────────────────────────


@pytest.mark.parametrize("ending", ["cancelled", "unfulfilled"])
def test_an_offer_whose_date_passed_while_it_was_matched_comes_back_with_a_new_one(world, ending):
    match = world.match(status="accepted")
    Offer.objects.filter(pk=world.rides.pk).update(expires_at=timezone.now() - timedelta(days=10))
    waiting = world.match(need=world.need(world.member("Dan")))
    world.press(world.ada, match, ending)

    expire_stale_offers()

    world.rides.refresh_from_db()
    waiting.refresh_from_db()
    assert world.rides.status == "active" and waiting.status == "proposed"
    assert timedelta(days=89) < world.rides.expires_at - timezone.now() <= timedelta(days=90)


def test_an_offer_with_time_left_keeps_its_date(world):
    match = world.match(status="accepted")
    date = Offer.objects.get(pk=world.rides.pk).expires_at
    world.press(world.ada, match, "cancelled")
    assert Offer.objects.get(pk=world.rides.pk).expires_at == date


# ── a match that runs out while somebody is still deciding ────────


def _past(post):
    type(post).objects.filter(pk=post.pk).update(expires_at=timezone.now() - timedelta(hours=1))


def test_the_asker_hears_when_an_offer_waiting_for_them_runs_out(world):
    dan = world.member("Dan")
    world.match()
    world.match(need=world.need(dan, title="Fix a step"))
    gone = world.member("Gwen")
    world.match(need=world.need(gone, title="Left behind"))
    gone.is_active = False
    gone.save(update_fields=["is_active"])
    settled = world.match(need=world.need(world.member("Eve"), title="Settled"))
    settled.transition_to("cancelled")
    _past(world.rides)

    expire_stale_offers()

    for member, ask in ((world.ada, "Ride to the clinic"), (dan, "Fix a step")):
        told = _notice(member)
        assert told.title == f"An offer on '{ask}' has run out"
        assert told.body == "It ran out before you both said yes. Your ask is still on the board."
        assert _client(member).get(told.link).status_code == 200 and "/needs/" in told.link
    assert _notice(world.ben).type == "offer_expired", "the helper still hears once, about the offer"
    assert Notification.objects.count() == 3, "nobody who left, and nobody whose match was already settled"


def test_the_helper_hears_when_the_ask_they_offered_on_runs_out(world):
    dan = world.member("Dan")
    world.match()
    MatchFactory(need=world.ask, offer=None, proposed_by=dan, status="proposed")
    _past(world.ask)

    expire_stale_needs()

    for member in (world.ben, dan):
        told = _notice(member)
        assert told.title == "The ask 'Ride to the clinic' has run out"
        assert told.body == "It ran out before you both said yes. Thank you for being ready to help."
        assert told.link == world.board and _client(member).get(told.link).status_code == 200
    assert _notice(world.ada).type == "need_expired"
    assert Notification.objects.count() == 3


def _nobody_answered(match, days=20):
    Match.objects.filter(pk=match.pk).update(proposed_at=timezone.now() - timedelta(days=days))


def test_both_people_hear_when_nobody_answers_in_the_time_a_community_gives():
    world = World(settings={"match_expiry_days": 14})
    User.objects.filter(pk=world.ada.user_id).update(email="ada@example.org", email_confirmed_at=timezone.now())
    _nobody_answered(world.match(by=world.cora))

    assert expire_stale_proposals() == 1

    told = {name: _notice(getattr(world, name)) for name in ("ada", "ben", "cora")}
    assert {notice.title for notice in told.values()} == {"The match on 'Ride to the clinic' has run out"}
    assert told["ada"].body == "It went 14 days without a yes from both of you. Your ask is still on the board."
    assert told["ben"].body == "It went 14 days without a yes from both of you. If you can still help, offer again."
    assert told["cora"].body == "It went 14 days without a yes from both of them."
    for name, notice in told.items():
        assert notice.link == (world.board if name == "cora" else world.ask.get_absolute_url())
    assert [message.to for message in mail.outbox] == [["ada@example.org"]], "by email too, where there is one"


def test_a_helper_the_ask_no_longer_opens_for_is_sent_to_the_board():
    world = World(settings={"match_expiry_days": 1})
    _nobody_answered(world.match())
    _block(world)
    expire_stale_proposals()
    told = _notice(world.ben)
    assert told.link == world.board
    assert told.body == "It went 1 day without a yes from both of you. Thank you for being ready to help."


def test_one_notice_that_fails_does_not_stop_the_rest(monkeypatch):
    world = World(settings={"match_expiry_days": 14})
    first, second = world.match(), world.match(need=world.need(world.member("Dan")))
    for match in (first, second):
        _nobody_answered(match)
    send, calls = NotificationAdapter.send, []

    def fails_once(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("the first one")
        return send(*args, **kwargs)

    monkeypatch.setattr(NotificationAdapter, "send", staticmethod(fails_once))
    assert expire_stale_proposals() == 2
    assert Notification.objects.count() == 3


# ── when only a name is shared ────────────────────────────────────

WAY_OUT = (
    "may reach out to you. If you hear nothing in a few days, you can cancel this match below, "
    "and the ask goes back on the board."
)
NAME_ONLY = "No phone or email is shared here. A coordinator can pass a message along."
NOBODY = "No phone or email is shared here, and nobody else here can pass a message along."


@pytest.fixture
def names_only(world):
    """Neither Ada nor Ben has a phone or email saved."""
    for member in (world.ada, world.ben):
        member.user.phone = ""
        member.user.save(update_fields=["phone"])
    return world


def _what_they_read(world):
    """Everything the two of them read from the moment there is a match, until both have said yes."""
    match = world.match(by=world.cora if world.cora.is_active else None)
    where = world.url("match-detail", match.pk)
    read = [_words(_client(member).get(where)) for member in (world.ada, world.ben)]
    world.press(world.ben, match, "accepted")
    world.press(world.ada, match, "accepted")
    match.refresh_from_db()
    assert match.status == "accepted"
    read += [_words(_client(member).get(where)) for member in (world.ada, world.ben)]
    accepted = Notification.objects.filter(
        type="match_accepted", recipient__in=(world.ada.user, world.ben.user)
    ).order_by("pk")
    return read, [notice.body for notice in accepted]


def test_the_notice_promises_nobody(names_only):
    """It said a coordinator "will help you get in touch", whether or not one had been told."""
    _read, notices = _what_they_read(names_only)
    assert notices == [
        "You'll see only their name for now. A coordinator can pass a message along. "
        "Open the match to see where things stand."
    ]


def test_each_of_them_has_a_way_out_if_nothing_comes_of_it(names_only):
    read, _notices = _what_they_read(names_only)
    for page, other in zip(read[2:], ("Ben", "Ada"), strict=True):
        assert f"{NAME_ONLY} If you shared yours, {other} {WAY_OUT}" in page


@pytest.mark.parametrize("by_the_coordinator", [True, False])
@pytest.mark.parametrize("who", ["ada", "ben"])
def test_a_block_with_the_only_coordinator_changes_not_one_word(who, by_the_coordinator):
    """That coordinator is not asked to connect them. Saying so would tell somebody about the block."""

    def read(blocked):
        world = World(slug=f"here-{blocked}".lower())
        for member in (world.ada, world.ben):
            member.user.phone = ""
            member.user.save(update_fields=["phone"])
        if blocked:
            pair = (world.cora, getattr(world, who))
            blocker, other = pair if by_the_coordinator else reversed(pair)
            Block.objects.create(community=world.community, blocker=blocker, blocked=other)
        words = _what_they_read(world)
        told = Notification.objects.filter(recipient=world.cora.user, type="match_accepted").exists()
        assert told != blocked, "setup: the coordinator hears of it only without a block"
        return words

    assert read(blocked=True) == read(blocked=False)


@pytest.mark.parametrize("why", ["the coordinator is the helper", "nobody coordinates here"])
def test_nobody_is_told_of_a_coordinator_who_isnt_there(names_only, why):
    world = names_only
    if why == "nobody coordinates here":
        world.cora.is_active = False
        world.cora.save(update_fields=["is_active"])
    else:
        world.cora.role = "member"
        world.cora.save(update_fields=["role"])
        world.ben.role = "coordinator"
        world.ben.save(update_fields=["role"])
    read, notices = _what_they_read(world)
    waiting, connected = read[:2], read[2:]
    assert "so Ben will see only your name." in waiting[0]
    for page in [*waiting, *connected, *notices]:
        assert "A coordinator can" not in page and "one of them" not in page
    for page, other in zip(connected, ("Ben", "Ada"), strict=True):
        assert f"{NOBODY} If you shared yours, {other} {WAY_OUT}" in page
    assert notices == ["You'll see only their name for now. Open the match to see where things stand."]


def test_a_coordinator_whose_details_wait_for_a_vouch_is_told_what_releases_them(world):
    """The asker is the only coordinator, so nobody else can introduce the helper."""
    world.cora.is_active = False
    world.cora.save(update_fields=["is_active"])
    world.ada.role = "coordinator"
    world.ada.save(update_fields=["role"])
    match = world.match()
    where = world.url("match-detail", match.pk)
    asked = _words(_client(world.ada).get(where))
    assert "Ben will see only your name until this community has vouched for them in person." in asked
    world.press(world.ada, match, "accepted")
    page = _words(_client(world.ben).get(where))
    assert "A coordinator can put you in touch" not in page
    assert "A neighbor's details reach a helper once this community has vouched for them in person." in page
    assert f"Ada {WAY_OUT}" in page


def test_the_way_out_is_only_for_a_name_alone_while_the_match_is_open(world):
    Vouch.objects.create(community=world.community, user=world.ben.user)
    match = world.match(status="accepted")
    where = world.url("match-detail", match.pk)
    assert "555-0100" in _words(_client(world.ben).get(where)), "the control: Ada's phone is right there"
    assert "If you hear nothing" not in _words(_client(world.ben).get(where))
    # Finished: there is no button left to press.
    world.ada.user.phone = ""
    world.ada.user.save(update_fields=["phone"])
    assert "If you hear nothing" in _words(_client(world.ben).get(where))
    match.transition_to("fulfilled")
    done = _words(_client(world.ben).get(where))
    assert NAME_ONLY in done and "If you hear nothing" not in done
    # A coordinator looks on at both people, and reads what they always did.
    over = _words(_client(world.cora).get(where))
    assert "Shares no phone or email here. A coordinator can pass a message along." in over
    assert "If you hear nothing" not in over

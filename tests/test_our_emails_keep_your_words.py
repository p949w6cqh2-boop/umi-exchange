"""An email from us says that something happened and where to look. What somebody asked for, who answered and what a
case is about stay on the board: a company carries the email, and afterwards it lies in a mailbox for years."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.communities.models import Member
from apps.communities.validators import REVIEW_WORDS
from apps.federation.outbox import notify_coordinators
from apps.matches.tasks import expire_stale_proposals
from apps.moderation.models import Flag
from apps.moderation.services import flag_listed_words
from apps.needs.tasks import expire_stale_needs
from apps.notifications.adapter import NotificationAdapter
from apps.notifications.letters import LETTERS
from apps.notifications.models import Notification
from apps.offers.models import Offer
from apps.offers.tasks import expire_stale_offers

from .conftest import UserFactory
from .test_when_something_ends import World, _client, _words

pytestmark = pytest.mark.django_db
PRIVATE = ["clinic", "Rides most mornings", "Ada", "Ben", "Cora", "Dan", "unkind", *REVIEW_WORDS]


def _all_of(message):
    return "\n".join([message.subject, message.body, *(part for part, _ in message.alternatives)])


def _confirmed(member):
    member.user.email = f"{member.pk.hex}@example.org"
    member.user.email_confirmed_at = timezone.now()
    member.user.save(update_fields=["email", "email_confirmed_at"])


@pytest.fixture
def world():
    made = World()
    for member in (made.ada, made.ben, made.cora):
        _confirmed(member)
    mail.outbox.clear()
    return made


def _aged(thing, **fields):
    type(thing).objects.filter(pk=thing.pk).update(**fields)
    return thing


def _ago(**time):
    return timezone.now() - timedelta(**time)


def _post(world, member, name, **data):
    """Press a button on the board, and hear that it worked."""
    answer = _client(member).post(world.url(name), {key: str(value) for key, value in data.items()})
    assert answer.status_code == 302, answer.content[:300]


def offered(world):
    _post(world, world.ben, "match-propose", need_id=world.ask.pk, offer_id=world.rides.pk)


def brought_together_by_a_coordinator(world):
    _post(world, world.cora, "match-propose", need_id=world.ask.pk, offer_id=world.rides.pk)


def asked_about_an_offer(world):
    _post(world, world.ada, "match-ask", need_id=world.ask.pk, offer_id=world.rides.pk)


def one_said_yes(world):
    world.press(world.ada, world.match(by=world.cora), "accepted")


def both_said_yes(world):
    world.press(world.ada, world.match(), "accepted")


def shared_a_number(world):
    _aged(world.rides, contact_pref="in_app")
    match = world.match(offer=Offer.objects.get(), status="accepted")
    _client(world.ben).post(world.url("match-share", match.pk), {"share": "phone"})


def a_month_later(world):
    _aged(world.match(status="accepted"), accepted_at=_ago(days=40))
    expire_stale_proposals()


def done(world):
    world.press(world.ada, world.match(status="accepted"), "fulfilled")


def not_done(world):
    world.press(world.ada, world.match(status="accepted"), "unfulfilled")


def done_with_somebody_else(world):
    dan = world.member("Dan")
    _confirmed(dan)
    accepted = world.match(status="accepted")
    world.match(offer=world.offer(dan, title="A lift from Dan"))
    world.press(world.ada, accepted, "fulfilled")


def said_no(world):
    world.press(world.ada, world.match(), "cancelled")


def the_helper_cannot_after_all(world):
    world.press(world.ben, world.match(status="accepted"), "cancelled")


def the_match_ran_out(world):
    world.community.settings = {**world.community.settings, "match_expiry_days": 14}
    world.community.save(update_fields=["settings"])
    _aged(world.match(), proposed_at=_ago(days=90))
    expire_stale_proposals()


def the_ask_ran_out(world):
    world.match()
    _aged(world.ask, expires_at=_ago(days=1))
    expire_stale_needs()


def the_offer_ran_out(world):
    world.match()
    _aged(world.rides, expires_at=_ago(days=1))
    expire_stale_offers()


def a_listed_word(world):
    flag_listed_words(world.ask, "need", sorted(REVIEW_WORDS)[0], author=world.ada)


def reported(world):
    data = {"target_type": "need", "target_id": world.ask.pk, "reason": "unsafe", "detail": "Ada was unkind"}
    _post(world, world.ben, "moderation:flag", **data)


def a_report_was_closed(world):
    reported(world)
    _client(world.cora).post(world.url("moderation:resolve", Flag.objects.get().pk), {"action": "keep"})


def nobody_wrote_a_letter_for_this(world):
    notify_coordinators(world.community, "Ada's 'Ride to the clinic' did not arrive", "Ben's side was away.")


SENDS = {
    offered: {"someone_offered"},
    brought_together_by_a_coordinator: {"someone_offered", "your_offer_fits"},
    asked_about_an_offer: {"asked_about_your_offer"},
    one_said_yes: {"waiting_for_your_yes"},
    both_said_yes: {"both_said_yes", "connect_them"},
    shared_a_number: {"they_shared"},
    a_month_later: {"is_it_done"},
    done: {"done"},
    not_done: {"not_done"},
    done_with_somebody_else: {"done", "someone_else_helped"},
    said_no: {"match_ended"},
    the_helper_cannot_after_all: {"cant_help_after_all"},
    the_match_ran_out: {"match_ran_out"},
    the_ask_ran_out: {"ask_ran_out", "match_ran_out"},
    the_offer_ran_out: {"offer_ran_out", "match_ran_out"},
    a_listed_word: {"post_needs_a_look"},
    reported: {"concern_raised"},
    a_report_was_closed: {"concern_raised", "report_reviewed"},
    nobody_wrote_a_letter_for_this: {"news"},
}


@pytest.mark.parametrize("road", SENDS, ids=lambda road: road.__name__)
def test_an_email_says_that_something_happened_and_not_what(world, road):
    road(world)

    names = {words: name for name, words in LETTERS.items()}
    sent = {names.get((message.subject, message.body.split("\n\n")[0])) for message in mail.outbox}
    assert sent == SENDS[road], [message.subject for message in mail.outbox]
    for message in mail.outbox:
        assert [word for word in PRIVATE if word in _all_of(message)] == [], _all_of(message)


@pytest.mark.parametrize("road", [road for road in SENDS if road is not a_report_was_closed], ids=lambda r: r.__name__)
def test_its_link_opens_a_page_that_says_which_one(world, road):
    """Somebody with three asks can't tell from the email which of them it is about."""
    road(world)

    assert mail.outbox, "read"
    for message in mail.outbox:
        whose = Member.objects.get(user__email=message.to[0])
        (link,) = re.findall(r"^View: https?://[^/]+(/\S+)$", message.body, re.M)
        assert (link == reverse("notification-list")) == ("your notifications" in message.body), message.body
        page = _client(whose).get(link)
        assert page.status_code == 200, link
        assert re.search("Ride to the clinic|Rides most mornings", _words(page)), (message.subject, link)


def test_every_letter_is_sent_by_somebody():
    assert set().union(*SENDS.values()) == set(LETTERS)


@pytest.mark.parametrize("named", [{}, {"letter": "a_misspelled_one"}], ids=["none named", "a misspelled one"])
def test_a_notice_nobody_wrote_a_letter_for_says_only_that_there_is_news(named):
    user = UserFactory(email="ada@example.org")
    mail.outbox.clear()
    words = ("anything", "Ben offered on 'Ride to the clinic'", "He can come at 9.")
    NotificationAdapter.send(user, *words, link="/c/x/", **named)
    assert mail.outbox[0].subject == LETTERS["news"][0]
    assert "Ben" not in _all_of(mail.outbox[0]) and "clinic" not in _all_of(mail.outbox[0])
    assert Notification.objects.get().title == "Ben offered on 'Ride to the clinic'"


def test_the_privacy_page_quotes_a_letter_we_really_send():
    page = " ".join(Client().get(reverse("privacy")).content.decode().split())
    assert f'like "{LETTERS["someone_offered"][0]}." What you asked for and who answered stay on the board.' in page


def test_the_code_asks_only_for_letters_that_are_there_and_nothing_in_one_can_be_filled_in():
    code = "\n".join(p.read_text() for p in Path("apps").rglob("*.py") if "tests" not in p.parts)
    asked_for = {name for line in re.findall(r"\bletter ?= ?(.+)", code) for name in re.findall(r'"(\w+)"', line)}
    asked_for -= {"fulfilled", "match_expired"}  # what two of them look at to choose
    assert asked_for == set(LETTERS)
    assert [words for pair in LETTERS.values() for words in pair if re.search(r"[{}%]|\u2014", words)] == []

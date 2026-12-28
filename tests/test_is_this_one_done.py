"""Key 699 (2026-12-26): a month after two neighbors both said yes, they are asked whether it is done.

A match that nobody marks done never ends by itself, and how to reach each other stays on its page. So the board asks,
kindly and once. It never closes one for them: a lift every Tuesday is still going on.
"""

import re
from datetime import UTC, datetime, timedelta
from html import unescape
from types import SimpleNamespace

import pytest
from django.contrib.messages import get_messages
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import strip_tags

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.communities.models import Community, Member, Vouch
from apps.matches.models import Match
from apps.matches.tasks import expire_stale_proposals
from apps.moderation.models import Block
from apps.needs.models import Need
from apps.notifications.letters import LETTERS
from apps.notifications.models import Notification
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

ASK = "A lift on Tuesday"
QUESTION = "Is this one done?"
NOTICE = f"Is '{ASK}' done?"


@pytest.fixture
def world():
    """Ada asked and Ben helped. Cora coordinates, and Cal is a neighbor who isn't in it."""
    community = CommunityFactory()
    people = {
        name.lower(): MemberFactory(community=community, display_name=name, role=role)
        for name, role in (("Cora", "coordinator"), ("Ada", "member"), ("Ben", "member"), ("Cal", "member"))
    }
    for name in ("ada", "ben"):
        User.objects.filter(pk=people[name].user_id).update(
            email=f"{name}@example.org", email_confirmed_at=timezone.now() - timedelta(days=900)
        )
        people[name].user.refresh_from_db()
    Vouch.objects.create(community=community, user=people["ben"].user, vouched_by=people["cora"].user)
    category = CategoryFactory(community=community)
    w = SimpleNamespace(community=community, category=category, **people)
    w.match = _agreed(w, days=31)
    return w


def _agreed(w, days, title=ASK, **fields):
    """Ada and Ben both said yes to this, that many days ago."""
    need = NeedFactory(community=w.community, category=w.category, requester=w.ada, title=title, contact_pref="any")
    match = MatchFactory(need=need, offer=None, proposed_by=w.ben, helper_contact_pref="any")
    match.transition_to("accepted")
    Match.objects.filter(pk=match.pk).update(accepted_at=timezone.now() - timedelta(days=days), **fields)
    return Match.objects.get(pk=match.pk)


def _as(member):
    client = Client()
    client.force_login(User.objects.get(pk=member.user_id))
    return client


def _html(member, match):
    page = _as(member).get(reverse("match-detail", args=[match.need.community.slug, match.pk]))
    assert page.status_code == 200
    return page.content.decode().split("<main", 1)[1].split("</main>", 1)[0]


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


def _reads(member, match):
    return _words(_html(member, match))


def _press(member, match, button):
    """Send what the form behind that button on their own page would send."""
    for form in re.findall(r"<form.*?</form>", _html(member, match), re.S):
        if re.search(rf">\s*{re.escape(button)}\s*</button>", form):
            sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form))
            return _as(member).post(re.search(r'action="([^"]+)"', form)[1], sent)
    raise AssertionError(f"there is no {button!r} on the page")


def _said(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def _home(member):
    page = _as(member).get(reverse("hub:community", args=[member.community.slug])).content.decode()
    return page.split("</header>")[-1].split('id="hub-pulse-h"', 1)[0]


def _day(match):
    """The day in New York, and the year too once it was another one: a month before January 5 is last year."""
    day = timezone.localtime(match.accepted_at)
    return date_format(day, "F j" if day.year == timezone.localtime().year else "F j, Y")


# ── the match page ─────────────────────────────────────────────


@pytest.mark.parametrize("who", ["ada", "ben"])
def test_after_a_month_the_page_asks_either_of_them(world, who):
    page = _reads(getattr(world, who), world.match)
    assert f"{QUESTION} You both said yes on {_day(world.match)}." in page
    assert "Yes, it's done" in page and "Not yet" in page
    assert "Mark fulfilled" not in page, "one button for it, not two"
    assert "Cancel this match" in page
    assert page.count("Contact details close two weeks after it's marked done.") == 1


def test_before_that_it_doesnt(world):
    match = _agreed(world, days=29)
    page = _reads(world.ada, match)
    assert QUESTION not in page and "Not yet" not in page and "Mark fulfilled" in page


def test_it_is_a_question_for_the_two_of_them(world):
    assert QUESTION not in _reads(world.cora, world.match) and QUESTION not in _reads(world.cal, world.match)


@pytest.mark.parametrize("status", ["proposed", "fulfilled", "cancelled", "unfulfilled", "expired"])
def test_only_about_one_that_is_still_on(world, status):
    Match.objects.filter(pk=world.match.pk).update(status=status)
    assert QUESTION not in _reads(world.ada, world.match)


def test_yes_marks_it_done(world):
    assert _press(world.ben, world.match, "Yes, it's done").status_code == 302
    world.match.refresh_from_db()
    assert world.match.status == "fulfilled" and QUESTION not in _reads(world.ada, world.match)


def test_not_yet_is_an_answer_for_both_and_the_month_starts_again(world):
    answer = _press(world.ben, world.match, "Not yet")
    assert answer.status_code == 302 and _said(answer) == ["Okay. We'll ask again in a month."]
    world.match.refresh_from_db()
    assert world.match.status == "accepted"
    for who in (world.ada, world.ben):
        assert QUESTION not in _reads(who, world.match) and "Mark fulfilled" in _reads(who, world.match)
    assert AuditLog.objects.filter(action="match.not_yet", resource_id=str(world.match.pk)).count() == 1

    Match.objects.filter(pk=world.match.pk).update(not_yet_at=timezone.now() - timedelta(days=31))
    assert QUESTION in _reads(world.ada, world.match)


def test_it_says_the_year_when_that_was_another_one(world):
    then = timezone.localtime().replace(year=timezone.localtime().year - 1, month=3, day=5)
    Match.objects.filter(pk=world.match.pk).update(accepted_at=then)
    assert f"You both said yes on March 5, {then.year}." in _reads(world.ada, world.match)


@pytest.mark.parametrize(
    "said_yes, words", [((2027, 6, 12), "June 12"), ((2027, 1, 1), "January 1"), ((2026, 12, 31), "December 31, 2026")]
)
def test_the_day_is_the_one_it_was_here_at_half_past_eleven_at_night(monkeypatch, said_yes, words):
    """Half past eleven at night in New York is already tomorrow by the server's clock, and once a year next year."""

    def late(*day):
        return datetime(*day, 23, 30, tzinfo=timezone.get_default_timezone()).astimezone(UTC)

    monkeypatch.setattr(timezone, "now", lambda: late(2027, 12, 31))
    assert Match(accepted_at=late(*said_yes)).said_yes_on == words


# ── "Not yet", sent some other way ─────────────────────────────


def _not_yet(member, match, slug=None):
    return _as(member).post(reverse("match-not-yet", args=[slug or match.need.community.slug, match.pk]))


def test_it_is_only_theirs_to_say(world):
    assert _not_yet(world.cora, world.match).status_code == 403 and _not_yet(world.cal, world.match).status_code == 403
    elsewhere = MemberFactory()
    assert _not_yet(elsewhere, world.match).status_code == 404
    assert _not_yet(elsewhere, world.match, slug=elsewhere.community.slug).status_code == 404
    world.match.refresh_from_db()
    assert world.match.not_yet_at is None


def test_from_a_page_left_open_until_it_was_over(world):
    Match.objects.filter(pk=world.match.pk).update(status="cancelled")
    answer = _not_yet(world.ada, world.match)
    assert answer.status_code == 409 and "already closed, so nothing was changed" in answer.content.decode()
    world.match.refresh_from_db()
    assert world.match.not_yet_at is None


def test_the_second_not_yet_of_two_moves_nothing(world):
    """Both of them had the page open. The first answer counts, and the second one hears the same."""
    _not_yet(world.ada, world.match)
    world.match.refresh_from_db()
    first = world.match.not_yet_at
    assert _said(_not_yet(world.ben, world.match)) == ["Okay. We'll ask again in a month."]
    world.match.refresh_from_db()
    assert world.match.not_yet_at == first and AuditLog.objects.filter(action="match.not_yet").count() == 1


# ── the notice, from the job that runs every day ───────────────


def _asked(member):
    return Notification.objects.filter(recipient=member.user, title=NOTICE)


def test_both_of_them_get_one_notice(world):
    """Through the function the schedule on the live site already runs by name, so there is nothing to register."""
    _agreed(world, days=29, title="Not this one yet")
    expire_stale_proposals()
    for who in (world.ada, world.ben):
        notice = _asked(who).get()
        assert notice.body == (
            f"You both said yes on {_day(world.match)}. If it's done, say so on the match page. If not, there's no "
            "rush. And if it isn't going to happen, you can cancel it there."
        )
        assert notice.link == reverse("match-detail", args=[world.community.slug, world.match.pk])
    assert sorted(m.to[0] for m in mail.outbox) == ["ada@example.org", "ben@example.org"]
    assert {m.subject for m in mail.outbox} == {LETTERS["is_it_done"][0]}, "which one stays on the board"

    expire_stale_proposals()
    assert Notification.objects.count() == 2 and len(mail.outbox) == 2


def test_after_not_yet_they_are_asked_once_more_a_month_later(world):
    expire_stale_proposals()
    _not_yet(world.ada, world.match)
    expire_stale_proposals()
    assert _asked(world.ada).count() == 1
    Match.objects.filter(pk=world.match.pk).update(not_yet_at=timezone.now() - timedelta(days=31))
    expire_stale_proposals()
    expire_stale_proposals()
    assert _asked(world.ada).count() == 2 and _asked(world.ben).count() == 2


def test_somebody_who_has_gone_hears_nothing(world):
    Member.objects.filter(pk=world.ben.pk).update(is_active=False)
    expire_stale_proposals()
    assert _asked(world.ada).count() == 1 and not _asked(world.ben).exists()


def test_nor_does_anybody_in_a_community_that_is_closed(world):
    Community.objects.filter(pk=world.community.pk).update(is_active=False)
    expire_stale_proposals()
    assert not Notification.objects.exists()


def test_one_notice_that_cant_go_out_doesnt_stop_the_others(world, monkeypatch):
    from apps.notifications.adapter import NotificationAdapter

    another = _agreed(world, days=40, title="Soup on Sunday")
    real = NotificationAdapter.send

    def sometimes(user, kind, title, *args, **kwargs):
        if user == world.ada.user and title == NOTICE:
            raise RuntimeError("no")
        return real(user, kind, title, *args, **kwargs)

    monkeypatch.setattr(NotificationAdapter, "send", staticmethod(sometimes))
    expire_stale_proposals()
    assert _asked(world.ben).count() == 1
    assert Notification.objects.filter(title=f"Is '{another.need.title}' done?").count() == 2
    assert QUESTION in _reads(world.ada, world.match), "her page asks all the same"


# ── the home page ──────────────────────────────────────────────


def test_the_home_page_asks_too_and_opens_the_match(world):
    for who in (world.ada, world.ben):
        card = _home(who)
        link = reverse("match-detail", args=[world.community.slug, world.match.pk])
        assert f"{QUESTION} You both said yes to “{ASK}” on {_day(world.match)}." in _words(card)
        assert "Waiting for your answer" in _words(card) and card.count(f'href="{link}"') == 1
    assert QUESTION not in _words(_home(world.cora)) and QUESTION not in _words(_home(world.cal))


def test_it_goes_from_there_once_either_has_answered(world):
    _not_yet(world.ben, world.match)
    assert QUESTION not in _words(_home(world.ada)) and "Waiting for your answer" not in _words(_home(world.ada))


def test_an_offer_waiting_for_a_yes_comes_first_and_five_in_all(world):
    for n in range(6):
        _agreed(world, days=40 + n, title=f"Soup {n}")
    need = NeedFactory(community=world.community, category=world.category, requester=world.ada, title="A stroller")
    offer = OfferFactory(community=world.community, category=world.category, offerer=world.ben)
    MatchFactory(need=need, offer=offer, proposed_by=world.ben)
    card = _words(_home(world.ada))
    assert card.index("Ben offered to help you.") < card.index(QUESTION)
    assert card.count("Ben offered to help you.") == 1 and card.count(QUESTION) == 4
    assert "Soup 5" in card, "the longest wait first" and "Soup 0" not in card


def test_the_card_under_it_never_says_that_nothing_is_waiting(world):
    nothing = "Nothing is waiting for you right now."
    another = reverse("hub:spotlight", args=[world.community.slug])
    assert nothing not in _words(_home(world.ada)) and nothing not in _as(world.ada).get(another).content.decode()
    assert 'id="hub-spotlight"' not in _home(world.ada), "nor is there an empty card"
    assert nothing in _words(_home(world.cal)), "control: he has nothing to answer"

    NeedFactory(community=world.community, category=world.category, requester=world.cal, title="A ride to the clinic")
    page = _words(_home(world.ada))
    assert page.index(QUESTION) < page.index("A ride to the clinic"), "an ask that needs somebody is there all the same"


# ── what must not change ───────────────────────────────────────


def test_it_never_tells_on_a_block(world):
    """The notice, the home page and the question on the match page are the same with a block and without."""

    def what_ben_gets():
        Match.objects.filter(pk=world.match.pk).update(asked_if_done_at=None)
        Notification.objects.all().delete()
        expire_stale_proposals()
        asks = re.search(rf"{re.escape(QUESTION)}.*?marked done\.", _reads(world.ben, world.match))
        return list(_asked(world.ben).values_list("title", "body", "link")), asks and asks[0], _words(_home(world.ben))

    before = what_ben_gets()
    assert len(before[0]) == 1 and before[1]
    Block.objects.create(community=world.community, blocker=world.ada, blocked=world.ben)
    assert what_ben_gets() == before


def test_an_older_version_can_still_write_a_match(world):
    """A release that is taken back leaves the two columns, and code that doesn't know them."""
    for column in ("asked_if_done_at", "not_yet_at"):
        assert Match._meta.get_field(column).null is True


def test_an_ask_a_coordinator_took_down_is_still_theirs_to_finish(world):
    Need.objects.filter(pk=world.match.need_id).update(moderation_hidden=True)
    assert QUESTION in _reads(world.ada, world.match) and QUESTION in _reads(world.ben, world.match)

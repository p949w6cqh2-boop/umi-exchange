"""An ask that ran out with nobody on it (801, 2026-12-28).

It ended with "Your need has expired. You can repost it", and a link to a page with no way to do that. The
same day it left the coordinators' list of asks that wait, and when it had been the last one, their page
showed a tick. So whoever had waited a month was the only one who knew, and had to ask twice, from nothing.

Now they get a question, their own words back in the form, and a coordinator who can still see them.
"""

import re
import uuid
from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.moderation.services import leave_community
from apps.needs.models import Need
from apps.needs.ran_out import asked_again
from apps.needs.tasks import expire_stale_needs
from apps.notifications.models import Notification
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

ASK = "A ride to the eye doctor"
MORE = "Tuesdays, about ten in the morning."
QUESTION = "Do you still need a hand with it?"
AGAIN = "Post it again"
THEIR_WORDS = "This is what you wrote last time."
STILL_SEEN = "Ran out with nobody on them"
TICK = "No ask has waited 7 days without someone on it."
NOBODY_CAME = "Nobody offered while it was up."
ONE_WAS_WAITING = "You had a match waiting, and it ran out before you both said yes."
NOT_ALONE = "A coordinator can see that too."


class Town:
    def __init__(self):
        self.community = CommunityFactory()
        self.rides = CategoryFactory(community=self.community, name="Rides", icon="R")
        self.meals = CategoryFactory(community=self.community, name="Meals", icon="M")
        self.nuala = MemberFactory(community=self.community, display_name="Nuala")
        self.ben = MemberFactory(community=self.community, display_name="Ben")
        self.boss = MemberFactory(community=self.community, display_name="Cora", role="coordinator")
        self.nuala.user.phone = "555-0100"
        self.nuala.user.save(update_fields=["phone"])
        self.form = reverse("need-create", args=[self.community.slug])
        self.dashboard = reverse("community-dashboard", args=[self.community.slug])

    def ask(self, by=None, title=ASK, days_ago=30, **more):
        """An ask posted `days_ago`, whose month is over when that is 30 or more."""
        by = by or self.nuala
        more = {
            "community": by.community,
            "category": self.rides,
            "description": MORE,
            "urgency": "high",
            "neighborhood": "Westside",
            "contact_pref": "phone",
            **more,
        }
        ask = NeedFactory(requester=by, title=title, **more)
        posted = timezone.now() - timedelta(days=days_ago, hours=1)
        Need.objects.filter(pk=ask.pk).update(created_at=posted, expires_at=posted + timedelta(days=30))
        ask.refresh_from_db()
        return ask

    def ran_out(self, **more):
        ask = self.ask(**more)
        expire_stale_needs()
        ask.refresh_from_db()
        assert ask.status == "expired", "setup"
        return ask

    def offered(self, ask, status="proposed"):
        offer = OfferFactory(community=self.community, offerer=self.ben, category=self.rides)
        return MatchFactory(need=ask, offer=offer, proposed_by=self.ben, status=status)

    def again(self, which):
        return f"{self.form}?again={which}"

    def notice(self):
        return Notification.objects.get(recipient=self.nuala.user, type="need_expired")


@pytest.fixture
def town():
    return Town()


def _as(member):
    browser = Client()
    browser.force_login(User.objects.get(pk=member.user_id))
    return browser


def _page(member, where):
    answer = _as(member).get(where)
    assert answer.status_code == 200, where
    return re.sub(r"\s+", " ", answer.content.decode())


def _ticked(page, name):
    """The value of whichever choice called `name` is ticked on this page."""
    for box in re.findall(r"<input[^>]*>", page):
        if f'name="{name}"' in box and re.search(r"\bchecked\b", box):
            return re.search(r'value="([^"]*)"', box).group(1)
    return None


def _filled(page):
    title = re.search(r'<input[^>]*name="title"[^>]*>', page).group(0)
    words = re.search(r'value="([^"]*)"', title)
    return words.group(1) if words else ""


def _sent(page, **changes):
    """What a browser would send from this form: its own hidden boxes, and what somebody typed or left as it was."""
    boxes = [box for box in re.findall(r"<input[^>]*>", page) if 'type="hidden"' in box]
    hidden = {re.search(r'name="([^"]*)"', box).group(1): re.search(r'value="([^"]*)"', box).group(1) for box in boxes}
    hidden.pop("csrfmiddlewaretoken", None)
    return {
        **hidden,
        "title": _filled(page),
        "description": MORE,
        "category": _ticked(page, "category") or "",
        "urgency": _ticked(page, "urgency") or "",
        "contact_pref": "in_app",
        **changes,
    }


# ── What whoever asked is told ─────────────────────────────────


@pytest.mark.parametrize(
    "ending, happened",
    [(None, NOBODY_CAME), ("proposed", ONE_WAS_WAITING), ("cancelled", "")],
    ids=["nobody came", "a match was waiting", "a helper tried, and couldn't"],
)
def test_they_get_a_question_and_what_happened(town, ending, happened):
    ask = town.ask()
    if ending:
        town.offered(ask, ending)
    expire_stale_needs()

    notice = town.notice()
    assert notice.title == f"Your ask '{ASK}' has run out"
    assert notice.body == f"{happened} {QUESTION} You can post it again.".strip()

    page = _page(town.nuala, notice.link)
    assert QUESTION in page and '<span class="umi-pill">Ran out</span>' in page
    assert [line for line in (NOBODY_CAME, ONE_WAS_WAITING) if line in page] == ([happened] if happened else [])


@pytest.mark.parametrize("hidden", [False, True], ids=["control: on the board", "a coordinator had hidden it"])
def test_the_link_opens_for_whoever_gets_it(town, hidden):
    """The page of a hidden ask is closed to its own owner, and "nobody offered" isn't fair when nobody could see it."""
    town.ask(moderation_hidden=hidden)
    expire_stale_needs()

    notice = town.notice()
    _page(town.nuala, notice.link)
    assert (NOBODY_CAME in notice.body) is not hidden
    assert QUESTION in notice.body


@pytest.mark.parametrize("somebody_coordinates", [True, False], ids=["somebody does", "nobody but them"])
def test_they_hear_that_they_are_not_the_only_one_who_knows(town, somebody_coordinates):
    if not somebody_coordinates:
        type(town.boss).objects.filter(pk=town.boss.pk).update(role="member")
        type(town.nuala).objects.filter(pk=town.nuala.pk).update(role="coordinator")

    page = _page(town.nuala, town.ran_out().get_absolute_url())
    assert QUESTION in page
    assert (NOT_ALONE in page) is somebody_coordinates


# ── The way back ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "who, ran_out, there",
    [("nuala", True, True), ("nuala", False, False), ("ben", True, False), ("boss", True, False)],
    ids=["theirs", "theirs, still up", "a neighbor's", "a coordinator looks"],
)
def test_their_own_page_has_the_way_back(town, who, ran_out, there):
    ask = town.ran_out() if ran_out else town.ask(days_ago=3)

    page = _page(getattr(town, who), ask.get_absolute_url())
    assert (AGAIN in page, town.again(ask.pk) in page) == (there, there)


def test_the_form_opens_with_their_words_in_it(town):
    ask = town.ran_out()

    page = _page(town.nuala, town.again(ask.pk))
    assert THEIR_WORDS in page
    assert _filled(page) == ASK and MORE in page
    assert _ticked(page, "category") == str(town.rides.pk)
    assert _ticked(page, "urgency") == "high"
    assert 'value="Westside"' in page


def test_how_to_reach_them_is_asked_again_and_not_copied(town):
    """A number somebody shared last month may not be one they would share today."""
    ask = town.ran_out()
    assert ask.contact_pref == "phone" and "phone" in town.nuala.contact_ways(), "setup"

    first_time = _ticked(_page(town.nuala, town.form), "contact_pref")
    assert first_time != "phone", "setup"
    assert _ticked(_page(town.nuala, town.again(ask.pk)), "contact_pref") == first_time


@pytest.mark.parametrize("which", ["still up", "a neighbor's", "hidden", "from another town", "no such ask", "no id"])
def test_nothing_else_fills_it_in(town, which):
    """Whatever stands in the address, the page is the empty form, and it doesn't say why."""
    elsewhere = MemberFactory(user=town.nuala.user, community=CommunityFactory())
    ids = {
        "still up": lambda: town.ask(days_ago=3).pk,
        "a neighbor's": lambda: town.ran_out(by=town.ben).pk,
        "hidden": lambda: town.ran_out(moderation_hidden=True).pk,
        "from another town": lambda: town.ran_out(by=elsewhere).pk,
        "no such ask": uuid.uuid4,
        "no id": lambda: "'; drop",
    }
    page = _page(town.nuala, town.again(ids[which]()))
    assert _filled(page) == "" and MORE not in page and THEIR_WORDS not in page


# ── Up again ───────────────────────────────────────────────────


@pytest.mark.parametrize("times", [1, 2], ids=["once", "the same thing sent twice"])
def test_once_it_is_up_again_the_old_one_is_closed(town, times):
    old = town.ran_out()
    assert ASK in _page(town.boss, town.dashboard), "setup"

    browser = _as(town.nuala)
    form = _sent(_page(town.nuala, town.again(old.pk)), title="A ride to the eye doctor, Fridays now")
    for _ in range(times):
        assert browser.post(town.form, form).status_code == 302

    new = Need.objects.get(status="open")
    assert (new.title, new.category, new.requester) == (form["title"], town.rides, town.nuala)
    before = old.updated_at
    old.refresh_from_db()
    assert old.status == "closed"
    # How long we keep a name counts from the day an ask ended. Asking again doesn't start it over.
    assert old.updated_at == before
    line = AuditLog.objects.get(action="need.closed", resource_id=old.pk)
    assert line.details == {"status": "expired", "kept": True, "asked_again": str(new.pk)}
    assert STILL_SEEN not in _page(town.boss, town.dashboard)


def test_a_form_that_comes_back_still_knows_which_one(town):
    old = town.ran_out()
    form = _sent(_page(town.nuala, town.again(old.pk)), title="")

    back = _as(town.nuala).post(town.form, form)
    old.refresh_from_db()
    assert (back.status_code, old.status, Need.objects.count()) == (200, "expired", 1)

    page = re.sub(r"\s+", " ", back.content.decode())
    assert _as(town.nuala).post(town.form, _sent(page, title=ASK)).status_code == 302
    old.refresh_from_db()
    assert old.status == "closed"


def test_two_open_tabs_close_it_once(town, rf):
    old, request = town.ran_out(), rf.post(town.form)
    request.user = town.nuala.user
    for title in ("A ride on Friday", "A ride on Monday"):
        asked_again(old, town.ask(title=title, days_ago=0), request)

    line = AuditLog.objects.get(action="need.closed", resource_id=old.pk)
    assert line.details["asked_again"] == str(Need.objects.get(title="A ride on Friday").pk)


def test_nobody_closes_a_neighbors_ask_that_way(town):
    bens = town.ran_out(by=town.ben, title="A ladder for Saturday")
    form = _sent(_page(town.nuala, town.form), title=ASK, category=str(town.rides.pk), again=str(bens.pk))

    assert _as(town.nuala).post(town.form, form).status_code == 302
    bens.refresh_from_db()
    assert (bens.status, Need.objects.get(status="open").title) == ("expired", ASK)


# ── The coordinator still sees them ────────────────────────────


@pytest.mark.parametrize("ran_out", [False, True], ids=["control: still up", "a month, and nobody came"])
def test_it_never_leaves_the_coordinators_page_on_the_day_it_runs_out(town, ran_out):
    ask = town.ran_out() if ran_out else town.ask(days_ago=29)

    page = _page(town.boss, town.dashboard)
    assert ASK in page and ask.get_absolute_url() in page
    assert (STILL_SEEN in page) is ran_out
    assert TICK not in page


def test_the_one_that_ran_out_last_comes_first(town):
    town.ran_out(title="Three weeks ago", days_ago=51)
    town.ran_out(title="Yesterday", days_ago=31)

    page = _page(town.boss, town.dashboard)
    assert page.index("Yesterday") < page.index("Three weeks ago")


def test_a_longer_list_asks_the_database_no_more_often(town):
    def asked():
        with CaptureQueriesContext(connection) as queries:
            _page(town.boss, town.dashboard)
        return len(queries.captured_queries)

    town.ran_out(title="The first")
    asked()  # what a page looks up only once
    one = asked()
    for n in range(4):
        town.ran_out(title=f"Another {n}")
    assert asked() == one


def test_with_nobody_waiting_the_tick_is_there(town):
    page = _page(town.boss, town.dashboard)
    assert TICK in page and STILL_SEEN not in page


@pytest.mark.parametrize("which", ["long ago", "hidden", "they left", "another town"])
def test_what_does_not_belong_on_that_list(town, which):
    elsewhere = MemberFactory(user=town.nuala.user, community=CommunityFactory())
    town.ran_out(title="This one belongs here", by=town.ben)
    if which == "long ago":
        town.ran_out(days_ago=61)
    elif which == "hidden":
        town.ran_out(moderation_hidden=True)
    elif which == "another town":
        town.ran_out(by=elsewhere)
    else:
        town.ran_out()
        leave_community(town.nuala)

    page = _page(town.boss, town.dashboard)
    assert "This one belongs here" in page
    assert ASK not in page

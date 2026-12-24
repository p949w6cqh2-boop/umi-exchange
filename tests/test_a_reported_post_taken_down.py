"""2026-12-24, the founder's key 599: a reported post can be taken down, and the report still says what it was.

The post leaves the board at once and its row is really deleted. What it said stays with each open report a
neighbor made about it, until a coordinator closes that report. Whoever posted it sees nothing different."""

import json
import re
import threading
import time
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.contrib.messages import get_messages
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.erasure import erase_account
from apps.audit.models import AuditLog
from apps.holds.models import LegalHold
from apps.matches.models import Match
from apps.moderation.models import Flag
from apps.moderation.services import flag_listed_words
from apps.needs.models import Need
from apps.needs.tasks import shred_aged_need_pii
from apps.notifications.models import Notification
from apps.offers.models import Offer
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

BOTH = pytest.mark.parametrize("kind", ["need", "offer"])
SAID = "Send me a gift card first and I will come round"


@pytest.fixture(autouse=True)
def _key(settings):
    settings.ENCRYPTION_KEY = Fernet.generate_key().decode()


@pytest.fixture
def w():
    community = CommunityFactory(name="Harbor")
    return SimpleNamespace(
        community=community,
        category=CategoryFactory(community=community, name="Rides"),
        ada=MemberFactory(community=community, role="admin", display_name="Ada"),
        cora=MemberFactory(community=community, role="coordinator", display_name="Cora"),
        paul=MemberFactory(community=community, display_name="Paul"),
        rita=MemberFactory(community=community, display_name="Rita"),
        ruth=MemberFactory(community=community, display_name="Ruth"),
    )


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _words(response):
    text = re.sub(r"<(script|style).*?</\1>", " ", response.content.decode(), flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text).replace("&#x27;", "'").replace("&quot;", '"')
    return re.sub(r"\s+", " ", text)


def _said(response):
    return " ".join(str(m) for m in get_messages(response.wsgi_request))


def _post(w, kind, who=None, title="Cash for a ride"):
    fields = {
        "community": w.community,
        "category": w.category,
        "title": title,
        "description": SAID,
        "neighborhood": "Westside",
    }
    who = who or w.paul
    return NeedFactory(requester=who, **fields) if kind == "need" else OfferFactory(offerer=who, **fields)


def _report(w, by, kind, post, detail="He asked me for money"):
    answer = _as(by).post(
        reverse("moderation:flag", args=[w.community.slug]),
        {"target_type": kind, "target_id": str(post.pk), "reason": "fake", "detail": detail},
    )
    return Flag.objects.filter(reporter=by, target_id=post.pk).first() if answer.status_code == 302 else answer


def _take_down(w, by, kind, post):
    return _as(by).post(reverse(f"{kind}-delete", args=[w.community.slug, post.pk]))


def _queue(w, member=None):
    return _as(member or w.ada).get(reverse("moderation:queue", args=[w.community.slug]))


def _act(w, flag, action, by=None):
    return _as(by or w.ada).post(reverse("moderation:resolve", args=[w.community.slug, flag.pk]), {"action": action})


def _gone(w, kind, by=None, who=None):
    """A post of Paul's that Rita reported and he then took down."""
    post = _post(w, kind, who)
    flag = _report(w, w.rita, kind, post)
    _take_down(w, by or who or w.paul, kind, post)
    flag.refresh_from_db()
    return post, flag


# ── It goes, and what it said stays with the report ────────────


@BOTH
def test_the_post_is_really_deleted_and_the_report_still_says_what_it_was(w, kind):
    post, flag = _gone(w, kind)
    assert not type(post).objects.filter(pk=post.pk).exists()
    assert flag.status == "open"
    words = _words(_queue(w))
    for part in ("Cash for a ride", SAID, "Rides", "Westside", "He asked me for money"):
        assert part in words, part
    assert "Paul took this down" not in words and "It was taken down" in words
    assert "Posted by Paul" in words
    assert "The reported item is no longer available" not in words


@BOTH
def test_nobody_but_the_coordinators_reading_reports_can_find_it(w, kind):
    _gone(w, kind)
    for where in ("community-feed", "moderation:queue"):
        for neighbor in (w.paul, w.rita, w.ruth):
            assert SAID not in _words(_as(neighbor).get(reverse(where, args=[w.community.slug])))


@BOTH
@pytest.mark.parametrize("by", ["paul", "ada"], ids=["whoever posted it", "a coordinator"])
def test_whoever_takes_it_down_sees_the_same_with_and_without_a_report(w, kind, by):
    def answer(reported):
        post = _post(w, kind, title="A quiet post")
        if reported:
            _report(w, w.rita, kind, post)
        there = _take_down(w, getattr(w, by), kind, post)
        return there.status_code, there["Location"], there.content, _said(there)

    assert answer(reported=True) == answer(reported=False)
    assert not Notification.objects.filter(recipient=w.paul.user).exists()


@BOTH
def test_a_coordinator_who_deletes_a_reported_post_keeps_the_words_too(w, kind):
    _post_, flag = _gone(w, kind, by=w.cora)
    assert flag.kept["description"] == SAID


def test_the_name_somebody_asked_for_is_never_in_it(w):
    need = _post(w, "need")
    need.on_behalf_of_name = "Old Mrs. Doyle"
    need.save()
    flag = _report(w, w.rita, "need", need)
    _take_down(w, w.paul, "need", need)
    flag.refresh_from_db()
    assert flag.kept and "Doyle" not in json.dumps(flag.kept)


# ── Only a report keeps it, and only while it is open ──────────


@BOTH
def test_nothing_is_kept_when_no_neighbor_is_waiting_on_a_report(w, kind):
    unreported, closed, listed = _post(w, kind), _post(w, kind), _post(w, kind)
    _act(w, _report(w, w.rita, kind, closed), "keep")
    flag_listed_words(listed, kind, "prescription drugs", author=w.paul)
    for post in (unreported, closed, listed):
        _take_down(w, w.paul, kind, post)
    assert Flag.objects.count() == 2 and not Flag.objects.filter(kept__isnull=False).exists()


@BOTH
def test_closing_the_report_deletes_what_was_kept(w, kind):
    _post_, flag = _gone(w, kind)
    assert "Close the report" in _words(_queue(w))
    assert _act(w, flag, "close").status_code == 302
    flag.refresh_from_db()
    assert (flag.status, flag.resolution, flag.resolved_by, flag.kept) == ("resolved", "close", w.ada, None)
    assert SAID not in _words(_queue(w))
    assert Notification.objects.filter(recipient=w.rita.user, type="flag_reviewed").count() == 1
    assert SAID not in str(list(AuditLog.objects.values_list("details", flat=True)))


@pytest.mark.parametrize("action", ["keep", "dismiss"])
def test_so_does_a_button_on_a_page_opened_before_it_was_taken_down(w, action):
    _post_, flag = _gone(w, "need")
    _act(w, flag, action)
    flag.refresh_from_db()
    assert flag.status != "open" and flag.kept is None


def test_each_report_keeps_its_own(w):
    need = _post(w, "need")
    first, second = _report(w, w.rita, "need", need), _report(w, w.ruth, "need", need)
    _take_down(w, w.paul, "need", need)
    _act(w, first, "close")
    second.refresh_from_db()
    assert second.kept["description"] == SAID and _words(_queue(w)).count(SAID) == 1


def test_hide_from_an_old_page_says_it_is_already_down_and_closes_nothing(w):
    _post_, flag = _gone(w, "need")
    assert "That post is already down" in _said(_act(w, flag, "hide"))
    flag.refresh_from_db()
    assert flag.status == "open" and flag.kept


def test_an_ask_that_connected_two_neighbors_is_kept_as_it_was_and_needs_no_copy(w):
    need = _post(w, "need")
    MatchFactory(need=need, offer=None, proposed_by=w.rita, status="cancelled", accepted_at=timezone.now())
    flag = _report(w, w.rita, "need", need)
    _take_down(w, w.paul, "need", need)
    flag.refresh_from_db()
    assert flag.kept is None and Need.objects.get(pk=need.pk).status == "closed"
    assert "View the ask: Cash for a ride" in _words(_queue(w))


# ── With the post gone, the report is where they can act ───────


@BOTH
def test_the_person_can_be_removed_from_there(w, kind):
    _post_, flag = _gone(w, kind)
    assert "Yes, remove Paul" in _words(_queue(w))
    assert _act(w, flag, "remove").status_code == 302
    flag.refresh_from_db()
    w.paul.refresh_from_db()
    assert not w.paul.is_active and w.paul.removed_by == w.ada
    assert (flag.status, flag.resolution, flag.kept) == ("resolved", "remove", None)
    assert AuditLog.objects.filter(action="member.removed", resource_id=w.paul.pk).exists()


def test_not_a_coordinator(w):
    _post_, flag = _gone(w, "offer", who=w.cora)
    words = _words(_queue(w))
    assert "You can't remove a coordinator here" in words and "Yes, remove Cora" not in words
    assert _act(w, flag, "remove").status_code == 403
    flag.refresh_from_db()
    w.cora.refresh_from_db()
    assert w.cora.is_active and flag.status == "open" and flag.kept


def test_not_someone_already_removed(w):
    _post_, flag = _gone(w, "need")
    type(w.paul).objects.filter(pk=w.paul.pk).update(is_active=False, removed_at=timezone.now(), removed_by=w.ada)
    words = _words(_queue(w))
    assert SAID in words and "Yes, remove Paul" not in words
    _act(w, flag, "remove")
    flag.refresh_from_db()
    assert flag.status == "open"


def test_not_while_the_post_is_still_up(w):
    """There it is the report about the person that removes them, and this one is about the post."""
    flag = _report(w, w.rita, "need", _post(w, "need"))
    assert "Yes, remove Paul" not in _words(_queue(w))
    _act(w, flag, "remove")
    flag.refresh_from_db()
    w.paul.refresh_from_db()
    assert w.paul.is_active and flag.status == "open"


# ── A legal hold, and somebody who asks to be erased ───────────


@pytest.mark.parametrize("scope", [LegalHold.SCOPE_COMMUNITY, LegalHold.SCOPE_ALL])
def test_under_a_legal_hold_the_copy_stays_until_the_hold_ends(w, scope):
    _post_, flag = _gone(w, "need")
    community = w.community if scope == LegalHold.SCOPE_COMMUNITY else None
    hold = LegalHold.objects.create(scope=scope, community=community, reference="a letter")
    _act(w, flag, "close")
    shred_aged_need_pii()
    flag.refresh_from_db()
    assert flag.status == "resolved" and flag.kept["description"] == SAID
    LegalHold.objects.filter(pk=hold.pk).update(released_at=timezone.now())
    shred_aged_need_pii()
    flag.refresh_from_db()
    assert flag.kept is None


def test_the_daily_job_leaves_an_open_report_alone(w):
    _post_, flag = _gone(w, "need")
    shred_aged_need_pii()
    flag.refresh_from_db()
    assert flag.kept


def test_erasing_the_account_erases_the_copy(w):
    _post_, flag = _gone(w, "need")
    erase_account(w.paul.user, no_case_record=True)
    flag.refresh_from_db()
    assert flag.kept is None and flag.status == "open" and flag.detail == "He asked me for money"


def test_the_privacy_page_says_so():
    words = _words(Client().get(reverse("privacy")))
    assert "An ask or offer you delete after a neighbor reported it" in words
    assert "a copy, until a coordinator closes the report" in words


# ── In the same moment ─────────────────────────────────────────


def _together(*acts):
    """Run each at once, on its own connection, and hand back what each one answered."""
    if connection.vendor != "postgresql":
        pytest.skip("sqlite takes no row locks")
    start, answers = threading.Barrier(len(acts)), [None] * len(acts)

    def run(i, act):
        start.wait(timeout=10)
        try:
            answers[i] = act()
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i, act)) for i, act in enumerate(acts)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    return answers


def _slow(monkeypatch, owner, name, seconds=0.4):
    """Whoever gets there first stays a moment, so the other one is really waiting."""
    act = getattr(owner, name)

    def slowly(*args, **kwargs):
        done = act(*args, **kwargs)
        time.sleep(seconds)
        return done

    monkeypatch.setattr(owner, name, slowly)


@BOTH
@pytest.mark.django_db(transaction=True)
def test_a_report_and_a_delete_in_the_same_moment(w, kind, monkeypatch):
    """Either the report came first and keeps the words, or the post was gone and there is no report."""
    post = _post(w, kind)
    _slow(monkeypatch, Flag, "save")
    _slow(monkeypatch, type(post), "delete")
    reported, _down = _together(lambda: _report(w, w.rita, kind, post), lambda: _take_down(w, w.paul, kind, post))
    assert not type(post).objects.filter(pk=post.pk).exists()
    flag = Flag.objects.first()
    if flag is None:
        assert reported.status_code == 404
    else:
        assert flag.kept["description"] == SAID


@pytest.mark.django_db(transaction=True)
def test_an_offer_of_help_and_a_delete_in_the_same_moment(w, monkeypatch):
    """The ask is deleted or it has a match waiting on it. It was both, and the match went with it."""
    need = _post(w, "need")
    _slow(monkeypatch, Match, "save")
    _slow(monkeypatch, Need, "delete")
    helped, down = _together(
        lambda: _as(w.ruth).post(reverse("match-propose", args=[w.community.slug]), {"need_id": str(need.pk)}),
        lambda: _take_down(w, w.paul, "need", need),
    )
    if Need.objects.filter(pk=need.pk).exists():
        assert (helped.status_code, down.status_code) == (302, 409) and Match.objects.count() == 1
    else:
        assert (helped.status_code, down.status_code) == (404, 302)


@pytest.mark.django_db(transaction=True)
def test_an_offer_of_help_and_an_ask_that_is_closed_and_kept(w, monkeypatch):
    """The same, for one that connected two neighbors before: nobody's help is left waiting on a closed ask."""
    need = _post(w, "need")
    MatchFactory(need=need, offer=None, proposed_by=w.rita, status="cancelled", accepted_at=timezone.now())
    _slow(monkeypatch, Match, "save")
    _together(
        lambda: _as(w.ruth).post(reverse("match-propose", args=[w.community.slug]), {"need_id": str(need.pk)}),
        lambda: _take_down(w, w.paul, "need", need),
    )
    need.refresh_from_db()
    assert (need.status, need.matches.filter(status="proposed").count()) in (("open", 1), ("closed", 0))


@pytest.mark.django_db(transaction=True)
def test_an_offer_put_to_an_ask_and_taken_back_in_the_same_moment(w, monkeypatch):
    need, offer = _post(w, "need", w.ruth), _post(w, "offer")
    _slow(monkeypatch, Match, "save")
    _slow(monkeypatch, Offer, "delete")
    pair = {"need_id": str(need.pk), "offer_id": str(offer.pk)}
    helped, down = _together(
        lambda: _as(w.cora).post(reverse("match-propose", args=[w.community.slug]), pair),
        lambda: _take_down(w, w.paul, "offer", offer),
    )
    if Offer.objects.filter(pk=offer.pk).exists():
        assert (helped.status_code, down.status_code) == (302, 409) and Match.objects.get().offer == offer
    else:
        assert (helped.status_code, down.status_code) == (404, 302) and not Match.objects.exists()


@BOTH
@pytest.mark.django_db(transaction=True)
def test_hiding_it_and_deleting_it_in_the_same_moment(w, kind, monkeypatch):
    """Both wait for the post first, so neither is left holding what the other one needs."""
    post = _post(w, kind)
    flag = _report(w, w.rita, kind, post)
    _slow(monkeypatch, Flag, "save")
    _slow(monkeypatch, type(post), "save")
    hidden, down = _together(lambda: _act(w, flag, "hide"), lambda: _take_down(w, w.paul, kind, post))
    assert (hidden.status_code, down.status_code) == (302, 302)
    assert not type(post).objects.filter(pk=post.pk).exists()
    flag.refresh_from_db()
    assert (flag.kept is None) == (flag.status == "resolved")


@pytest.mark.django_db(transaction=True)
def test_deleting_it_twice_in_the_same_moment(w, monkeypatch):
    need = _post(w, "need")
    _slow(monkeypatch, Need, "delete")
    answers = _together(*[lambda: _take_down(w, w.paul, "need", need)] * 2)
    assert {a.status_code for a in answers} <= {302, 404}
    assert AuditLog.objects.filter(action="need.deleted").count() == 1
    assert not Offer.objects.exists() and not Need.objects.exists()

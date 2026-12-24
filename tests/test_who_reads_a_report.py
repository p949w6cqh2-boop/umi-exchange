"""2026-12-24, the founder's key 598: a report about a coordinator is read by the other coordinators.

The form says who will read it before anyone writes a word. Where nobody else would, there is no form:
it names who to go to instead. A report about anyone who doesn't coordinate reads as it always did."""

import importlib
import re
from types import SimpleNamespace

import pytest
from django.apps import apps as django_apps
from django.contrib.admin.sites import site
from django.contrib.messages import get_messages
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.communities.models import Community, Member
from apps.moderation.models import Flag
from apps.moderation.services import flag_listed_words
from apps.notifications.models import Notification
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
    PageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

KINDS = pytest.mark.parametrize("kind", ["member", "need", "offer"])
OUTSIDE = "Sister Agnes, at the office on weekday mornings"


@pytest.fixture
def w():
    community = CommunityFactory(name="Harbor")
    return SimpleNamespace(
        community=community,
        category=CategoryFactory(community=community),
        ada=MemberFactory(community=community, role="admin", display_name="Ada"),
        cora=MemberFactory(community=community, role="coordinator", display_name="Cora"),
        rita=MemberFactory(community=community, display_name="Rita"),
        paul=MemberFactory(community=community, display_name="Paul"),
    )


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _words(response):
    """What a person reads: no tags, one space, plain apostrophes."""
    text = re.sub(r"<(script|style).*?</\1>", " ", response.content.decode(), flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text).replace("&#x27;", "'").replace("&quot;", '"')
    return re.sub(r"\s+", " ", text)


def _said(response):
    return " ".join(str(m) for m in get_messages(response.wsgi_request))


def _about(w, kind, who):
    """The thing a report about `who` points at: the person, or a post of theirs."""
    if kind == "member":
        return who
    posted = {"community": w.community, "category": w.category, "title": f"{who.display_name} wrote this"}
    return NeedFactory(requester=who, **posted) if kind == "need" else OfferFactory(offerer=who, **posted)


def _send(w, by, kind, thing, detail="He was unkind at the door"):
    return _as(by).post(
        reverse("moderation:flag", args=[w.community.slug]),
        {"target_type": kind, "target_id": str(thing.pk), "reason": "unsafe", "detail": detail},
    )


def _reported(w, kind, who, by=None):
    _send(w, by or w.rita, kind, _about(w, kind, who))
    return Flag.objects.get()


def _queue(w, member):
    return _as(member).get(reverse("moderation:queue", args=[w.community.slug]))


def _close(w, member, flag, action="keep"):
    return _as(member).post(reverse("moderation:resolve", args=[w.community.slug, flag.pk]), {"action": action})


def _told(member):
    return Notification.objects.filter(recipient=member.user, type="flag_received").count()


def _form_page(w, kind, who, viewer=None):
    """The page `viewer` would report from. A person is reported from their post's page too."""
    post = _about(w, "need" if kind == "member" else kind, who)
    name = "offer-detail" if kind == "offer" else "need-detail"
    return _as(viewer or w.rita).get(reverse(name, args=[w.community.slug, post.pk]))


def _forms(w, response):
    """How many report forms are on the page (the block form is another matter)."""
    return response.content.decode().count(f'action="{reverse("moderation:flag", args=[w.community.slug])}"')


def _name_someone(w, words=OUTSIDE):
    w.community.settings = {**(w.community.settings or {}), "concerns_contact": words}
    w.community.save(update_fields=["settings"])


# ── The one it is about never sees it, and the others do ───────


@KINDS
def test_the_others_are_told_and_the_one_it_is_about_is_not(w, kind):
    _reported(w, kind, w.cora)
    assert _told(w.ada) == 1 and _told(w.cora) == 0


@KINDS
def test_it_is_on_the_others_page_and_not_on_theirs(w, kind):
    _reported(w, kind, w.cora)
    theirs, others = _words(_queue(w, w.cora)), _words(_queue(w, w.ada))
    assert "He was unkind at the door" in others and "Open (1)" in others
    assert "He was unkind at the door" not in theirs and "Open (0)" in theirs


@KINDS
def test_they_cannot_close_it_and_another_coordinator_can(w, kind):
    flag = _reported(w, kind, w.cora)
    for action in ("hide", "keep", "dismiss"):
        assert _close(w, w.cora, flag, action).status_code == 404, action
    flag.refresh_from_db()
    assert flag.status == "open" and flag.resolved_by is None
    assert _close(w, w.ada, flag).status_code == 302
    flag.refresh_from_db()
    assert flag.status == "resolved" and flag.resolved_by == w.ada


@KINDS
def test_once_it_is_closed_nothing_shows_them_there_was_one(w, kind):
    flag = _reported(w, kind, w.cora)
    _close(w, w.ada, flag)
    activity = reverse("community-activity", args=[w.community.slug])
    assert "Recently handled" in _words(_queue(w, w.ada)), "control"
    assert "Recently handled" not in _words(_queue(w, w.cora))
    assert "acted on a flag" in _words(_as(w.ada).get(activity)), "control"
    assert "acted on a flag" not in _words(_as(w.cora).get(activity))


@KINDS
def test_a_report_about_anyone_else_is_read_by_every_coordinator(w, kind):
    flag = _reported(w, kind, w.paul)
    for coordinator in (w.ada, w.cora):
        assert _told(coordinator) == 1
        assert "He was unkind at the door" in _words(_queue(w, coordinator))
    assert _close(w, w.cora, flag).status_code == 302


def test_someone_who_becomes_a_coordinator_later_still_cannot_read_it(w):
    _reported(w, "need", w.paul)
    Member.objects.filter(pk=w.paul.pk).update(role="coordinator")
    assert "Open (0)" in _words(_queue(w, w.paul))
    assert "Open (1)" in _words(_queue(w, w.cora))


def test_a_word_on_the_review_list_in_their_own_post_is_still_on_their_page(w):
    """Nobody reported anything there, and whoever wrote the post was told about the word when they posted it."""
    need = NeedFactory(community=w.community, category=w.category, requester=w.cora)
    assert flag_listed_words(need, "need", "Pick up my prescription drugs", author=w.cora) == "drugs"
    assert Flag.objects.get().about is None and _told(w.ada) == 1 and _told(w.cora) == 0
    assert "Open (1)" in _words(_queue(w, w.cora))


@pytest.mark.parametrize(
    "model, count", [(Flag, 1), (AuditLog, 2)], ids=["reports", "the log, which names who reported"]
)
def test_a_steward_who_coordinates_does_not_come_across_it_in_the_admin_either(w, model, count):
    """Both lists say they leave these out, whether or not there is one."""
    _close(w, w.ada, _reported(w, "member", w.cora))
    AuditLog.log(w.ada.user, "community.updated", "community", w.community.pk)
    User.objects.filter(pk=w.cora.user_id).update(is_staff=True, is_superuser=True)
    steward, another = User.objects.get(pk=w.cora.user_id), UserFactory(is_staff=True, is_superuser=True)
    listing, request = site.get_model_admin(model), RequestFactory().get("/")

    def rows(user):
        request.user = user
        return listing.get_queryset(request)

    of_reports = {} if model is Flag else {"action__startswith": "flag."}
    assert rows(another).filter(**of_reports).count() == count, "control"
    assert not rows(steward).filter(**of_reports).exists()
    if model is AuditLog:
        assert rows(steward).filter(action="community.updated").exists(), "and only these"
    said = "Any report about you is left out here." if model is Flag else "Any report or block about you is left out"
    for user in (steward, another):
        request.user = user
        assert said in _words(listing.changelist_view(request).render())


# ── The form says who will read it ─────────────────────────────


@KINDS
def test_about_a_coordinator_it_names_the_others(w, kind):
    page = _form_page(w, kind, w.cora)
    words = _words(page)
    assert "Cora coordinates here. They won't be told about your report" in words
    assert "Ada will read it." in words
    assert _forms(w, page) == 2


def test_it_does_not_promise_more_than_the_site_can_keep(w):
    """Someone may both coordinate and run the server, and the words are the same whoever it is about."""
    assert "Whoever runs this site's server could still look it up." in _words(_form_page(w, "need", w.cora))
    assert "server" not in _words(_form_page(w, "need", w.paul))


def test_it_counts_them_when_there_are_many(w):
    for name in ("Bea", "Dan"):
        MemberFactory(community=w.community, role="coordinator", display_name=name)
    assert "Ada, Bea and Dan will read it." in _words(_form_page(w, "need", w.cora))
    MemberFactory(community=w.community, role="coordinator", display_name="Eve")
    assert "The other 4 coordinators will read it." in _words(_form_page(w, "need", w.cora))


def test_it_does_not_name_the_person_writing_it(w):
    MemberFactory(community=w.community, role="coordinator", display_name="Bea")
    assert "Bea will read it." in _words(_form_page(w, "need", w.cora, viewer=w.ada))


def test_the_only_other_coordinator_is_told_nobody_else_will(w):
    assert "Nobody else here will read it." in _words(_form_page(w, "need", w.cora, viewer=w.ada))


def test_it_names_the_person_outside_too_when_the_community_has_named_one(w):
    assert "You can also go to" not in _words(_form_page(w, "need", w.cora))
    _name_someone(w)
    assert f"You can also go to: {OUTSIDE}" in _words(_form_page(w, "need", w.cora))


def test_someone_whose_account_is_closed_is_not_named_and_not_told(w):
    gone = MemberFactory(community=w.community, role="coordinator", display_name="Gus", user=UserFactory())
    type(gone.user).objects.filter(pk=gone.user_id).update(is_active=False)
    assert "Ada will read it." in _words(_form_page(w, "need", w.cora))


@KINDS
def test_about_anyone_else_the_form_reads_as_it_did(w, kind):
    _name_someone(w)
    page = _form_page(w, kind, w.paul)
    words = _words(page)
    assert _forms(w, page) == 2 and "Report Paul to a coordinator" in words
    assert "coordinates here" not in words and "will read it" not in words and OUTSIDE not in words


def test_the_match_page_says_it_too(w):
    need = NeedFactory(community=w.community, category=w.category, requester=w.rita)
    match = MatchFactory(need=need, offer=None, proposed_by=w.cora)
    page = _as(w.rita).get(reverse("match-detail", args=[w.community.slug, match.pk]))
    assert "Cora coordinates here." in _words(page) and "Ada will read it." in _words(page)


def test_a_report_about_a_page_says_the_coordinators_wrote_it(w):
    """Several of them write, edit and publish a page, so it is nobody's alone, and they all read the report."""
    _name_someone(w)
    page = PageFactory(community=w.community, title="Our story", created_by=w.cora)
    page.publish(by=w.ada)
    where = reverse("pages:view", kwargs={"slug": w.community.slug, "page_slug": page.slug})
    words = _words(_as(w.rita).get(where))
    assert "The coordinators here write these pages, and they are the ones who will read this." in words
    assert f"You can also go to: {OUTSIDE}" in words
    _send(w, w.rita, "page", page)
    assert _told(w.ada) == 1 and _told(w.cora) == 1
    assert "Open (1)" in _words(_queue(w, w.cora))


# ── Nobody else would read it: no form, and who to go to ───────


@KINDS
def test_about_the_only_coordinator_there_is_no_form_to_fill_in(w, kind):
    Member.objects.filter(pk=w.ada.pk).update(role="member")
    page = _form_page(w, kind, w.cora)
    words = _words(page)
    assert _forms(w, page) == 0
    assert "Cora is the only coordinator here, so nobody else on this site would read a report about them." in words
    assert "Please talk to someone you trust." in words
    assert "call 911" in words and "may not see this right away" not in words
    assert reverse("moderation:block", args=[w.community.slug]) in page.content.decode(), "they can still block"
    _name_someone(w)
    words = _words(_form_page(w, kind, w.cora))
    assert f"You can go to: {OUTSIDE}" in words and "someone you trust" not in words


@KINDS
def test_and_one_sent_from_an_old_page_is_turned_back_and_not_kept(w, kind):
    Member.objects.filter(pk=w.ada.pk).update(role="member")
    _name_someone(w)
    thing = _about(w, kind, w.cora)
    said = _said(_send(w, w.rita, kind, thing))
    assert "Cora is the only coordinator here" in said and OUTSIDE in said
    assert not Flag.objects.exists() and not Notification.objects.exists()
    assert not AuditLog.objects.filter(action__startswith="flag.").exists()


def test_with_nobody_coordinating_it_says_so(w):
    Member.objects.filter(community=w.community).update(role="member")
    page = _form_page(w, "need", w.paul)
    assert "Nobody is coordinating here right now, so nobody would read a report." in _words(page)
    assert _forms(w, page) == 0
    assert "Nobody is coordinating here right now" in _said(_send(w, w.rita, "member", w.paul))
    assert not Flag.objects.exists()


# ── What the other coordinators read about it ──────────────────


def test_their_page_says_the_person_was_not_told_and_what_can_be_done(w):
    _name_someone(w)
    _reported(w, "member", w.cora)
    words = _words(_queue(w, w.ada))
    assert "Cora coordinates here. They weren't told about this report, and this page won't show it to them." in words
    assert f"You can also go to: {OUTSIDE}" in words
    assert "You can't remove a coordinator here. An admin can change their role in Settings first." in words
    assert "Talk with them directly" not in words


def test_about_the_only_admin_it_says_nobody_else_can_change_that(w):
    _reported(w, "member", w.ada)
    words = _words(_queue(w, w.cora))
    assert "Ada is the only admin, so nobody else here can change their role." in words


def test_about_anyone_else_their_page_reads_as_it_did(w):
    _name_someone(w)
    _reported(w, "member", w.paul)
    words = _words(_queue(w, w.ada))
    assert "Yes, remove Paul" in words and "coordinates here" not in words and OUTSIDE not in words


# ── Naming somebody outside the site ───────────────────────────


def _settings(w, member, **fields):
    return _as(member).post(reverse("community-settings", args=[w.community.slug]), fields)


def _named(w):
    return (Community.objects.get(pk=w.community.pk).settings or {}).get("concerns_contact")


def test_an_admin_names_them_in_settings_and_blank_takes_it_away(w):
    w.community.settings = {"theme": "evergreen"}
    w.community.save(update_fields=["settings"])
    _settings(w, w.ada, action="set_concerns", concerns_contact=f"  {OUTSIDE}\n ")
    assert _named(w) == OUTSIDE
    assert Community.objects.get(pk=w.community.pk).settings["theme"] == "evergreen"
    assert OUTSIDE in _as(w.ada).get(reverse("community-settings", args=[w.community.slug])).content.decode()
    _settings(w, w.ada, action="set_concerns", concerns_contact=" ")
    assert "concerns_contact" not in Community.objects.get(pk=w.community.pk).settings


def test_a_coordinator_who_is_not_an_admin_cannot(w):
    """The people it may be about don't choose who hears about them."""
    _name_someone(w)
    said = _said(_settings(w, w.cora, action="set_concerns", concerns_contact="Cora"))
    assert "Only an admin can change this." in said and _named(w) == OUTSIDE
    page = _as(w.cora).get(reverse("community-settings", args=[w.community.slug])).content.decode()
    assert 'value="set_concerns"' not in page


def test_too_long_is_turned_back(w):
    said = _said(_settings(w, w.ada, action="set_concerns", concerns_contact="x" * 201))
    assert "200" in said and _named(w) is None


def test_the_change_is_on_who_did_what_without_the_words(w):
    _settings(w, w.ada, action="set_concerns", concerns_contact=OUTSIDE)
    assert OUTSIDE not in str(AuditLog.objects.get(action="community.concerns_set").details)
    activity = _words(_as(w.cora).get(reverse("community-activity", args=[w.community.slug])))
    assert "changed who neighbors can go to about a coordinator" in activity


def test_settings_tells_an_only_coordinator_why_it_matters(w):
    where = reverse("community-settings", args=[w.community.slug])
    alone = "You are the only coordinator here, so nobody else on this site could read a report about you."
    assert alone not in _words(_as(w.ada).get(where))
    Member.objects.filter(pk=w.cora.pk).update(role="member")
    assert alone in _words(_as(w.ada).get(where))


# ── Reports made before this ───────────────────────────────────


@KINDS
def test_a_report_made_before_this_is_filled_in(w, kind):
    flag = _reported(w, kind, w.cora)
    listed = Flag.objects.create(
        community=w.community, target_type="need", target_id=_about(w, "need", w.cora).pk, reason="word_list"
    )
    Flag.objects.update(about=None)
    importlib.import_module("apps.moderation.migrations.0006_fill_in_who_a_report_is_about").fill_in(django_apps, None)
    flag.refresh_from_db()
    listed.refresh_from_db()
    assert flag.about == w.cora and listed.about is None

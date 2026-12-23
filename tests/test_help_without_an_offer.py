"""Someone who taps "I can help" and has posted no offer gets a way to help, and can be reached.

The server has always taken a proposal with no offer behind it (Protocol §8.2 counts that volunteer as
a participant), but no page ever offered one. A neighbor with nothing posted read "You have no offers in
this category." and that was the end of it. A proposal made that way also had no contact choice, so it
was fixed at "in-app": the asker and the coordinators got a bare name. The button therefore asks how the
asker can reach the helper, and offers only the ways that would work.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.matches.models import Match
from apps.notifications.models import Notification

from .conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory, OfferFactory
from .test_first_match_dead_ends import _forms

pytestmark = pytest.mark.django_db

PHONE = "555-0142"


def _client(member):
    client = Client()
    client.force_login(member.user)
    return client


@pytest.fixture
def board():
    community = CommunityFactory()
    category = CategoryFactory(community=community, name="Groceries")
    asker = MemberFactory(community=community, display_name="Ada")
    helper = MemberFactory(
        community=community,
        display_name="Ben",
        user__phone=PHONE,
        user__email="ben@example.invalid",
        user__email_confirmed_at=timezone.now(),
    )
    coordinator = MemberFactory(community=community, display_name="Cara", role="coordinator")
    need = NeedFactory(community=community, category=category, requester=asker, status="open")
    return community, category, asker, helper, coordinator, need


def _ask_page(viewer, need):
    resp = _client(viewer).get(reverse("need-detail", args=[need.community.slug, need.pk]))
    assert resp.status_code == 200
    return resp.content.decode()


def _help_forms(html, need):
    """The served forms that propose help on this ask with no offer behind them."""
    forms = _forms(html, reverse("match-propose", args=[need.community.slug]))
    return [f for f in forms if "offer_id" not in f["hidden"] and f["hidden"].get("need_id") == str(need.pk)]


def _choices(html):
    """(value, label, already chosen) for each way to be reached, in page order."""
    rows = re.findall(
        r'<input type="radio" name="contact_pref" value="([^"]*)"([^>]*)>\s*<span[^>]*>([^<]*)</span>', html
    )
    return [(value, label.strip(), "checked" in rest) for value, rest, label in rows]


def _propose(helper, need, **extra):
    return _client(helper).post(
        reverse("match-propose", args=[need.community.slug]), {"need_id": str(need.pk), **extra}
    )


# --- the page ---------------------------------------------------------------------------------------


def test_a_neighbor_with_no_offer_is_given_a_way_to_help(board):
    _community, _category, _asker, helper, _coordinator, need = board

    html = _ask_page(helper, need)

    forms = _help_forms(html, need)
    assert len(forms) == 1
    assert [(b["type"], b["text"].strip()) for b in forms[0]["buttons"]] == [("submit", "Offer to help")]
    assert _choices(html) == [
        ("any", "Email or phone", True),
        ("email", "Email", False),
        ("phone", "Phone", False),
        ("in_app", "Through a coordinator", False),
    ]


@pytest.mark.parametrize(
    ("phone", "email", "expected"),
    [
        ("", True, [("email", "Email", True), ("in_app", "Through a coordinator", False)]),
        (PHONE, False, [("phone", "Phone", True), ("in_app", "Through a coordinator", False)]),
        ("", False, [("in_app", "Through a coordinator", True)]),
    ],
    ids=["no phone", "no confirmed email", "neither"],
)
def test_only_ways_that_would_work_are_offered(board, phone, email, expected):
    # Choosing "Phone" with no number on the account would put the asker right back at a bare name.
    _community, _category, _asker, helper, _coordinator, need = board
    helper.user.phone = phone
    if not email:
        helper.user.email_confirmed_at = None
    helper.user.save()

    assert _choices(_ask_page(helper, need)) == expected


def test_the_limits_are_stated_beside_the_button_because_pressing_it_is_the_yes(board):
    # The asker reads them in the accept dialog. This helper never sees that dialog, so without the
    # sentence here they would first read it after contact was exchanged.
    _community, _category, _asker, helper, _coordinator, need = board

    html = _ask_page(helper, need)
    form = html[html.index("How can Ada reach you?") : html.index("Offer to help")]

    assert "Pressing the button is your yes." in form
    for words in ("brokers introductions", "does not vet people", "background checks", "guarantee anyone's safety"):
        assert words in form


def test_someone_with_an_offer_that_fits_is_shown_that_offer_instead(board):
    community, category, _asker, helper, _coordinator, need = board
    offer = OfferFactory(community=community, category=category, offerer=helper)

    html = _ask_page(helper, need)

    forms = _forms(html, reverse("match-propose", args=[community.slug]))
    assert [f["hidden"].get("offer_id") for f in forms] == [str(offer.pk)]


def test_there_is_no_button_where_help_would_be_refused(board):
    from apps.tags.models import Tag

    community, category, asker, helper, _coordinator, need = board

    assert _help_forms(_ask_page(asker, need), need) == []  # your own ask

    need.status = "matched"
    need.save(update_fields=["status"])
    assert _help_forms(_ask_page(helper, need), need) == []  # already matched

    need.status = "open"
    need.save(update_fields=["status"])
    category.required_tag = Tag.objects.create(community=community, slug="safe-env", label="Safe Environment")
    category.save()
    assert _help_forms(_ask_page(helper, need), need) == []  # a tag they do not hold


# --- what happens next --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "sees_email", "sees_phone"),
    [("any", True, True), ("email", True, False), ("phone", False, True), ("in_app", False, False)],
)
def test_the_asker_gets_exactly_what_the_helper_chose_and_only_after_both_yeses(board, choice, sees_email, sees_phone):
    community, _category, asker, helper, coordinator, need = board
    form = _help_forms(_ask_page(helper, need), need)[0]

    resp = _client(helper).post(form["action"], {**form["hidden"], "contact_pref": choice})

    match = Match.objects.get(need=need)
    detail = reverse("match-detail", args=[community.slug, match.pk])
    assert resp.status_code == 302 and resp["Location"] == detail
    assert (match.offer, match.proposed_by, match.status) == (None, helper, "proposed")
    assert Notification.objects.filter(recipient=asker.user, type="match_proposed").count() == 1

    # Before the asker says yes, nobody sees the helper's details.
    for viewer in (asker, coordinator):
        early = _client(viewer).get(detail).content.decode()
        assert helper.user.email not in early and PHONE not in early

    _client(asker).post(reverse("match-update", args=[community.slug, match.pk]), {"status": "accepted"})

    for viewer in (asker, coordinator):
        html = _client(viewer).get(detail).content.decode()
        assert (helper.user.email in html, PHONE in html) == (sees_email, sees_phone), viewer.display_name


def test_a_proposal_that_says_nothing_about_contact_still_shares_only_a_name(board):
    # A page opened before this change, and every proposal that comes from another community.
    _community, _category, asker, helper, _coordinator, need = board

    _propose(helper, need)

    match = Match.objects.get(need=need)
    match.status = "accepted"
    assert match.get_contact_info_for(asker) == {"display_name": "Ben", "preference": "in_app"}


def test_a_made_up_choice_is_refused_and_leaves_nothing_behind(board):
    _community, _category, _asker, helper, _coordinator, need = board

    resp = _propose(helper, need, contact_pref="carrier-pigeon")

    assert resp.status_code == 400
    assert not Match.objects.filter(need=need).exists()


def test_an_offer_keeps_its_own_choice_whatever_the_request_says(board):
    community, category, asker, helper, _coordinator, need = board
    offer = OfferFactory(community=community, category=category, offerer=helper, contact_pref="in_app")

    _propose(helper, need, offer_id=str(offer.pk), contact_pref="any")

    match = Match.objects.get(need=need)
    match.status = "accepted"
    assert match.helper_contact_pref is None
    info = match.get_contact_info_for(asker)
    assert "email" not in info and "phone" not in info


def test_the_helper_is_told_what_happens_next(board):
    _community, _category, _asker, helper, _coordinator, need = board

    resp = _client(helper).post(
        reverse("match-propose", args=[need.community.slug]),
        {"need_id": str(need.pk), "contact_pref": "any"},
        follow=True,
    )

    html = resp.content.decode()
    # Not "contact opens": a helper this community has not vouched for is handed a name, not a number.
    assert "Ada gets a notice, and you&#x27;ll get one when they answer." in html
    assert "Both parties" not in html


def test_a_coordinator_who_pairs_two_people_is_still_told_both_hear_about_it(board):
    community, category, _asker, helper, coordinator, need = board
    offer = OfferFactory(community=community, category=category, offerer=helper)

    resp = _client(coordinator).post(
        reverse("match-propose", args=[community.slug]),
        {"need_id": str(need.pk), "offer_id": str(offer.pk)},
        follow=True,
    )

    assert "Both parties will be notified." in resp.content.decode()
    assert Notification.objects.filter(type="match_proposed").count() == 2


def test_once_they_have_offered_the_page_says_so_and_does_not_ask_again(board):
    community, _category, _asker, helper, _coordinator, need = board
    _propose(helper, need, contact_pref="any")
    match = Match.objects.get(need=need)

    html = _ask_page(helper, need)

    assert _help_forms(html, need) == []
    assert "You offered to help with this one." in html
    assert reverse("match-detail", args=[community.slug, match.pk]) in html

    match.status = "cancelled"
    match.save(update_fields=["status"])
    assert len(_help_forms(_ask_page(helper, need), need)) == 1  # it ended: they may offer again


def test_an_older_version_of_the_app_can_still_write_a_match():
    # A release that has to be rolled back keeps the new column and runs the old code, which does not
    # know it. A column that must be filled in would then refuse every new match.
    assert Match._meta.get_field("helper_contact_pref").null is True

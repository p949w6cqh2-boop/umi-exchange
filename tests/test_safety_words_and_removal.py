"""2026-12-23, his keys 465, 466 and 468: what the board says about danger, contact and removal."""

import re

import pytest
from django.test import Client
from django.urls import reverse

from apps.moderation.models import Flag
from apps.moderation.services import remove_member
from apps.notifications.models import Notification
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
)

pytestmark = pytest.mark.django_db


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _text(response):
    return re.sub(r"\s+", " ", response.content.decode())


@pytest.fixture
def world():
    community = CommunityFactory()
    return {
        "community": community,
        "coordinator": MemberFactory(community=community, role="coordinator", display_name="Anne"),
        "asker": MemberFactory(community=community, display_name="Paul"),
        "helper": MemberFactory(community=community, display_name="Ruth"),
        "category": CategoryFactory(community=community),
    }


def _match(world, status, with_offer=True):
    accepted = "matched" if status == "accepted" else None
    common = {"community": world["community"], "category": world["category"]}
    need = NeedFactory(requester=world["asker"], status=accepted or "open", title="Ride to clinic", **common)
    offer = OfferFactory(offerer=world["helper"], status=accepted or "active", **common) if with_offer else None
    return MatchFactory(need=need, offer=offer, proposed_by=world["helper"], status=status)


# ── 465: danger comes before the form ──────────────────────────


def test_both_report_forms_say_call_911_before_the_send_button(world):
    match = _match(world, "accepted")
    slug = world["community"].slug
    for url in (
        reverse("need-detail", args=[slug, match.need.pk]),
        reverse("match-detail", args=[slug, match.pk]),
    ):
        body = _text(_as(world["helper"]).get(url))
        assert "call 911" in body, url
        assert body.index("call 911") < body.index("Send to a coordinator"), url


# ── 466: who can see contact, and when ─────────────────────────


def test_the_ask_page_says_coordinators_can_already_see_contact(world):
    need = NeedFactory(
        community=world["community"], category=world["category"], requester=world["asker"], contact_pref="phone"
    )
    # A phone to share. The page goes by what would reach a neighbor, not by the choice alone.
    type(world["asker"].user).objects.filter(pk=world["asker"].user.pk).update(phone="555-0100")
    where = reverse("need-detail", args=[world["community"].slug, need.pk])
    body = _text(_as(world["asker"]).get(where))
    assert "Nothing about you is shared" not in body
    assert "Coordinators here can already see them" in body
    # An ask that shares no phone or email has nothing for anyone to see, before a match or after.
    type(need).objects.filter(pk=need.pk).update(contact_pref="in_app")
    body = _text(_as(world["asker"]).get(where))
    assert "Coordinators here can already see them" not in body and "This ask shares no phone or email." in body


@pytest.mark.parametrize("name", ["terms", "privacy"])
def test_the_public_pages_say_it_too(name):
    body = _text(Client().get(f"/{name}/"))
    assert "from the time you post" in body


# ── 468: a removal says what it is, and nobody is left waiting ─


@pytest.mark.parametrize("status", ["proposed", "accepted"])
@pytest.mark.parametrize("with_offer", [True, False])
def test_the_asker_is_told_when_their_helper_is_removed(world, status, with_offer):
    match = _match(world, status, with_offer)
    remove_member(world["helper"], by=world["coordinator"])
    match.need.refresh_from_db()
    assert match.need.status == "open"
    note = Notification.objects.get(recipient=world["asker"].user, type="match_cancelled")
    assert "Ride to clinic" in note.title
    assert "Your ask is still on the board" in note.body
    assert "remove" not in (note.title + note.body).lower() and "Ruth" not in note.title + note.body
    assert not Notification.objects.filter(recipient=world["helper"].user, type="match_cancelled").exists()


def test_the_helper_is_told_when_the_asker_is_removed(world):
    _match(world, "accepted")
    remove_member(world["asker"], by=world["coordinator"])
    note = Notification.objects.get(recipient=world["helper"].user, type="match_cancelled")
    assert "still on the board" not in note.body
    assert "Thank you for being ready to help" in note.body


def test_a_hidden_ask_is_not_called_still_on_the_board(world):
    match = _match(world, "accepted")
    match.need.moderation_hidden = True
    match.need.save()
    remove_member(world["helper"], by=world["coordinator"])
    note = Notification.objects.get(recipient=world["asker"].user, type="match_cancelled")
    assert "still on the board" not in note.body


def _queue(world, target_type, target):
    Flag.objects.create(
        community=world["community"],
        reporter=world["helper"],
        target_type=target_type,
        target_id=target.pk,
        reason="unsafe",
    )
    return _text(_as(world["coordinator"]).get(reverse("moderation:queue", args=[world["community"].slug])))


def test_a_report_about_a_person_says_remove_and_what_happens(world):
    body = _queue(world, "member", world["asker"])
    assert "Hide it" not in body and "Take it off the board" not in body
    assert "Remove Paul" in body and "Yes, remove Paul" in body
    assert "matches stay cancelled" in body


def test_a_report_about_a_post_still_says_hide_it(world):
    need = NeedFactory(community=world["community"], category=world["category"], requester=world["asker"])
    body = _queue(world, "need", need)
    assert "Hide it" in body and "Yes, remove" not in body


def test_a_report_about_a_coordinator_offers_no_button_that_is_refused(world):
    peer = MemberFactory(community=world["community"], role="coordinator", display_name="Dan")
    body = _queue(world, "member", peer)
    assert 'value="hide"' not in body
    assert "You can't remove a coordinator here" in body.replace("&#x27;", "'")

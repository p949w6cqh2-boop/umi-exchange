"""Key 641 (2026-12-25): two neighbors who both said yes can tell whose turn it is to reach out.

"Through a coordinator" was offered to the only coordinator in a community, who would have been carrying messages
to themselves. And someone who had shared nothing read that their details were "shared between the two of you", so
they waited for a call the other person had no way to make."""

import re
from html import unescape
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.communities.models import Vouch
from apps.moderation.models import Block
from apps.needs.models import Need
from apps.offers.models import Offer
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

User = get_user_model()
pytestmark = pytest.mark.django_db

PHONES = {"Cora": "555-0100", "Ada": "555-0101", "Ben": "555-0102"}
PICK_ONE = "Pick one, so your helper knows how to reach you."


@pytest.fixture
def world():
    """Cora is the only coordinator. Everyone has a phone and a confirmed email, and Ben is vouched for."""
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    people = {}
    for name, role in (("Cora", "admin"), ("Ada", "member"), ("Ben", "member")):
        member = MemberFactory(community=community, display_name=name, role=role)
        _account(member, phone=PHONES[name], email=f"{name.lower()}@example.org", email_confirmed_at=timezone.now())
        people[name.lower()] = member
    Vouch.objects.create(community=community, user=people["ben"].user, vouched_by=people["cora"].user)
    return SimpleNamespace(community=community, category=category, **people)


def _account(member, **fields):
    User.objects.filter(pk=member.user_id).update(**fields)
    member.user.refresh_from_db()


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


# ── which ways a form offers ──────────────────────────────────────────────


def _ways(html):
    """(way, ticked) for each choice of how to be reached."""
    found = re.findall(r'<input type="radio" name="contact_pref" value="(\w+)"([^>]*)>', html)
    return [(way, "checked" in rest) for way, rest in found]


def _ask_form(member):
    return _as(member).get(reverse("need-create", args=[member.community.slug])).content.decode()


def _offer_form(member):
    return _as(member).get(reverse("offer-create", args=[member.community.slug])).content.decode()


def _help_form(w, member):
    need = NeedFactory(community=w.community, category=w.category, requester=w.ada)
    return _as(member).get(need.get_absolute_url()).content.decode()


def test_the_only_coordinator_picks_a_way_that_works_and_nothing_is_picked_for_them(world):
    """Coordinators see what an ask shares from the moment it is posted, so sharing it is never the starting point."""
    assert _ways(_ask_form(world.cora)) == [("email", False), ("phone", False), ("any", False)]


def test_an_offer_and_an_offer_to_help_leave_it_out_too(world):
    assert _ways(_offer_form(world.cora)) == [("email", False), ("phone", False), ("any", True)]
    assert _ways(_help_form(world, world.cora)) == [("any", True), ("email", False), ("phone", False)]


ALL = [("any", False), ("email", False), ("phone", False), ("in_app", True)]


def test_anyone_with_a_coordinator_to_ask_still_has_it(world):
    assert sorted(_ways(_ask_form(world.ada))) == sorted(ALL)
    MemberFactory(community=world.community, role="coordinator")
    assert sorted(_ways(_ask_form(world.cora))) == sorted(ALL)


@pytest.mark.parametrize("gone", ["left", "account off"])
def test_a_coordinator_who_is_gone_carries_nothing(world, gone):
    other = MemberFactory(community=world.community, role="coordinator", is_active=gone != "left")
    if gone == "account off":
        _account(other, is_active=False)
    assert "in_app" not in dict(_ways(_ask_form(world.cora)))


def test_with_no_coordinator_at_all_nobody_is_offered_one(world):
    """The only one's account can be turned off. Then the choice leads nowhere for everybody."""
    _account(world.cora, is_active=False)
    assert _ways(_ask_form(world.ada)) == [("email", False), ("phone", False), ("any", False)]


def test_with_nothing_else_to_share_it_stays(world):
    _account(world.cora, phone="", email_confirmed_at=None)
    assert _ways(_ask_form(world.cora)) == [("in_app", True)]


def _post_an_ask(w, **fields):
    form = {"category": w.category.pk, "title": "A ride on Friday", "urgency": "medium", "description": "", **fields}
    url = reverse("need-create", args=[w.community.slug])
    return _as(w.cora).post(url, form, follow=True).content.decode()


def test_an_ask_with_no_way_picked_comes_back_and_says_so(world):
    page = _post_an_ask(world)
    assert PICK_ONE in _words(page) and "A ride on Friday" in page
    assert not Need.objects.exists()
    assert _ways(page) == [("email", False), ("phone", False), ("any", False)]
    assert PICK_ONE not in _words(_ask_form(world.cora)), "not before they have tried"


def test_with_one_picked_it_goes_up(world):
    _post_an_ask(world, contact_pref="phone")
    assert Need.objects.get().contact_pref == "phone"


# ── what the two of them read once both have said yes ─────────────────────


def _connected(w, asker_shares, helper_shares, helper=None, status="accepted"):
    helper = helper or w.ben
    need = NeedFactory(community=w.community, category=w.category, requester=w.ada, contact_pref=asker_shares)
    offer = OfferFactory(community=w.community, category=w.category, offerer=helper, contact_pref=helper_shares)
    match = MatchFactory(need=need, offer=offer, proposed_by=helper, status="proposed")
    if status == "accepted":
        match.transition_to("accepted")
    return match


def _reads(member, match):
    page = _as(member).get(reverse("match-detail", args=[match.need.community.slug, match.pk])).content.decode()
    return _words(page.split("<main", 1)[1].split("</main>", 1)[0])


SHARED = "Contact details are open below, shared between the two of you"
ONLY_YOUR_NAME = "sees only your name, so they can't call or write to you here."
NEITHER = "Neither of you can see how to reach the other yet"
YOU_SHARED = "You shared yours, so"


def test_an_asker_who_shared_nothing_reads_that_they_can_reach_out_first(world):
    ada = _reads(world.ada, _connected(world, "in_app", "any"))
    assert f"Ben {ONLY_YOUR_NAME} That's okay. Their details are below, so you can reach out first." in ada
    assert PHONES["Ben"] in ada
    assert SHARED not in ada


def test_a_helper_who_shared_nothing_reads_that_someone_may_be_waiting(world):
    ben = _reads(world.ben, _connected(world, "any", "in_app"))
    waiting = "Their details are below, and they may be waiting to hear from you."
    assert f"Ada {ONLY_YOUR_NAME} That's okay. {waiting}" in ben
    assert PHONES["Ada"] in ben
    assert SHARED not in ben


def test_the_other_person_is_never_told_that_someone_could_have_shared(world):
    match = _connected(world, "in_app", "any")
    ben = _reads(world.ben, match)
    assert "There's no phone or email for Ada here. A coordinator can pass a message along." in ben
    assert f"{YOU_SHARED} Ada may reach out to you." in ben
    assert ONLY_YOUR_NAME not in ben and NEITHER not in ben


def test_when_both_shared_it_says_who_can_see(world):
    match = _connected(world, "any", "any")
    for member in (world.ada, world.ben):
        assert f"{SHARED} and your coordinators. Reach out" in _reads(member, match)
    alone = _connected(world, "any", "any", helper=world.cora)
    assert f"{SHARED}. Reach out" in _reads(world.ada, alone), "no coordinator but the one helping"


def test_when_neither_shared_nobody_is_told_to_wait_for_a_call(world):
    match = _connected(world, "in_app", "in_app")
    for member in (world.ada, world.ben):
        words = _reads(member, match)
        assert f"{NEITHER}. A coordinator can pass a message along. If you hear nothing in a few days" in words
        assert YOU_SHARED not in words
    alone = _connected(world, "in_app", "in_app", helper=world.cora)
    assert f"{NEITHER}, and nobody else here can pass a message along." in _reads(world.ada, alone)


def test_once_it_is_done_nobody_is_told_about_not_yet(world):
    match = _connected(world, "in_app", "in_app")
    match.transition_to("fulfilled")
    done = _reads(world.ada, match)
    assert NEITHER not in done and "There's no phone or email for Ben here." in done


def test_details_that_wait_for_a_vouch_are_said_to_wait(world):
    Vouch.objects.all().delete()
    ada = _reads(world.ada, _connected(world, "any", "any"))
    assert "Ben sees only your name for now, so they can't call or write to you here." in ada


def test_where_a_coordinator_arranges_it_the_asker_reads_that(world):
    type(world.category).objects.filter(pk=world.category.pk).update(coordinators_only_contact=True)
    ada = _reads(world.ada, _connected(world, "any", "any"))
    assert "Ben sees only your name. A coordinator arranges this with you both, and Ben's details are below." in ada


@pytest.mark.parametrize("ada_shares", ["in_app", "any"])
def test_someone_who_was_blocked_reads_what_they_would_if_nothing_was_shared(world, ada_shares):
    match = _connected(world, ada_shares, "in_app")
    as_usual = _reads(world.ada, match)
    Offer.objects.filter(pk=match.offer_id).update(contact_pref="any")
    assert _reads(world.ada, match) != as_usual, "control: Ben's phone shows"
    Block.objects.create(community=world.community, blocker=world.ben, blocked=world.ada)
    assert _reads(world.ada, match) == as_usual


# ── before the yes ────────────────────────────────────────────────────────


def test_the_accept_box_says_what_sharing_nothing_means(world):
    before = "You haven't shared a phone or email, so {} will see only your name"
    words = _reads(world.ada, _connected(world, "in_app", "any", status="proposed"))
    assert f"{before.format('Ben')}. A coordinator can put the two of you in touch." in words
    alone = _reads(world.ada, _connected(world, "in_app", "any", helper=world.cora, status="proposed"))
    assert f"{before.format('Cora')}, and won't be able to call or write to you here." in alone

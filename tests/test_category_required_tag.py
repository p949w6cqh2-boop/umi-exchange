"""A category can require a verified tag (the founder's key 402, 2026-12-15).

A parish board keeps categories that put a helper near children (Childcare, Tutoring). His answer
was "need tag": keep them, and let only a member whose tag a coordinator verified be the helper.
Anyone can still ask. Design: docs/superpowers/specs/2026-12-15-category-required-tag-design.md
"""

from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.urls import reverse

from apps.matches.models import Match
from apps.needs.models import Need
from apps.offers.models import Offer
from apps.tags.models import MemberTag, Tag
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

REFUSAL = "Helping with Childcare needs a verified Safe Environment tag. A coordinator can verify it."


def _tag(member, tag, status="verified"):
    return MemberTag.objects.create(member=member, tag=tag, status=status)


@pytest.fixture
def w():
    c = CommunityFactory()
    tag = Tag.objects.create(
        community=c, slug="safe-environment", label="Safe Environment", tier="coordinator_verified"
    )
    gated = CategoryFactory(community=c, name="Childcare", required_tag=tag)
    open_cat = CategoryFactory(community=c, name="Home Repair")
    return SimpleNamespace(
        c=c,
        tag=tag,
        gated=gated,
        open_cat=open_cat,
        asker=MemberFactory(community=c),
        helper=MemberFactory(community=c),
        coord=MemberFactory(community=c, role="coordinator"),
    )


# ── Task 1: the field and the check ──────────────────────────────────


def test_helper_allowed_without_a_required_tag(w):
    assert w.open_cat.helper_allowed(w.helper) is True


@pytest.mark.parametrize("status", ["self_claimed", "pending", "rejected", "revoked", "removed"])
def test_helper_allowed_needs_a_verified_tag(w, status):
    _tag(w.helper, w.tag, status)
    assert w.gated.helper_allowed(w.helper) is False


def test_a_verified_tag_allows_the_helper(w):
    _tag(w.helper, w.tag, "verified")
    assert w.gated.helper_allowed(w.helper) is True


def test_another_members_verified_tag_does_not_count(w):
    _tag(w.asker, w.tag, "verified")
    assert w.gated.helper_allowed(w.helper) is False


def test_a_coordinator_without_the_tag_is_not_allowed(w):
    assert w.gated.helper_allowed(w.coord) is False


def test_helper_refusal_names_the_category_and_the_tag(w):
    assert w.gated.helper_refusal() == REFUSAL


def test_a_tag_from_another_community_is_refused(w):
    other = CommunityFactory()
    foreign = Tag.objects.create(community=other, slug="safe-environment", label="Safe Environment")
    w.open_cat.required_tag = foreign
    with pytest.raises(ValidationError) as exc:
        w.open_cat.full_clean()
    assert "required_tag" in exc.value.message_dict


def test_a_required_tag_cannot_be_deleted(w):
    with pytest.raises(ProtectedError):
        w.tag.delete()


# ── Task 2: the offer form ───────────────────────────────────────────


def _offer(client, w, member, category):
    client.force_login(member.user)
    return client.post(
        reverse("offer-create", args=[w.c.slug]),
        {"category": str(category.id), "title": "Can help", "description": "", "contact_pref": "in_app"},
    )


def test_an_untagged_member_cannot_offer_in_a_gated_category(client, w):
    resp = _offer(client, w, w.helper, w.gated)
    assert resp.status_code == 200
    assert REFUSAL in resp.content.decode()
    assert not Offer.objects.filter(offerer=w.helper).exists()


def test_a_pending_tag_cannot_offer_in_a_gated_category(client, w):
    _tag(w.helper, w.tag, "pending")
    _offer(client, w, w.helper, w.gated)
    assert not Offer.objects.filter(offerer=w.helper).exists()


def test_a_verified_member_can_offer_in_a_gated_category(client, w):
    _tag(w.helper, w.tag, "verified")
    resp = _offer(client, w, w.helper, w.gated)
    assert resp.status_code == 302
    assert Offer.objects.filter(offerer=w.helper, category=w.gated).count() == 1


def test_offering_in_an_ungated_category_is_unchanged(client, w):
    resp = _offer(client, w, w.helper, w.open_cat)
    assert resp.status_code == 302
    assert Offer.objects.filter(offerer=w.helper, category=w.open_cat).count() == 1


# ── Task 3: propose and accept ───────────────────────────────────────


def _propose(client, by, w, need, offer=None):
    client.force_login(by.user)
    data = {"need_id": str(need.id)}
    if offer is not None:
        data["offer_id"] = str(offer.id)
    return client.post(reverse("match-propose", args=[w.c.slug]), data)


def _gated_need(w):
    return NeedFactory(community=w.c, requester=w.asker, category=w.gated)


def test_an_untagged_volunteer_cannot_propose(client, w):
    need = _gated_need(w)
    resp = _propose(client, w.helper, w, need)
    assert resp.status_code == 403
    assert REFUSAL in resp.content.decode()
    assert not Match.objects.filter(need=need).exists()


def test_a_verified_volunteer_can_propose(client, w):
    _tag(w.helper, w.tag, "verified")
    need = _gated_need(w)
    resp = _propose(client, w.helper, w, need)
    assert resp.status_code == 302
    assert Match.objects.filter(need=need, proposed_by=w.helper).count() == 1


def test_a_coordinator_cannot_broker_an_untagged_helper(client, w):
    need = _gated_need(w)
    offer = OfferFactory(community=w.c, offerer=w.helper, category=w.gated)
    resp = _propose(client, w.coord, w, need, offer)
    assert resp.status_code == 403
    assert not Match.objects.filter(need=need).exists()


def test_a_coordinator_can_broker_a_verified_helper(client, w):
    _tag(w.helper, w.tag, "verified")
    need = _gated_need(w)
    offer = OfferFactory(community=w.c, offerer=w.helper, category=w.gated)
    resp = _propose(client, w.coord, w, need, offer)
    assert resp.status_code == 302
    assert Match.objects.filter(need=need, offer=offer).count() == 1


def test_an_offer_from_another_category_cannot_help_a_gated_need(client, w):
    need = _gated_need(w)
    offer = OfferFactory(community=w.c, offerer=w.helper, category=w.open_cat)
    resp = _propose(client, w.helper, w, need, offer)
    assert resp.status_code == 403
    assert not Match.objects.filter(need=need).exists()


def test_accept_refuses_after_the_tag_is_revoked(client, w):
    held = _tag(w.helper, w.tag, "verified")
    need = _gated_need(w)
    _propose(client, w.helper, w, need)
    match = Match.objects.get(need=need)
    MemberTag.objects.filter(pk=held.pk).update(status="revoked")

    client.force_login(w.asker.user)
    resp = client.post(reverse("match-update", args=[w.c.slug, match.pk]), {"status": "accepted"})

    assert resp.status_code == 403
    assert REFUSAL in resp.content.decode()
    match.refresh_from_db()
    need.refresh_from_db()
    assert match.status == "proposed"
    assert need.status == "open"


def test_accept_still_works_for_a_verified_helper(client, w):
    _tag(w.helper, w.tag, "verified")
    need = _gated_need(w)
    _propose(client, w.helper, w, need)
    match = Match.objects.get(need=need)

    client.force_login(w.asker.user)
    client.post(reverse("match-update", args=[w.c.slug, match.pk]), {"status": "accepted"})

    match.refresh_from_db()
    assert match.status == "accepted"


def test_asking_in_a_gated_category_is_open_to_anyone(client, w):
    client.force_login(w.asker.user)
    resp = client.post(
        reverse("need-create", args=[w.c.slug]),
        {
            "category": str(w.gated.id),
            "title": "Someone to watch the kids Saturday",
            "description": "",
            "urgency": "medium",
            "contact_pref": "in_app",
        },
    )
    assert resp.status_code == 302
    assert Need.objects.filter(requester=w.asker, category=w.gated).count() == 1


# ── Task 4: the need page says why ───────────────────────────────────


def _need_page(client, w, viewer, need):
    client.force_login(viewer.user)
    return client.get(reverse("need-detail", args=[w.c.slug, need.pk])).content.decode()


def test_the_need_page_tells_an_untagged_helper_why(client, w):
    need = _gated_need(w)
    OfferFactory(community=w.c, offerer=w.helper, category=w.gated)
    page = _need_page(client, w, w.helper, need)
    assert REFUSAL in page
    assert "Propose Match" not in page


def test_the_need_page_is_unchanged_for_a_verified_helper(client, w):
    _tag(w.helper, w.tag, "verified")
    need = _gated_need(w)
    OfferFactory(community=w.c, offerer=w.helper, category=w.gated)
    page = _need_page(client, w, w.helper, need)
    assert REFUSAL not in page
    assert "Propose Match" in page


def test_the_poster_sees_no_refusal(client, w):
    need = _gated_need(w)
    assert REFUSAL not in _need_page(client, w, w.asker, need)


def test_an_ungated_need_page_is_unchanged(client, w):
    need = NeedFactory(community=w.c, requester=w.asker, category=w.open_cat)
    OfferFactory(community=w.c, offerer=w.helper, category=w.open_cat)
    page = _need_page(client, w, w.helper, need)
    assert "Propose Match" in page
    assert "needs a verified" not in page


def test_the_poster_is_shown_only_tagged_neighbours_offers(client, w):
    need = _gated_need(w)
    tagged = MemberFactory(community=w.c, display_name="Tagged Neighbour")
    _tag(tagged, w.tag, "verified")
    OfferFactory(community=w.c, offerer=tagged, category=w.gated, title="Verified sitter")
    OfferFactory(community=w.c, offerer=w.helper, category=w.gated, title="Untagged sitter")
    page = _need_page(client, w, w.asker, need)
    assert "Verified sitter" in page
    assert "Untagged sitter" not in page

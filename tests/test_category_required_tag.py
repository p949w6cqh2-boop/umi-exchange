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

from apps.offers.models import Offer
from apps.tags.models import MemberTag, Tag
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory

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

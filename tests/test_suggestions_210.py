"""#210: suggestions reach related categories, and the offer side lists the most urgent asks first.

Before this, an ask listed active offers in its own category only, and an offer listed open asks in
its own category only, newest first. A Meals ask never saw a Groceries offer, and a critical ask could
sit below a low one. The founder's keys "86a" (related categories) and "86c" (the ask's urgency),
2026-11-29.

Categories are per-community rows with free names and no grouping, so the groups are by name, in
code (apps/communities/related.py). A category in no group keeps the old behaviour exactly.
"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.communities.models import Category
from apps.communities.related import related_category_ids
from apps.moderation.models import Block
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def parish():
    # Every new community gets DEFAULT_CATEGORIES (Food, Home Repair, Yard Work, ...): build on them,
    # and add the demo parish's names that the defaults lack.
    community = CommunityFactory()
    for name in ("Meals", "Groceries", "Transport"):
        CategoryFactory(community=community, name=name)
    cats = {c.name: c for c in Category.objects.filter(community=community)}
    ada = MemberFactory(community=community, display_name="Ada")
    ben = MemberFactory(community=community, display_name="Ben")
    return community, cats, ada, ben


def _client(member):
    from django.test import Client

    c = Client()
    c.force_login(member.user)
    return c


def _need_ctx(member, need):
    resp = _client(member).get(reverse("need-detail", args=[need.community.slug, need.pk]))
    assert resp.status_code == 200
    return resp


def _offer_ctx(member, offer):
    resp = _client(member).get(reverse("offer-detail", args=[offer.community.slug, offer.pk]))
    assert resp.status_code == 200
    return resp


# --------------------------------------------------------------------- the groups
def _names(ids):
    return sorted(Category.objects.filter(pk__in=ids).values_list("name", flat=True))


def test_related_ids_are_the_other_members_of_the_group(parish):
    community, cats, ada, ben = parish
    assert _names(related_category_ids(cats["Meals"])) == ["Food", "Groceries"]
    assert _names(related_category_ids(cats["Home Repair"])) == ["Yard Work"]
    assert _names(related_category_ids(cats["Tutoring"])) == ["Tech Help"]


def test_a_category_in_no_group_has_no_relations(parish):
    community, cats, ada, ben = parish
    for name in ("Transport", "Transportation", "Childcare", "Translation", "Companionship", "Other"):
        assert related_category_ids(cats[name]) == [], name


def test_names_match_without_case_or_edge_spaces():
    community = CommunityFactory()
    meals = CategoryFactory(community=community, name="  meals ")
    CategoryFactory(community=community, name="GROCERIES")
    assert _names(related_category_ids(meals)) == ["Food", "GROCERIES"]


def test_relations_never_cross_communities(parish):
    community, cats, ada, ben = parish
    CategoryFactory(community=CommunityFactory(), name="Groceries")
    ids = related_category_ids(cats["Meals"])
    assert _names(ids) == ["Food", "Groceries"]
    assert set(Category.objects.filter(pk__in=ids).values_list("community_id", flat=True)) == {community.id}


# --------------------------------------------------------- 86a, the ask's page
def test_own_ask_lists_a_related_offer(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Meals"], requester=ada)
    OfferFactory(community=community, category=cats["Groceries"], offerer=ben, title="I shop on Fridays")
    OfferFactory(community=community, category=cats["Transport"], offerer=ben, title="I can drive")

    titles = [o.title for o in _need_ctx(ada, need).context["suggested_offers"]]

    assert titles == ["I shop on Fridays"]


def test_same_category_offers_come_before_related_ones(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Meals"], requester=ada)
    same = OfferFactory(community=community, category=cats["Meals"], offerer=ben, title="Soup on Sundays")
    related = OfferFactory(community=community, category=cats["Groceries"], offerer=ben, title="I shop on Fridays")
    # The related offer is newer, so newest-first alone would put it on top.
    type(same).objects.filter(pk=same.pk).update(created_at=timezone.now() - timedelta(days=3))
    assert related.created_at > timezone.now() - timedelta(days=1)

    titles = [o.title for o in _need_ctx(ada, need).context["suggested_offers"]]

    assert titles == ["Soup on Sundays", "I shop on Fridays"]


def test_an_ungrouped_category_keeps_same_category_only(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Transport"], requester=ada)
    OfferFactory(community=community, category=cats["Transport"], offerer=ben, title="I can drive")
    OfferFactory(community=community, category=cats["Meals"], offerer=ben, title="Soup on Sundays")

    resp = _need_ctx(ada, need)

    assert [o.title for o in resp.context["suggested_offers"]] == ["I can drive"]
    assert "a related one" not in resp.content.decode()


def test_a_related_offer_keeps_the_hidden_and_block_filters(parish):
    community, cats, ada, ben = parish
    cara = MemberFactory(community=community, display_name="Cara")
    need = NeedFactory(community=community, category=cats["Meals"], requester=ada)
    OfferFactory(
        community=community, category=cats["Groceries"], offerer=ben, title="Hidden shop", moderation_hidden=True
    )
    OfferFactory(community=community, category=cats["Groceries"], offerer=cara, title="Cara shops")
    Block.objects.create(community=community, blocker=ada, blocked=cara, reason="")

    assert list(_need_ctx(ada, need).context["suggested_offers"]) == []


def test_someone_elses_ask_lists_my_related_offer(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Meals"], requester=ben)
    OfferFactory(community=community, category=cats["Groceries"], offerer=ada, title="I shop on Fridays")
    OfferFactory(community=community, category=cats["Groceries"], offerer=ben, title="Ben shops too")

    titles = [o.title for o in _need_ctx(ada, need).context["suggested_offers"]]

    assert titles == ["I shop on Fridays"]


def test_a_related_offer_says_its_category(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Meals"], requester=ada)
    OfferFactory(community=community, category=cats["Groceries"], offerer=ben, title="I shop on Fridays")

    body = _need_ctx(ada, need).content.decode()

    assert "Ben &middot; Groceries" in body


def test_the_empty_line_names_related_categories_when_there_are_some(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Meals"], requester=ada)

    body = _need_ctx(ada, need).content.decode()

    assert "No offers in this category or a related one yet." in body


def test_still_five_at_most(parish):
    community, cats, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Meals"], requester=ada)
    for i in range(4):
        OfferFactory(community=community, category=cats["Meals"], offerer=ben, title=f"Meal {i}")
        OfferFactory(community=community, category=cats["Groceries"], offerer=ben, title=f"Shop {i}")

    assert len(_need_ctx(ada, need).context["suggested_offers"]) == 5


# ------------------------------------------------------ 86a + 86c, the offer's page
def test_an_offer_lists_a_related_ask(parish):
    community, cats, ada, ben = parish
    offer = OfferFactory(community=community, category=cats["Groceries"], offerer=ada)
    NeedFactory(community=community, category=cats["Meals"], requester=ben, title="Supper this week")
    NeedFactory(community=community, category=cats["Transport"], requester=ben, title="A ride")

    titles = [n.title for n in _offer_ctx(ada, offer).context["matching_needs"]]

    assert titles == ["Supper this week"]


def test_the_most_urgent_ask_comes_first(parish):
    community, cats, ada, ben = parish
    offer = OfferFactory(community=community, category=cats["Meals"], offerer=ada)
    for urgency in ("low", "critical", "medium", "high"):
        NeedFactory(community=community, category=cats["Meals"], requester=ben, title=urgency, urgency=urgency)

    titles = [n.title for n in _offer_ctx(ada, offer).context["matching_needs"]]

    assert titles == ["critical", "high", "medium", "low"]


def test_urgency_outranks_category_closeness(parish):
    community, cats, ada, ben = parish
    offer = OfferFactory(community=community, category=cats["Meals"], offerer=ada)
    NeedFactory(community=community, category=cats["Meals"], requester=ben, title="Same, low", urgency="low")
    NeedFactory(
        community=community, category=cats["Groceries"], requester=ben, title="Related, critical", urgency="critical"
    )

    titles = [n.title for n in _offer_ctx(ada, offer).context["matching_needs"]]

    assert titles == ["Related, critical", "Same, low"]


def test_at_equal_urgency_the_same_category_comes_first(parish):
    community, cats, ada, ben = parish
    offer = OfferFactory(community=community, category=cats["Meals"], offerer=ada)
    same = NeedFactory(community=community, category=cats["Meals"], requester=ben, title="Same", urgency="high")
    NeedFactory(community=community, category=cats["Groceries"], requester=ben, title="Related", urgency="high")
    type(same).objects.filter(pk=same.pk).update(created_at=timezone.now() - timedelta(days=3))

    titles = [n.title for n in _offer_ctx(ada, offer).context["matching_needs"]]

    assert titles == ["Same", "Related"]


def test_a_related_ask_says_its_category(parish):
    community, cats, ada, ben = parish
    offer = OfferFactory(community=community, category=cats["Groceries"], offerer=ada)
    NeedFactory(community=community, category=cats["Meals"], requester=ben, urgency="high")

    body = _offer_ctx(ada, offer).content.decode()

    assert "Ben &middot; High &middot; Meals" in body


def test_a_related_ask_keeps_the_hidden_and_block_filters(parish):
    community, cats, ada, ben = parish
    cara = MemberFactory(community=community, display_name="Cara")
    offer = OfferFactory(community=community, category=cats["Groceries"], offerer=ada)
    NeedFactory(community=community, category=cats["Meals"], requester=ben, moderation_hidden=True)
    NeedFactory(community=community, category=cats["Meals"], requester=cara)
    Block.objects.create(community=community, blocker=ada, blocked=cara, reason="")

    assert list(_offer_ctx(ada, offer).context["matching_needs"]) == []

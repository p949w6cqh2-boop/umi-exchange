"""#210, the area work: a community's own list of areas (90a), which of them border each other (90b),
and the community's area setting actually enforced (88). The founder's keys, 2026-11-29.

Before this: an ask's area was free text, so "Westside" and "west side" never matched; offers had no
area at all; and the area setting ("required" / "hidden") reached only the template's label, so
"required" never required anything and "hidden" still saved a posted value. No screen let a
coordinator change that setting either.
"""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.communities.areas import area_rank, bordering_map, parse_areas, parse_borders
from apps.communities.models import Category, Community
from apps.needs.forms import NeedForm
from apps.offers.forms import OfferForm
from apps.offers.models import Offer
from tests.conftest import CommunityFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db


def _set(community, **values):
    settings = dict(community.settings or {})
    settings.update(values)
    community.settings = settings
    community.save(update_fields=["settings"])


def _client(member):
    c = Client()
    c.force_login(member.user)
    return c


@pytest.fixture
def parish():
    community = CommunityFactory()
    cats = {c.name: c for c in Category.objects.filter(community=community)}
    coordinator = MemberFactory(community=community, role="coordinator", display_name="Cora")
    ada = MemberFactory(community=community, display_name="Ada")
    ben = MemberFactory(community=community, display_name="Ben")
    return community, cats, coordinator, ada, ben


def _need_data(cat, **kw):
    data = {"category": cat.id, "title": "A lift to the clinic", "description": "", "urgency": "medium"}
    data.update({"contact_pref": "any", "neighborhood": ""}, **kw)
    return data


def _offer_data(cat, **kw):
    data = {"category": cat.id, "title": "I can drive", "description": "", "contact_pref": "any"}
    data.update({"neighborhood": ""}, **kw)
    return data


FORMS = [(NeedForm, _need_data), (OfferForm, _offer_data)]


# ------------------------------------------------------------------ parsing the coordinator's words
def test_areas_are_one_per_line_trimmed_and_unique():
    names, errors = parse_areas("Westside\n  WESTSIDE \n\n Downtown \nNorth   End\n")
    assert names == ["Westside", "Downtown", "North End"]
    assert errors == []


def test_an_area_longer_than_the_field_is_refused():
    names, errors = parse_areas("x" * 101)
    assert names == []
    assert len(errors) == 1


def test_at_most_forty_areas():
    _names, errors = parse_areas("\n".join(f"Area {i}" for i in range(41)))
    assert len(errors) == 1


def test_borders_are_pairs_of_listed_areas():
    areas = ["Westside", "Downtown", "North End"]
    pairs, errors = parse_borders("Westside, downtown\nDowntown , Westside\nNorth End, Nowhere\nWestside\n", areas)
    assert pairs == [["Westside", "Downtown"]]
    assert len(errors) == 2


def test_an_area_cannot_border_itself():
    pairs, errors = parse_borders("Westside, westside", ["Westside"])
    assert pairs == []
    assert len(errors) == 1


def test_area_rank_same_then_bordering_then_the_rest():
    community = CommunityFactory()
    _set(community, areas=["Westside", "Downtown", "North End"], area_borders=[["Westside", "Downtown"]])
    borders = bordering_map(community)
    assert area_rank(" westside ", "Westside", borders) == 0
    assert area_rank("Westside", "Downtown", borders) == 1
    assert area_rank("Downtown", "Westside", borders) == 1
    assert area_rank("Westside", "North End", borders) == 2
    assert area_rank("", "Westside", borders) == 2
    assert area_rank("Westside", "", borders) == 2


# ------------------------------------------------------------------ 88: the setting is enforced
@pytest.mark.parametrize("form_class,data", FORMS)
def test_optional_free_text_by_default(parish, form_class, data):
    community, cats, _c, ada, _b = parish
    form = form_class(data=data(cats["Food"]), community=community, member=ada)
    assert form.is_valid(), form.errors


@pytest.mark.parametrize("form_class,data", FORMS)
def test_required_means_required(parish, form_class, data):
    community, cats, _c, ada, _b = parish
    _set(community, neighborhood_mode="required")
    form = form_class(data=data(cats["Food"]), community=community, member=ada)
    assert not form.is_valid()
    assert "neighborhood" in form.errors
    form = form_class(data=data(cats["Food"], neighborhood="Westside"), community=community, member=ada)
    assert form.is_valid(), form.errors


@pytest.mark.parametrize("form_class,data", FORMS)
def test_hidden_means_no_area_is_saved(parish, form_class, data):
    community, cats, _c, ada, _b = parish
    _set(community, neighborhood_mode="hidden")
    form = form_class(data=data(cats["Food"], neighborhood="12 Oak St"), community=community, member=ada)
    assert "neighborhood" not in form.fields
    assert form.is_valid(), form.errors
    assert form.save(commit=False).neighborhood == ""


# ------------------------------------------------------------------ 90a: the list becomes a menu
@pytest.mark.parametrize("form_class,data", FORMS)
def test_with_a_list_the_area_is_picked_from_it(parish, form_class, data):
    community, cats, _c, ada, _b = parish
    _set(community, areas=["Westside", "Downtown"])
    form = form_class(data=data(cats["Food"], neighborhood="Downtown"), community=community, member=ada)
    assert form.is_valid(), form.errors
    assert form.save(commit=False).neighborhood == "Downtown"
    html = str(form["neighborhood"])
    assert "<select" in html and ">Westside<" in html and ">Downtown<" in html


@pytest.mark.parametrize("form_class,data", FORMS)
def test_an_unlisted_area_is_refused(parish, form_class, data):
    community, cats, _c, ada, _b = parish
    _set(community, areas=["Westside", "Downtown"])
    form = form_class(data=data(cats["Food"], neighborhood="12 Oak St"), community=community, member=ada)
    assert not form.is_valid()
    assert "neighborhood" in form.errors


@pytest.mark.parametrize("form_class,data", FORMS)
def test_a_list_and_required_together(parish, form_class, data):
    community, cats, _c, ada, _b = parish
    _set(community, areas=["Westside"], neighborhood_mode="required")
    form = form_class(data=data(cats["Food"]), community=community, member=ada)
    assert not form.is_valid()
    assert "neighborhood" in form.errors


# ------------------------------------------------------------------ the coordinator's panel
def _post_areas(member, community, **fields):
    data = {"action": "set_areas", "area_mode": "optional", "areas": "", "area_borders": ""}
    data.update(fields)
    return _client(member).post(reverse("community-settings", args=[community.slug]), data)


def test_a_coordinator_saves_areas_borders_and_mode(parish):
    community, _cats, coordinator, _a, _b = parish
    resp = _post_areas(
        coordinator,
        community,
        area_mode="required",
        areas="Westside\nDowntown\nwestside\nNorth End",
        area_borders="Westside, Downtown",
    )
    assert resp.status_code == 302
    community.refresh_from_db()
    assert community.settings["areas"] == ["Westside", "Downtown", "North End"]
    assert community.settings["area_borders"] == [["Westside", "Downtown"]]
    assert community.settings["neighborhood_mode"] == "required"
    log = AuditLog.objects.filter(action="community.areas_set").latest("timestamp")
    assert log.details == {"mode": "required", "areas": 3, "borders": 1}


def test_a_bad_border_saves_nothing_and_keeps_the_typing(parish):
    community, _cats, coordinator, _a, _b = parish
    resp = _post_areas(coordinator, community, areas="Westside\nDowntown", area_borders="Westside, Nowhere")
    assert resp.status_code == 200
    community.refresh_from_db()
    assert "areas" not in community.settings
    body = resp.content.decode()
    assert "Westside, Nowhere" in body


def test_an_unknown_mode_is_refused(parish):
    community, _cats, coordinator, _a, _b = parish
    resp = _post_areas(coordinator, community, area_mode="everywhere", areas="Westside")
    assert resp.status_code == 200
    community.refresh_from_db()
    assert community.neighborhood_mode == "optional"
    assert "areas" not in community.settings


def test_blank_clears_the_list_and_its_borders(parish):
    community, _cats, coordinator, _a, _b = parish
    _set(community, areas=["Westside", "Downtown"], area_borders=[["Westside", "Downtown"]])
    _post_areas(coordinator, community, areas="", area_borders="")
    community.refresh_from_db()
    assert "areas" not in community.settings
    assert "area_borders" not in community.settings


def test_a_plain_member_cannot_set_areas(parish):
    community, _cats, _c, ada, _b = parish
    resp = _post_areas(ada, community, areas="Westside")
    assert resp.status_code == 302
    community.refresh_from_db()
    assert "areas" not in (community.settings or {})


def test_the_panel_shows_what_is_saved(parish):
    community, _cats, coordinator, _a, _b = parish
    _set(
        community, areas=["Westside", "Downtown"], area_borders=[["Westside", "Downtown"]], neighborhood_mode="required"
    )
    body = _client(coordinator).get(reverse("community-settings", args=[community.slug])).content.decode()
    assert 'name="action" value="set_areas"' in body
    assert "Westside\nDowntown" in body
    assert "Westside, Downtown" in body
    assert 'value="required" selected' in body


# ------------------------------------------------------------------ offers carry an area now
def test_the_offer_form_page_asks_for_an_area(parish):
    community, _cats, _c, ada, _b = parish
    body = _client(ada).get(reverse("offer-create", args=[community.slug])).content.decode()
    assert 'id="id_neighborhood"' in body


def test_the_offer_form_page_hides_the_area_when_the_community_does(parish):
    community, _cats, _c, ada, _b = parish
    _set(community, neighborhood_mode="hidden")
    body = _client(ada).get(reverse("offer-create", args=[community.slug])).content.decode()
    assert 'id="id_neighborhood"' not in body


def test_an_offer_shows_its_area(parish):
    community, cats, _c, ada, ben = parish
    offer = OfferFactory(community=community, category=cats["Food"], offerer=ben, neighborhood="Westside")
    body = _client(ada).get(reverse("offer-detail", args=[community.slug, offer.pk])).content.decode()
    assert "Westside" in body


def test_the_board_finds_an_offer_by_its_area(parish):
    community, cats, _c, ada, ben = parish
    OfferFactory(
        community=community, category=cats["Food"], offerer=ben, title="Soup on Sundays", neighborhood="Westside"
    )
    OfferFactory(
        community=community, category=cats["Food"], offerer=ben, title="Bread on Mondays", neighborhood="Downtown"
    )
    body = _client(ada).get(reverse("community-feed", args=[community.slug]), {"q": "Westside"}).content.decode()
    assert "Soup on Sundays" in body
    assert "Bread on Mondays" not in body


def test_the_board_finds_what_is_under_a_kind_by_its_name(parish):
    """Somebody types the word that stands on the tile."""
    community, cats, _c, ada, ben = parish
    other = next(kind for name, kind in cats.items() if name != "Food")
    for kind, ask, offer in ((cats["Food"], "For Sunday", "Soup"), (other, "For Monday", "My hands")):
        NeedFactory(community=community, category=kind, requester=ben, title=ask)
        OfferFactory(community=community, category=kind, offerer=ben, title=offer)
    body = _client(ada).get(reverse("community-feed", args=[community.slug]), {"q": "food"}).content.decode()
    assert "For Sunday" in body and "Soup" in body
    assert "For Monday" not in body and "My hands" not in body


# ------------------------------------------------------------------ ranking: the ask's page
def _age(obj, days):
    type(obj).objects.filter(pk=obj.pk).update(created_at=timezone.now() - timedelta(days=days))


def test_same_area_then_bordering_then_the_rest(parish):
    community, cats, _c, ada, ben = parish
    _set(community, areas=["Westside", "Downtown", "North End"], area_borders=[["Westside", "Downtown"]])
    need = NeedFactory(community=community, category=cats["Food"], requester=ada, neighborhood="Westside")
    far = OfferFactory(community=community, category=cats["Food"], offerer=ben, title="far", neighborhood="North End")
    near = OfferFactory(community=community, category=cats["Food"], offerer=ben, title="near", neighborhood="Downtown")
    same = OfferFactory(community=community, category=cats["Food"], offerer=ben, title="same", neighborhood="westside")
    _age(same, 3)
    _age(near, 2)
    _age(far, 1)  # newest first alone would put "far" on top

    resp = _client(ada).get(reverse("need-detail", args=[community.slug, need.pk]))
    titles = [o.title for o in resp.context["suggested_offers"]]

    assert titles == ["same", "near", "far"]


def test_category_still_comes_before_area(parish):
    community, cats, _c, ada, ben = parish
    meals = Category.objects.create(community=community, name="Meals")
    need = NeedFactory(community=community, category=meals, requester=ada, neighborhood="Westside")
    OfferFactory(
        community=community, category=cats["Food"], offerer=ben, title="related, same area", neighborhood="Westside"
    )
    OfferFactory(community=community, category=meals, offerer=ben, title="exact, elsewhere", neighborhood="Downtown")

    resp = _client(ada).get(reverse("need-detail", args=[community.slug, need.pk]))
    titles = [o.title for o in resp.context["suggested_offers"]]

    assert titles == ["exact, elsewhere", "related, same area"]


def test_a_suggested_offer_shows_its_area(parish):
    community, cats, _c, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Food"], requester=ada)
    OfferFactory(community=community, category=cats["Food"], offerer=ben, neighborhood="Westside")

    body = _client(ada).get(reverse("need-detail", args=[community.slug, need.pk])).content.decode()

    assert "Ben &middot; Westside" in body


# ------------------------------------------------------------------ ranking: the offer's page
def test_urgency_then_category_then_area(parish):
    community, cats, _c, ada, ben = parish
    _set(community, areas=["Westside", "Downtown"])
    meals = Category.objects.create(community=community, name="Meals")
    offer = OfferFactory(community=community, category=cats["Food"], offerer=ada, neighborhood="Westside")
    NeedFactory(
        community=community,
        category=cats["Food"],
        requester=ben,
        title="high elsewhere",
        urgency="high",
        neighborhood="Downtown",
    )
    NeedFactory(
        community=community,
        category=cats["Food"],
        requester=ben,
        title="high same area",
        urgency="high",
        neighborhood="Westside",
    )
    NeedFactory(
        community=community,
        category=meals,
        requester=ben,
        title="high related, same area",
        urgency="high",
        neighborhood="Westside",
    )
    NeedFactory(
        community=community,
        category=cats["Food"],
        requester=ben,
        title="critical elsewhere",
        urgency="critical",
        neighborhood="Downtown",
    )

    resp = _client(ada).get(reverse("offer-detail", args=[community.slug, offer.pk]))
    titles = [n.title for n in resp.context["matching_needs"]]

    assert titles == ["critical elsewhere", "high same area", "high elsewhere", "high related, same area"]


def test_no_areas_anywhere_changes_nothing(parish):
    community, cats, _c, ada, ben = parish
    need = NeedFactory(community=community, category=cats["Food"], requester=ada)
    older = OfferFactory(community=community, category=cats["Food"], offerer=ben, title="older")
    OfferFactory(community=community, category=cats["Food"], offerer=ben, title="newer")
    _age(older, 2)

    resp = _client(ada).get(reverse("need-detail", args=[community.slug, need.pk]))

    assert [o.title for o in resp.context["suggested_offers"]] == ["newer", "older"]


def test_existing_offers_have_an_empty_area():
    offer = OfferFactory()
    assert Offer.objects.get(pk=offer.pk).neighborhood == ""
    assert isinstance(Community.objects.get(pk=offer.community_id).settings, dict)

"""#210, nearby help first by ZIP code (the founder's key "91", 2026-11-29).

A person may give a ZIP code once, in account settings. It is never shown to anyone else and never leaves
the server: it only puts the nearest help first in the two suggestion panels, and lets an offer say
how far its helper will go. Distances run between ZIP-area centres (U.S. Census Bureau 2024 ZCTA
Gazetteer, public domain), so they are coarse by construction. US ZIPs only.
"""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.forms import ProfileForm
from apps.communities.models import Category
from apps.communities.nearby import beyond_radius, distance_km, km_to_miles, miles_to_km, normalize_zip, zip_point
from apps.offers.forms import OfferForm
from tests.conftest import CommunityFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db


# The ZIP is stored encrypted since #256 (2026-12-16), and CI runs with ENCRYPTION_KEY="".
@pytest.fixture(autouse=True)
def _encryption_key(settings):
    from cryptography.fernet import Fernet

    settings.ENCRYPTION_KEY = Fernet.generate_key().decode()


# Real ZIP areas: Midtown Manhattan, Brooklyn Heights (6.7 km away), the South Bronx (10.3 km),
# San Francisco (4,128 km). 99999 has the right shape and is in no ZIP area.
MIDTOWN, BROOKLYN, BRONX, SAN_FRANCISCO, NOWHERE = "10001", "11201", "10451", "94103", "99999"


def _client(member):
    c = Client()
    c.force_login(member.user)
    return c


def _zip(member, code):
    member.user.postal_code = code
    member.user.save(update_fields=["postal_code_enc", "postal_code_enc_dek"])
    return member


def _age(obj, days):
    type(obj).objects.filter(pk=obj.pk).update(created_at=timezone.now() - timedelta(days=days))


@pytest.fixture
def town():
    community = CommunityFactory()
    food = Category.objects.get(community=community, name="Food")
    members = {
        name: MemberFactory(community=community, display_name=name.title())
        for name in ("ada", "ben", "cara", "dan", "eve")
    }
    return community, food, members


# ------------------------------------------------------------------ the data and the arithmetic
def test_a_zip_is_five_digits_and_zip_plus_four_is_cut_to_five():
    assert normalize_zip("10001") == "10001"
    assert normalize_zip(" 10001-1234 ") == "10001"
    assert normalize_zip("") == ""
    for bad in ("1000", "100011", "abcde", "10 001"):
        assert normalize_zip(bad) is None, bad


def test_the_census_points_are_loaded():
    lat, lon = zip_point(MIDTOWN)
    assert (round(lat, 2), round(lon, 2)) == (40.75, -74.0)
    assert zip_point(NOWHERE) is None
    assert zip_point("") is None


def test_distances_are_between_zip_centres():
    assert 6 < distance_km(MIDTOWN, BROOKLYN) < 7.5
    assert 9.5 < distance_km(MIDTOWN, BRONX) < 11
    assert 4000 < distance_km(MIDTOWN, SAN_FRANCISCO) < 4300
    assert distance_km(MIDTOWN, MIDTOWN) == 0
    assert distance_km(MIDTOWN, NOWHERE) is None
    assert distance_km(MIDTOWN, "") is None


def test_miles_survive_the_trip_through_kilometres():
    for miles in range(1, 201):
        assert km_to_miles(miles_to_km(miles)) == miles


def test_beyond_radius_only_when_both_places_are_known():
    assert beyond_radius(5, MIDTOWN, BROOKLYN) is True
    assert beyond_radius(10, MIDTOWN, BROOKLYN) is False
    assert beyond_radius(None, MIDTOWN, SAN_FRANCISCO) is False
    assert beyond_radius(5, MIDTOWN, NOWHERE) is False
    assert beyond_radius(5, "", SAN_FRANCISCO) is False


# ------------------------------------------------------------------ account settings
def _profile(user, **kw):
    data = {"email": user.email or "", "phone": "", "postal_code": "", "email_notifications": "on"}
    data.update(kw)
    return ProfileForm(data=data, instance=user)


def test_the_zip_is_saved_from_account_settings(town):
    _c, _f, m = town
    form = _profile(m["ada"].user, postal_code="10001-1234")
    assert form.is_valid(), form.errors
    form.save()
    m["ada"].user.refresh_from_db()
    assert m["ada"].user.postal_code == "10001"


def test_a_bad_zip_is_refused_and_blank_is_fine(town):
    _c, _f, m = town
    assert "postal_code" in _profile(m["ada"].user, postal_code="1000").errors
    form = _profile(m["ada"].user, postal_code="")
    assert form.is_valid(), form.errors


def test_the_owner_sees_their_zip_in_settings(town):
    _c, _f, m = town
    _zip(m["ada"], MIDTOWN)
    body = _client(m["ada"]).get(reverse("account-settings")).content.decode()
    assert 'value="10001"' in body


def test_settings_say_the_zip_is_never_shown_to_anyone_else(town):
    # The owner sees their own ZIP on this very page, so "Never shown to anyone." was false where it
    # was printed. The true claim: the board shows it to nobody else.
    _c, _f, m = town
    body = _client(m["ada"]).get(reverse("account-settings")).content.decode()
    assert "Never shown to anyone else." in body
    assert "Never shown to anyone." not in body


def test_nobody_else_ever_sees_a_zip(town):
    community, food, m = town
    _zip(m["ada"], BROOKLYN)
    need = NeedFactory(community=community, category=food, requester=m["ada"])
    offer = OfferFactory(community=community, category=food, offerer=m["ada"])
    viewer = _client(m["ben"])
    for url in (
        reverse("need-detail", args=[community.slug, need.pk]),
        reverse("offer-detail", args=[community.slug, offer.pk]),
        reverse("community-feed", args=[community.slug]),
    ):
        assert BROOKLYN not in viewer.get(url).content.decode(), url


# ------------------------------------------------------------------ the ask's page
def test_the_nearest_offer_comes_first(town):
    community, food, m = town
    _zip(m["ada"], MIDTOWN)
    need = NeedFactory(community=community, category=food, requester=m["ada"])
    far = OfferFactory(community=community, category=food, offerer=_zip(m["ben"], SAN_FRANCISCO), title="far")
    mid = OfferFactory(community=community, category=food, offerer=_zip(m["cara"], BROOKLYN), title="mid")
    near = OfferFactory(community=community, category=food, offerer=_zip(m["dan"], MIDTOWN), title="near")
    unknown = OfferFactory(community=community, category=food, offerer=m["eve"], title="no zip")
    _age(near, 4)
    _age(mid, 3)
    _age(unknown, 1)  # far is the newest, so newest-first alone would put it on top

    titles = [
        o.title
        for o in _client(m["ada"])
        .get(reverse("need-detail", args=[community.slug, need.pk]))
        .context["suggested_offers"]
    ]

    assert titles == ["near", "mid", "far", "no zip"]
    assert far.pk


def test_an_offer_beyond_its_radius_is_not_suggested(town):
    community, food, m = town
    _zip(m["ada"], MIDTOWN)
    need = NeedFactory(community=community, category=food, requester=m["ada"])
    OfferFactory(community=community, category=food, offerer=_zip(m["cara"], BROOKLYN), title="5 km", radius=5)
    OfferFactory(community=community, category=food, offerer=_zip(m["dan"], BROOKLYN), title="10 km", radius=10)
    OfferFactory(community=community, category=food, offerer=m["eve"], title="no zip, 5 km", radius=5)

    titles = [
        o.title
        for o in _client(m["ada"])
        .get(reverse("need-detail", args=[community.slug, need.pk]))
        .context["suggested_offers"]
    ]

    assert titles == ["10 km", "no zip, 5 km"]


def test_my_own_offer_beyond_its_radius_is_not_offered_on_a_far_ask(town):
    community, food, m = town
    need = NeedFactory(community=community, category=food, requester=_zip(m["ben"], SAN_FRANCISCO))
    _zip(m["ada"], MIDTOWN)
    OfferFactory(community=community, category=food, offerer=m["ada"], title="within 10 km", radius=10)
    OfferFactory(community=community, category=food, offerer=m["ada"], title="anywhere")

    titles = [
        o.title
        for o in _client(m["ada"])
        .get(reverse("need-detail", args=[community.slug, need.pk]))
        .context["suggested_offers"]
    ]

    assert titles == ["anywhere"]


def test_the_area_still_comes_before_distance(town):
    community, food, m = town
    community.settings = {**(community.settings or {}), "areas": ["Westside", "Downtown"]}
    community.save(update_fields=["settings"])
    _zip(m["ada"], MIDTOWN)
    need = NeedFactory(community=community, category=food, requester=m["ada"], neighborhood="Westside")
    OfferFactory(
        community=community,
        category=food,
        offerer=_zip(m["ben"], MIDTOWN),
        title="near, Downtown",
        neighborhood="Downtown",
    )
    OfferFactory(
        community=community,
        category=food,
        offerer=_zip(m["cara"], BRONX),
        title="farther, Westside",
        neighborhood="Westside",
    )

    titles = [
        o.title
        for o in _client(m["ada"])
        .get(reverse("need-detail", args=[community.slug, need.pk]))
        .context["suggested_offers"]
    ]

    assert titles == ["farther, Westside", "near, Downtown"]


# ------------------------------------------------------------------ the offer's page
def test_the_offer_page_drops_far_asks_and_puts_the_nearest_first(town):
    community, food, m = town
    offer = OfferFactory(community=community, category=food, offerer=_zip(m["ada"], MIDTOWN), radius=15)
    NeedFactory(
        community=community, category=food, requester=_zip(m["ben"], SAN_FRANCISCO), title="far", urgency="high"
    )
    NeedFactory(community=community, category=food, requester=_zip(m["cara"], BRONX), title="bronx", urgency="high")
    NeedFactory(
        community=community, category=food, requester=_zip(m["dan"], BROOKLYN), title="brooklyn", urgency="high"
    )
    NeedFactory(community=community, category=food, requester=m["eve"], title="critical, no zip", urgency="critical")

    titles = [
        n.title
        for n in _client(m["ada"])
        .get(reverse("offer-detail", args=[community.slug, offer.pk]))
        .context["matching_needs"]
    ]

    assert titles == ["critical, no zip", "brooklyn", "bronx"]


# ------------------------------------------------------------------ how far an offer goes
def _offer_data(cat, **kw):
    data = {"category": cat.id, "title": "I can drive", "description": "", "contact_pref": "any", "neighborhood": ""}
    data.update(kw)
    return data


def test_the_offer_form_takes_miles_and_stores_kilometres(town):
    community, food, m = town
    form = OfferForm(data=_offer_data(food, radius_miles="5"), community=community, member=m["ada"])
    assert form.is_valid(), form.errors
    offer = form.save(commit=False)
    assert offer.radius == 8


def test_no_distance_means_any_distance(town):
    community, food, m = town
    form = OfferForm(data=_offer_data(food), community=community, member=m["ada"])
    assert form.is_valid(), form.errors
    assert form.save(commit=False).radius is None


def test_a_silly_distance_is_refused(town):
    community, food, m = town
    for bad in ("0", "-3", "501"):
        form = OfferForm(data=_offer_data(food, radius_miles=bad), community=community, member=m["ada"])
        assert "radius_miles" in form.errors, bad


def test_the_offer_says_how_far_it_goes(town):
    community, food, m = town
    offer = OfferFactory(community=community, category=food, offerer=m["ada"], radius=8)
    body = _client(m["ben"]).get(reverse("offer-detail", args=[community.slug, offer.pk])).content.decode()
    assert "up to 5 miles" in body

"""Reset codes are off for every community until a superuser turns them on (2026-12-23).

A reset opens the whole ACCOUNT, while a coordinator role belongs to one community, so the role
alone is not enough. docs/specs/account-recovery.md §C.
"""

import pytest
from django.contrib.admin.sites import site
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts.models import RecoveryCredential
from apps.communities.forms import CommunityCreateForm
from apps.communities.models import Community, Member
from tests.factories import CommunityFactory, MemberFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _no_throttle(settings):
    from django.core.cache import cache

    settings.RATELIMIT_ENABLED = False
    cache.clear()


def _as(user):
    client = Client()
    client.force_login(user)
    return client


def test_a_new_community_gets_no_reset_codes_even_if_its_form_asks():
    founder = UserFactory()
    data = {"name": "New Board", "description": "x", "visibility": "private", "resets_enabled": "on"}
    assert _as(founder).post(reverse("community-create"), data).status_code == 302
    community = Community.objects.get(name="New Board")
    assert Member.objects.get(user=founder, community=community).role == "admin"
    neighbor = MemberFactory(community=community, role="member", user=UserFactory(username="lost"))

    resp = _as(founder).post(reverse("member-reset", kwargs={"slug": community.slug}), {"username": "lost"})

    assert resp.status_code == 403
    assert not RecoveryCredential.objects.filter(user=neighbor.user).exists()


@pytest.mark.parametrize("role", ["coordinator", "admin"])
def test_the_switch_and_the_role_are_both_needed(role):
    off, on = CommunityFactory(), CommunityFactory(resets_enabled=True)
    assert not MemberFactory(community=off, role=role).can_reset
    assert MemberFactory(community=on, role=role).can_reset
    assert not MemberFactory(community=on, role="member").can_reset
    assert not MemberFactory(community=on, role="intake").can_reset


def test_saving_community_settings_cannot_turn_it_on():
    admin = MemberFactory(community=CommunityFactory(), role="admin")
    community = admin.community
    url = reverse("community-settings", kwargs={"slug": community.slug})
    for action in ("", "set_theme", "set_identity"):
        _as(admin.user).post(url, {"action": action, "name": community.name, "resets_enabled": "on"})
    community.refresh_from_db()
    assert community.resets_enabled is False
    assert "resets_enabled" not in CommunityCreateForm().fields


def test_settings_shows_the_form_only_when_on_and_says_what_to_do_when_off():
    for enabled in (False, True):
        admin = MemberFactory(community=CommunityFactory(resets_enabled=enabled), role="admin")
        slug = admin.community.slug
        body = _as(admin.user).get(reverse("community-settings", kwargs={"slug": slug})).content.decode()
        assert (reverse("member-reset", kwargs={"slug": slug}) in body) is enabled
        assert ("Reset codes are off for this community" in body) is not enabled


@pytest.mark.parametrize("superuser", [True, False])
def test_only_a_superuser_can_change_it_in_the_admin(superuser):
    request = RequestFactory().get("/")
    request.user = UserFactory(is_staff=True, is_superuser=superuser)
    readonly = site._registry[Community].get_readonly_fields(request, CommunityFactory())
    assert ("resets_enabled" in readonly) is not superuser


@pytest.mark.parametrize("page", ["password_reset.html", "password_reset_done.html", "phone_recover.html"])
def test_no_way_back_in_page_promises_a_coordinator_code(page):
    # Codes are off until someone turns them on, so a locked-out person must not be sent to ask for one.
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "templates" / "accounts" / page).read_text()
    assert "coordinator for one" not in text and "15-minute code" not in text
    assert "put you in touch with the person who runs this board" in text

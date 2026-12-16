"""A community can list itself in a public directory, by a coordinator's choice (his "416", 2026-12-16).

Spec: docs/superpowers/specs/2026-12-16-community-directory-opt-in-design.md. Nobody could find a
community at all; now a coordinator may choose to be found. Off by default, the join code never
shown, joining still takes the code from a person.
"""

import pytest
from django.test import Client
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.communities.forms import CommunityCreateForm
from apps.communities.models import Community
from tests.conftest import CommunityFactory, MemberFactory, PageFactory

pytestmark = pytest.mark.django_db


def _directory(client=None):
    return (client or Client()).get(reverse("community-directory"))


def test_anyone_signed_out_can_see_a_listed_community_and_never_its_code():
    c = CommunityFactory(name="Hawthorne Hall", description="Neighbors on the east side.", listed=True)
    resp = _directory()
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "Hawthorne Hall" in body
    assert "Neighbors on the east side." in body
    assert c.join_code not in body


def test_a_community_is_not_listed_until_someone_chooses_it():
    c = CommunityFactory(name="Quiet Parish")
    assert c.listed is False
    assert Community._meta.get_field("listed").default is False
    assert "Quiet Parish" not in _directory().content.decode()


def test_an_inactive_community_is_not_listed():
    CommunityFactory(name="Closed Board", listed=True, is_active=False)
    assert "Closed Board" not in _directory().content.decode()


def test_the_description_is_escaped():
    CommunityFactory(name="Odd Name", description="<script>alert(1)</script>", listed=True)
    body = _directory().content.decode()
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;" in body


def test_an_open_front_door_is_linked_and_a_private_one_is_not():
    open_door = CommunityFactory(name="Open Door", visibility="public", listed=True)
    PageFactory(community=open_door, status="published", show_on_landing=True)
    closed = CommunityFactory(name="Private Listed", visibility="private", listed=True)
    PageFactory(community=closed, status="published", show_on_landing=True)
    body = _directory().content.decode()
    assert reverse("pages:index", kwargs={"slug": open_door.slug}) in body
    assert "Private Listed" in body
    assert reverse("pages:index", kwargs={"slug": closed.slug}) not in body


def test_the_empty_directory_says_so():
    assert "No community has listed itself yet." in _directory().content.decode()


def test_a_coordinator_can_list_their_community_and_it_is_audited():
    coord = MemberFactory(role="coordinator")
    community = coord.community
    client = Client()
    client.force_login(coord.user)
    resp = client.post(
        reverse("community-settings", kwargs={"slug": community.slug}),
        {
            "name": community.name,
            "description": community.description,
            "visibility": community.visibility,
            "listed": "on",
        },
    )
    assert resp.status_code == 302
    community.refresh_from_db()
    assert community.listed is True
    row = AuditLog.objects.filter(action="community.updated", resource_id=community.pk).latest("timestamp")
    assert row.details.get("listed") is True


def test_a_plain_member_cannot_list_the_community():
    member = MemberFactory(role="member")
    community = member.community
    client = Client()
    client.force_login(member.user)
    client.post(
        reverse("community-settings", kwargs={"slug": community.slug}),
        {"name": community.name, "description": "", "visibility": community.visibility, "listed": "on"},
    )
    community.refresh_from_db()
    assert community.listed is False


def test_listing_is_chosen_after_creation_not_on_the_create_form():
    assert "listed" not in CommunityCreateForm.Meta.fields


def test_the_landing_and_join_pages_point_to_the_directory():
    url = reverse("community-directory")
    assert url in Client().get(reverse("landing")).content.decode()
    member = MemberFactory()
    client = Client()
    client.force_login(member.user)
    assert url in client.get(reverse("community-join")).content.decode()

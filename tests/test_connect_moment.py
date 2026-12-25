"""P4 — the connect moment pays off: a channel-less contact never renders as
a bare name (the 2026-07-11 rehearsal finding), and new asks and offers default
to a reachable preference. Offers were missed on 07-11: they kept "in_app",
pre-selected on the form, so most offer matches showed the asker only a name
(found 2026-10-29)."""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.needs.models import Need
from apps.offers.forms import OfferForm
from apps.offers.models import Offer
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory

pytestmark = pytest.mark.django_db


def test_new_needs_default_to_reachable_contact():
    assert Need._meta.get_field("contact_pref").default == "any"


def test_new_offers_default_to_reachable_contact():
    assert Offer._meta.get_field("contact_pref").default == "any"


def test_the_offer_form_preselects_a_reachable_contact():
    # What a helper actually sees: the radio that is already chosen when the form opens.
    assert OfferForm()["contact_pref"].value() == "any"


@pytest.fixture
def accepted_match():
    community = CommunityFactory()
    requester = MemberFactory(community=community, role="member")
    helper = MemberFactory(community=community, role="member")
    MemberFactory(community=community, role="coordinator")  # somebody who could carry a message
    need = NeedFactory(
        community=community,
        requester=requester,
        category=CategoryFactory(community=community),
        contact_pref="in_app",
    )
    match = MatchFactory(need=need, proposed_by=helper, offer=None, status="accepted")
    return community, requester, helper, need, match


def _login(member):
    c = Client()
    c.force_login(member.user)
    return c


def test_channel_less_contact_gets_the_graceful_line(accepted_match):
    community, requester, helper, need, match = accepted_match
    resp = _login(helper).get(reverse("match-detail", kwargs={"slug": community.slug, "pk": match.pk}))
    body = resp.content.decode()
    # What the page knows, not a reason it guessed: they may simply have no phone or email saved. This helper
    # shares nothing either, so it says that neither of them can reach the other (key 641).
    assert "Neither of you can see how to reach the other yet. A coordinator can pass a message along." in body
    assert "prefer to arrange" not in body
    # Kept beside a bare name until 2026-12-24. It named no way to do it, and whoever has been blocked
    # reads this same page: asking them to reach out is the one thing it should not do.
    assert "Reach out kindly" not in body


def test_contact_with_email_shows_the_email_not_the_fallback(accepted_match):
    community, requester, helper, need, match = accepted_match
    requester.user.email = "maria@example.org"
    requester.user.email_confirmed_at = timezone.now()  # an address a member uses is a proven one (#172)
    requester.user.save()
    Need.objects.filter(pk=need.pk).update(contact_pref="any")
    # A volunteer with no standing offer sees the asker's channels once this community has vouched
    # for them (docs/specs/vouch-before-volunteer-reveal.md).
    from apps.communities.models import Vouch

    Vouch.objects.create(community=community, user=helper.user)
    resp = _login(helper).get(reverse("match-detail", kwargs={"slug": community.slug, "pk": match.pk}))
    body = resp.content.decode()
    assert "maria@example.org" in body and "Reach out kindly" in body
    assert "No phone or email is shared here" not in body

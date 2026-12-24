"""Ask this neighbor (the founder's key 156, approach 156a, approved 2026-12-01).

Someone who posts a need could see offers that fit and do nothing with them: only an offerer could
start a match. The ask is a notice to the offer's owner and nothing else. No match is created, no
contact is shared and the offer is not bound; the offerer still proposes with the button that
already exists, so Protocol §8.6 ("Proposer MUST NOT equal requester") stands as written.
"""

from types import SimpleNamespace

import pytest
from django.urls import reverse

from apps.matches.models import Match
from apps.moderation.models import Block
from apps.notifications.models import Notification
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db


# The ZIP is stored encrypted since #256 (2026-12-16), and CI runs with ENCRYPTION_KEY="".
@pytest.fixture(autouse=True)
def _encryption_key(settings):
    from cryptography.fernet import Fernet

    settings.ENCRYPTION_KEY = Fernet.generate_key().decode()


@pytest.fixture
def w():
    c = CommunityFactory()
    cat = CategoryFactory(community=c)
    a = MemberFactory(community=c)
    b = MemberFactory(community=c)
    need = NeedFactory(community=c, requester=a, category=cat)
    offer = OfferFactory(community=c, offerer=b, category=cat)
    return SimpleNamespace(c=c, cat=cat, a=a, b=b, need=need, offer=offer)


def _ask(client, w, member=None, offer=None):
    client.force_login((member or w.a).user)
    return client.post(
        reverse("match-ask", args=[w.c.slug]),
        {"need_id": str(w.need.id), "offer_id": str((offer or w.offer).id)},
    )


def _notices(w):
    return Notification.objects.filter(recipient=w.b.user, type="match_requested")


def test_an_ask_notifies_the_offerer_once_with_a_link_to_the_need(client, w):
    resp = _ask(client, w)

    need_url = reverse("need-detail", args=[w.c.slug, w.need.pk])
    assert resp.status_code == 302
    assert resp.url == need_url
    notes = list(_notices(w))
    assert len(notes) == 1
    assert notes[0].link == need_url
    assert notes[0].title == f"{w.a.display_name} asked about your offer"
    assert notes[0].body == (
        f"Could '{w.offer.title}' help with their ask, '{w.need.title}'? If so, open it and offer it."
    )


def test_an_ask_creates_no_match_and_shares_nothing(client, w):
    _ask(client, w)

    w.offer.refresh_from_db()
    w.need.refresh_from_db()
    assert Match.objects.count() == 0
    assert w.offer.status == "active"
    assert w.need.status == "open"


def test_asking_twice_sends_one_notice(client, w):
    from apps.matches.models import OfferAsk

    _ask(client, w)
    _ask(client, w)

    assert OfferAsk.objects.count() == 1
    assert _notices(w).count() == 1


def test_only_the_asker_can_ask_on_their_need(client, w):
    resp = _ask(client, w, member=MemberFactory(community=w.c))

    assert resp.status_code == 403
    assert _notices(w).count() == 0


def test_cannot_ask_your_own_offer(client, w):
    own = OfferFactory(community=w.c, offerer=w.a, category=w.cat)

    assert _ask(client, w, offer=own).status_code == 400


def test_cannot_ask_an_inactive_offer(client, w):
    """A stale page (the offer went while it sat open) gets the proposal's answer: back to the need
    with a message, never a bare-text dead end (final review I1)."""
    from apps.matches.models import OfferAsk

    w.offer.status = "withdrawn"
    w.offer.save()

    resp = _ask(client, w)

    assert resp.status_code == 302
    assert resp.url == reverse("need-detail", args=[w.c.slug, w.need.pk])
    assert _notices(w).count() == 0
    assert OfferAsk.objects.count() == 0


def test_cannot_ask_on_a_closed_need(client, w):
    w.need.status = "matched"
    w.need.save()

    resp = _ask(client, w)

    assert resp.status_code == 302
    assert resp.url == reverse("need-detail", args=[w.c.slug, w.need.pk])
    assert _notices(w).count() == 0


@pytest.mark.parametrize("which", ["need", "offer"])
def test_cannot_ask_on_hidden_posts(client, w, which):
    post = getattr(w, which)
    post.moderation_hidden = True
    post.save()

    assert _ask(client, w).status_code == 404


def test_cannot_ask_across_a_block(client, w):
    Block.objects.create(community=w.c, blocker=w.b, blocked=w.a, reason="")

    resp = _ask(client, w)

    assert resp.status_code == 404  # as if the offer were gone
    assert _notices(w).count() == 0
    assert "block" not in resp.content.decode().lower()


def test_cannot_ask_an_offer_outside_the_suggested_categories(client, w):
    elsewhere = OfferFactory(community=w.c, offerer=w.b, category=CategoryFactory(community=w.c, name="Tutoring"))

    assert _ask(client, w, offer=elsewhere).status_code == 400


def test_unverified_asker_is_sent_to_verify(client, w):
    w.a.user.verified_at = None
    w.a.user.save(update_fields=["verified_at"])

    resp = _ask(client, w)

    assert resp.status_code == 302
    assert resp.url == reverse("verify-pending")


SECTION_8_6 = "You cannot propose a match on your own need."


def _propose_as(client, w, member, offer_id=None):
    client.force_login(member.user)
    data = {"need_id": str(w.need.id)}
    if offer_id is not None:
        data["offer_id"] = str(offer_id)
    return client.post(reverse("match-propose", args=[w.c.slug]), data)


def test_the_asker_still_cannot_propose(client, w):
    """Pins §8.6 by its own message: the "only an offer you own" rule also answers 400 here, so a
    status alone would stay green with §8.6 deleted (final review I2)."""
    resp = _propose_as(client, w, w.a, offer_id=w.offer.id)

    assert resp.status_code == 400
    assert SECTION_8_6 in resp.content.decode()
    assert Match.objects.count() == 0


def test_the_asker_cannot_propose_themselves_as_volunteer(client, w):
    """An offer-less proposal on your own need: only §8.6 stands between this and a self-match."""
    resp = _propose_as(client, w, w.a)

    assert resp.status_code == 400
    assert SECTION_8_6 in resp.content.decode()
    assert Match.objects.count() == 0


def test_a_coordinator_cannot_propose_on_their_own_need(client, w):
    """A coordinator may broker another member's offer, so only §8.6 stops one doing it on their own need."""
    w.a.role = "coordinator"
    w.a.save()

    resp = _propose_as(client, w, w.a, offer_id=w.offer.id)

    assert resp.status_code == 400
    assert SECTION_8_6 in resp.content.decode()
    assert Match.objects.count() == 0


def _need_page(client, w, member):
    client.force_login(member.user)
    return client.get(reverse("need-detail", args=[w.c.slug, w.need.pk])).content.decode()


def test_your_own_need_offers_ask_this_neighbor(client, w):
    body = _need_page(client, w, w.a)

    assert "Ask this neighbor" in body
    assert reverse("match-ask", args=[w.c.slug]) in body


def test_after_asking_the_row_reads_asked(client, w):
    from apps.matches.models import OfferAsk

    OfferAsk.objects.create(need=w.need, offer=w.offer)

    body = _need_page(client, w, w.a)

    assert ">Asked<" in body
    assert "Ask this neighbor" not in body


def test_someone_elses_need_shows_no_ask(client, w):
    body = _need_page(client, w, w.b)

    assert "Ask this neighbor" not in body
    assert "Propose Match" in body


# ── The final review's five minors, keyed "1-5" by the founder, 2026-12-02 ─────────────────────

MIDTOWN, BROOKLYN, SAN_FRANCISCO = "10001", "11201", "94103"


def _zip(member, code):
    member.user.postal_code = code
    member.user.save(update_fields=["postal_code_enc", "postal_code_enc_dek"])


def test_cannot_ask_an_offer_whose_radius_excludes_the_asker(client, w):
    """M1: the page never suggests an offer whose radius leaves the asker out, so the ask refuses it too."""
    _zip(w.a, MIDTOWN)
    _zip(w.b, SAN_FRANCISCO)
    w.offer.radius = 10
    w.offer.save()

    assert _ask(client, w).status_code == 400
    assert _notices(w).count() == 0


def test_an_offer_whose_radius_reaches_the_asker_can_be_asked(client, w):
    _zip(w.a, MIDTOWN)
    _zip(w.b, BROOKLYN)
    w.offer.radius = 10
    w.offer.save()

    assert _ask(client, w).status_code == 302
    assert _notices(w).count() == 1


def test_a_coordinator_who_did_not_post_the_need_cannot_ask(client, w):
    """M2: a coordinator may broker a proposal, but an ask is the asker's own word."""
    resp = _ask(client, w, member=MemberFactory(community=w.c, role="coordinator"))

    assert resp.status_code == 403
    assert _notices(w).count() == 0


def test_an_offer_from_another_community_is_not_found(client, w):
    stranger_offer = OfferFactory(category=CategoryFactory())

    assert _ask(client, w, offer=stranger_offer).status_code == 404


def test_an_offer_in_a_related_category_can_be_asked(client, w):
    yard = OfferFactory(community=w.c, offerer=w.b, category=CategoryFactory(community=w.c, name="Yard Work"))

    assert _ask(client, w, offer=yard).status_code == 302


@pytest.mark.parametrize(
    "case",
    ["stranger", "own_offer", "inactive", "closed", "hidden", "blocked", "elsewhere", "unverified", "radius"],
)
def test_every_refusal_leaves_no_ask_and_no_notice(client, w, case):
    """M2: whatever the refusal looks like to the asker, nothing is recorded and nobody is told."""
    from apps.matches.models import OfferAsk

    member, offer = None, None
    if case == "stranger":
        member = MemberFactory(community=w.c)
    elif case == "own_offer":
        offer = OfferFactory(community=w.c, offerer=w.a, category=w.cat)
    elif case == "inactive":
        w.offer.status = "withdrawn"
        w.offer.save()
    elif case == "closed":
        w.need.status = "matched"
        w.need.save()
    elif case == "hidden":
        w.offer.moderation_hidden = True
        w.offer.save()
    elif case == "blocked":
        Block.objects.create(community=w.c, blocker=w.b, blocked=w.a, reason="")
    elif case == "elsewhere":
        offer = OfferFactory(community=w.c, offerer=w.b, category=CategoryFactory(community=w.c, name="Tutoring"))
    elif case == "unverified":
        w.a.user.verified_at = None
        w.a.user.save(update_fields=["verified_at"])
    elif case == "radius":
        _zip(w.a, MIDTOWN)
        _zip(w.b, SAN_FRANCISCO)
        w.offer.radius = 10
        w.offer.save()

    _ask(client, w, member=member, offer=offer)

    assert OfferAsk.objects.count() == 0
    assert Notification.objects.filter(type="match_requested").count() == 0


def test_an_ask_is_audited_once_with_ids_only(client, w):
    """M3: a proposal leaves an audit row; an ask now does too, keyed on the offer, ids only."""
    from apps.audit.models import AuditLog

    _ask(client, w)
    _ask(client, w)

    rows = AuditLog.objects.filter(action="create", resource_type="offer_ask", resource_id=w.offer.id)
    assert rows.count() == 1
    assert rows.get().details == {"need_id": str(w.need.id)}


def test_each_ask_button_names_the_neighbor_for_screen_readers(client, w):
    """M4: five identical "Ask this neighbor" buttons tell a screen reader nothing."""
    w.b.display_name = "Bea"
    w.b.save()
    w.offer.title = "Fix a fence"
    w.offer.save()

    body = _need_page(client, w, w.a)

    assert 'aria-label="Ask Bea about Fix a fence"' in body


def test_a_double_tap_shows_one_message(client, w):
    """M5: a second tap before the page renders used to queue "already asked" beside "Asked"."""
    _ask(client, w)
    _ask(client, w)

    body = _need_page(client, w, w.a)

    assert body.count("get a notice") == 1
    assert "already asked them" not in body

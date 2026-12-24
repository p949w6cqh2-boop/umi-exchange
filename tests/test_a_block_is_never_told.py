"""2026-12-24: "They aren't told", says the box beside the block button. This holds every page and answer to it.

A neighbor who has been blocked reads what anyone reads about a post that is gone. A coordinator keeps
seeing the board, so every page of theirs stays as it was, but for a phone or an email: there it reads as it
does for a neighbor who shares neither. Whoever made the block is told plainly what it does. The pair is still
never matched, and no contact is ever handed over."""

import re
from types import SimpleNamespace

import pytest
from django.contrib.admin.sites import site
from django.contrib.messages import get_messages
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.matches.models import Match, OfferAsk
from apps.moderation.models import Block
from apps.needs.models import Need
from apps.notifications.models import Notification
from apps.offers.models import Offer
from apps.tags.models import Tag
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

TAKEN = "This need is not accepting matches."
GONE = "This post is no longer available."


@pytest.fixture
def w():
    community = CommunityFactory(name="Harbor")
    category = CategoryFactory(community=community)
    here = {"community": community, "category": category}
    mabel = MemberFactory(community=community, display_name="Mabel")
    User.objects.filter(pk=mabel.user_id).update(phone="555-0100", email="mabel@example.org")
    mabel.user.refresh_from_db()
    cora = MemberFactory(community=community, role="coordinator", display_name="Cora")
    ben = MemberFactory(community=community, display_name="Ben")
    return SimpleNamespace(
        community=community,
        mabel=mabel,
        cora=cora,
        ben=ben,
        ask=NeedFactory(requester=mabel, title="A lift on Tuesday", contact_pref="any", **here),
        offer=OfferFactory(offerer=mabel, title="I can mend coats", contact_pref="any", **here),
        can_help={who: OfferFactory(offerer=who, title=f"{who.display_name} drives", **here) for who in (cora, ben)},
        asks={who: NeedFactory(requester=who, title=f"{who.display_name} has a hole", **here) for who in (cora, ben)},
    )


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _block(w, blocker, blocked):
    return Block.objects.create(community=w.community, blocker=blocker, blocked=blocked)


def _still(html):
    """The page without what changes on every load."""
    return re.sub(r'(name="csrfmiddlewaretoken" value|content|nonce|hx-headers)=(["\']).*?\2', r"\1", html)


def _page(member, name, w, post):
    return _still(_as(member).get(reverse(name, args=[w.community.slug, post.pk])).content.decode())


def _answer(response):
    """The whole of what the person gets back: the code, where they land, the words, and the ways on from there."""
    html = response.content.decode().replace("&#x27;", "'")
    refused = re.search(r'role="alert">(.*?)</p>(.*?)</div>', html, re.S)
    words, buttons = (refused[1], re.findall(r'href="([^"]+)"', refused[2])) if refused else ("", [])
    said = " ".join(str(m) for m in get_messages(response.wsgi_request))
    return response.status_code, response.get("Location"), words, said, buttons


def _propose(w, who, need, offer=None):
    data = {"need_id": str(need.pk), **({"offer_id": str(offer.pk)} if offer else {})}
    return _answer(_as(who).post(reverse("match-propose", args=[w.community.slug]), data))


def _ask(w, who, need, offer):
    data = {"need_id": str(need.pk), "offer_id": str(offer.pk)}
    return _answer(_as(who).post(reverse("match-ask", args=[w.community.slug]), data))


def _yes(w, who, match):
    return _answer(_as(who).post(reverse("match-update", args=[w.community.slug, match.pk]), {"status": "accepted"}))


# ── A coordinator who has been blocked ─────────────────────────


def _everywhere(w, member):
    """Every page of theirs that could show a neighbor or her posts, as they read it."""
    at = [w.community.slug]
    pages = {
        "the board": reverse("community-feed", args=at),
        "home": reverse("hub:community", args=at),
        "what's new on home": reverse("hub:pulse", args=at),
        "the one ask on home": reverse("hub:spotlight", args=at),
        "the dashboard": reverse("community-dashboard", args=at),
        "the reports": reverse("moderation:queue", args=at),
        "who did what": reverse("community-activity", args=at),
        "their own ask": reverse("need-detail", args=[*at, w.asks[member].pk]),
        "their own offer": reverse("offer-detail", args=[*at, w.can_help[member].pk]),
        "a neighbor's ask": reverse("need-detail", args=[*at, w.asks[w.ben].pk]),
        "a neighbor's offer": reverse("offer-detail", args=[*at, w.can_help[w.ben].pk]),
        "her ask": reverse("need-detail", args=[*at, w.ask.pk]),
        "her offer": reverse("offer-detail", args=[*at, w.offer.pk]),
        **{f"a match of hers, {m.status}": reverse("match-detail", args=[*at, m.pk]) for m in Match.objects.all()},
    }
    client, read = _as(member), {}
    for name, url in pages.items():
        response = client.get(url)
        assert response.status_code == 200, name
        read[name] = _still(response.content.decode())
    return read


@pytest.mark.parametrize("who_else", ["a whole board", "nobody but her"])
def test_every_page_of_theirs_stays_as_it_was(w, who_else):
    """On a full board, and with hers the only ask on it. Everyone here has an email: whom to go and tell in person
    has a rule of its own (apps/matches/waiting.py)."""
    User.objects.filter(pk=w.ben.user_id).update(email="ben@example.org")
    here = {"community": w.community, "category": w.ask.category}
    if who_else == "a whole board":
        met = NeedFactory(requester=w.mabel, title="Hang a door", status="matched", contact_pref="in_app", **here)
        MatchFactory(
            need=met, offer=w.can_help[w.ben], proposed_by=w.ben, status="accepted", accepted_at=timezone.now()
        )
        MatchFactory(need=w.asks[w.ben], offer=w.offer, proposed_by=w.mabel)
    else:
        Need.objects.filter(pk__in=[ask.pk for ask in w.asks.values()]).update(status="fulfilled")
    for post in (w.ask, w.offer):
        type(post).objects.filter(pk=post.pk).update(contact_pref="in_app")
    before = _everywhere(w, w.cora)
    hers = [name for name, page in before.items() if "Mabel" in page or w.ask.title in page or w.offer.title in page]
    assert {"the board", "home", "what's new on home", "the one ask on home", "their own offer"} <= set(hers), "control"
    _block(w, w.mabel, w.cora)
    after = _everywhere(w, w.cora)
    assert [name for name in before if after[name] != before[name]] == []


def test_a_neighbor_who_coordinates_nothing_stops_seeing_her_everywhere_as_before(w):
    before = _as(w.ben).get(reverse("hub:community", args=[w.community.slug])).content.decode()
    assert "A lift on Tuesday" in before, "control"
    _block(w, w.mabel, w.ben)
    for name in ("hub:community", "hub:pulse", "hub:spotlight", "community-feed"):
        page = _as(w.ben).get(reverse(name, args=[w.community.slug])).content.decode()
        assert "Mabel" not in page and "A lift on Tuesday" not in page, name


@pytest.mark.parametrize("name", ["hub:community", "hub:pulse", "hub:spotlight"])
def test_a_coordinator_who_made_the_block_is_not_shown_them_on_home(w, name):
    assert "A lift on Tuesday" in _as(w.cora).get(reverse(name, args=[w.community.slug])).content.decode(), "control"
    _block(w, w.cora, w.mabel)
    assert "A lift on Tuesday" not in _as(w.cora).get(reverse(name, args=[w.community.slug])).content.decode()


def test_the_servers_own_log_leaves_it_out_for_whoever_it_is_about(w):
    for name in ("block", "unblock"):
        _as(w.mabel).post(reverse(f"moderation:{name}", args=[w.community.slug]), {"blocked_id": str(w.cora.pk)})
    log = site.get_model_admin(AuditLog)

    def reads(member):
        User.objects.filter(pk=member.user_id).update(is_staff=True, is_superuser=True)
        request = RequestFactory().get("/")
        request.user = User.objects.get(pk=member.user_id)
        said = log.changelist_view(request).context_data["subtitle"]
        return said, set(
            log.get_queryset(request).filter(action__startswith="member.").values_list("action", flat=True)
        )

    said, rows = reads(w.cora)
    assert rows == set() and said == "Any report or block about you is left out here."
    assert reads(w.ben) == (said, {"member.blocked", "member.unblocked"}), "everyone else reads the same words"


@pytest.mark.parametrize("name, post", [("need-detail", "ask"), ("offer-detail", "offer")])
def test_their_page_reads_as_it_does_for_a_neighbor_who_shares_no_phone_or_email(w, name, post):
    post = getattr(w, post)
    before = _page(w.cora, name, w, post)
    assert "555-0100" in before and "mabel@example.org" in before, "control: coordinators see it"
    type(post).objects.filter(pk=post.pk).update(contact_pref="in_app")
    shares_nothing = _page(w.cora, name, w, post)
    type(post).objects.filter(pk=post.pk).update(contact_pref="any")
    seen = AuditLog.objects.filter(action__endswith="contact_disclosed").count()
    _block(w, w.mabel, w.cora)
    assert _page(w.cora, name, w, post) == shares_nothing
    assert "Mabel" in shares_nothing and "No phone or email is shared here." in shares_nothing
    assert AuditLog.objects.filter(action__endswith="contact_disclosed").count() == seen, "nothing was handed over"


@pytest.mark.parametrize("name, post", [("need-detail", "ask"), ("offer-detail", "offer")])
def test_so_does_the_page_of_someone_who_has_left(w, name, post):
    type(w.mabel).objects.filter(pk=w.mabel.pk).update(is_active=False, left_at=timezone.now())
    before = _page(w.cora, name, w, getattr(w, post))
    assert "Contact details open on the match page" in before, "the box every neighbor sees, not a coordinator's"
    assert not AuditLog.objects.filter(action__endswith="contact_disclosed").exists(), "so there is nothing to log"
    _block(w, w.mabel, w.cora)
    assert _page(w.cora, name, w, getattr(w, post)) == before


@pytest.mark.parametrize("missing", ["the tag it asks for", "an offer that is still up", "one they set up before"])
def test_whatever_else_is_in_the_way_is_said_first_with_or_without_a_block(w, missing):
    """An answer that skipped ahead would give it away: only a taken ask answers for a block."""
    if missing == "the tag it asks for":
        type(w.ask.category).objects.filter(pk=w.ask.category_id).update(
            required_tag=Tag.objects.create(community=w.community, slug="driver", label="Driver")
        )
    elif missing == "an offer that is still up":
        Offer.objects.filter(pk=w.can_help[w.cora].pk).update(status="expired")
    else:
        MatchFactory(need=w.ask, offer=w.can_help[w.cora], proposed_by=w.cora)
    matches = Match.objects.count()
    before = _propose(w, w.cora, w.ask, w.can_help[w.cora])
    assert TAKEN not in before[3] and Match.objects.count() == matches, "control"
    _block(w, w.mabel, w.cora)
    assert _propose(w, w.cora, w.ask, w.can_help[w.cora]) == before


@pytest.mark.parametrize("with_offer", [True, False])
def test_offering_help_there_ends_as_it_does_on_an_ask_that_was_just_taken(w, with_offer):
    offer = w.can_help[w.cora] if with_offer else None
    Need.objects.filter(pk=w.ask.pk).update(status="matched")
    taken = _propose(w, w.cora, w.ask, offer)
    assert TAKEN in taken[3], "control"
    Need.objects.filter(pk=w.ask.pk).update(status="open")
    _block(w, w.mabel, w.cora)
    assert _propose(w, w.cora, w.ask, offer) == taken
    assert not Match.objects.exists() and not Notification.objects.filter(recipient=w.mabel.user).exists()


def test_asking_about_their_offer_ends_as_it_does_on_one_that_was_just_taken(w):
    Offer.objects.filter(pk=w.offer.pk).update(status="expired")
    taken = _ask(w, w.cora, w.asks[w.cora], w.offer)
    assert "That offer is no longer available." in taken[3], "control"
    Offer.objects.filter(pk=w.offer.pk).update(status="active")
    _block(w, w.mabel, w.cora)
    assert _ask(w, w.cora, w.asks[w.cora], w.offer) == taken
    assert not OfferAsk.objects.exists() and not Notification.objects.exists()


@pytest.mark.parametrize("in_the_way", ["it is another kind of help", "they have asked before"])
def test_and_whatever_else_is_in_the_way_of_asking_is_said_first(w, in_the_way):
    if in_the_way == "it is another kind of help":
        Offer.objects.filter(pk=w.offer.pk).update(category=CategoryFactory(community=w.community, name="Tutoring"))
    else:
        OfferAsk.objects.create(need=w.asks[w.cora], offer=w.offer)
    before = _ask(w, w.cora, w.asks[w.cora], w.offer)
    assert "no longer available" not in before[2] + before[3], "control"
    _block(w, w.mabel, w.cora)
    assert _ask(w, w.cora, w.asks[w.cora], w.offer) == before


def test_nor_can_they_set_up_a_match_for_the_one_who_blocked_them(w):
    _block(w, w.mabel, w.cora)
    assert TAKEN in _propose(w, w.cora, w.ask, w.can_help[w.ben])[3]
    assert TAKEN in _propose(w, w.cora, w.asks[w.ben], w.offer)[3]
    assert not Match.objects.exists() and not Notification.objects.exists()


# ── Anyone who has been blocked, from a page they had open ─────


@pytest.mark.parametrize("with_offer", [True, False])
def test_offering_help_ends_as_it_does_on_a_post_that_is_gone(w, with_offer):
    offer = w.can_help[w.ben] if with_offer else None
    Need.objects.filter(pk=w.ask.pk).update(moderation_hidden=True)
    gone = _propose(w, w.ben, w.ask, offer)
    assert gone[0] == 404 and gone[2] == GONE, "control"
    Need.objects.filter(pk=w.ask.pk).update(moderation_hidden=False)
    _block(w, w.mabel, w.ben)
    assert _propose(w, w.ben, w.ask, offer) == gone
    assert not Match.objects.exists() and not Notification.objects.exists()


def test_so_does_asking_about_their_offer(w):
    Offer.objects.filter(pk=w.offer.pk).update(moderation_hidden=True)
    gone = _ask(w, w.ben, w.asks[w.ben], w.offer)
    assert gone[0] == 404 and gone[2] == GONE, "control"
    Offer.objects.filter(pk=w.offer.pk).update(moderation_hidden=False)
    _block(w, w.mabel, w.ben)
    assert _ask(w, w.ben, w.asks[w.ben], w.offer) == gone
    assert not OfferAsk.objects.exists() and not Notification.objects.exists()


def test_and_so_does_saying_yes(w):
    match = MatchFactory(need=w.asks[w.ben], offer=w.offer, proposed_by=w.mabel)
    Offer.objects.filter(pk=w.offer.pk).update(moderation_hidden=True)
    gone = _yes(w, w.ben, match)
    assert gone[0] == 409 and gone[2] == GONE, "control"
    Offer.objects.filter(pk=w.offer.pk).update(moderation_hidden=False)
    _block(w, w.mabel, w.ben)
    assert _yes(w, w.ben, match) == gone
    match.refresh_from_db()
    assert match.status == "proposed" and match.accepted_at is None


def test_an_offer_that_is_not_yours_gets_one_answer_whoever_owns_it(w):
    before = _propose(w, w.ben, w.asks[w.cora], w.offer)
    assert before[2] == "You can only propose an offer you own."
    _block(w, w.mabel, w.ben)
    assert _propose(w, w.ben, w.asks[w.cora], w.offer) == before


# ── Whoever made it ────────────────────────────────────────────


@pytest.mark.parametrize("both_ways", [False, True], ids=["only they did", "each did, and reads only about their own"])
def test_whoever_made_the_block_is_told_what_it_does(w, both_ways):
    match = MatchFactory(need=w.asks[w.ben], offer=w.offer, proposed_by=w.mabel)
    _block(w, w.ben, w.mabel)
    if both_ways:
        _block(w, w.mabel, w.ben)
    assert "You blocked a neighbor in this match, so you can't set it up." in _propose(w, w.ben, w.ask)[2]
    assert "You blocked this neighbor, so nothing was sent." in _ask(w, w.ben, w.asks[w.ben], w.offer)[2]
    assert "You blocked this neighbor, so this match can't go ahead." in _yes(w, w.ben, match)[2]
    assert not OfferAsk.objects.exists() and Match.objects.get().status == "proposed"


def test_a_coordinator_who_made_it_reads_it_on_the_ask(w):
    _block(w, w.cora, w.mabel)
    page = _page(w.cora, "need-detail", w, w.ask).replace("&#x27;", "'")
    assert "You blocked Mabel, so the two of you can't be matched." in page
    assert "555-0100" not in page and "mabel@example.org" not in page
    assert reverse("match-propose", args=[w.community.slug]) not in page

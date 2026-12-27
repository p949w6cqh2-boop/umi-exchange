"""Key 682 (2026-12-26): two weeks after a match is done, its page stops showing how to reach each other. A number or
an address that came after it was done isn't shown there at all.

There is no timed job. The page works it out each time it opens, so a job that never ran can't leave a number showing.
"""

import re
from datetime import timedelta
from html import unescape
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import strip_tags

from apps.accounts.models import User
from apps.accounts.verification import make_email_token
from apps.audit.models import AuditLog
from apps.communities.models import Vouch
from apps.matches.models import Match
from apps.matches.sharing import sharing_for
from apps.moderation.models import Block
from apps.needs.models import Need
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, UserFactory

pytestmark = pytest.mark.django_db

ADA, BEN = ("555-0101", "ada@example.org"), ("555-0102", "ben@example.org")
CLOSED = "Contact details for this match have closed. That happens two weeks after it's done."
NEW = "555-0199"


@pytest.fixture
def world():
    """Ada asked and Ben helped. Each shares a phone and an email. Cora coordinates and vouched for Ben. Cal is a
    neighbor who isn't in it."""
    community = CommunityFactory()
    people = {
        name.lower(): MemberFactory(community=community, display_name=name, role=role)
        for name, role in (("Cora", "coordinator"), ("Ada", "member"), ("Ben", "member"), ("Cal", "member"))
    }
    for who, (phone, email) in (("ada", ADA), ("ben", BEN)):
        _account(people[who], phone=phone, email=email, email_confirmed_at=timezone.now() - timedelta(days=900))
    Vouch.objects.create(community=community, user=people["ben"].user, vouched_by=people["cora"].user)
    need = NeedFactory(
        community=community,
        category=CategoryFactory(community=community),
        requester=people["ada"],
        contact_pref="any",
        title="A lift on Tuesday",
    )
    match = MatchFactory(need=need, offer=None, proposed_by=people["ben"], helper_contact_pref="any")
    match.transition_to("accepted")
    return SimpleNamespace(community=community, match=match, **people)


def _account(member, **fields):
    User.objects.filter(pk=member.user_id).update(**fields)
    member.user.refresh_from_db()


def _done(w, **ago):
    """Marked done, that long ago."""
    match = Match.objects.get(pk=w.match.pk)
    match.transition_to("fulfilled")
    when = timezone.now() - timedelta(**ago)
    Match.objects.filter(pk=match.pk).update(fulfilled_at=when)
    return when


def _page(w, who):
    """The page as they get it, without what changes on every load."""
    client = Client()
    client.force_login(User.objects.get(pk=getattr(w, who).user_id))
    page = client.get(reverse("match-detail", args=[w.community.slug, w.match.pk]))
    assert page.status_code == 200
    html = page.content.decode().split("<main", 1)[1].split("</main>", 1)[0]
    return re.sub(r'(name="csrfmiddlewaretoken" value|nonce)=(["\']).*?\2', r"\1", html)


def _reads(w, who):
    return " ".join(unescape(strip_tags(_page(w, who))).split())


# ── how long ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "ago, there",
    [
        ({"minutes": 1}, True),
        ({"days": 13, "hours": 23}, True),
        ({"days": 14, "minutes": 1}, False),
        ({"days": 400}, False),
    ],
    ids=["just now", "almost two weeks", "two weeks", "last year"],
)
def test_it_is_there_for_two_weeks_and_then_it_is_not(world, ago, there):
    _done(world, **ago)
    for who, theirs in (("ada", BEN), ("ben", ADA), ("cora", ADA + BEN)):
        page = _reads(world, who)
        assert [way in page for way in theirs] == [there] * len(theirs), who


def test_a_match_that_is_still_on_keeps_it(world):
    long_ago = timezone.now() - timedelta(days=400)
    Match.objects.filter(pk=world.match.pk).update(proposed_at=long_ago, accepted_at=long_ago)
    assert ADA[0] in _reads(world, "ben") and BEN[0] in _reads(world, "ada")


def test_one_with_no_date_on_it_shows_nothing(world):
    """There is no telling how old it is."""
    _done(world, days=1)
    Match.objects.filter(pk=world.match.pk).update(fulfilled_at=None)
    assert ADA[0] not in _reads(world, "ben") and CLOSED in _reads(world, "ben")


# ── what the page says about it ────────────────────────────────


def test_they_know_before_anybody_marks_it_done(world):
    assert "Contact details close two weeks after it's marked done." in _reads(world, "ada")
    assert "Contact details close two weeks after it's marked done." in _reads(world, "ben")
    Match.objects.filter(pk=world.match.pk).update(status="proposed")
    Need.objects.filter(pk=world.match.need_id).update(status="open")
    before = _reads(world, "ada")
    assert (
        "sees your contact details once you have both said yes, and until two weeks after it's marked done." in before
    )


def test_then_it_says_until_which_day(world):
    day = date_format(timezone.localtime(_done(world, days=3) + timedelta(days=14)), "F j")
    until = f"This match is done, so contact details close here on {day}."
    for who in ("ada", "ben"):
        assert f"{until} If you'd both like to stay in touch, ask each other before then." in _reads(world, who)
    assert until in _reads(world, "cora") and "stay in touch" not in _reads(world, "cora")


def test_and_after_that_day_that_they_have_closed(world):
    _done(world, days=15)
    for who in ("ada", "ben", "cora"):
        page = _reads(world, who)
        assert CLOSED in page and "You're connected" not in page, who
    assert CLOSED not in _reads(world, "cal"), "it was never open to a neighbor who isn't in it"


def test_someone_who_shares_theirs_knows_until_when_even_if_they_see_only_a_name(world):
    Match.objects.filter(pk=world.match.pk).update(helper_contact_pref="in_app")
    _done(world, days=3)
    page = _reads(world, "ada")
    assert "There's no phone or email for Ben here" in page and "contact details close here on" in page
    assert "stay in touch" not in page, "with nothing to ask them with"


# ── a number or an address that came later ─────────────────────


@pytest.mark.parametrize("who_reads", ["ben", "cora"])
def test_a_number_changed_since_is_nobodys_business(world, who_reads):
    """The page reads as it does for anyone who shares no phone. It never says that they changed it."""
    _done(world, days=3)
    Need.objects.filter(pk=world.match.need_id).update(contact_pref="email")
    shares_no_phone = _page(world, who_reads)
    Need.objects.filter(pk=world.match.need_id).update(contact_pref="any")
    assert ADA[0] in _page(world, who_reads), "control"

    world.ada.user.phone = NEW
    world.ada.user.save()
    page = _page(world, who_reads)
    assert NEW not in page and ADA[0] not in page and ADA[1] in page
    assert page == shares_no_phone


def test_nor_is_an_address(world):
    _done(world, days=3)
    _account(world.ada, email="new@example.org", email_confirmed_at=timezone.now())
    page = _reads(world, "ben")
    assert "new@example.org" not in page and ADA[0] in page


def test_opening_the_same_link_twice_is_not_a_new_address(world):
    """The page goes by the day an address was shown to be theirs. The link in a first email works for two days."""
    first = world.ada.user.email_confirmed_at
    page = Client().get(reverse("verify-email", args=[make_email_token(world.ada.user)]))
    assert page.status_code == 302
    assert User.objects.get(pk=world.ada.user_id).email_confirmed_at == first

    _account(world.ada, email_confirmed_at=None)
    Client().get(reverse("verify-email", args=[make_email_token(world.ada.user)]))
    assert User.objects.get(pk=world.ada.user_id).email_confirmed_at > first, "control"


def test_while_a_match_is_on_a_new_number_is_what_they_need(world):
    world.ada.user.phone = NEW
    world.ada.user.save()
    assert NEW in _reads(world, "ben")
    _done(world, minutes=-1)
    assert NEW in _reads(world, "ben"), "it was theirs before the match was done"


@pytest.mark.parametrize("fields", [None, ["phone"], ["phone", "phone_confirmed_at"]], ids=["all", "phone", "proven"])
def test_an_account_knows_when_its_number_came(fields):
    user = UserFactory(phone="555-0101")
    assert user.phone_changed_at is None, "the one they joined with"
    user.save()
    assert User.objects.get(pk=user.pk).phone_changed_at is None

    before = timezone.now()
    user.phone = NEW
    if fields and len(fields) == 2:
        user.phone_confirmed_at = timezone.now()
    user.save(**({"update_fields": fields} if fields else {}))
    user = User.objects.get(pk=user.pk)
    assert user.phone == NEW and before <= user.phone_changed_at <= timezone.now()

    user.phone = ""
    user.save()
    assert User.objects.get(pk=user.pk).phone_changed_at is None, "and nothing about one that is gone"


# ── what must not change ───────────────────────────────────────


@pytest.mark.parametrize("ago", [3, 15], ids=["while it is open", "once it has closed"])
def test_it_never_tells_on_a_block(world, ago):
    """Whoever was blocked reads what they'd read about a neighbor who shares only a name, on an ask that a
    coordinator took down. (That is why it can't be opened from here any more.)"""
    _done(world, days=ago)
    ask = Need.objects.filter(pk=world.match.need_id)
    ask.update(contact_pref="in_app", moderation_hidden=True)
    nothing_to_do_with_a_block = _page(world, "ben")
    ask.update(contact_pref="any", moderation_hidden=False)
    assert _page(world, "ben") != nothing_to_do_with_a_block, "control"
    Block.objects.create(community=world.community, blocker=world.ada, blocked=world.ben)
    assert _page(world, "ben") == nothing_to_do_with_a_block


def test_whoever_made_the_block_reads_that_nothing_shows_and_not_when_it_closes(world):
    Block.objects.create(community=world.community, blocker=world.ada, blocked=world.ben)
    page = _reads(world, "ada")
    assert "This page no longer shows either of you the other's phone or email." in page
    assert "two weeks" not in page


def test_what_was_shared_on_the_page_ends_with_it(world):
    Need.objects.filter(pk=world.match.need_id).update(contact_pref="in_app")
    Match.objects.filter(pk=world.match.pk).update(asker_shares="phone")
    _done(world, days=3)
    assert ADA[0] in _reads(world, "ben") and "You chose to share your phone number" in _reads(world, "ada")
    Match.objects.filter(pk=world.match.pk).update(fulfilled_at=timezone.now() - timedelta(days=15))
    assert ADA[0] not in _reads(world, "ben")
    page = _reads(world, "ada")
    assert "You chose to share" not in page and "Stop sharing" not in page, "there is nothing left to stop"
    assert sharing_for(Match.objects.get(pk=world.match.pk), world.ada) is None

    client = Client()
    client.force_login(world.ada.user)
    again = client.post(reverse("match-share", args=[world.community.slug, world.match.pk]), {"share": "phone"})
    assert again.status_code == 409 and "nothing was saved" in again.content.decode()


def test_nobody_is_written_down_as_having_read_what_they_did_not_get(world):
    reads = AuditLog.objects.filter(resource_type="match_contact")
    _done(world, days=3)
    _page(world, "ben")
    assert reads.count() == 1, "control"
    Match.objects.filter(pk=world.match.pk).update(fulfilled_at=timezone.now() - timedelta(days=15))
    _page(world, "ben")
    assert reads.count() == 1

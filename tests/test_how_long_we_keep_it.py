"""Key 696 (2026-12-26): the privacy page said "what you share has an expiry date". A name on someone's behalf does. An
email, a phone number and the words in a post don't: they stay until somebody asks. So the page says which is which, and
each line of it is held to the code here.
"""

import re
from datetime import timedelta
from html import unescape
from importlib import import_module
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.matches.models import CONTACT_STAYS
from apps.matches.still_on import ASK_AFTER
from apps.matches.tasks import expire_stale_proposals
from apps.needs.models import Need
from apps.needs.tasks import expire_stale_needs, shred_aged_need_pii
from apps.offers.models import Offer
from apps.offers.tasks import expire_stale_offers
from tests.conftest import CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

pytestmark = pytest.mark.django_db

REPO = Path(__file__).resolve().parents[1]
YOU = "Your name, email, phone number and ZIP code"
WORDS = "The words in your asks and offers"
REACH = "How to reach you, on a match in your own community"


def _plain(html):
    return " ".join(unescape(strip_tags(html)).split())


def _page():
    return Client().get(reverse("privacy")).content.decode()


def _schedule():
    """{what: (kept, then)}, as the page's own table has it."""
    rows = re.findall(r"<tr>(.*?)</tr>", _page(), re.DOTALL)
    cells = [[_plain(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)] for row in rows]
    return {what: (kept, then) for what, kept, then in cells}


def test_it_no_longer_says_that_everything_you_share_runs_out():
    words = _plain(_page())
    assert "expiry date" not in words
    assert "you choose what to share, and the schedule below says how long we keep it." in words


def test_the_schedule_starts_with_what_a_neighbor_gives_us():
    schedule = _schedule()
    assert list(schedule)[:3] == [YOU, WORDS, REACH]
    assert schedule[YOU] == ("until you change them, or ask us to erase you", "erased within 30 days of asking")
    assert schedule[WORDS] == (
        "until you ask us to erase you, even after they leave the board",
        "erased within 30 days of asking. If you delete an ask or offer that nobody answered, its words go right away",
    )
    assert schedule[REACH] == (
        "until two weeks after the match is marked done",
        "the match page stops showing it. If nobody marks it done, we ask you both after a month. "
        "What your neighbor wrote down stays with them",
    )


def test_a_posts_words_do_stay_after_it_leaves_the_board():
    community = CommunityFactory()
    long_ago = timezone.now() - timedelta(days=800)
    ask = NeedFactory(community=community, title="A lift to dialysis", description="Tuesdays, from the old mill")
    offer = OfferFactory(community=community, title="Soup on Fridays", description="I can bring it over")
    for post in (ask, offer):
        type(post).objects.filter(pk=post.pk).update(expires_at=long_ago, updated_at=long_ago)
    for daily in (expire_stale_needs, expire_stale_offers, expire_stale_proposals, shred_aged_need_pii):
        daily()
    ask.refresh_from_db()
    offer.refresh_from_db()
    assert (ask.status, offer.status) == ("expired", "expired"), "control: both ran out"
    assert (ask.title, ask.description) == ("A lift to dialysis", "Tuesdays, from the old mill")
    assert (offer.title, offer.description) == ("Soup on Fridays", "I can bring it over")


@pytest.mark.parametrize("answered", [False, True])
@pytest.mark.parametrize("kind", ["need", "offer"])
def test_deleting_one_that_nobody_answered_takes_its_words(kind, answered):
    community = CommunityFactory()
    owner, neighbor = (MemberFactory(community=community) for _ in range(2))
    ask = NeedFactory(community=community, requester=owner if kind == "need" else neighbor)
    offer = OfferFactory(community=community, offerer=owner if kind == "offer" else neighbor)
    if answered:
        match = MatchFactory(need=ask, offer=offer, proposed_by=neighbor)
        match.transition_to("accepted")
        match.transition_to("fulfilled")
    page = Client()
    page.force_login(owner.user)
    post = ask if kind == "need" else offer
    page.post(reverse(f"{kind}-delete", args=[community.slug, post.pk]))
    assert {"need": Need, "offer": Offer}[kind].objects.filter(pk=post.pk).exists() is answered


def test_the_pages_name_the_lengths_of_time_the_code_keeps():
    """Change either number and this names every page that has to change with it."""
    spoken = {timedelta(weeks=2): "two weeks", timedelta(days=30): "a month"}
    contact, ask = spoken.get(CONTACT_STAYS), spoken.get(ASK_AFTER)
    said_in = {
        "templates/pages/privacy.html": (contact, ask),
        "templates/pages/terms.html": (contact,),
        "templates/matches/detail.html": (contact,),
        "templates/matches/_when_contact_closes.html": (contact,),
        "templates/matches/_share_here.html": (contact,),
        "templates/components/_contact_info_box.html": (contact,),
        "apps/matches/views.py": (ask,),
        "docs/privacy-retention.md": (contact, ask),
    }
    wrong = [
        f"{path} doesn't say {words!r}"
        for path, both in said_in.items()
        for words in both
        if words is None or words not in " ".join((REPO / path).read_text().split())
    ]
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize(
    "what, said, module, name, length",
    [
        (
            '"On behalf of" names on fulfilled or expired requests',
            "12 months",
            "apps.needs.tasks",
            "NEED_PII_RETENTION_DAYS",
            365,
        ),
        ("Casework notes (closed cases)", "seven years", "apps.casework.tasks", "CASE_RETENTION_DAYS", 2555),
        (
            "Contact details exchanged across communities",
            "until fulfilled + 72 hours",
            "apps.federation.outbox",
            "CONTACT_GRACE_HOURS",
            72,
        ),
    ],
)
def test_a_number_that_erases_is_the_one_the_page_promises(what, said, module, name, length):
    """The number itself, not a word about it: what a slip here erases never comes back."""
    assert _schedule()[what][0] == said, "the page changed: change the number here and in the code with it"
    assert getattr(import_module(module), name) == length

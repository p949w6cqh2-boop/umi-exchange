"""Key 641 (2026-12-25): on the match page, one of the two can share a phone number or an email with the other.

An ask or an offer says how its owner can be reached before they know who will answer, and neither can be edited.
So two neighbors could both say yes and be left with only each other's name. What someone adds here is for the
other person and this match alone. Four things hold it: no coordinator is shown it, the next helper never gets it,
a helper this community hasn't vouched for never gets an asker's, and a block always wins without being told."""

import re
from html import unescape
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.audit.models import AuditLog
from apps.communities.models import Vouch
from apps.matches.models import Match
from apps.moderation.models import Block, Flag
from apps.needs.models import Need
from apps.notifications.models import Notification
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory, OfferFactory

User = get_user_model()
pytestmark = pytest.mark.django_db

PHONES = {"Cora": "555-0100", "Ada": "555-0101", "Ben": "555-0102", "Cal": "555-0103"}
SAVED = "Saved for this match."
NOT_NOW = "That can't be shared on this match now, so nothing was saved."


@pytest.fixture
def world():
    """Cora coordinates. Ada asked, Ben helps and is vouched for. Each has a phone and a confirmed email, and
    each picked "Through a coordinator", so all the two of them have is a name."""
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    people = {}
    for name, role in (("Cora", "coordinator"), ("Ada", "member"), ("Ben", "member"), ("Cal", "member")):
        member = MemberFactory(community=community, display_name=name, role=role)
        _account(member, phone=PHONES[name], email=f"{name.lower()}@example.org", email_confirmed_at=timezone.now())
        people[name.lower()] = member
    for helper in (people["ben"], people["cal"]):
        Vouch.objects.create(community=community, user=helper.user, vouched_by=people["cora"].user)
    return SimpleNamespace(community=community, category=category, **people)


def _account(member, **fields):
    User.objects.filter(pk=member.user_id).update(**fields)
    member.user.refresh_from_db()


def _connected(w, asker_picked="in_app", helper_picked="in_app", *, with_offer=False, status="accepted"):
    need = NeedFactory(
        community=w.community,
        category=w.category,
        requester=w.ada,
        contact_pref=asker_picked,
        title="A lift on Tuesday",
    )
    if with_offer:
        offer = OfferFactory(community=w.community, category=w.category, offerer=w.ben, contact_pref=helper_picked)
        match = MatchFactory(need=need, offer=offer, proposed_by=w.ben, status="proposed")
    else:
        match = MatchFactory(
            need=need, offer=None, proposed_by=w.ben, status="proposed", helper_contact_pref=helper_picked
        )
    if status == "expired":
        match.transition_to("expired")
    elif status != "proposed":
        match.transition_to("accepted")
        if status != "accepted":
            match.transition_to(status)
    return match


def _as(member):
    client = Client()
    client.force_login(member.user)
    return client


def _html(member, match):
    page = _as(member).get(reverse("match-detail", args=[match.need.community.slug, match.pk]))
    assert page.status_code == 200
    return page.content.decode().split("<main", 1)[1].split("</main>", 1)[0]


def _reads(member, match):
    return " ".join(unescape(strip_tags(_html(member, match))).split())


def _still(html):
    """The page without what changes on every load."""
    return re.sub(r'(name="csrfmiddlewaretoken" value|content|nonce|hx-headers)=(["\']).*?\2', r"\1", html)


def _buttons(member, match):
    """What the page lets this person press: the ways they could share, and "stop"."""
    url = reverse("match-share", args=[match.need.community.slug, match.pk])
    forms = re.findall(rf'<form[^>]*action="{re.escape(url)}".*?</form>', _html(member, match), re.S)
    return [re.search(r'name="share" value="(\w+)"', form)[1] for form in forms]


def _press(member, match, what):
    """Press it, whether or not the page shows it: an old page and a hand-made request look the same from here."""
    url = reverse("match-share", args=[match.need.community.slug, match.pk])
    return _as(member).post(url, {"share": what})


def _answer(response):
    said = [str(message) for message in get_messages(response.wsgi_request)]
    return response.status_code, response.get("Location"), said, _still(response.content.decode())


def _saved(match):
    return Match.objects.values_list("asker_shares", "helper_shares").get(pk=match.pk)


# ── what it is for ────────────────────────────────────────────────────────


@pytest.mark.parametrize("with_offer", [False, True], ids=["volunteered", "from their offer"])
@pytest.mark.parametrize("who, other", [("ada", "ben"), ("ben", "ada")])
def test_someone_who_shared_nothing_can_share_a_phone_number_with_the_other_person(world, who, other, with_offer):
    one, two = getattr(world, who), getattr(world, other)
    match = _connected(world, with_offer=with_offer)
    number = PHONES[one.display_name]
    assert number not in _reads(two, match), "setup: they have only a name"
    assert _buttons(one, match) == ["phone", "email"]

    response = _press(one, match, "phone")

    assert response.status_code == 302 and response["Location"].endswith(f"/matches/{match.pk}/")
    assert _answer(response)[2] == [SAVED]
    assert f"Phone: {number}" in _reads(two, match)
    assert one.user.email not in _reads(two, match), "only what was picked"


def test_each_can_be_shared_and_both_can(world):
    match = _connected(world)
    _press(world.ben, match, "email")
    ada = _reads(world.ada, match)
    assert "ben@example.org" in ada and PHONES["Ben"] not in ada
    assert _buttons(world.ben, match) == ["stop", "phone"], "the other one is still there to share"

    _press(world.ben, match, "phone")
    ada = _reads(world.ada, match)
    assert "ben@example.org" in ada and PHONES["Ben"] in ada
    assert _buttons(world.ben, match) == ["stop"]


@pytest.mark.parametrize("picked, left", [("email", ["phone"]), ("phone", ["email"]), ("any", [])])
def test_it_adds_to_what_the_post_already_shares_and_takes_nothing_away(world, picked, left):
    match = _connected(world, helper_picked=picked)
    before = _reads(world.ada, match)
    assert _buttons(world.ben, match) == left
    for way in left:
        _press(world.ben, match, way)
    after = _reads(world.ada, match)
    assert "ben@example.org" in after and PHONES["Ben"] in after
    assert before != after or not left


def test_the_page_offers_only_what_would_reach_them(world):
    """An email nobody has confirmed may be somebody else's."""
    match = _connected(world)
    _account(world.ben, email_confirmed_at=None)
    assert _buttons(world.ben, match) == ["phone"]
    assert _answer(_press(world.ben, match, "email"))[0] == 409
    assert _saved(match) == (None, None)


def test_the_words_say_who_it_goes_to_and_show_the_number_before_it_goes(world):
    match = _connected(world)
    words = _reads(world.ben, match)
    assert "You can share your phone number or email with Ada on this match. It goes to nobody else." in words
    assert "Share your phone number with Ada?" in words
    later = (
        "for this match only, until two weeks after it's marked done. You can stop sooner, but Ada may have "
        "written it down."
    )
    assert f"That's {PHONES['Ben']}, {later}" in words and f"That's ben@example.org, {later}" in words

    _press(world.ben, match, "phone")
    words = _reads(world.ben, match)
    assert "You chose to share your phone number with Ada on this match." in words
    assert "You can stop, but they may already have it." in words
    assert "You can share your email with Ada on this match too. It goes to nobody else." in words


@pytest.mark.parametrize("who, other", [("ada", "ben"), ("ben", "ada")])
def test_afterwards_the_page_no_longer_says_they_see_only_a_name(world, who, other):
    """And it doesn't name the coordinators, who see what a post shares and not this."""
    one, two = getattr(world, who), getattr(world, other)
    match = _connected(world, **{"asker_picked" if other == "ada" else "helper_picked": "any"})
    only_a_name = f"{two.display_name} sees only your name, so they can't call or write to you here."
    assert only_a_name in _reads(one, match)
    _press(one, match, "phone")
    words = _reads(one, match)
    assert only_a_name not in words
    assert "Contact details are open below, shared between the two of you. Reach out" in words


def test_the_box_above_never_seems_to_say_that_nothing_was_shared(world):
    """It said "No phone or email is shared here", meaning the other person's, right above "You chose to share"."""
    match = _connected(world)
    _press(world.ada, match, "phone")
    ada = _reads(world.ada, match)
    assert "There's no phone or email for Ben here. A coordinator can pass a message along." in ada
    assert "You shared yours, so Ben may reach out to you." in ada
    assert "is shared here" not in ada and "If you shared" not in ada


def test_someone_with_nothing_on_their_account_is_told_what_would_help(world):
    """The usual newcomer: no email, and no phone number either."""
    match = _connected(world)
    _account(world.ben, phone="", email_confirmed_at=None)
    assert _buttons(world.ben, match) == []
    words = _reads(world.ben, match)
    assert "We don't have a phone number or a confirmed email for you." in words
    assert "Add one in settings, and you can share it with Ada here." in words
    assert reverse("account-settings") in _html(world.ben, match)
    _account(world.ben, phone=PHONES["Ben"])
    assert _buttons(world.ben, match) == ["phone"]


# ── who never gets it ─────────────────────────────────────────────────────


def test_sharing_with_one_helper_is_not_sharing_with_the_next(world):
    """An ask goes back on the board after a cancel. What was shared stays with the match it was shared on."""
    first = _connected(world)
    _press(world.ada, first, "phone")
    assert PHONES["Ada"] in _reads(world.ben, first), "control: Ben sees it"

    slug = world.community.slug
    _as(world.ada).post(reverse("match-update", args=[slug, first.pk]), {"status": "cancelled"})
    _as(world.cal).post(
        reverse("match-propose", args=[slug]), {"need_id": str(first.need_id), "contact_pref": "in_app"}
    )
    second = Match.objects.get(proposed_by=world.cal)
    _as(world.ada).post(reverse("match-update", args=[slug, second.pk]), {"status": "accepted"})
    second.refresh_from_db()
    assert second.status == "accepted", "setup"

    assert PHONES["Ada"] not in _reads(world.cal, second)
    assert PHONES["Ada"] not in _reads(world.ben, first), "and the first match is over"
    assert Need.objects.get(pk=first.need_id).contact_pref == "in_app"


@pytest.mark.parametrize("who, other", [("Ada", "Ben"), ("Ben", "Ada")])
def test_a_coordinator_reads_that_it_was_shared_and_never_what(world, who, other):
    """They carry messages for two people who can't reach each other, so they need to know when that has changed."""
    one = getattr(world, who.lower())
    match = _connected(world)
    carry = "Shares no phone or email here. A coordinator can pass a message along."
    assert _reads(world.cora, match).count(carry) == 2
    _press(one, match, "phone")
    cora = _reads(world.cora, match)
    assert f"{who} Chose to share a way to be reached with {other} alone, so it isn't shown here." in cora
    assert cora.count(carry) == 1, "the other one still shares nothing"
    for page in (cora, *(_post_page(world, world.cora, post) for post in _posts(match))):
        assert PHONES[who] not in page and one.user.email not in page


def _posts(match):
    return [post for post in (match.need, match.offer) if post is not None]


def _post_page(w, member, post):
    return _as(member).get(post.get_absolute_url()).content.decode()


def test_nor_from_the_ask_or_the_offer_itself(world):
    match = _connected(world, with_offer=True)
    for who in (world.ada, world.ben):
        _press(who, match, "phone")
    for post in _posts(match):
        page = _post_page(world, world.cora, post)
        assert PHONES["Ada"] not in page and PHONES["Ben"] not in page


def test_the_privacy_page_says_so_and_no_other_page_of_a_coordinators_shows_it(world):
    """It may only say so for as long as it's true: the site once promised that contact went to one person alone,
    when every coordinator could see it (tests/test_copy_matches_code.py)."""
    privacy = " ".join(unescape(strip_tags(Client().get(reverse("privacy")).content.decode())).split())
    assert "A phone number or email you share later, on the match's own page, goes only to that neighbor." in privacy

    match = _connected(world, with_offer=True)
    for who in (world.ada, world.ben):
        _press(who, match, "phone")
        _press(who, match, "email")
    assert PHONES["Ada"] in _reads(world.ben, match) and "ben@example.org" in _reads(world.ada, match), "control"
    of_the_board = ("feed", "dashboard", "activity", "settings", "resources")
    pages = [reverse(f"community-{name}", args=[world.community.slug]) for name in of_the_board]
    pages += [reverse(name, args=[world.community.slug]) for name in ("dashboard-export", "member-vouch-page")]
    pages.append(reverse("match-detail", args=[world.community.slug, match.pk]))
    for page in pages:
        shown = _as(world.cora).get(page)
        assert shown.status_code == 200, page
        for detail in (PHONES["Ada"], PHONES["Ben"], "ada@example.org", "ben@example.org"):
            assert detail not in shown.content.decode(), page


@pytest.mark.parametrize("who", ["cora", "cal"])
def test_nobody_shares_for_someone_else(world, who):
    match = _connected(world)
    other = getattr(world, who)
    assert _buttons(other, match) == []
    response = _press(other, match, "phone")
    assert response.status_code == 403
    assert "Only the two people in a match can share on it." in unescape(response.content.decode())
    assert _saved(match) == (None, None)


def test_a_match_on_another_board_is_not_found(world):
    match = _connected(world)
    elsewhere = MemberFactory(user=world.ben.user, community=CommunityFactory())
    url = reverse("match-share", args=[elsewhere.community.slug, match.pk])
    assert _as(world.ben).post(url, {"share": "phone"}).status_code == 404
    assert Client().post(url, {"share": "phone"}).status_code == 302, "signed out: sign in first"
    assert _saved(match) == (None, None)


# ── when the button isn't there ───────────────────────────────────────────


def _refused(w, member, match, words=NOT_NOW):
    """No button, and pressing one on an old page saves nothing, tells nobody, and says so."""
    before = (_saved(match), Notification.objects.count(), AuditLog.objects.filter(action="match.shared").count())
    assert _buttons(member, match) == []
    for way in ("phone", "email"):
        response = _press(member, match, way)
        assert response.status_code == 409
        assert words in unescape(response.content.decode())
    after = (_saved(match), Notification.objects.count(), AuditLog.objects.filter(action="match.shared").count())
    assert after == before


@pytest.mark.parametrize("status", ["proposed", "expired", "cancelled", "unfulfilled", "fulfilled"])
def test_not_before_both_have_said_yes_and_not_once_it_is_over(world, status):
    match = _connected(world, status=status)
    for who in (world.ada, world.ben):
        _refused(world, who, match)


def test_not_the_asker_until_the_helper_is_vouched_for(world):
    """One tap would go around the rule that holds an asker's details for a helper nobody here has met."""
    Vouch.objects.all().delete()
    match = _connected(world)
    _refused(world, world.ada, match)
    waits = "You can share your phone number or email with Ben once this community has vouched for them in person."
    assert waits in _reads(world.ada, match)
    assert _buttons(world.ben, match) == ["phone", "email"], "a helper's own details wait for nothing"

    Vouch.objects.create(community=world.community, user=world.ben.user, vouched_by=world.cora.user)
    assert _buttons(world.ada, match) == ["phone", "email"]
    assert waits not in _reads(world.ada, match)


def test_nobody_is_told_to_add_a_number_they_could_not_share_yet(world):
    """With nothing on her account, Ada has nothing that could wait for a vouch, and settings wouldn't help her."""
    match = _connected(world)
    _account(world.ada, phone="", email_confirmed_at=None)
    add_one = "We don't have a phone number or a confirmed email for you."
    assert add_one in _reads(world.ada, match), "control: Ben is vouched for, so it would help"
    Vouch.objects.all().delete()
    assert add_one not in _reads(world.ada, match) and "vouched for them in person" not in _reads(world.ada, match)
    Vouch.objects.create(community=world.community, user=world.ben.user, vouched_by=world.cora.user)
    type(world.category).objects.filter(pk=world.category.pk).update(coordinators_only_contact=True)
    assert add_one not in _reads(world.ada, match), "nor where a coordinator arranges it"


def test_and_the_rule_holds_even_if_a_share_was_saved(world):
    match = _connected(world)
    _press(world.ada, match, "phone")
    assert PHONES["Ada"] in _reads(world.ben, match), "control"
    Vouch.objects.all().delete()
    ben = _reads(world.ben, match)
    assert PHONES["Ada"] not in ben
    assert "A neighbor's details reach a helper once this community has vouched for them in person." in ben


def test_an_asker_who_can_vouch_is_shown_where(world):
    """The only coordinator asks for help, a newcomer answers, and nobody else could vouch for them."""
    Vouch.objects.all().delete()
    match = _connected(world, asker_picked="any")
    page = reverse("member-vouch-page", args=[world.community.slug])
    sees = "Ben will see how to reach you once this community has vouched for them in person."
    assert sees in _reads(world.ada, match) and page not in _html(world.ada, match)

    world.ada.role = "coordinator"
    world.ada.save(update_fields=["role"])
    assert f"{sees} If you've met them, you can vouch for them yourself." in _reads(world.ada, match)
    assert page in _html(world.ada, match)
    assert page not in _html(world.ben, match)


def test_where_a_coordinator_arranges_it_the_asker_has_no_button_and_the_helper_does(world):
    type(world.category).objects.filter(pk=world.category.pk).update(coordinators_only_contact=True)
    match = _connected(world)
    _refused(world, world.ada, match)
    _press(world.ben, match, "phone")
    assert PHONES["Ben"] in _reads(world.ada, match)


def test_and_there_too_the_rule_holds_even_if_a_share_was_saved(world):
    match = _connected(world)
    _press(world.ada, match, "phone")
    assert PHONES["Ada"] in _reads(world.ben, match), "control"
    type(world.category).objects.filter(pk=world.category.pk).update(coordinators_only_contact=True)
    assert PHONES["Ada"] not in _reads(world.ben, match)


@pytest.mark.parametrize("gone", ["left", "removed", "account switched off"])
def test_not_when_the_other_person_is_gone(world, gone):
    match = _connected(world)
    if gone == "account switched off":
        _account(world.ben, is_active=False)
    else:
        world.ben.is_active = False
        world.ben.removed_at = timezone.now() if gone == "removed" else None
        world.ben.save(update_fields=["is_active", "removed_at"])
    _refused(world, world.ada, match)


# ── a block ───────────────────────────────────────────────────────────────


def _block(w, blocker, blocked):
    return Block.objects.create(community=w.community, blocker=blocker, blocked=blocked)


def test_whoever_made_a_block_has_no_button(world):
    match = _connected(world)
    _block(world, world.ada, world.ben)
    assert "You blocked Ben." in _reads(world.ada, match)
    _refused(world, world.ada, match)


@pytest.mark.parametrize("who, blocker", [("ada", "ben"), ("ben", "ada")])
def test_someone_who_was_blocked_sees_and_is_answered_the_same_and_nothing_reaches_the_other(world, who, blocker):
    """Every page and every answer of theirs, in order, is the same with the block and without it. The card on top
    is left out: a block closes the ask's own page to them, as hiding it does, so its title there isn't a link."""
    one, other = getattr(world, who), getattr(world, blocker)
    match = _connected(world)

    def page():
        return _still(_html(one, match)).split('aria-label="Match timeline"', 1)[1]

    def the_whole_way():
        seen = [page()]
        for what in ("phone", "email", "phone", "stop", "email", "stop"):
            seen.append(_answer(_press(one, match, what)))
            seen.append(page())
        Match.objects.filter(pk=match.pk).update(asker_shares=None, helper_shares=None)
        return seen

    without = the_whole_way()
    assert Notification.objects.filter(recipient=other.user).count() == 1, "control: they hear of it"
    Notification.objects.all().delete()
    mail.outbox.clear()

    _block(world, other, one)
    assert the_whole_way() == without

    _press(one, match, "phone")
    _press(one, match, "email")
    assert Notification.objects.count() == 0 and mail.outbox == []
    theirs = _html(other, match)
    assert PHONES[one.display_name] not in theirs and one.user.email not in theirs


@pytest.mark.parametrize("who, other", [("ada", "ben"), ("ben", "ada")])
def test_a_block_wins_over_what_was_shared_before_it(world, who, other):
    one, two = getattr(world, who), getattr(world, other)
    match = _connected(world)
    _press(one, match, "phone")
    assert PHONES[one.display_name] in _reads(two, match), "control"
    _block(world, one, two)
    assert PHONES[one.display_name] not in _reads(two, match)


def test_a_coordinator_reads_the_same_whether_or_not_there_is_a_block(world):
    """ "Chose to share" is true either way. Anything else would tell a coordinator, who might pass it on."""
    match = _connected(world)
    _press(world.ben, match, "phone")
    before = _still(_html(world.cora, match))
    _block(world, world.ada, world.ben)
    assert _still(_html(world.cora, match)) == before


def test_an_open_report_changes_nothing_they_can_see(world):
    match = _connected(world)
    before = _still(_html(world.ben, match))
    Flag.objects.create(
        community=world.community, reporter=world.ada, target_type="member", target_id=world.ben.pk, reason="unsafe"
    )
    assert _still(_html(world.ben, match)) == before
    assert _buttons(world.ben, match) == ["phone", "email"]


# ── telling them, once ────────────────────────────────────────────────────


def test_the_other_person_gets_one_notice_and_it_never_holds_the_number(world):
    match = _connected(world)
    for what in ("phone", "phone", "email", "stop", "phone", "stop", "email"):
        _press(world.ben, match, what)

    notice = Notification.objects.get(recipient=world.ada.user)
    assert notice.title == "Ben shared their phone number with you"
    assert notice.body == "Open your match on 'A lift on Tuesday' to see it."
    assert notice.link == reverse("match-detail", args=[world.community.slug, match.pk])
    assert Notification.objects.count() == 1, "nobody else is told"
    assert [message.to for message in mail.outbox] == [["ada@example.org"]]
    for words in (notice.title, notice.body, mail.outbox[0].subject, mail.outbox[0].body):
        assert PHONES["Ben"] not in words and "ben@example.org" not in words


def test_each_of_the_two_gets_their_own(world):
    match = _connected(world)
    _press(world.ben, match, "email")
    _press(world.ada, match, "phone")
    told = {(n.recipient_id, n.title) for n in Notification.objects.all()}
    assert told == {
        (world.ada.user_id, "Ben shared their email with you"),
        (world.ben.user_id, "Ada shared their phone number with you"),
    }


def test_the_same_button_twice_is_one_share(world):
    match = _connected(world)
    first, second = _answer(_press(world.ben, match, "phone")), _answer(_press(world.ben, match, "phone"))
    assert first == second
    assert _saved(match) == (None, "phone")
    assert AuditLog.objects.filter(action="match.shared").count() == 1


def test_the_log_says_who_and_which_kind_and_never_the_number(world):
    match = _connected(world)
    _press(world.ada, match, "phone")
    _press(world.ada, match, "stop")
    rows = list(AuditLog.objects.filter(resource_id=match.pk, action__startswith="match.").order_by("pk"))
    assert [(row.action, row.user_id, row.details) for row in rows] == [
        ("match.shared", world.ada.user_id, {"way": "phone"}),
        ("match.share_stopped", world.ada.user_id, None),
    ]


def test_whoever_then_reads_the_number_is_in_the_log(world):
    """Protocol §8.2: every disclosure is audited, and this one happens after the match was made."""
    match = _connected(world)
    _press(world.ada, match, "phone")
    shared = AuditLog.objects.get(action="match.shared")
    seen = AuditLog.objects.filter(
        action="read", resource_type="match_contact", resource_id=match.pk, user=world.ben.user, pk__gt=shared.pk
    )
    assert not seen.exists(), "control"
    assert PHONES["Ada"] in _reads(world.ben, match)
    assert seen.count() == 1


def test_the_other_persons_page_never_says_someone_could_have_shared(world):
    match = _connected(world, helper_picked="any")
    ada_can_share = _reads(world.ben, match)
    _account(world.ada, phone="", email_confirmed_at=None)
    assert _reads(world.ben, match) == ada_can_share


# ── taking it back ────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["accepted", "fulfilled"])
def test_it_can_be_taken_back_for_as_long_as_the_page_shows_it(world, status):
    match = _connected(world, helper_picked="email")
    _press(world.ben, match, "phone")
    if status == "fulfilled":
        match.refresh_from_db()
        match.transition_to("fulfilled")
        assert _buttons(world.ben, match) == ["stop"], "nothing more to share, and this is still theirs to stop"
    assert PHONES["Ben"] in _reads(world.ada, match), "control"

    response = _press(world.ben, match, "stop")

    assert _answer(response)[2] == ["You're not sharing it on this match any more."]
    ada = _reads(world.ada, match)
    assert PHONES["Ben"] not in ada
    assert "ben@example.org" in ada, "what their offer to help shares was never this button's to take back"
    assert Notification.objects.filter(recipient=world.ada.user).count() == 1, "and nobody is told"


def test_it_can_be_taken_back_from_a_page_left_open_after_the_match_ended(world):
    """Nothing is shown by then, so "nothing was saved" would only worry them."""
    match = _connected(world)
    _press(world.ben, match, "phone")
    match.refresh_from_db()
    match.transition_to("cancelled")
    response = _press(world.ben, match, "stop")
    assert _answer(response)[:3] == (
        302,
        reverse("match-detail", args=[world.community.slug, match.pk]),
        ["You're not sharing it on this match any more."],
    )
    assert _saved(match) == (None, "")


def test_stopping_what_was_never_started_does_nothing(world):
    match = _connected(world)
    response = _press(world.ben, match, "stop")
    assert response.status_code == 302 and _saved(match) == (None, None)
    assert not AuditLog.objects.filter(action="match.share_stopped").exists()


def test_stopping_is_only_ever_your_own(world):
    match = _connected(world)
    _press(world.ada, match, "phone")
    _press(world.ben, match, "stop")
    assert PHONES["Ada"] in _reads(world.ben, match)
    assert _press(world.cora, match, "stop").status_code == 403
    assert _saved(match) == ("phone", None)


# ── the plumbing ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("what", ["", "any", "in_app", "PHONE"])
def test_anything_else_is_refused(world, what):
    match = _connected(world)
    assert _press(world.ben, match, what).status_code == 400
    assert _saved(match) == (None, None)


def test_looking_at_the_address_shares_nothing(world):
    match = _connected(world)
    url = reverse("match-share", args=[world.community.slug, match.pk])
    assert _as(world.ben).get(url, {"share": "phone"}).status_code == 405
    assert _saved(match) == (None, None)


def test_an_older_version_of_the_app_can_still_write_a_match():
    """A release that has to be rolled back keeps the columns and runs the code from before them."""
    for column in ("asker_shares", "helper_shares"):
        assert Match._meta.get_field(column).null is True

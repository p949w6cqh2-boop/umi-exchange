"""One person's first day: signed up at the back of a church, an old phone, no email, then home alone.

Each test is a place that person could have been left standing (2026-12-23). The rows are in the
founder's list: 480, 481, 512, 513, 514, 516, 532, 554, 575.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth import get_user
from django.test import Client
from django.urls import reverse

from apps.accounts.credentials import issue
from apps.accounts.models import RecoveryCredential, User
from apps.accounts.usernames import account_named
from apps.accounts.verification import make_add_email_token
from apps.communities.models import Vouch
from apps.moderation.models import Block, Flag
from apps.moderation.services import leave_community, reinstate_member, remove_member
from apps.notifications.models import Notification
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
    UserFactory,
    register_payload,
)

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Str0ng-pass-word!"


@pytest.fixture(autouse=True)
def _no_throttle(settings):
    from django.core.cache import cache

    settings.RATELIMIT_ENABLED = False
    cache.clear()


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _account(username, **fields):
    user = UserFactory(username=username, **fields)
    user.set_password(PASSWORD)
    user.save()
    return user


def _sign_in(username):
    client = Client()
    client.post(reverse("login"), {"username": username, "password": PASSWORD})
    return get_user(client)


def _html(response):
    return response.content.decode()


def _words(response):
    """What the page says, without its tags, scripts or line breaks."""
    text = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->|<[^>]+>", " ", _html(response), flags=re.S)
    return re.sub(r"\s+", " ", text).replace("&#x27;", "'").replace("&rsquo;", "'")


# ── 514: the phone capitalizes the first letter ───────


@pytest.mark.parametrize("page", ["register", "login"])
def test_the_username_box_asks_the_phone_to_leave_the_letters_alone(page):
    box = re.search(r'<input[^>]*name="username"[^>]*>', _html(Client().get(reverse(page)))).group()
    for attribute in ('autocapitalize="none"', 'autocorrect="off"', 'spellcheck="false"', 'autocomplete="username"'):
        assert attribute in box, attribute


@pytest.mark.parametrize("stored, typed", [("Martha", "martha"), ("martha", "Martha"), ("martha", "MARTHA")])
def test_sign_in_does_not_care_about_capitals(stored, typed):
    user = _account(stored)
    assert _sign_in(typed) == user


def test_two_old_accounts_that_differ_only_by_capitals_stay_two_people():
    """Possible for accounts made before sign-up refused it (RegistrationForm.clean_username)."""
    small, big = _account("martha"), _account("Martha")
    assert _sign_in("martha") == small
    assert _sign_in("Martha") == big
    assert not _sign_in("MARTHA").is_authenticated, "it could be either of them, so it is neither"


def test_a_wrong_password_is_still_a_wrong_password():
    _account("Martha")
    client = Client()
    client.post(reverse("login"), {"username": "martha", "password": "not-this-one"})
    assert not get_user(client).is_authenticated


@pytest.mark.parametrize("typed", ["ros\u0131e", "ro\u017fie", "RO\u017fIE"])
def test_a_look_alike_letter_is_not_another_way_to_type_a_name(typed):
    """Postgres folds a dotless i to I and a long s to S. The limit on guesses counts by the name as
    typed, in small letters, so each look-alike was a fresh count against the same account."""
    user = _account("Rosie")
    assert account_named("ROSIE") == user
    assert account_named(typed) is None


def test_the_paper_code_does_not_care_about_capitals_either():
    user = _account("Martha", email=None)
    _cred, code = issue(user, RecoveryCredential.PURPOSE_RECOVERY_CODE)
    page = Client().post(reverse("recovery-code-redeem"), {"username": "martha", "code": code})
    assert "Your new recovery code" in _html(page)
    # 513: the name as it is stored, on a page nobody is signed in to.
    assert _on_the_sheet(page) == "Martha"


# ── 513: a code is no use without the name ───────


def _on_the_sheet(page):
    return re.search(r"Your username</dt>\s*<dd[^>]*>([^<]*)</dd>", _html(page)).group(1)


def test_the_paper_says_what_to_do_if_it_is_lost():
    """Whoever holds it can set a new password. A new code retires it (credentials.issue)."""
    user = _account("martha", email=None)
    _cred, code = issue(user, RecoveryCredential.PURPOSE_RECOVERY_CODE)
    page = Client().post(reverse("recovery-code-redeem"), {"username": "martha", "code": code})
    words = _words(page)
    assert "Lost this paper? Sign in, open your settings, and print a new code. The old one stops working." in words


def test_the_paper_carries_the_name_with_the_code():
    page = Client().post(
        reverse("register"), register_payload(username="martha", email="", password=PASSWORD, password_confirm=PASSWORD)
    )
    assert _on_the_sheet(page) == "martha"
    assert "You need your username and the code" in _words(page)


def test_the_code_is_never_split_across_two_lines():
    """At the old size a phone put "JN7U-MTM9-" on one line and "X3PF" under it, on the one page people
    copy by hand (2026-12-23)."""
    page = Client().post(
        reverse("register"), register_payload(username="martha", email="", password=PASSWORD, password_confirm=PASSWORD)
    )
    code = re.search(r'<dd class="([^"]*)" aria-label="Recovery code', _html(page))
    assert "whitespace-nowrap" in code.group(1)
    assert "text-4xl" not in code.group(1), "too wide for a phone in one piece"


def test_a_sheet_made_for_a_neighbor_carries_the_neighbor_s_name():
    """The person signed in there is the coordinator."""
    community = CommunityFactory()
    coordinator = MemberFactory(community=community, role="coordinator", user=UserFactory(username="jo"))
    page = _client(coordinator.user).post(
        reverse("intake-register", args=[community.slug]),
        {"username": "martha", "email": "", "password": PASSWORD, "password_confirm": PASSWORD},
    )
    assert _on_the_sheet(page) == "martha"


@pytest.mark.parametrize("page", ["register", "recovery-code-redeem"])
def test_the_forms_that_show_a_code_once_are_sent_once(page):
    """The second send of a paper code is refused, and the new code was on the page it threw away."""
    form = re.search(r'<form method="post"[^>]*>', _html(Client().get(reverse(page)))).group()
    assert "data-once" in form


# ── 554 and 532: the second tap ───────


def _forms_posting_to(html, url):
    return re.findall(rf'<form[^>]*action="{re.escape(url)}"[^>]*>', html)


@pytest.fixture
def pair():
    """An asker, a helper with an offer who proposed it, and the match between them."""
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    asker = MemberFactory(community=community, display_name="Rosa", user=UserFactory(phone="555-0100"))
    helper = MemberFactory(community=community, display_name="Dan", user=UserFactory(phone="555-0199"))
    need = NeedFactory(community=community, requester=asker, category=category, contact_pref="phone")
    offer = OfferFactory(community=community, offerer=helper, category=category, contact_pref="phone")
    match = MatchFactory(need=need, offer=offer, proposed_by=helper, status="proposed")
    return community, asker, helper, need, offer, match


def _match_urls(community, match):
    where = {"slug": community.slug, "pk": match.pk}
    return reverse("match-detail", kwargs=where), reverse("match-update", kwargs=where)


def test_every_button_on_a_match_is_sent_once(pair):
    community, asker, helper, need, offer, match = pair
    page, update = _match_urls(community, match)
    client = _client(asker.user)
    for state in ("proposed", "accepted"):
        type(match).objects.filter(pk=match.pk).update(status=state)
        forms = _forms_posting_to(_html(client.get(page)), update)
        assert len(forms) == 2, state
        assert all("data-once" in form for form in forms), state


def test_saying_yes_twice_ends_on_the_match_not_on_a_line_of_text(pair):
    community, asker, helper, need, offer, match = pair
    page, update = _match_urls(community, match)
    client = _client(asker.user)
    assert client.post(update, {"status": "accepted"}).url == page
    notices = Notification.objects.count()
    second = client.post(update, {"status": "accepted"})
    assert second.status_code == 302 and second.url == page
    assert "You&rsquo;re connected" in _html(client.get(page))
    assert Notification.objects.count() == notices, "the second tap told somebody something again"


def test_a_first_yes_said_twice_tells_the_other_person_once(pair):
    community, asker, helper, need, offer, match = pair
    coordinator = MemberFactory(community=community, role="coordinator")
    type(match).objects.filter(pk=match.pk).update(proposed_by=coordinator)
    page, update = _match_urls(community, match)
    client = _client(asker.user)
    for _tap in range(2):
        assert client.post(update, {"status": "accepted"}).url == page
    assert Notification.objects.filter(recipient=helper.user).count() == 1


def test_a_refusal_is_a_page_with_a_way_back(pair):
    community, asker, helper, need, offer, match = pair
    other_need = NeedFactory(community=community, requester=asker, category=need.category)
    other = MatchFactory(need=other_need, offer=offer, proposed_by=helper, status="proposed")
    client = _client(asker.user)
    client.post(_match_urls(community, match)[1], {"status": "accepted"})
    refused = client.post(_match_urls(community, other)[1], {"status": "accepted"})
    assert refused.status_code == 409
    html = _html(refused)
    assert "<title>" in html and "That offer has already been matched." in html
    assert f'href="{_match_urls(community, other)[0]}"' in html
    assert f'href="{reverse("community-feed", args=[community.slug])}"' in html


# ── 481: vouched for, and nobody said so ───────


def test_the_waiting_page_lets_a_vouched_person_carry_on():
    martha = _account("martha", email=None, verified_at=None, verified_via="")
    client = _client(martha)
    waiting = client.get(reverse("verify-pending"))
    assert waiting.status_code == 200
    assert "I've been vouched for" in _words(waiting)
    User.objects.filter(pk=martha.pk).update(verified_at="2026-12-24T17:00Z", verified_via="coordinator")
    onward = client.get(reverse("verify-pending"), follow=True)
    assert onward.redirect_chain[-1][0] == reverse("community-join")
    assert "vouched for" in _words(onward) and "code" in _words(onward)


def test_tapping_too_early_says_what_to_check():
    martha = _account("martha", email=None, verified_at=None, verified_via="")
    page = _client(martha).get(reverse("verify-pending"), {"check": "1"})
    assert "Not yet" in _words(page) and "martha" in _words(page)


def test_whoever_vouches_is_told_to_say_so():
    """The person has no email and is standing there. A notice on the site would wait for them unseen."""
    community = CommunityFactory()
    coordinator = MemberFactory(community=community, role="coordinator")
    _account("martha", email=None, verified_at=None, verified_via="")
    vouched = _client(coordinator.user).post(
        reverse("member-vouch", args=[community.slug]), {"username": "martha"}, follow=True
    )
    assert "Tell them now" in _words(vouched) and "code" in _words(vouched)


# ── 516: the email link's landing ───────


def test_confirming_an_email_leads_to_the_community_not_to_settings():
    martha = _account("martha", email=None, email_confirmed_at=None, verified_at=None, verified_via="")
    client = _client(martha)
    link = reverse("account-confirm-email", args=[make_add_email_token(martha, "martha@example.org")])
    landed = client.get(link, follow=True)
    assert landed.redirect_chain[-1][0] == reverse("community-join")
    assert "Your email is confirmed" in _words(landed)
    assert "reset your password" not in _words(landed)


def test_the_link_opened_somewhere_else_still_leads_there():
    """A mail app opens the link in its own browser, where nobody is signed in."""
    martha = _account("martha", email=None, email_confirmed_at=None, verified_at=None, verified_via="")
    link = reverse("account-confirm-email", args=[make_add_email_token(martha, "martha@example.org")])
    client = Client()
    landed = client.get(link)
    assert landed.url == f"{reverse('login')}?next={reverse('community-join')}"
    assert client.post(landed.url, {"username": "martha", "password": PASSWORD}).url == reverse("community-join")


def test_someone_already_in_a_community_still_lands_on_settings():
    member = MemberFactory(user=UserFactory(username="dan"))
    link = reverse("account-confirm-email", args=[make_add_email_token(member.user, "dan@example.org")])
    landed = _client(member.user).get(link)
    assert landed.url == reverse("account-settings")


# ── 512: the promise beside "Yes, Accept" ───────


def _accept_box(client, page):
    html = _html(client.get(page))
    box = html[html.index("Accept this match?") : html.index("Yes, Accept")]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", box)).replace("&#x27;", "'")


def test_the_asker_is_not_told_a_helper_will_see_details_they_will_not(pair):
    community, asker, helper, need, offer, match = pair
    MemberFactory(community=community, role="coordinator")  # somebody who could carry a message
    page = _match_urls(community, match)[0]
    before = _accept_box(_client(asker.user), page)
    assert "Dan will see only your name for now" in before
    assert "Coordinators can already see your contact details" in before
    assert "555" not in before, "the box says who sees what, never the details themselves"
    Vouch.objects.create(community=community, user=helper.user)
    after = _accept_box(_client(asker.user), page)
    assert "Dan sees your contact details once you have both said yes" in after
    assert "Coordinators can already see them" in after


def test_a_helper_is_told_when_the_asker_s_details_will_wait(pair):
    community, asker, helper, need, offer, match = pair
    coordinator = MemberFactory(community=community, role="coordinator")
    type(match).objects.filter(pk=match.pk).update(proposed_by=coordinator)
    page = _match_urls(community, match)[0]
    before = _accept_box(_client(helper.user), page)
    assert "Rosa sees your contact details once you have both said yes" in before
    assert "You will see Rosa's phone or email only after someone here has vouched for you" in before
    Vouch.objects.create(community=community, user=helper.user)
    assert "vouched for you" not in _accept_box(_client(helper.user), page)


@pytest.mark.parametrize("vouched", [True, False])
@pytest.mark.parametrize("shares", ["phone", "in_app"])
def test_the_box_agrees_with_what_is_then_shown(pair, vouched, shares):
    """The words come from the rule that does the reveal, so check the pair of them, every way."""
    community, asker, helper, need, offer, match = pair
    type(need).objects.filter(pk=need.pk).update(contact_pref=shares)
    if vouched:
        Vouch.objects.create(community=community, user=helper.user)
    page, update = _match_urls(community, match)
    box = _accept_box(_client(asker.user), page)
    promised = "Dan sees your contact details" in box
    assert promised == (vouched and shares == "phone")
    assert ("You haven't shared a phone or email" in box) == (shares == "in_app")
    _client(asker.user).post(update, {"status": "accepted"})
    assert ("555-0100" in _html(_client(helper.user).get(page))) == promised


def test_the_box_keeps_the_communion_rule(pair):
    """At-home communion: the number stays with the coordinators, whoever helps (phone-codes.md)."""
    community, asker, helper, need, offer, match = pair
    MemberFactory(community=community, role="coordinator")  # somebody who could carry a message
    Vouch.objects.create(community=community, user=helper.user)
    type(need.category).objects.filter(pk=need.category_id).update(coordinators_only_contact=True)
    page = _match_urls(community, match)[0]
    box = _accept_box(_client(asker.user), page)
    # Not "for now": the number never goes to whoever helps, vouched for or not.
    assert "Dan will see only your name." in box and "for now" not in box
    assert "Coordinators can see your contact details" in box
    helper_reads = _words(_client(helper.user).get(page))
    assert "A coordinator arranges this one, so you will see only Rosa's name" in helper_reads
    ask = _words(_client(asker.user).get(reverse("need-detail", args=[community.slug, need.pk])))
    assert "The neighbor who helps will see only your name" in ask
    assert "see your contact details only after you both say yes" not in ask


def test_a_helper_who_offered_is_told_too(pair):
    """Offering is their yes, so they never open the accept box, where the truth was. What they read
    was "Contact opens once Rosa says yes too", and for someone nobody has vouched for it does not."""
    community, asker, helper, need, offer, match = pair
    page = _match_urls(community, match)[0]
    before = _words(_client(helper.user).get(page))
    assert "You said yes. Rosa hasn't answered yet." in before
    assert "Rosa's phone or email only after someone here has vouched for you" in before
    assert "will show here" not in before
    Vouch.objects.create(community=community, user=helper.user)
    after = _words(_client(helper.user).get(page))
    assert "If they say yes too, any phone or email they share will show here." in after
    assert "vouched for you" not in after


def test_a_bare_name_is_not_called_a_preference(pair):
    """The page said "They prefer to arrange things through the community" of people who had chosen
    no such thing, right under "Contact details are open below"."""
    community, asker, helper, need, offer, match = pair
    MemberFactory(community=community, role="coordinator")  # somebody who could carry a message
    page, update = _match_urls(community, match)
    _client(asker.user).post(update, {"status": "accepted"})
    type(need).objects.filter(pk=need.pk).update(contact_pref="in_app")
    words = _words(_client(helper.user).get(page))
    assert f"no phone or email for {asker.display_name} here. A coordinator can pass a message along." in words
    assert "prefer to arrange" not in words and "details are below" not in words
    assert "Their details are below" in _words(_client(asker.user).get(page)), "the control"


@pytest.mark.parametrize("proposed_by_helper", [True, False])
@pytest.mark.parametrize("ended", ["cancelled", "fulfilled"])
def test_a_yes_to_a_match_that_has_ended_is_refused(pair, ended, proposed_by_helper):
    """A page left open while the other person declined. The answer was "Your yes is in", and the
    other person was told to open the match and say yes: to something that could never happen."""
    community, asker, helper, need, offer, match = pair
    proposer = helper if proposed_by_helper else MemberFactory(community=community, role="coordinator")
    type(match).objects.filter(pk=match.pk).update(proposed_by=proposer, status=ended)
    page, update = _match_urls(community, match)
    late = _client(asker.user).post(update, {"status": "accepted"})
    match.refresh_from_db()
    assert late.status_code == 409 and match.status == ended and match.asker_yes_at is None
    assert "This match has already closed, so nothing was changed." in _words(late)
    assert "transition" not in _words(late) and page in _html(late)
    assert not Notification.objects.exists()


# ── the record of a match is not one person's to take away ───────


def test_the_helper_can_still_report_after_the_ask_is_deleted(pair):
    """See the helper's number, cancel, delete the ask: the match went with it, and with the match
    the only page the helper had to report or block them from."""
    community, asker, helper, need, offer, match = pair
    MemberFactory(community=community, role="coordinator")  # somebody a report can go to
    page, update = _match_urls(community, match)
    client = _client(asker.user)
    client.post(update, {"status": "accepted"})
    client.post(update, {"status": "cancelled"})
    gone = client.post(reverse("need-delete", args=[community.slug, need.pk]))
    need.refresh_from_db()
    assert need.status == "closed"
    board = _words(client.get(gone.url))
    assert "Your ask is closed and off the board." in board and "kept" in board
    assert need.title not in _html(_client(helper.user).get(reverse("community-feed", args=[community.slug])))
    html = _html(_client(helper.user).get(page))
    assert "Report Rosa to a coordinator" in html and "Block Rosa" in html


def test_an_ask_nobody_was_connected_through_is_deleted(pair):
    """The control: a proposal that was turned down opened nothing, so the ask is the asker's to delete."""
    community, asker, helper, need, offer, match = pair
    client = _client(asker.user)
    client.post(_match_urls(community, match)[1], {"status": "cancelled"})
    client.post(reverse("need-delete", args=[community.slug, need.pk]))
    assert not type(need).objects.filter(pk=need.pk).exists()


def test_a_refusal_never_leads_to_a_page_that_will_not_open(pair):
    """A blocked person cannot open the ask, nor anyone an ask that was taken down. A link there
    would end on "not found", one tap after being told no."""
    community, asker, helper, need, offer, match = pair
    propose = reverse("match-propose", args=[community.slug])
    ask = reverse("need-detail", args=[community.slug, need.pk])
    third = MemberFactory(community=community)

    own = _client(asker.user).post(propose, {"need_id": str(need.pk)})
    assert own.status_code == 400 and ask in _html(own), "the control: this one can open it"

    Block.objects.create(community=community, blocker=asker, blocked=third)
    blocked = _client(third.user).post(propose, {"need_id": str(need.pk)})
    type(need).objects.filter(pk=need.pk).update(moderation_hidden=True)
    gone = _client(helper.user).post(propose, {"need_id": str(need.pk)})
    for refused in (blocked, gone):
        assert refused.status_code == 404
        assert ask not in _html(refused) and "See the board" in _html(refused)
    assert "block" not in _words(blocked).lower()


# ── a helper who gets the details and then leaves ───────


def test_someone_who_left_can_still_be_reported_blocked_and_kept_out(pair):
    """Leaving took both controls off the match page, the only page the asker still had, and the
    code let the helper straight back in."""
    community, asker, helper, need, offer, match = pair
    coordinator = MemberFactory(community=community, role="coordinator")
    page, update = _match_urls(community, match)
    client = _client(asker.user)
    client.post(update, {"status": "accepted"})
    leave_community(helper)

    html = _html(client.get(page))
    assert "Report Dan to a coordinator" in html and "Block Dan" in html
    client.post(
        reverse("moderation:flag", args=[community.slug]),
        {"target_type": "member", "target_id": str(helper.pk), "reason": "unsafe"},
    )
    flag = Flag.objects.get(reporter=asker, target_type="member", target_id=helper.pk)
    client.post(reverse("moderation:block", args=[community.slug]), {"blocked_id": str(helper.pk)})
    assert Block.objects.filter(blocker=asker, blocked=helper).exists()

    queue = _client(coordinator.user)
    words = _words(queue.get(reverse("moderation:queue", args=[community.slug])))
    assert "Dan, who has left" in words and "Yes, remove Dan" in words
    queue.post(reverse("moderation:resolve", args=[community.slug, flag.pk]), {"action": "hide"})
    helper.refresh_from_db()
    assert helper.removed_at is not None
    _client(helper.user).post(reverse("community-join"), {"join_code": community.join_code, "display_name": "Dan"})
    helper.refresh_from_db()
    assert not helper.is_active, "the code let a removed neighbor back in"


def test_the_report_box_goes_once_a_coordinator_has_removed_them(pair):
    """Nothing is left to do about them, and the report would have ended on "not found"."""
    community, asker, helper, need, offer, match = pair
    page = _match_urls(community, match)[0]
    _reported_and_removed(community, asker, helper)
    assert "to a coordinator" not in _html(_client(asker.user).get(page))


def test_a_stranger_who_left_cannot_be_reported_by_someone_they_never_met(pair):
    community, asker, helper, need, offer, match = pair
    bystander = MemberFactory(community=community)
    leave_community(helper)
    refused = _client(bystander.user).post(
        reverse("moderation:flag", args=[community.slug]),
        {"target_type": "member", "target_id": str(helper.pk), "reason": "unsafe"},
    )
    assert refused.status_code == 404 and not Flag.objects.exists()


def test_an_account_that_is_nobody_here_gets_no_report_box(pair):
    """Another community's stand-in, or an erased account: the sign-in behind it is switched off."""
    community, asker, helper, need, offer, match = pair
    type(helper.user).objects.filter(pk=helper.user.pk).update(is_active=False)
    type(helper).objects.filter(pk=helper.pk).update(is_active=False)
    assert "to a coordinator" not in _html(_client(asker.user).get(_match_urls(community, match)[0]))


def _reported_and_removed(community, asker, helper):
    """The helper leaves, the asker reports them, a coordinator removes them from the queue."""
    coordinator = MemberFactory(community=community, role="coordinator")
    leave_community(helper)
    flag = Flag.objects.create(community=community, reporter=asker, target_type="member", target_id=helper.pk)
    client = _client(coordinator.user)
    page = _words(client.get(reverse("moderation:queue", args=[community.slug])))
    done = client.post(reverse("moderation:resolve", args=[community.slug, flag.pk]), {"action": "hide"})
    helper.refresh_from_db()
    return client, page, done


def _type_the_code(member):
    _client(member.user).post(
        reverse("community-join"), {"join_code": member.community.join_code, "display_name": member.display_name}
    )
    member.refresh_from_db()


def test_a_coordinator_who_left_can_be_kept_out_too(pair):
    """The queue spares a serving coordinator. The seat stayed on the row of one who had left."""
    community, asker, helper, need, offer, match = pair
    type(helper).objects.filter(pk=helper.pk).update(role="coordinator")
    helper.refresh_from_db()
    client, page, done = _reported_and_removed(community, asker, helper)
    assert "Yes, remove Dan" in page and "You can't remove a coordinator here" not in page
    assert done.status_code == 302 and helper.removed_at is not None


def test_undoing_that_does_not_put_back_someone_who_chose_to_leave(pair):
    """Reinstating switches a membership on, and with it the contact reveal on their old matches.
    Someone who had left gets the way back in, and takes it or not."""
    community, asker, helper, need, offer, match = pair
    client, page, done = _reported_and_removed(community, asker, helper)
    queue = _words(client.get(reverse("moderation:queue", args=[community.slug])))
    assert "Let them rejoin" in queue and "Reinstate" not in queue
    said = client.post(
        reverse("moderation:reinstate", args=[community.slug]), {"member_id": str(helper.pk)}, follow=True
    )
    assert "back on the board" not in _words(said)
    helper.refresh_from_db()
    assert helper.removed_at is None and not helper.is_active
    _type_the_code(helper)
    assert helper.is_active and helper.role == "member"


def test_someone_who_left_before_we_kept_the_date_is_not_put_back_either(pair):
    community, asker, helper, need, offer, match = pair
    leave_community(helper)
    type(helper).objects.filter(pk=helper.pk).update(left_at=None)
    helper.refresh_from_db()
    coordinator = MemberFactory(community=community, role="coordinator")
    remove_member(helper, by=coordinator)
    reinstate_member(helper, by=coordinator)
    helper.refresh_from_db()
    assert not helper.is_active


def test_coming_back_and_then_being_removed_starts_over(pair):
    """Left once, came back, removed while here: undoing that puts them back, as it always has."""
    community, asker, helper, need, offer, match = pair
    leave_community(helper)
    _type_the_code(helper)
    coordinator = MemberFactory(community=community, role="coordinator")
    remove_member(helper, by=coordinator)
    reinstate_member(helper, by=coordinator)
    helper.refresh_from_db()
    assert helper.is_active


def test_the_code_loses_to_a_removal_made_a_moment_earlier(pair):
    """The join page had read them as only having left. The removal landed before it wrote."""
    community, asker, helper, need, offer, match = pair
    leave_community(helper)
    as_the_join_page_read_them = type(helper).objects.get(pk=helper.pk)
    remove_member(helper, by=MemberFactory(community=community, role="coordinator"))
    assert as_the_join_page_read_them.come_back() is False
    helper.refresh_from_db()
    assert not helper.is_active and helper.removed_at is not None


@pytest.mark.parametrize("status,says", [("proposed", True), ("cancelled", False), ("accepted", False)])
def test_nobody_is_told_to_wait_for_details_that_will_not_come(pair, status, says):
    community, asker, helper, need, offer, match = pair
    bystander = MemberFactory(community=community)
    type(match).objects.filter(pk=match.pk).update(status=status)
    page = _match_urls(community, match)[0]
    assert ("contact details until both have said yes" in _html(_client(bystander.user).get(page))) == says


def test_the_ask_page_does_not_say_the_details_open_there(pair):
    """They open on the match page. The ask page said "here"."""
    community, asker, helper, need, offer, match = pair
    html = _html(_client(helper.user).get(reverse("need-detail", args=[community.slug, need.pk])))
    assert "will appear here" not in html and "Contact details open on the match page" in html


# ── offered to help, then posted an offer that fits ───────


def test_one_person_makes_one_offer_of_help_on_an_ask(pair):
    community, asker, helper, need, offer, match = pair
    type(match).objects.filter(pk=match.pk).update(offer=None)
    client = _client(helper.user)
    page = _html(client.get(reverse("need-detail", args=[community.slug, need.pk])))
    assert "See where it stands" in page and "Propose Match" not in page
    again = client.post(
        reverse("match-propose", args=[community.slug]), {"need_id": str(need.pk), "offer_id": str(offer.pk)}
    )
    assert again.url == _match_urls(community, match)[0]
    assert type(match).objects.filter(need=need).count() == 1


def test_the_other_order_makes_one_offer_of_help_too(pair):
    """Proposed with an offer first. The page kept the button up, and pressing "Offer to help" by
    another road told the asker about the same person twice."""
    community, asker, helper, need, offer, match = pair
    client = _client(helper.user)
    page = _html(client.get(reverse("need-detail", args=[community.slug, need.pk])))
    assert "See where it stands" in page and "Propose Match" not in page
    second = OfferFactory(community=community, offerer=helper, category=need.category)
    for body in ({"need_id": str(need.pk)}, {"need_id": str(need.pk), "offer_id": str(second.pk)}):
        again = client.post(reverse("match-propose", args=[community.slug]), body)
        assert again.url == _match_urls(community, match)[0]
    assert type(match).objects.filter(need=need).count() == 1


def test_a_coordinator_who_offered_to_help_can_still_pair_someone_else(pair):
    community, asker, helper, need, offer, match = pair
    coordinator = MemberFactory(community=community, role="coordinator")
    type(match).objects.filter(pk=match.pk).update(offer=None, proposed_by=coordinator)
    _client(coordinator.user).post(
        reverse("match-propose", args=[community.slug]), {"need_id": str(need.pk), "offer_id": str(offer.pk)}
    )
    assert type(match).objects.filter(need=need, offer=offer, proposed_by=coordinator).exists()


# ── the ways to be reached that would work ───────


def _ways(html):
    return re.findall(r'name="contact_pref" value="(\w+)"', html)


@pytest.mark.parametrize("page", ["need-create", "offer-create"])
def test_a_post_form_shows_only_what_would_reach_you(page):
    community = CommunityFactory()
    MemberFactory(community=community, role="coordinator")  # someone to carry an "In-app" message (key 641)
    nobody = MemberFactory(community=community, user=UserFactory(email=None, phone=""))
    phoned = MemberFactory(community=community, user=UserFactory(email=None, phone="555-0100"))
    where = reverse(page, args=[community.slug])

    html = _html(_client(nobody.user).get(where))
    assert _ways(html) == ["in_app"]
    assert re.search(r'value="in_app" checked', html)
    assert "We don't have a phone number or a confirmed email for you" in html
    assert html.index("We don't have a phone") < html.index('name="category"'), "said after the typing"

    html = _html(_client(phoned.user).get(where))
    assert _ways(html) == ["in_app", "phone"]
    assert "We don't have a phone" not in html
    # An ask shares a phone number only when the asker chooses it. An offer opens on what reaches them.
    opens_on = "in_app" if page == "need-create" else "phone"
    assert re.findall(r'name="contact_pref" value="(\w+)" checked', html) == [opens_on]


def test_an_asker_with_no_email_is_told_to_come_back(pair):
    community, asker, helper, need, offer, match = pair
    where = reverse("need-detail", args=[community.slug, need.pk])
    type(asker.user).objects.filter(pk=asker.user.pk).update(email=None, email_confirmed_at=None)
    words = _words(_client(asker.user).get(where))
    assert "Sign in again soon and look at your alerts" in words and "You'll get a notification" not in words
    type(asker.user).objects.filter(pk=asker.user.pk).update(
        email="rosa@example.org", email_confirmed_at="2026-12-24T17:00Z"
    )
    assert "You'll get a notification the moment" in _words(_client(asker.user).get(where))
    # An address they typed and never confirmed is one tap away from being told.
    type(asker.user).objects.filter(pk=asker.user.pk).update(email_confirmed_at=None)
    assert "Confirm your email in settings" in _words(_client(asker.user).get(where))


@pytest.mark.parametrize("shares", ["in_app", "email"])
def test_an_ask_that_shares_nothing_says_that(pair, shares):
    """By what would really be shared, not by the choice: "Email" with no confirmed address shares
    nothing. And neighbors see the whole ask, so "only your name" was not true either."""
    community, asker, helper, need, offer, match = pair
    type(need).objects.filter(pk=need.pk).update(contact_pref=shares)
    type(asker.user).objects.filter(pk=asker.user.pk).update(email="rosa@example.org", email_confirmed_at=None)
    words = _words(_client(asker.user).get(reverse("need-detail", args=[community.slug, need.pk])))
    assert "This ask shares no phone or email." in words
    assert "only your name" not in words and "Coordinators here can already see them" not in words


@pytest.mark.parametrize("can_email", [True, False])
def test_someone_we_cannot_email_lands_on_the_ask_they_posted(can_email):
    """The board said "Your need has been posted!" and nothing else. The one line they needed, that
    nobody can tell them about an offer, was on a page they had no reason to open."""
    member = MemberFactory(user=UserFactory(email="rosa@example.org" if can_email else None))
    if can_email:
        type(member.user).objects.filter(pk=member.user.pk).update(email_confirmed_at="2026-12-24T17:00Z")
    slug = member.community.slug
    ask = {
        "category": str(CategoryFactory(community=member.community).pk),
        "title": "A ride on Tuesday",
        "description": "To the clinic and back.",
        "urgency": "medium",
        "contact_pref": "in_app",
    }
    client = _client(member.user)
    landed = client.post(reverse("need-create", args=[slug]), ask)
    if can_email:
        assert landed.url == reverse("community-feed", args=[slug])
        return
    assert landed.url == reverse("need-detail", args=[slug, member.needs.get().pk])
    words = _words(client.get(landed.url))
    assert "Your need has been posted!" in words and "Sign in again soon and look at your alerts" in words


def test_nobody_is_welcomed_back_the_first_time():
    community = CommunityFactory()
    new = MemberFactory(community=community, display_name="Rosa")
    home = reverse("hub:community", args=[community.slug])
    assert "Welcome, Rosa." in _words(_client(new.user).get(home))
    NeedFactory(community=community, requester=new)
    assert "Welcome back, Rosa." in _words(_client(new.user).get(home))


# ── 480: an ask that did not go through ───────


def test_a_failed_send_is_answered_on_every_page():
    """htmx says nothing when a request fails. The ask form is an htmx form."""
    html = _html(Client().get("/"))
    for event in ("htmx:sendError", "htmx:timeout", "htmx:responseError"):
        assert event in html, event
    assert "What you typed is still here" in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_only_what_a_person_did_gets_the_notice():
    """The home page asks for news once a minute by itself. On a weak signal every one of those would
    have put up a red box for something nobody did."""
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", _html(Client().get("/")), re.S)
    source = next(script for script in scripts if "sendError" in script)
    script = """
      const L = {}, said = [];
      const box = { appendChild: (t) => said.push(t.textContent) };
      const made = () => ({ dataset: {}, classList: { add() {} }, setAttribute() {}, addEventListener() {} });
      global.window = {};
      global.document = { body: { addEventListener: (n, f) => (L[n] = f) }, addEventListener() {},
        createElement: made, getElementById: () => box };
      global.setTimeout = () => 0;
      eval(process.argv[1]);
      const xhr = { getResponseHeader: () => null };
      const fails = (verb, headers) => {
        const detail = { xhr, requestConfig: { verb, headers } };
        for (const n of ["htmx:sendError", "htmx:responseError"]) L[n]({ detail });
        return said.splice(0).length; };
      console.log(JSON.stringify({ byItself: fails("get", { "X-Umi-Background": "1" }),
        asked: fails("get", {}), posted: fails("post", {}) }));
    """
    run = subprocess.run(["node", "-e", script, source], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"byItself": 0, "asked": 2, "posted": 2}


# ── 575: what the board does not do, beside every button that says yes ───────


def test_the_limits_stand_beside_the_older_offer_buttons_too(pair):
    community, asker, helper, need, offer, match = pair
    match.delete()
    ask_page = _html(_client(helper.user).get(reverse("need-detail", args=[community.slug, need.pk])))
    offer_page = _html(_client(helper.user).get(reverse("offer-detail", args=[community.slug, offer.pk])))
    for html in (ask_page, offer_page):
        assert "Propose Match" in html
        assert html.count("It does not vet people") == 1
    own_ask = _html(_client(asker.user).get(reverse("need-detail", args=[community.slug, need.pk])))
    assert "Propose Match" not in own_ask and "It does not vet people" not in own_ask


# ── the script behind "sent once", run for real ───────


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_second_tap_is_stopped_and_a_later_try_is_not():
    script = """
      const fs = require("fs"); const L = {}; let now = 1000;
      Date.now = () => now; const timers = []; global.setTimeout = (f, ms) => timers.push({ f, at: now + ms });
      const wait = (ms) => { now += ms;
        timers.filter((t) => t.at <= now && !t.ran).forEach((t) => { t.ran = 1; t.f(); }); };
      global.window = { addEventListener: (n, f) => (L["w:" + n] = f), confirm: () => true };
      const form = { a: { "data-once": "" }, tagName: "FORM",
        getAttribute(k) { return k in this.a ? this.a[k] : null; }, hasAttribute(k) { return k in this.a; },
        setAttribute(k, v) { this.a[k] = v; }, removeAttribute(k) { delete this.a[k]; } };
      global.document = { addEventListener: (n, f) => (L[n] = f), querySelectorAll: () => [form] };
      eval(fs.readFileSync(process.argv[1], "utf8"));
      const tap = () => { let stopped = false;
        L.submit({ target: form, preventDefault: () => (stopped = true), stopPropagation() {} }); return stopped; };
      const out = { first: tap() }; now += 400; out.second = tap(); out.busy = form.a["aria-busy"];
      wait(30000); out.busyWhenNoAnswerCame = form.a["aria-busy"] || null;
      now += 30000; out.later = tap(); wait(5000); out.busyAgain = form.a["aria-busy"];
      L["w:pageshow"]({ persisted: true }); out.busyAfterBack = form.a["aria-busy"] || null; out.afterBack = tap();
      console.log(JSON.stringify(out));
    """
    run = subprocess.run(
        ["node", "-e", script, str(ROOT / "static/js/actions.js")], capture_output=True, text=True, timeout=30
    )
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {
        "first": False,
        "second": True,
        "busy": "true",
        "busyWhenNoAnswerCame": None,
        "later": False,
        "busyAgain": "true",
        "busyAfterBack": None,
        "afterBack": False,
    }

"""Joining on a phone or tablet a neighbor used a few minutes ago (2026-12-25).

Somebody new is handed it, opens the join link, types their own name and presses Join. Nothing said the
neighbor was still signed in there, so they went on in the neighbor's account without knowing. The join
page says whose account it is, above the form, and signing out from there leads back to the same invite
code. The page that asks them to wait shows the code they came with too: the site forgets it when they
are signed out, and someone waiting for a coordinator can wait for days."""

import re
import time
from html import unescape

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from django.utils.html import strip_tags

from apps.accounts.idle import SESSION_KEY as IDLE_SESSION_KEY
from apps.accounts.verification import PENDING_JOIN_CODE_KEY
from tests.conftest import CommunityFactory, MemberFactory, UserFactory, register_payload

pytestmark = pytest.mark.django_db

CODE = "AB12CD34"
WHOSE = "You're signed in as cal-h."


def _main(response):
    return response.content.decode().split("<main", 1)[1].split("</main>", 1)[0]


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


def _on_a_tablet_with(user):
    tablet = Client(enforce_csrf_checks=True)
    tablet.force_login(user)
    return tablet


@pytest.fixture
def cal():
    return UserFactory(username="cal-h")


@pytest.fixture
def tablet(cal):
    return _on_a_tablet_with(cal)


def _press_not_you(client, page):
    """Press the button the page shows, sending exactly what its own form carries."""
    for form in re.findall(r"<form.*?</form>", _main(page), re.S):
        if "Not you? Sign out" in _words(form):
            action = re.search(r'action="([^"]*)"', form)[1]
            fields = {
                re.search(r'name="([^"]*)"', box)[1]: unescape(re.search(r'value="([^"]*)"', box)[1])
                for box in re.findall(r'<input type="hidden"[^>]*>', form)
            }
            return client.post(action, fields, follow=True)
    raise AssertionError("the page has no way to say it isn't them")


# ── the join page ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("a_member_there", [True, False], ids=["a member there", "in no community yet"])
def test_the_join_page_says_whose_account_it_is_before_it_asks_for_a_name(cal, tablet, a_member_there):
    community = CommunityFactory()
    if a_member_there:
        MemberFactory(community=community, user=cal)
    page = tablet.get(reverse("community-join"), {"code": community.join_code})
    assert page.status_code == 200
    before_the_name = _words(_main(page).split('name="display_name"', 1)[0])
    assert WHOSE in before_the_name and "Not you? Sign out" in before_the_name


def test_signing_out_there_leads_back_to_the_same_code(tablet):
    after = _press_not_you(tablet, tablet.get(reverse("community-join"), {"code": CODE}))
    assert after.status_code == 200 and "_auth_user_id" not in tablet.session
    assert "You have an invite code" in _words(_main(after))
    assert tablet.session[PENDING_JOIN_CODE_KEY] == CODE


def test_a_code_kept_from_earlier_comes_along(cal):
    tablet = Client(enforce_csrf_checks=True)
    tablet.get(reverse("community-join"), {"code": CODE})  # opened before anyone signed in
    tablet.force_login(cal)
    after = _press_not_you(tablet, tablet.get(reverse("community-join")))
    assert "You have an invite code" in _words(_main(after))
    assert tablet.session[PENDING_JOIN_CODE_KEY] == CODE


@pytest.mark.parametrize("link", [{}, {"code": "<script>"}], ids=["no code", "not a code at all"])
def test_without_a_code_it_leads_to_the_plain_sign_in_page(tablet, link):
    after = _press_not_you(tablet, tablet.get(reverse("community-join"), link))
    assert "_auth_user_id" not in tablet.session
    assert "Welcome back" in _words(_main(after)) and "New here? Create an account" in _words(_main(after))
    assert PENDING_JOIN_CODE_KEY not in tablet.session


def test_it_still_says_so_when_the_code_was_not_right(client, cal):
    client.force_login(cal)
    page = client.post(reverse("community-join"), {"join_code": "ZZ99YY88", "display_name": "Wren"})
    assert page.status_code == 200 and page.context["form"].errors
    assert WHOSE in _words(_main(page))


# ── a device somebody left signed in, once the quiet limit has passed ─────


def _sat_still(client):
    session = client.session
    session[IDLE_SESSION_KEY] = time.time() - settings.SESSION_IDLE_TIMEOUT_SECONDS - 60
    session.save()


def test_a_join_link_does_not_greet_a_newcomer_as_the_last_person(tablet):
    _sat_still(tablet)
    page = tablet.get(reverse("community-join"), {"code": CODE}, follow=True)
    said = _words(page.content.decode())
    assert "You have an invite code" in said
    assert "Whoever was signed in here was signed out after 15 minutes without activity." in said
    assert "You were signed out" not in said and "pick up where you left off" not in said


def test_every_other_page_still_tells_them_they_can_pick_up(tablet):
    _sat_still(tablet)
    said = _words(tablet.get(reverse("account-settings"), follow=True).content.decode())
    assert "You were signed out after 15 minutes without activity" in said
    assert "Sign in to pick up where you left off." in said


# ── waiting to be confirmed or vouched for ────────────────────────────────


def _new_account(client, n, email, code=CODE):
    if code:
        client.get(reverse("community-join"), {"code": code})
    strong = "Quiet-Harbor-Lantern-42"
    client.post(
        reverse("register"),
        register_payload(username=f"wren{n}", email=email, password=strong, password_confirm=strong),
        REMOTE_ADDR=f"10.94.0.{n}",
    )
    assert "_auth_user_id" in client.session, "setup: the account was made"
    page = client.get(reverse("community-join"), follow=True)
    assert page.redirect_chain[-1][0] == reverse("verify-pending"), "setup: they have to wait"
    return page


@pytest.mark.parametrize("n, email", [(1, ""), (2, "wren@example.org")], ids=["no email", "an email"])
def test_the_waiting_page_shows_the_code_they_came_with(client, n, email):
    words = _words(_main(_new_account(client, n, email)))
    assert f"The invite code you came with is {CODE}. Keep it." in words


def test_with_no_code_the_waiting_page_does_not_mention_one_they_came_with(client):
    assert "you came with" not in _words(_main(_new_account(client, 3, "", code=None)))


def test_the_waiting_page_does_not_say_whether_the_code_is_right():
    community = CommunityFactory()

    def seen(code, n):
        main = _main(_new_account(Client(), n, "", code=code))
        return _words(main).replace(code, "CODE").replace(f"wren{n}", "WREN")

    assert seen(community.join_code, 4) == seen("ZZ99YY88", 5)

"""A newcomer's way in, as walked on a phone on 2026-12-24.

Someone signed out who opens a join link, the flyer's QR included, is sent to the sign-in page. It
opened on "Welcome back": nothing said the code had been read, and "Create an account" was one small
line at the bottom. When the way back holds a join code, that page now says so and puts the account
first. It never says whose code it is or whether it is right, so every code reads the same there."""

import re
import time
from html import unescape

import pytest
from django.urls import reverse
from django.utils.html import strip_tags

from apps.accounts.idle import SESSION_KEY as IDLE_SESSION_KEY
from apps.accounts.verification import PENDING_JOIN_CODE_KEY
from tests.conftest import CommunityFactory, UserFactory

pytestmark = pytest.mark.django_db

CODE = "AB12CD34"
HAS_A_CODE = "You have an invite code"


def _words(response):
    main = response.content.decode().split("<main", 1)[1].split(">", 1)[1].split("</main>", 1)[0]
    return " ".join(unescape(strip_tags(main)).split())


def _join_link(client, code=CODE):
    """What a phone does with the flyer's QR: open the link, follow it to the page they see."""
    sent_on = client.get(reverse("community-join"), {"code": code})
    assert sent_on.status_code == 302 and sent_on["Location"].startswith(reverse("login"))
    return client.get(sent_on["Location"])


def _sign_in(client, way_back, n, password="testpass123", **fields):
    return client.post(
        f"{reverse('login')}?next={way_back}", {"password": password, **fields}, REMOTE_ADDR=f"10.91.0.{n}"
    )


# ── the page a join link opens on ─────────────────────────────────────────


def test_a_join_link_opens_on_making_an_account(client):
    page = _join_link(client)
    words = _words(page)
    assert page.status_code == 200
    assert HAS_A_CODE in words and "New here?" in words
    assert "Make an account first. Then you join with your code." in words
    assert "Welcome back" not in words
    # The first thing to press is the account; signing in is folded away under it.
    main = page.content.decode().split("<main", 1)[1]
    assert re.search(rf'<a href="{reverse("register")}" class="btn-primary[^"]*">Create an account</a>', main)
    assert main.index("Create an account") < main.index("<details") < main.index('name="password"')
    assert "Been here before? Sign in" in words


def test_someone_with_an_account_signs_in_on_that_same_page(client):
    user = UserFactory()
    page = _join_link(client)
    assert page.context["form"].fields.keys() >= {"username", "password"}
    way_back = page.context["next"]
    signed_in = client.post(
        page.wsgi_request.get_full_path(),
        {"username": user.username, "password": "testpass123"},
        REMOTE_ADDR="10.91.0.1",
    )
    assert signed_in.status_code == 302 and signed_in["Location"] == way_back
    assert client.get(way_back).context["form"].initial["join_code"] == CODE


def test_every_code_reads_the_same_there(client):
    """The page is open to anyone, so it must not become a place to try codes."""
    community = CommunityFactory()

    def seen(code):
        body = _join_link(client, code).content.decode()
        assert community.name not in body
        return re.sub(r'(name="csrfmiddlewaretoken" value=|nonce=)"[^"]*"', "", body).replace(code, "CODE")

    assert seen(community.join_code) == seen("ZZ99YY88")


def test_a_failed_sign_in_puts_its_error_at_the_top(client):
    page = _sign_in(client, f"/join/?code={CODE}", 2, username="nobody", password="wrong")
    words = _words(page)
    assert page.status_code == 200 and page.context["form"].errors
    assert "Welcome back" in words and HAS_A_CODE not in words
    assert "<details" not in page.content.decode().split("<main", 1)[1]


@pytest.mark.parametrize(
    "way_back",
    [
        "",
        "/join/",  # the confirmation link's way back: they have just made an account
        "/join/?code=",
        "/join/?code=%3Cscript%3E",
        "/join/?code=AB12CD34EF567",
        "/c/some-parish/?code=AB12CD34",
        "https://elsewhere.example/join/?code=AB12CD34",
    ],
)
def test_without_a_join_code_in_the_way_back_the_page_is_the_plain_one(client, way_back):
    page = client.get(reverse("login"), {"next": way_back} if way_back else {})
    words = _words(page)
    assert "Welcome back" in words and "New here? Create an account" in words
    assert HAS_A_CODE not in words
    assert PENDING_JOIN_CODE_KEY not in client.session


def test_a_code_kept_from_earlier_does_not_change_plain_sign_in(client):
    _join_link(client)
    assert client.session[PENDING_JOIN_CODE_KEY] == CODE
    assert "Welcome back" in _words(client.get(reverse("login")))


def test_the_code_lives_through_an_idle_sign_out(client, settings):
    """A family tablet someone left signed in. The next person scans the flyer: the idle sign-out
    empties the session before the join page can keep the code, so the sign-in page keeps it."""
    client.force_login(UserFactory())
    session = client.session
    session[IDLE_SESSION_KEY] = time.time() - settings.SESSION_IDLE_TIMEOUT_SECONDS - 60
    session.save()
    page = _join_link(client)
    assert "_auth_user_id" not in client.session
    assert HAS_A_CODE in _words(page)
    assert client.session[PENDING_JOIN_CODE_KEY] == CODE


# ── the sign-up page, for someone holding a code ──────────────────────────


def test_sign_up_says_what_comes_after_for_someone_with_a_code(client):
    _join_link(client)
    page = client.get(reverse("register"))
    words = _words(page)
    assert "After this, you join with your invite code." in words
    # Someone who already has an account goes from here to sign-in and back to the join page.
    assert f'href="{reverse("login")}?next={reverse("community-join")}"' in page.content.decode()
    user = UserFactory()
    signed_in = _sign_in(client, reverse("community-join"), 3, username=user.username)
    assert signed_in["Location"] == reverse("community-join")
    assert client.get(reverse("community-join")).context["form"].initial["join_code"] == CODE

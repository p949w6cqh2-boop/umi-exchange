"""A newcomer's way in, as walked on a phone on 2026-12-24.

Someone signed out who opens a join link, the flyer's QR included, is sent to the sign-in page. It
opened on "Welcome back": nothing said the code had been read, and "Create an account" was one small
line at the bottom. When the way back holds a join code, that page now says so and puts the account
first. It never says whose code it is or whether it is right, so every code reads the same there.

The button on a community's own public page went to that sign-in page too. It starts with an account
now, with a way to sign in beside it."""

import re
import time
from html import unescape

import pytest
from django.urls import reverse
from django.utils.html import strip_tags

from apps.accounts.idle import SESSION_KEY as IDLE_SESSION_KEY
from apps.accounts.verification import PENDING_JOIN_CODE_KEY
from apps.pages.models import CommunityPage
from tests.conftest import CommunityFactory, MemberFactory, UserFactory, register_payload

pytestmark = pytest.mark.django_db

CODE = "AB12CD34"
HAS_A_CODE = "You have an invite code"
# The printed flyer names three steps, and the pages name the same three in the same words. They used to
# skip the one in the middle, so a step nobody had mentioned turned up after the account was made.
ON_THE_INVITE_PAGE = "Make an account, then tap the link in the email we send you. After that, you join with your code."
ON_THE_SIGN_UP_PAGE = "Next, tap the link in the email we send you. Then you join with your invite code."
NO_EMAIL = "No email? Leave this empty. A coordinator can vouch for you in person instead."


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
    assert ON_THE_INVITE_PAGE in words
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
    assert ON_THE_SIGN_UP_PAGE in words
    # Someone who already has an account goes from here to sign-in and back to the join page.
    assert f'href="{reverse("login")}?next={reverse("community-join")}"' in page.content.decode()
    user = UserFactory()
    signed_in = _sign_in(client, reverse("community-join"), 3, username=user.username)
    assert signed_in["Location"] == reverse("community-join")
    assert client.get(reverse("community-join")).context["form"].initial["join_code"] == CODE


@pytest.mark.parametrize("has_a_code", [True, False], ids=["with a code", "without one"])
def test_the_email_box_says_what_leaving_it_empty_means(client, has_a_code):
    if has_a_code:
        _join_link(client)
    main = client.get(reverse("register")).content.decode().split("<main", 1)[1]
    box = re.search(r'<input type="email"[^>]*>', main)[0]
    tied_to = re.search(r'aria-describedby="([^"]*)"', box)[1]
    said = re.search(rf'<p id="{tied_to}"[^>]*>(.*?)</p>', main, re.S)
    assert said and " ".join(unescape(said[1]).split()) == NO_EMAIL


def test_every_hint_and_mistake_on_sign_up_is_tied_to_its_box(client):
    page = _sign_up(client, reverse("register"), 3, username="", password="a", password_confirm="b")
    main = page.content.decode().split("<main", 1)[1]
    named = {one for ids in re.findall(r'aria-describedby="([^"]*)"', main) for one in ids.split()}
    assert {"id_username_error", "id_email_helptext", "id_password_error"} <= named
    assert not named - set(re.findall(r'\bid="([^"]*)"', main))


def test_the_coordinators_own_sign_up_page_does_not_say_it(client):
    """They fill the same form in for a neighbor standing next to them."""
    coordinator = MemberFactory(role="coordinator")
    client.force_login(coordinator.user)
    page = client.get(reverse("intake-register", args=[coordinator.community.slug]))
    assert page.status_code == 200 and "(optional)" in _words(page)
    assert "Leave this empty" not in _words(page)


# ── the button on a community's own public page ───────────────────────────

BOTH_PAGES = pytest.mark.parametrize("which", [0, 1], ids=["the list of pages", "one page"])


@pytest.fixture
def addresses():
    """A community with one page left open for anyone to read: where the list is, and the page."""
    community = CommunityFactory(visibility="public")
    writer = MemberFactory(community=community, role="admin")
    page = CommunityPage.objects.create(
        community=community,
        title="Our story",
        slug="our-story",
        content_md="Hello.",
        created_by=writer,
        show_on_landing=True,
    )
    page.publish(by=writer)
    return [reverse("pages:index", args=[community.slug]), reverse("pages:view", args=[community.slug, page.slug])]


def _door(response):
    """The card under a public page: where its button goes, and where its sign-in line goes."""
    card = response.content.decode().split("Have an invite code for ", 1)[1].split("</div>", 1)[0]
    button = re.search(r'<a href="([^"]*)" class="btn-primary[^"]*">Join with your code</a>', card)
    sign_in = re.search(r'Been here before\? <a href="([^"]*)"[^>]*>Sign in</a>', card)
    return unescape(button[1]), sign_in and unescape(sign_in[1])


@BOTH_PAGES
def test_the_button_starts_a_newcomer_on_an_account(client, addresses, which):
    button, _ = _door(client.get(addresses[which]))
    assert button == f"{reverse('register')}?next={reverse('community-join')}"
    page = client.get(button)
    assert "Create an account" in _words(page) and ON_THE_SIGN_UP_PAGE in _words(page)
    # Someone who has an account already signs in from there and lands on the join page.
    assert f'href="{reverse("login")}?next={reverse("community-join")}"' in page.content.decode()


def _sign_up(client, address, n, **fields):
    return client.post(address, register_payload(**fields), REMOTE_ADDR=f"10.92.0.{n}")


def test_the_sign_up_page_keeps_saying_so_when_the_form_comes_back(client):
    page = _sign_up(client, f"{reverse('register')}?next={reverse('community-join')}", 1, username="")
    assert page.status_code == 200 and page.context["form"].errors
    assert ON_THE_SIGN_UP_PAGE in _words(page)


def test_an_account_made_from_the_button_goes_on_to_the_join_page(client, addresses):
    button, _ = _door(client.get(addresses[0]))
    strong = "Quiet-Harbor-Lantern-42"
    made = _sign_up(
        client, button, 2, username="newneighbor", email="new@example.org", password=strong, password_confirm=strong
    )
    assert "_auth_user_id" in client.session
    assert made.status_code == 302 and made["Location"] == reverse("community-join")


@pytest.mark.parametrize("way_back", ["", "/", "/join", "/c/some-parish/", "https://elsewhere.example/join/"])
def test_only_the_join_page_counts_as_having_a_code(client, way_back):
    words = _words(client.get(reverse("register"), {"next": way_back}))
    assert "Joining a community takes an invite code from someone in it." in words
    assert ON_THE_SIGN_UP_PAGE not in words


@BOTH_PAGES
def test_someone_who_has_been_here_signs_in_beside_it_and_comes_back(client, addresses, which):
    here = addresses[which]
    _, sign_in = _door(client.get(here))
    assert sign_in == f"{reverse('login')}?next={here}"
    assert "Welcome back" in _words(client.get(sign_in))
    member = MemberFactory(community=CommunityPage.objects.get().community)
    assert _sign_in(client, here, 4 + which, username=member.user.username)["Location"] == here
    assert "Join with your code" not in client.get(here).content.decode()


def test_a_member_signed_out_who_opens_their_board_is_not_sent_to_a_second_account(client, addresses):
    """Signed out by a quiet hour, a member's own board opens on the list of public pages. The button
    there makes an account, so the way back in has to stand beside it."""
    page = client.get(f"/c/{CommunityPage.objects.get().community.slug}/", follow=True)
    assert page.redirect_chain[-1][0] == addresses[0]
    assert _door(page)[1] == f"{reverse('login')}?next={addresses[0]}"


@BOTH_PAGES
def test_signed_in_the_button_goes_straight_to_the_join_page(client, addresses, which):
    client.force_login(UserFactory())
    button, sign_in = _door(client.get(addresses[which]))
    assert button == reverse("community-join") and sign_in is None
    assert client.get(button).status_code == 200

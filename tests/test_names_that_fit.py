"""A person's own name is good enough: at sign-up, at sign-in, and on the board (762, 2026-12-27).

"Maria Garcia" and "O'Shea" were refused at sign-up with a line that listed symbols and never said the
word space. Now what a username can't hold is left out, the page says what it became, and typing it
the first way still signs in. And an email address or a phone number never becomes the name neighbors
see: the page asks for one instead.
"""

import unicodedata
from itertools import count

import pytest
from django.contrib.auth import get_user
from django.test import Client
from django.urls import reverse

from apps.accounts.credentials import issue
from apps.accounts.models import RecoveryCredential, User
from apps.accounts.ratelimit import AUTH_ACCT_LIMIT
from apps.accounts.usernames import account_named, counted_as, fit, looks_like_contact
from apps.communities.models import Community, Member, Vouch
from tests.conftest import CommunityFactory, MemberFactory, UserFactory, register_payload

pytestmark = pytest.mark.django_db
PASSWORD = "Str0ng-pass-word!"
ADDRESS = count(1)


def somewhere():
    """A browser at an address nobody used yet: the site counts sign-ups and sign-ins by address."""
    return Client(REMOTE_ADDR=f"198.51.100.{next(ADDRESS)}")


def sign_up(typed, **more):
    client = somewhere()
    fields = register_payload(username=typed, password=PASSWORD, password_confirm=PASSWORD, **more)
    return client, client.post(reverse("register"), fields, follow=True)


def signed_in(user):
    client = Client()
    client.force_login(user)
    return client


# ── At sign-up ────────────────────────────────────────


@pytest.mark.parametrize(
    ("typed", "becomes"),
    [
        ("Maria Garcia", "MariaGarcia"),
        ("O'Shea", "OShea"),
        ("O’Shea", "OShea"),
        ("  Ana   María ", "AnaMaría"),
        ("Smith, John", "SmithJohn"),
        (unicodedata.normalize("NFD", "José Peña"), "JoséPeña"),
        ("李 小龙", "李小龙"),
    ],
)
def test_a_name_with_a_space_or_a_mark_gets_in(typed, becomes):
    client, page = sign_up(typed)
    assert page.status_code == 200
    assert User.objects.filter(username=becomes).count() == 1, User.objects.values_list("username", flat=True)
    assert get_user(client).username == becomes
    # Whichever page comes next, it says what the username is now.
    assert f"Your username is {becomes}" in page.content.decode()


def test_the_same_with_an_email(mailoutbox):
    _, page = sign_up("Maria Garcia", email="maria@example.com")
    body = page.content.decode()
    assert "Your username is MariaGarcia" in body
    assert len(mailoutbox) == 1


def test_a_name_that_fits_is_not_talked_about():
    _, page = sign_up("maria.garcia")
    assert User.objects.filter(username="maria.garcia").exists()
    assert "Your username is maria.garcia" not in page.content.decode()


def test_the_box_says_what_the_name_is_for():
    page = Client().get(reverse("register")).content.decode()
    assert "Spaces don't count" in page or "Spaces don&#x27;t count" in page
    assert "can't be changed later" in page or "can&#x27;t be changed later" in page
    assert "150 characters" not in page


@pytest.mark.parametrize("typed", ["!!!", "' '", "🙂"])
def test_a_name_with_nothing_left_is_asked_for_again(typed):
    _, page = sign_up(typed)
    assert User.objects.count() == 0
    assert "Use letters or numbers" in page.content.decode()


def test_a_taken_name_says_so_and_what_to_do():
    UserFactory(username="mariagarcia")
    _, page = sign_up("Maria Garcia")
    body = page.content.decode()
    assert User.objects.count() == 1
    assert "Someone already has that name. Try adding a number." in body
    assert "user with that username" not in body


def test_a_coordinator_signing_up_a_neighbor_gets_the_same():
    coordinator = MemberFactory(role="coordinator")
    client = signed_in(coordinator.user)
    page = client.post(
        reverse("intake-register", kwargs={"slug": coordinator.community.slug}),
        register_payload(username="Maria Garcia", password=PASSWORD, password_confirm=PASSWORD),
        follow=True,
    )
    assert User.objects.filter(username="MariaGarcia").exists()
    body = page.content.decode()
    assert "Their username is MariaGarcia" in body
    assert "Your username is MariaGarcia" not in body


# ── Coming back ───────────────────────────────────────


@pytest.mark.parametrize("typed", ["Maria Garcia", "maria garcia", " MARIA  GARCIA ", "Maria'Garcia", "mariagarcia"])
def test_the_name_as_first_typed_signs_in(typed):
    user = UserFactory(username="MariaGarcia")
    user.set_password(PASSWORD)
    user.save()
    client = somewhere()
    client.post(reverse("login"), {"username": typed, "password": PASSWORD})
    assert get_user(client) == user


def test_an_accent_typed_as_two_marks_is_the_same_name():
    user = UserFactory(username="JoséLuis")
    user.set_password(PASSWORD)
    user.save()
    client = somewhere()
    client.post(reverse("login"), {"username": unicodedata.normalize("NFD", "José Luis"), "password": PASSWORD})
    assert get_user(client) == user


def test_a_wrong_password_still_stays_out():
    user = UserFactory(username="MariaGarcia")
    user.set_password(PASSWORD)
    user.save()
    client = somewhere()
    client.post(reverse("login"), {"username": "Maria Garcia", "password": PASSWORD + "x"})
    assert not get_user(client).is_authenticated


def test_two_old_accounts_that_differ_by_capitals_stay_two_people():
    small, big = UserFactory(username="mariagarcia"), UserFactory(username="MariaGarcia")
    for user in (small, big):
        user.set_password(PASSWORD + user.username)
        user.save()
    client = somewhere()
    client.post(reverse("login"), {"username": "Maria Garcia", "password": PASSWORD + "MariaGarcia"})
    assert get_user(client) == big
    client = somewhere()
    client.post(reverse("login"), {"username": "MARIA GARCIA", "password": PASSWORD + "MariaGarcia"})
    assert not get_user(client).is_authenticated


def test_the_paper_code_takes_the_name_as_typed():
    user = UserFactory(username="MariaGarcia")
    code = issue(user, RecoveryCredential.PURPOSE_RECOVERY_CODE)
    page = somewhere().post(reverse("recovery-code-redeem"), {"username": "Maria Garcia", "code": code})
    assert page.status_code in (200, 302)
    assert "don&#x27;t match" not in page.content.decode()


def test_every_way_to_type_it_spends_from_one_count():
    """Tries are counted by name. Each spelling that opens an account has to spend from that account's count."""
    UserFactory(username="RosaDelgado")
    spellings = ["Rosa Delgado", "R osa Delgado", "rosadelgado", "ROSA'DELGADO", "rosa delgad o"]
    answers = []
    for i in range(AUTH_ACCT_LIMIT + 1):
        guess = {"username": spellings[i % len(spellings)], "password": f"no-{i}"}
        answers.append(somewhere().post(reverse("login"), guess).status_code)
    assert answers == [200] * AUTH_ACCT_LIMIT + [429]
    # A dot is a letter of a name here, so this one is somebody else, with a count of their own.
    other = somewhere().post(reverse("login"), {"username": "rosa.delgado", "password": "no"})
    assert other.status_code == 200


@pytest.mark.parametrize("stored", ["MariaGarcia", "İnci", "ﬁona", "Straße", "Kelvin", "maria.garcia", "Ｗide"])
def test_no_spelling_that_opens_an_account_has_a_count_of_its_own(stored):
    user = UserFactory(username=stored)
    ways = [stored, stored.lower(), stored.upper(), stored.title(), f" {stored} ", stored[:2] + " " + stored[2:]]
    ways += [unicodedata.normalize(form, way) for form in ("NFC", "NFD", "NFKC", "NFKD") for way in ways]
    assert account_named(stored) == user
    # Same small letters, as typed or fitted. The database finds no more than these, and may find fewer.
    alike = [way for way in ways if stored.lower() in (way.lower(), fit(way).lower())]
    assert len(alike) > 5 and all(way in alike for way in ways if account_named(way) == user)
    assert {counted_as(way) for way in alike} == {counted_as(stored)}


def test_a_phone_the_owner_used_before_still_gets_in_when_a_stranger_used_up_the_tries():
    user = UserFactory(username="RuthAlvarez")
    user.set_password(PASSWORD)
    user.save()
    phone = somewhere()
    phone.post(reverse("login"), {"username": "Ruth Alvarez", "password": PASSWORD})
    assert get_user(phone) == user
    phone.post(reverse("logout"))
    for i in range(AUTH_ACCT_LIMIT + 1):
        somewhere().post(reverse("login"), {"username": "ruthalvarez", "password": f"no-{i}"})
    assert somewhere().post(reverse("login"), {"username": "Ruth Alvarez", "password": PASSWORD}).status_code == 429
    phone.post(reverse("login"), {"username": "Ruth Alvarez", "password": PASSWORD})
    assert get_user(phone) == user


# ── A vouch is not a sign-in ──────────────────────────


def test_a_vouch_still_wants_the_exact_name():
    """Nothing is asked after a vouch, no password and no code, so a near miss must not land on anybody."""
    coordinator = MemberFactory(role="coordinator")
    UserFactory(username="MariaGarcia", email_confirmed_at=None, verified_at=None)
    client = signed_in(coordinator.user)
    page = client.post(
        reverse("member-vouch", kwargs={"slug": coordinator.community.slug}),
        {"username": "Maria Garcia"},
        follow=True,
    )
    assert Vouch.objects.count() == 0
    assert "no spaces" in page.content.decode()


# ── On the board ──────────────────────────────────────

CONTACTS = ["maria@example.com", "555-0134", "+15550134567", "5550134567"]


@pytest.mark.parametrize("name", CONTACTS)
def test_what_looks_like_contact_details(name):
    assert looks_like_contact(name)


@pytest.mark.parametrize(
    "name", ["maria", "Maria G.", "@maria", "maria2026", "Unit 5550134", "St. Pat's 2026", "", None]
)
def test_what_does_not(name):
    assert not looks_like_contact(name)


@pytest.mark.parametrize("username", CONTACTS)
def test_contact_details_never_become_the_board_name(username):
    community = CommunityFactory()
    user = UserFactory(username=username)
    client = signed_in(user)
    page = client.get(reverse("community-join")).content.decode()
    assert "Leave it empty" not in page
    page = client.post(reverse("community-join"), {"join_code": community.join_code, "display_name": ""})
    assert Member.objects.filter(user=user).count() == 0
    assert "What should neighbors call you?" in page.content.decode()
    client.post(reverse("community-join"), {"join_code": community.join_code, "display_name": "Maria"})
    assert Member.objects.get(user=user).display_name == "Maria"


@pytest.mark.parametrize("typed", CONTACTS)
def test_nobody_puts_contact_details_there_by_mistake(typed):
    community = CommunityFactory()
    user = UserFactory(username="maria")
    page = signed_in(user).post(reverse("community-join"), {"join_code": community.join_code, "display_name": typed})
    assert Member.objects.filter(user=user).count() == 0
    assert "Everyone on the board sees this name" in page.content.decode()


@pytest.mark.parametrize(
    "typed",
    [
        "Maria (joined Mar 3, 2026)",
        "Maria, JOINED March 3",
        "Maria (j o i n e d Mar 3, 2026)",
        "Maria (j0ined Mar 3, 2026)",
        "Maria (jo1ned Mar 3, 2026)",
        "Maria (jo\u0131ned Mar 3, 2026)",  # an i without its dot
        "Maria (jo\u200bined Mar 3, 2026)",  # a space of no width
        "Maria (\U0001d409oined Mar 3, 2026)",  # a bold J
        "Maria (j\u043eined Mar 3, 2026)",  # an o from the Cyrillic alphabet
        "Maria \uff08\uff4a\uff4f\uff49\uff4e\uff45\uff44 Mar 3, 2026\uff09",  # wide letters
    ],
)
def test_the_day_somebody_joined_is_for_the_board_to_say(typed):
    community = CommunityFactory()
    user = UserFactory(username="maria")
    client = signed_in(user)
    page = client.post(reverse("community-join"), {"join_code": community.join_code, "display_name": typed})
    assert "Just your name, please." in page.content.decode()
    fields = {"name": "St. Monica", "description": "", "visibility": "private", "display_name": typed}
    page = client.post(reverse("community-create"), fields)
    assert "Just your name, please." in page.content.decode()
    assert Member.objects.filter(user=user).count() == 0


def test_a_username_that_says_the_day_is_no_name_for_the_board():
    community = CommunityFactory()
    user = UserFactory(username="MariajoinedMar32026")
    client = signed_in(user)
    assert "Leave it empty" not in client.get(reverse("community-join")).content.decode()
    page = client.post(reverse("community-join"), {"join_code": community.join_code, "display_name": ""})
    assert "What should neighbors call you?" in page.content.decode()
    assert Member.objects.filter(user=user).count() == 0


def test_an_empty_box_still_means_the_username_and_the_page_says_so_first():
    community = CommunityFactory()
    user = UserFactory(username="maria")
    client = signed_in(user)
    page = client.get(reverse("community-join")).content.decode()
    assert "Leave it empty" in page and "<strong>maria</strong>" in page
    client.post(reverse("community-join"), {"join_code": community.join_code, "display_name": ""})
    assert Member.objects.get(user=user).display_name == "maria"


@pytest.mark.parametrize("typed", ["\u3164", "\u200b\u200b", " \ufe0f"])
def test_a_name_nobody_can_see_is_an_empty_box(typed):
    community = CommunityFactory()
    user = UserFactory(username="maria")
    signed_in(user).post(reverse("community-join"), {"join_code": community.join_code, "display_name": typed})
    assert Member.objects.get(user=user).display_name == "maria"


def test_a_very_long_username_can_join_too():
    community = CommunityFactory()
    user = UserFactory(username="m" * 150)
    page = signed_in(user).post(reverse("community-join"), {"join_code": community.join_code, "display_name": ""})
    assert page.status_code == 302
    assert Member.objects.get(user=user).display_name == "m" * 100


def test_whoever_starts_a_community_picks_their_name_too():
    user = UserFactory(username="maria@example.com")
    client = signed_in(user)
    fields = {"name": "St. Monica", "description": "", "visibility": "private"}
    page = client.post(reverse("community-create"), fields)
    assert Community.objects.count() == 0
    assert "What should neighbors call you?" in page.content.decode()
    client.post(reverse("community-create"), fields | {"display_name": "Maria"})
    assert Member.objects.get(user=user).display_name == "Maria"


def test_a_founder_with_an_ordinary_username_can_leave_it_empty():
    user = UserFactory(username="maria")
    fields = {"name": "St. Monica", "description": "", "visibility": "private"}
    signed_in(user).post(reverse("community-create"), fields)
    assert Member.objects.get(user=user).display_name == "maria"

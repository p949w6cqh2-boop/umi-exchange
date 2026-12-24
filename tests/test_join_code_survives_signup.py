"""A join link's code survives sign-up and the email link (option 289, the steward's key
2026-12-09).

The parish flyer's QR opens /join/?code=<code>. A newcomer has no account, so the join page
sends them to sign in; they sign up; and joining also needs a confirmed email, so they confirm
it by the link we mail them, which landed on account settings. Every hop dropped the code, and
the newcomer met an empty join form. Now the join page keeps a well-formed code from its link
in the session, offers it again when they come back, and the confirmation link brings them back
to it. Only the code is kept, never a URL, so nothing here redirects anywhere a visitor typed."""

import re
import time

import pytest
from django.core import mail, signing
from django.urls import reverse

from apps.accounts.verification import HONEYPOT_TS_SALT, PENDING_JOIN_CODE_KEY
from apps.communities.models import Member
from tests.conftest import CommunityFactory, UserFactory

pytestmark = pytest.mark.django_db

STRONG = "Str0ng-p4ss!x9-neighbor"
CONFIRM_LINK = re.compile(r"https?://\S+/auth/email/confirm/[^\s/]+/")


def _register(client, n, username, email):
    """POST the register form like a human: honeypot empty, form age past the minimum."""
    ts = signing.dumps(time.time() - 30, salt=HONEYPOT_TS_SALT)
    return client.post(
        reverse("register"),
        {
            "username": username,
            "email": email,
            "password": STRONG,
            "password_confirm": STRONG,
            "website": "",
            "hp_ts": ts,
        },
        REMOTE_ADDR=f"10.89.0.{n}",
    )


def _confirm_link(message):
    found = CONFIRM_LINK.search(message.body)
    assert found, message.body
    return found.group(0)


def test_a_signed_out_visitor_keeps_the_code_from_the_link(client):
    response = client.get(reverse("community-join"), {"code": "ab12cd34"})
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("login"))
    assert client.session[PENDING_JOIN_CODE_KEY] == "AB12CD34"


@pytest.mark.parametrize("bad", ["<script>", "AB12CD34EF567", "AB-12CD", "   "])
def test_a_malformed_code_is_not_kept(client, bad):
    client.get(reverse("community-join"), {"code": bad})
    assert PENDING_JOIN_CODE_KEY not in client.session


def test_the_kept_code_fills_the_join_form(client):
    client.get(reverse("community-join"), {"code": "AB12CD34"})
    client.force_login(UserFactory())
    response = client.get(reverse("community-join"))
    assert response.status_code == 200
    assert response.context["form"].initial["join_code"] == "AB12CD34"


def test_a_code_in_the_link_wins_over_a_kept_one(client):
    client.get(reverse("community-join"), {"code": "AB12CD34"})
    client.force_login(UserFactory())
    response = client.get(reverse("community-join"), {"code": "zz99yy88"})
    assert response.context["form"].initial["join_code"] == "ZZ99YY88"
    assert client.session[PENDING_JOIN_CODE_KEY] == "ZZ99YY88"


def test_the_whole_newcomer_path_ends_at_a_filled_join_form(client):
    community = CommunityFactory()
    code = community.join_code
    client.get(reverse("community-join"), {"code": code.lower()})  # the QR, signed out
    assert _register(client, 1, "brigid", "brigid@example.org").status_code == 302

    confirmed = client.get(_confirm_link(mail.outbox[-1]))  # the email link
    assert confirmed.status_code == 302
    assert confirmed["Location"] == reverse("community-join")

    page = client.get(reverse("community-join"))
    assert page.status_code == 200
    assert page.context["form"].initial["join_code"] == code

    joined = client.post(reverse("community-join"), {"join_code": code})
    assert joined.status_code == 302
    assert Member.objects.filter(user__username="brigid", community=community, is_active=True).exists()
    assert PENDING_JOIN_CODE_KEY not in client.session


def test_without_a_kept_code_the_email_link_goes_to_the_join_page_too(client):
    """It used to go to their settings, where nothing says how to join (2026-12-23). Someone who is
    already in a community still lands on settings (tests/test_first_day.py)."""
    assert _register(client, 2, "colm", "colm@example.org").status_code == 302
    response = client.get(_confirm_link(mail.outbox[-1]))
    assert response["Location"] == reverse("community-join")

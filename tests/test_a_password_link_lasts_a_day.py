"""A link that sets a new password is good once, and for a day. A code for getting back in may be valid for at most
"24 hours when sent to an email address" (NIST SP 800-63B-4, 4.2.1.2). Ours used to work for three days."""

import re
from datetime import datetime, timedelta
from random import randrange

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .conftest import UserFactory

pytestmark = pytest.mark.django_db
GONE = "This link doesn't work anymore."
NEW = "a-Brand-new-pass-77"


def _somewhere():
    """A browser with an address of its own, so no limit from another test counts here."""
    return Client(REMOTE_ADDR=f"10.{randrange(256)}.{randrange(256)}.{randrange(256)}")


def _asked():
    """Somebody forgot their password: the page they see next, and the email."""
    UserFactory(username="ada", email="ada@example.org", email_confirmed_at=timezone.now())
    mail.outbox.clear()
    page = _somewhere().post(reverse("password_reset"), {"email": "ada@example.org"}, follow=True)
    (message,) = mail.outbox
    return page, message


@pytest.fixture
def link():
    return re.search(r"https?://[^/\s]+(/\S+)", _asked()[1].body)[1]


def _words(page):
    return " ".join(page.content.decode().replace("&#x27;", "'").split())


def _later(monkeypatch, **time):
    monkeypatch.setattr(PasswordResetTokenGenerator, "_now", lambda self: datetime.now() + timedelta(**time))


@pytest.mark.parametrize("hours, opens", [(0, True), (23, True), (25, False), (71, False)])
def test_the_link_opens_until_the_next_day(link, monkeypatch, hours, opens):
    _later(monkeypatch, hours=hours)
    page = _words(Client().get(link, follow=True))
    assert (GONE in page, 'name="new_password1"' in page) == (not opens, opens)


def test_the_link_works_once(link):
    client = _somewhere()
    form = client.get(link, follow=True)
    done = client.post(form.request["PATH_INFO"], {"new_password1": NEW, "new_password2": NEW}, follow=True)
    assert done.redirect_chain[-1][0] == reverse("password_reset_complete")
    again = _words(Client().get(link, follow=True))
    assert GONE in again and f'href="{reverse("password_reset")}"' in again, "and the page has the way to a new one"


def test_the_page_and_the_email_say_how_long_it_works():
    page, message = _asked()
    assert "It works once, and for one day." in _words(page)
    assert "The link works once, and for one day." in message.body

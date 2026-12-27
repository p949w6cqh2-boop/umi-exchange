"""An email address is matched letter for letter, capitals aside (2026-12-27).

The database compares in capitals, where two different letters can come out as the same one. So whoever it
finds is checked once more, and what we send goes to the address the account holds, never to the one typed in.
"""

from itertools import count

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from tests.conftest import UserFactory

pytestmark = pytest.mark.django_db
BOTH_PAGES = pytest.mark.parametrize("page", ["username_recovery", "password_reset"])
ADDRESS = count(1)


def ask(page, email):
    """From a place nobody asked from yet: the site counts these by where they come from."""
    return Client(REMOTE_ADDR=f"203.0.113.{next(ADDRESS)}").post(reverse(page), {"email": email})


def neighbor(name, email):
    user = UserFactory(username=name, email=email, email_confirmed_at=timezone.now())
    user.set_password("Str0ng-pass-word!")
    user.save()
    return user


@BOTH_PAGES
@pytest.mark.parametrize(
    "typed",
    [
        "ro\u017fie@parish.example",
        "ros\u0131e@parish.example",
        "rosie@par\u0131sh.example",
        "rosie@pari\u017fh.example",
    ],
)
def test_another_letter_is_another_address(page, typed):
    neighbor("Rosie", "rosie@parish.example")
    answer = ask(page, typed)
    assert (answer.status_code, answer["Location"]) == (302, reverse(f"{page}_done"))  # what everyone sees
    assert mail.outbox == []


@BOTH_PAGES
def test_capitals_are_no_matter_and_it_goes_to_the_address_we_hold(page):
    rosie = neighbor("Rosie", "Rosie@parish.example")
    ask(page, "ROSIE@Parish.Example")
    assert [letter.to for letter in mail.outbox] == [[rosie.email]]


def test_two_addresses_that_differ_by_capitals_each_hear_their_own_name_only():
    neighbor("Rosalind", "R.Alvarez@parish.example")
    neighbor("Ramona", "r.alvarez@parish.example")
    ask("username_recovery", "r.alvarez@parish.example")
    heard = {letter.to[0]: [name for name in ("Rosalind", "Ramona") if name in letter.body] for letter in mail.outbox}
    assert heard == {"R.Alvarez@parish.example": ["Rosalind"], "r.alvarez@parish.example": ["Ramona"]}

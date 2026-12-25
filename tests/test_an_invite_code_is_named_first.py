"""Joining takes an invite code, and a newcomer hears it before making an account (2026-12-24).

Walked on a phone: the front page offers "Join a community", that opens sign-up, and only after
making an account did the join page ask for a code nobody had mentioned. The front page and the
sign-up page say it now, both in the word the join page uses."""

from html import unescape

import pytest
from django.urls import reverse
from django.utils.html import strip_tags

from apps.accounts.verification import PENDING_JOIN_CODE_KEY

pytestmark = pytest.mark.django_db

NEEDS_A_CODE = "Joining a community takes an invite code from someone in it. Starting your own doesn't."


def _main(client, name):
    return client.get(reverse(name)).content.decode().split("<main", 1)[1].split("</main>", 1)[0]


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


def test_the_front_page_says_it_right_under_the_button(client):
    main = _main(client, "landing")
    line = "You'll need an invite code from someone in it."
    words = _words(main)
    assert words.index("Join a community") < words.index(line) < words.index("this week")


def test_the_front_page_calls_it_one_thing(client):
    words = _words(_main(client, "landing"))
    assert "Ask your coordinator for the invite code, or start a board for your own parish." in words
    assert "community code" not in words.lower()


def test_the_join_page_uses_the_same_word():
    with open("templates/communities/join.html", encoding="utf-8") as f:
        assert ">Invite code</label>" in f.read()


def test_sign_up_says_it_before_the_form(client):
    main = _main(client, "register")
    assert NEEDS_A_CODE in _words(main.split("<form", 1)[0])


def test_sign_up_does_not_tell_someone_holding_a_code_to_go_and_get_one(client):
    client.get(reverse("community-join"), {"code": "AB12CD34"})
    assert client.session[PENDING_JOIN_CODE_KEY] == "AB12CD34"
    above = _words(_main(client, "register").split("<form", 1)[0])
    assert "After this, you join with your invite code." in above and NEEDS_A_CODE not in above

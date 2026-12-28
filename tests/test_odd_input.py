"""Odd input gets an ordinary answer, never "Something went wrong" (752, 2026-12-27).

A page that is told where to send someone afterwards crashed when that wasn't an address. A search or
a reason with an empty byte in it crashed too, because Postgres can't keep one. Nobody types either by
hand: they come from a broken program or an old bookmark.
"""

import time
from itertools import count

import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts.models import User
from apps.casework.middleware import SESSION_KEY, SESSION_USER_KEY
from apps.common.odd_input import NoEmptyByteMiddleware
from apps.common.way_back import way_back
from apps.moderation.models import Block
from tests.conftest import MemberFactory, UserFactory

pytestmark = pytest.mark.django_db
PASSWORD = "Str0ng-pass-word!"
ADDRESS = count(1)


def browser(user, *, notes_open=False):
    client = Client(REMOTE_ADDR=f"192.0.2.{next(ADDRESS)}", raise_request_exception=False)
    client.force_login(user)
    if notes_open:
        session = client.session
        session[SESSION_KEY], session[SESSION_USER_KEY] = time.time(), str(user.pk)
        session.save()
    return client


# ── "Send me back to" ─────────────────────────────────

ELSEWHERE = [
    "words",
    "a b",
    "javascript:alert(1)",
    "//elsewhere.example/x",
    "/\\elsewhere.example",
    "https://elsewhere.example/",
]


@pytest.mark.parametrize("typed", ELSEWHERE)
def test_after_a_block_you_land_on_the_board(typed):
    me = MemberFactory()
    them = MemberFactory(community=me.community)
    answer = browser(me.user).post(
        reverse("moderation:block", kwargs={"slug": me.community.slug}), {"blocked_id": them.pk, "next": typed}
    )
    assert answer.status_code == 302, answer.content[:200]
    assert answer["Location"] == reverse("community-feed", kwargs={"slug": me.community.slug})
    assert Block.objects.count() == 1


@pytest.mark.parametrize("typed", ELSEWHERE)
def test_after_a_new_theme_you_land_on_settings(typed):
    admin = MemberFactory(role="admin")
    url = reverse("community-settings", kwargs={"slug": admin.community.slug})
    answer = browser(admin.user).post(url, {"action": "set_theme", "theme": "parish", "next": typed})
    assert (answer.status_code, answer["Location"]) == (302, url)


@pytest.mark.parametrize("typed", ELSEWHERE)
def test_after_the_password_you_land_on_the_cases(typed):
    coordinator = MemberFactory(role="coordinator")
    coordinator.user.set_password(PASSWORD)
    coordinator.user.save()
    slug = {"slug": coordinator.community.slug}
    client = browser(User.objects.get(pk=coordinator.user.pk))
    answer = client.post(reverse("casework:reauth", kwargs=slug), {"password": PASSWORD, "next": typed})
    assert (answer.status_code, answer["Location"]) == (302, reverse("casework:list", kwargs=slug))


def test_a_page_of_ours_is_still_where_you_go():
    me = MemberFactory()
    them = MemberFactory(community=me.community)
    back = reverse("notification-list") + "?page=2"
    answer = browser(me.user).post(
        reverse("moderation:block", kwargs={"slug": me.community.slug}), {"blocked_id": them.pk, "next": back}
    )
    assert (answer.status_code, answer["Location"]) == (302, back)


@pytest.mark.parametrize("typed", [*ELSEWHERE, "", None])
def test_the_helper_says_no(typed):
    assert way_back(RequestFactory().get("/"), typed) is None


def test_the_helper_says_yes():
    assert way_back(RequestFactory().get("/"), "/c/st-monica/?type=need")["Location"] == "/c/st-monica/?type=need"


# ── The empty byte ────────────────────────────────────


def test_a_search_with_an_empty_byte_is_turned_away():
    member = MemberFactory()
    feed = reverse("community-feed", kwargs={"slug": member.community.slug})
    assert browser(member.user).get(feed, {"q": "ri\x00de"}).status_code == 400
    assert browser(member.user).get(feed, {"q": "ride"}).status_code == 200


def test_in_the_case_list_too():
    coordinator = MemberFactory(role="coordinator")
    cases = reverse("casework:list", kwargs={"slug": coordinator.community.slug})
    client = browser(coordinator.user, notes_open=True)
    assert client.get(cases, {"q": "a\x00b"}).status_code == 400
    assert client.get(cases, {"q": "ab"}).status_code == 200


def test_in_a_reason_too_and_nothing_is_saved():
    me = MemberFactory()
    them = MemberFactory(community=me.community)
    url = reverse("moderation:block", kwargs={"slug": me.community.slug})
    assert browser(me.user).post(url, {"blocked_id": them.pk, "reason": "a\x00b"}).status_code == 400
    assert Block.objects.count() == 0
    assert browser(me.user).post(url, {"blocked_id": them.pk, "reason": "ab"}).status_code == 302
    assert Block.objects.count() == 1


def through_the_door(request):
    return NoEmptyByteMiddleware(lambda _request: HttpResponse("in"))(request)


def test_everything_else_goes_through_untouched():
    make = RequestFactory()
    for request in (
        make.get("/", {"q": "O'Shea 👋 %00 \\x00"}),
        make.post("/", {"a": "b", "c": ["d", "e"]}),
        make.post("/", '{"drafts": []}', content_type="application/json"),
        make.put("/", b"\x00\x01", content_type="application/octet-stream"),
        make.head("/"),
    ):
        assert through_the_door(request).content == b"in"
    kept = make.post("/", '{"drafts": []}', content_type="application/json")
    through_the_door(kept)
    assert kept.body == b'{"drafts": []}'


def test_a_name_of_a_box_can_not_hold_one_either():
    from django.core.exceptions import BadRequest

    with pytest.raises(BadRequest):
        through_the_door(RequestFactory().post("/", {"a\x00": "b"}))


def test_someone_signed_out_gets_the_same_answer():
    UserFactory()
    client = Client(REMOTE_ADDR=f"192.0.2.{next(ADDRESS)}", raise_request_exception=False)
    assert client.post(reverse("login"), {"username": "a\x00b", "password": "x"}).status_code == 400

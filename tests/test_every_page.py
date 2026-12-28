"""A tireless neighbor: opens every page as everybody, and puts something odd in every box (752, 2026-12-27).

It finds the addresses by itself, so a new page is looked after from its first day. When it stops you:
a page that doesn't open, a box nobody named or nobody can see, a page that asks the database once for every
row, or a box where something odd ends in "Something went wrong".
"""

import inspect
import itertools
import re
import socket
import sys

import pytest
from django import forms
from django.core.signals import got_request_exception
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.casework.tests.conftest import _encryption_key, make_note, world  # noqa: F401
from tests.conftest import CommunityFactory, MemberFactory, UserFactory, register_payload
from tests.every_page import Page, address, browser, more_of_everything, one_of_everything, routes

pytestmark = pytest.mark.django_db


@pytest.fixture
def town(world, make_note, settings):  # noqa: F811
    settings.RATELIMIT_ENABLE = settings.RATELIMIT_ENABLED = False
    return one_of_everything(world, make_note(author=world.admin))


@pytest.fixture
def people(town):
    return {
        "coordinator": browser(town.admin_u, 1),
        "next visitor": browser(town.coord2_u, 2),
        "member": browser(town.plain_u, 3),
        "stranger": browser(None, 4),
    }


def pages(town, people):
    """Every page each of them can open: (who, route, answer)."""
    for route, _view in routes():
        for who, client in people.items():
            answer = client.get(address(route, town))
            yield who, route, answer


def test_every_page_opens_and_every_box_on_it_has_a_name_and_a_look(town, people):
    broken, nameless, plain, opened = [], set(), set(), 0
    for who, route, answer in pages(town, people):
        if answer.status_code >= 500:
            broken.append(f"{who} {route}")
        if answer.status_code == 200 and "html" in answer.get("Content-Type", ""):
            opened += 1
            page = Page(answer.content.decode())
            nameless |= {f"{route}: {box}" for box in page.nameless}
            plain |= {f"{route}: {box}" for box in page.plain}
    assert broken == []
    assert sorted(nameless) == []
    assert sorted(plain) == [], "a box with no class has no edge: give it umi-input"
    assert opened > 130, "each of the four should get well over 30 pages"


def test_what_was_told_in_confidence_is_on_no_page_for_anybody_else(town, people):
    """A number, an address, a name and what a case says, planted in the town. Every page looks for them, also the page
    nobody has thought of yet (788, 2026-12-28)."""
    asked = town.subject_member.user
    type(asked).objects.filter(pk=asked.pk).update(
        phone="555-014-7788",
        email="planted@example.org",
        phone_confirmed_at=timezone.now(),
        email_confirmed_at=timezone.now(),
    )
    town.person.display_name = "Planted Maria"
    town.person.save()
    town.note.body = "Planted words about the rent."
    town.note.save()
    town.case.summary = "Planted summary."
    town.case.save()
    planted = {
        "number": "5550147788",
        "address": "planted@example.org",
        "name": "Planted Maria",
        "note": "Planted words",
        "summary": "Planted summary",
    }
    elsewhere = MemberFactory(user=UserFactory(), community=CommunityFactory(), role="admin")
    people = {**people, "somebody from another board": browser(elsewhere.user, 5)}
    met = {who: set() for who in people}
    for who, route, answer in pages(town, people):
        page = b"".join(answer).decode("utf-8", "replace")
        for what, words in planted.items():
            if words in page or words in re.sub(r"\D", "", page):
                met[who].add(what)
                assert who not in ("stranger", "somebody from another board"), (who, what, route)
                assert (who, what) not in {("member", "note"), ("member", "summary"), ("member", "name")}, (
                    who,
                    what,
                    route,
                )
    # It can see them: each is on a page for somebody who may.
    assert set.union(*met.values()) == set(planted), met


def test_a_page_asks_the_database_no_more_when_there_is_more_on_it(town, people):
    def questions():
        asked = {}
        for route, _view in routes():
            for who in ("coordinator", "next visitor", "member"):
                with CaptureQueriesContext(connection) as queries:
                    answer = people[who].get(address(route, town))
                if answer.status_code == 200:
                    asked[f"{who} {route}"] = len(queries)
        return asked

    more_of_everything(town, 3)
    questions()  # the first look fills what is kept in memory
    few = questions()
    more_of_everything(town, 12)
    many = questions()
    assert {page: (few[page], many[page]) for page in few if many[page] > few[page] + 3} == {}


# ── Something odd in every box ────────────────────────

ODD = {
    "words where a number, a date or an address belongs": "words",
    "a small raised 2, a digit to Python that isn't a number": "\u00b2",
    "a number too long to keep": "9" * 400,
    "February 30": "2026-02-30",
    "February 30 at ten": "2026-02-30T10:00",
    "the last day there is": "9999-12-31",
    "two lines where one belongs": "a\r\nb",
    "an empty byte": "a\x00b",
}


def boxes_the_code_reads(view):
    """The names a view reads by itself, off its source and its forms: no page has to show them."""
    owner = getattr(view, "view_class", None) or inspect.unwrap(view)
    ours = [part for part in getattr(owner, "__mro__", [owner]) if part.__module__.startswith("apps.")]
    source = "\n".join(inspect.getsource(part) for part in ours)
    names = {
        how: set(re.findall(rf"{how.upper()}(?:\.get|\.getlist)?[(\[]\s*[\"']([\w-]+)", source))
        for how in ("post", "get")
    }
    module = sys.modules[owner.__module__]
    used = [getattr(module, name, None) for name in set(re.findall(r"\b(\w+Form)\b", source))]
    for form in [*used, getattr(owner, "form_class", None)]:
        if inspect.isclass(form) and issubclass(form, forms.BaseForm):
            names["post"] |= set(form.base_fields)
    return names


def press(client, how, url, sends):
    """One press, all the way through its emails and notices, and then put back as it was. True: it broke."""
    broke = []

    def heard(**_):
        broke.append(True)

    got_request_exception.connect(heard)
    try:
        with transaction.atomic():
            with TestCase.captureOnCommitCallbacks(execute=True):
                answer = getattr(client, how)(url, sends)
                b"".join(answer.streaming_content if answer.streaming else [])
            transaction.set_rollback(True)
    finally:
        got_request_exception.disconnect(heard)
    return answer.status_code, bool(broke) or answer.status_code >= 500


@pytest.fixture
def nothing_leaves_this_machine(monkeypatch):
    connect = socket.socket.connect

    def only_home(self, where):
        if isinstance(where, tuple) and where[0] not in ("127.0.0.1", "localhost", "::1"):
            raise OSError("a test doesn't call anybody")
        return connect(self, where)

    monkeypatch.setattr(socket.socket, "connect", only_home)


@pytest.mark.parametrize("who", ["coordinator", "member"])
def test_something_odd_in_a_box_gets_an_ordinary_answer(town, people, nothing_leaves_this_machine, who):
    client, on_the_page = people[who], {}
    for _who, route, answer in pages(town, {who: client}):
        if answer.status_code == 200 and "html" in answer.get("Content-Type", ""):
            for (how, where), sends in Page(answer.content.decode()).forms.items():
                where = (where or address(route, town)).split("?")[0]
                on_the_page.setdefault((how, where), {}).update(sends)

    broke, tried = [], 0
    for (route, view), how in itertools.product(routes(), ("post", "get")):
        url = address(route, town)
        sends = dict.fromkeys(boxes_the_code_reads(view)[how], "words" if how == "post" else "")
        sends |= on_the_page.get((how, url), {})
        if "website" in sends:
            sends |= register_payload()
        status, crashed = press(client, how, url, sends)
        if crashed:
            broke.append(f"{how} {route}, as the page sends it")
        if status in (403, 404, 405) or (how == "get" and not sends):
            continue
        for box, (what, value) in itertools.product(sorted(sends), ODD.items()):
            tried += 1
            if press(client, how, url, {**sends, box: value})[1]:
                broke.append(f"{how} {route}: {what}, in {box}")
    assert broke == []
    assert tried > 500


# ── It can see all of that ────────────────────────────


def test_it_would_notice(town, people, monkeypatch):
    from apps.communities import views

    monkeypatch.setattr(views.LandingView, "get", lambda self, request, *args, **kwargs: 1 / 0)
    assert press(people["stranger"], "get", "/", {}) == (500, True)
    assert "stranger " in {f"{who} {route}" for who, route, answer in pages(town, people) if answer.status_code == 500}

    page = Page(
        '<form method="post"><label>Town</label><input name="town"><label for="b">Street</label>'
        '<input id="b" name="s" class="umi-input">'
        '<label>Mine <input type="checkbox" name="mine"></label><input name="q" placeholder="Look for">'
        '<select name="c" aria-label="Color"><option value="red">Red</option></select><label for="t"> </label>'
        '<textarea id="t" name="words"></textarea><input type="hidden" name="next" value="/x/"></form>'
    )
    assert page.nameless == ["text town", "text q", "textarea words"]
    assert page.plain == ["text town", "text q", "select c", "textarea words"]
    assert page.forms == {
        ("post", ""): {"town": "", "s": "", "mine": "on", "q": "", "c": "red", "words": "words", "next": "/x/"}
    }

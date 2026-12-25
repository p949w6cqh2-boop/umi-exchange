"""Key 631 (2026-12-25): a neighbor who comes back can find their own board from wherever they land.

Someone already in a community opened the front page and read "Join a community. You'll need an invite
code", as if they had never been here, and nothing on it led to their board. The name at the top of the
page led back to that same page, and so did "Go home" on a page that went wrong."""

import re
import time
from html import unescape
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.accounts.idle import SESSION_KEY as IDLE_SESSION_KEY
from apps.communities.models import Member
from tests.conftest import CommunityFactory, MemberFactory, UserFactory

pytestmark = pytest.mark.django_db

NEEDS_A_CODE = "You'll need an invite code from someone in it."
ASK_FOR_THE_CODE = "Ask your coordinator for the invite code"


@pytest.fixture
def world():
    """Ada is in two communities and joined Lakeside last. Newt has an account and is in none."""
    ada = UserFactory()
    harbor, lakeside = CommunityFactory(name="Little Harbor"), CommunityFactory(name="Lakeside & Friends")
    in_harbor, in_lakeside = MemberFactory(user=ada, community=harbor), MemberFactory(user=ada, community=lakeside)
    Member.objects.filter(pk=in_harbor.pk).update(joined_at=timezone.now() - timezone.timedelta(days=9))
    newt = UserFactory()
    return SimpleNamespace(
        ada=ada, newt=newt, harbor=harbor, lakeside=lakeside, in_harbor=in_harbor, in_lakeside=in_lakeside
    )


def _client(user=None):
    client = Client()
    if user is not None:
        client.force_login(user)
    return client


def _home(community):
    return reverse("hub:community", args=[community.slug])


def _main(client):
    body = client.get(reverse("landing")).content.decode()
    return body.split("<main", 1)[1].split("</main>", 1)[0]


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


def _main_buttons(html):
    """(where it goes, what it says) for each main button."""
    found = re.findall(r'<a href="([^"]+)" class="btn-primary[^"]*"[^>]*>(.*?)</a>', html, re.S)
    return [(href, _words(label).replace("→", "").strip()) for href, label in found]


# ── the front page ────────────────────────────────────────────────────────


def test_the_front_page_leads_a_member_to_their_own_board(world):
    main = _main(_client(world.in_harbor.user))
    assert _main_buttons(main) == [(_home(world.lakeside), "Go to Lakeside & Friends")] * 2
    words = _words(main)
    assert NEEDS_A_CODE not in words and ASK_FOR_THE_CODE not in words


def test_it_goes_to_the_one_they_were_last_in(world):
    client = _client(world.ada)
    assert client.get(_home(world.harbor)).status_code == 200
    assert _main_buttons(_main(client))[0] == (_home(world.harbor), "Go to Little Harbor")


def test_the_front_page_and_slash_hub_agree(world):
    client = _client(world.ada)
    for visit in (None, world.harbor, world.lakeside):
        if visit:
            client.get(_home(visit))
        assert client.get(reverse("hub:index")).url == _main_buttons(_main(client))[0][0]


def test_a_community_they_left_or_that_closed_is_never_the_way_home(world):
    client = _client(world.ada)
    client.get(_home(world.lakeside))
    Member.objects.filter(pk=world.in_lakeside.pk).update(is_active=False)
    assert _main_buttons(_main(client))[0] == (_home(world.harbor), "Go to Little Harbor")
    type(world.harbor).objects.filter(pk=world.harbor.pk).update(is_active=False)
    assert _main_buttons(_main(client))[0] == (reverse("community-join"), "Join a community")


def test_they_can_still_join_or_start_another(world):
    main = _main(_client(world.ada))
    another = re.search(r'<a href="([^"]+)"[^>]*>Join another community</a>', main)
    assert another and another.group(1) == reverse("community-join")
    assert reverse("community-create") in main


def test_someone_in_no_community_is_still_told_about_the_code(world):
    main = _main(_client(world.newt))
    assert _main_buttons(main) == [(reverse("community-join"), "Join a community")] * 2
    assert NEEDS_A_CODE in _words(main) and ASK_FOR_THE_CODE in _words(main)
    assert "Go to" not in _words(main) and "Join another" not in _words(main)


def test_a_visitor_sees_the_page_they_always_saw(world):
    main = _main(_client())
    assert _main_buttons(main) == [(reverse("register"), "Join a community")] * 2
    assert NEEDS_A_CODE in _words(main)
    assert world.lakeside.slug not in main and world.harbor.slug not in main


# ── the name at the top, and "Go home" ─────────────────────────────────────


def _name_at_the_top(client, name="about"):
    header = client.get(reverse(name)).content.decode().split("<header", 1)[1].split("</header>", 1)[0]
    name_link = r'<a href="([^"]+)"[^>]*>\s*<span[^>]*></span>\s*<span[^>]*>Reciprocal Aid Network'
    return re.search(name_link, header).group(1)


def test_the_name_at_the_top_leads_home(world):
    assert _name_at_the_top(_client(world.ada)) == reverse("hub:index")
    assert _name_at_the_top(_client(world.ada), "landing") == reverse("hub:index")
    assert _name_at_the_top(_client()) == reverse("landing")


@pytest.mark.parametrize("page", ["403.html", "404.html", "429.html"])
def test_go_home_leads_home(world, rf, page):
    for user, home in ((world.ada, reverse("hub:index")), (AnonymousUser(), reverse("landing"))):
        request = rf.get("/nowhere/")
        request.user, request.session = user, SessionStore()
        html = render_to_string(page, request=request)
        for label in ("Go home", "Go back"):
            link = re.search(rf'<a href="([^"]+)"[^>]*>{label}</a>', html)
            assert link and link.group(1) == home, (page, label)


def test_a_wrong_address_leads_home_through_the_real_page(world):
    gone = _client(world.ada).get("/nowhere/")
    assert gone.status_code == 404
    assert re.search(r'<a href="([^"]+)"[^>]*>Go home</a>', gone.content.decode()).group(1) == reverse("hub:index")


def test_home_never_goes_in_a_circle_for_someone_in_no_community(world):
    """Not checked yet and in no community: /hub/ sends them to the front page, where they can read."""
    client = _client(world.newt)
    assert client.get(reverse("hub:index"), follow=True).status_code == 200


# ── signed out for sitting still ───────────────────────────────────────────


def _sat_still(client):
    session = client.session
    session[IDLE_SESSION_KEY] = time.time() - settings.SESSION_IDLE_TIMEOUT_SECONDS - 60
    session.save()


def test_signing_in_again_from_the_front_page_goes_home(world):
    world.ada.set_password("Str0ng-p4ss!x9")
    world.ada.save()
    client = _client(world.ada)
    client.get(_home(world.harbor))
    _sat_still(client)
    out = client.get(reverse("landing"))
    assert out.status_code == 302 and out.url == settings.LOGIN_URL
    back = client.post(out.url, {"username": world.ada.username, "password": "Str0ng-p4ss!x9"}, follow=True)
    assert back.redirect_chain[-1][0] == _home(world.lakeside)


def test_from_anywhere_else_they_return_to_the_page_they_were_on(world):
    client = _client(world.ada)
    client.get(_home(world.harbor))
    _sat_still(client)
    assert client.get(_home(world.harbor)).url == f"{settings.LOGIN_URL}?next={_home(world.harbor)}"

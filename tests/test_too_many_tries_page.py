"""What a person sees when a limit stops them (option 457, 2026-12-22).

Sign-up takes three tries a minute from one internet connection, and a room on the parish wifi
counts as one connection. The fourth person there was shown templates/403.html: "This page is kept
by the coordinators. Your account doesn't have access to it." django_ratelimit's Ratelimited is a
PermissionDenied, so Django answered it with the no-access page. From the sixth try the in-house
middleware answered first, with one line of plain text and no way back.

Both limiters now show templates/429.html, which says to wait a minute and try again.
"""

import types

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from apps.accounts.ratelimit import AUTH_IP_LIMIT
from tests.conftest import CommunityFactory, MemberFactory, register_payload

User = get_user_model()
pytestmark = pytest.mark.django_db

STRONG = "Str0ng-p4ss!x9"
WIFI = "203.0.113.40"  # one address for the whole room
WAIT = "Wait a minute, then try again"
NO_ACCESS = "This page is kept by the coordinators"


@pytest.fixture()
def clock(monkeypatch):
    """Both limiters count in fixed windows, so a test that straddled a minute boundary would split
    its posts between two (the flake test_auth_hardening.py pins). Pin both clocks and move them by hand."""
    now = {"t": 1_000_000_030.0}
    fake = types.SimpleNamespace(time=lambda: now["t"])
    monkeypatch.setattr("apps.accounts.ratelimit.time", fake)
    monkeypatch.setattr("django_ratelimit.core.time", fake)
    cache.clear()
    yield now
    cache.clear()


def _form(username):
    return register_payload(username=username, email="", password=STRONG, password_confirm=STRONG)


def _sign_up(form):
    """One person, on their own phone, on the shared wifi."""
    return Client().post(reverse("register"), form, REMOTE_ADDR=WIFI)


def _fill_the_minute():
    codes = [_sign_up(_form(f"pew{i}")).status_code for i in range(3)]
    assert all(code < 400 for code in codes), codes
    assert User.objects.filter(username__startswith="pew").count() == 3


@override_settings(RATELIMIT_ENABLE=True)
def test_the_fourth_signup_in_a_minute_is_told_to_wait(clock):
    _fill_the_minute()
    resp = _sign_up(_form("fourth"))
    body = resp.content.decode()
    assert resp.status_code == 429
    assert WAIT in body
    assert NO_ACCESS not in body
    assert "have access" not in body
    assert not User.objects.filter(username="fourth").exists()


@override_settings(RATELIMIT_ENABLE=True)
def test_the_same_form_goes_through_after_the_minute(clock):
    """The page's promise. Go back brings the same form, with its one-use stamp, so a stopped try
    must not use the stamp up."""
    _fill_the_minute()
    form = _form("patient")
    stopped = _sign_up(form)
    assert stopped.status_code == 429
    clock["t"] += 61
    assert _sign_up(form).status_code < 400
    assert User.objects.filter(username="patient").exists()


@override_settings(RATELIMIT_ENABLE=True)
def test_the_sixth_try_gets_the_same_page(clock):
    """The middleware's own limit (5 a minute across the sign-in pages) stops this one, before the view."""
    for i in range(AUTH_IP_LIMIT):
        _sign_up(_form(f"crowd{i}"))
    resp = _sign_up(_form("sixth"))
    assert resp.status_code == 429
    assert resp["Content-Type"].startswith("text/html")
    assert WAIT in resp.content.decode()
    assert int(resp["Retry-After"]) >= 1


def test_a_script_over_the_limit_still_gets_json(clock):
    for _ in range(AUTH_IP_LIMIT):
        Client().post(reverse("login"), {"username": "nobody", "password": "x"}, REMOTE_ADDR=WIFI)
    resp = Client().post(
        reverse("login"), {"username": "nobody", "password": "x"}, REMOTE_ADDR=WIFI, HTTP_HX_REQUEST="true"
    )
    assert resp.status_code == 429
    assert resp.json()["error"] == "rate_limited"


def test_a_page_someone_may_not_open_still_says_so():
    """The control: a refusal no limit raised keeps the no-access page and its 403."""
    parish = CommunityFactory()
    member = MemberFactory(community=parish, role="member")
    client = Client()
    client.force_login(member.user)
    resp = client.get(reverse("community-welcome", kwargs={"slug": parish.slug}))
    body = resp.content.decode()
    assert resp.status_code == 403
    assert NO_ACCESS in body
    assert WAIT not in body

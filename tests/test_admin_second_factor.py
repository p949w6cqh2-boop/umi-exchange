"""The admin asks staff for a verified second factor (site scan 2026-12-12, finding 1).

Before: /admin/ opened for a staff account signed in with a password alone, though the app
already signs people in with a second factor. With ADMIN_REQUIRE_2FA on (production's default):
a staff session that passed the second factor reaches the admin; one with an authenticator that
skipped it is sent to sign in again, where the code step verifies it; one with no authenticator
at all is sent to set one up, never back to a sign-in that cannot verify it (a dead end).
"""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from tests.conftest import UserFactory

pytestmark = pytest.mark.django_db

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def required(settings):
    settings.ADMIN_REQUIRE_2FA = True


@pytest.fixture
def staff():
    return UserFactory(is_staff=True, is_superuser=True)


def _device(user):
    return TOTPDevice.objects.create(user=user, name="phone", confirmed=True)


def _verify(client, device):
    session = client.session
    session[DEVICE_ID_SESSION_KEY] = device.persistent_id
    session.save()


def test_a_verified_staff_session_reaches_the_admin(client, staff, required):
    device = _device(staff)
    client.force_login(staff)
    _verify(client, device)
    assert client.get("/admin/").status_code == 200


def test_a_password_alone_does_not_open_the_admin(client, staff, required):
    _device(staff)
    client.force_login(staff)
    response = client.get("/admin/", follow=True)
    assert response.request["PATH_INFO"] == "/auth/login/"
    assert "admin" in response.redirect_chain[-1][0]


def test_staff_with_no_authenticator_are_sent_to_set_one_up(client, staff, required):
    client.force_login(staff)
    response = client.get("/admin/", follow=True)
    assert response.request["PATH_INFO"] == reverse("two_factor:setup")
    assert response.status_code == 200


def test_signed_out_visitors_still_go_to_the_sign_in_page(client, required):
    response = client.get("/admin/", follow=True)
    assert response.request["PATH_INFO"] == "/auth/login/"


def test_switched_off_the_admin_is_unchanged(client, staff, settings):
    settings.ADMIN_REQUIRE_2FA = False
    client.force_login(staff)
    assert client.get("/admin/").status_code == 200


def test_production_turns_it_on_unless_told_otherwise():
    env = {k: v for k, v in os.environ.items() if k != "ADMIN_REQUIRE_2FA"}
    env.update(
        DJANGO_SETTINGS_MODULE="config.settings.production",
        SECRET_KEY=secrets.token_urlsafe(60),
        ENCRYPTION_KEY=Fernet.generate_key().decode(),
        BLIND_INDEX_KEY=Fernet.generate_key().decode(),
        ALLOWED_HOSTS="example.com",
        REDIS_URL="redis://127.0.0.1:6379/0",
    )
    probe = "import config.settings.production as p; print(p.ADMIN_REQUIRE_2FA)"
    out = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert out.stdout.strip().splitlines()[-1:] == ["True"], out.stderr[-800:]

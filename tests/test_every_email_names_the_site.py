"""Every email uses the name people see on the site (2026-12-24).

Walked on a phone: every page says "Reciprocal Aid Network", and the emails said "UMI Exchange" and
"[UMI]". A newcomer had never seen either, on the one message that asks them to press a link. Each
mail the site sends goes out here through its real road, and one more test reads the code for the
sender nobody has written yet. The case-notes digest says "[Case Notes]" on purpose
(apps/casework/tasks.py), and the server's own From line is a setting, not code."""

import ast
import re
import time
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core import mail, signing
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.verification import HONEYPOT_TS_SALT, send_email_changed_notice
from apps.notifications.adapter import NotificationAdapter
from tests.conftest import CommunityFactory, MemberFactory, UserFactory

pytestmark = pytest.mark.django_db

SITE = "Reciprocal Aid Network"
OLD_NAMES = re.compile(r"UMI Exchange|\[UMI\]")
STRONG = "Str0ng-p4ss!x9-neighbor"


@pytest.fixture(autouse=True)
def _real_roads(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.RATELIMIT_ENABLED = False


def _sign_up(username, email):
    stamp = signing.dumps(time.time() - 30, salt=HONEYPOT_TS_SALT)
    fields = {"username": username, "email": email, "password": STRONG, "password_confirm": STRONG}
    Client().post(reverse("register"), fields | {"website": "", "hp_ts": stamp})


def _confirmed(username, **fields):
    user = UserFactory(username=username, email=f"{username}@example.org", **fields)
    get_user_model().objects.filter(pk=user.pk).update(email_confirmed_at=timezone.now())
    user.refresh_from_db()
    return user


def _as(user):
    client = Client()
    client.force_login(user)
    return client


def confirm_your_email():
    _sign_up("brigid", "brigid@example.org")


def send_it_again():
    user = UserFactory(username="stuck", email="stuck@example.org")
    get_user_model().objects.filter(pk=user.pk).update(email_confirmed_at=None)
    _as(user).post(reverse("verify-send"))


def already_registered():
    _confirmed("colm")
    _sign_up("colm-again", "colm@example.org")


def forgot_username():
    _confirmed("dara")
    Client().post(reverse("username_recovery"), {"email": "dara@example.org"})


def forgot_password():
    _confirmed("eithne")
    Client().post(reverse("password_reset"), {"email": "eithne@example.org"})


def email_changed():
    send_email_changed_notice(_confirmed("fiadh"), "fiadh@example.org", "new@example.org")


def coordinator_reset():
    parish = CommunityFactory(resets_enabled=True)
    MemberFactory(community=parish, role="member", user=_confirmed("lost"))
    coordinator = MemberFactory(community=parish, role="coordinator")
    _as(coordinator.user).post(reverse("member-reset", kwargs={"slug": parish.slug}), {"username": "lost"})


def admin_unlock():
    steward = _confirmed("steward", is_staff=True, is_superuser=True)
    UserFactory(username="locked-out", email="")
    _as(steward).post(
        reverse("staff-unlock"), {"username": "locked-out", "reason": "Confirmed in person at the office."}
    )


def notice():
    words = ("match_accepted", "They said yes", "Reach out today.")
    NotificationAdapter.send(_confirmed("gobnait"), *words, link="/c/x/", letter="both_said_yes")


def notice_without_a_link():
    NotificationAdapter.send(_confirmed("hanna"), "match_accepted", "They said yes", "Reach out today.")


def smoke_test():
    call_command("send_smoke", "steward@example.org")


def test_email_command():
    call_command("test_email", "steward@example.org")


test_email_command.__test__ = False

ROADS = [
    confirm_your_email,
    send_it_again,
    already_registered,
    forgot_username,
    forgot_password,
    email_changed,
    coordinator_reset,
    admin_unlock,
    notice,
    notice_without_a_link,
    smoke_test,
    test_email_command,
]


def test_the_site_still_goes_by_this_name(client):
    page = client.get(reverse("landing")).content.decode()
    header = page.split("<header", 1)[1].split("</header>", 1)[0]
    assert SITE in header


@pytest.mark.parametrize("road", ROADS, ids=lambda road: road.__name__)
def test_a_mail_names_the_site_and_nothing_else(road):
    road()
    assert len(mail.outbox) == 1, [m.subject for m in mail.outbox]
    message = mail.outbox[0]
    html = [part for part, kind in message.alternatives if kind == "text/html"]
    for part in [message.subject, message.body, *html]:
        assert not OLD_NAMES.search(part), part
    assert SITE in message.body
    assert all(SITE in part for part in html)
    assert "\u2014" not in message.subject + message.body


def test_a_notice_starts_with_what_happened():
    """The sender's name already says who it is; on a phone the subject has about forty letters."""
    notice()
    assert mail.outbox[0].subject == "You both said yes"


def test_no_sender_in_the_code_uses_the_old_names():
    senders = {"send_mail", "mail_quietly", "letter_went", "EmailMessage", "EmailMultiAlternatives"}
    found, wrong = 0, []
    for path in Path("apps").rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", "") not in senders:
                continue
            found += 1
            words = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            wrong += [f"{path}:{node.lineno} {text!r}" for text in words if OLD_NAMES.search(text)]
    assert found >= 10, found
    assert wrong == []


def test_no_mail_template_uses_the_old_names():
    templates = sorted(Path("templates/emails").iterdir())
    assert len(templates) >= 6
    assert [t.name for t in templates if OLD_NAMES.search(t.read_text(encoding="utf-8"))] == []

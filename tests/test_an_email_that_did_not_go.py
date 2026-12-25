"""When an email doesn't go out, the page says so, and someone can find out.

Sign-up said "We've sent a confirmation link" whatever the mail company had answered. "Send the link
again" and a helper's sign-up page fell over instead. And nothing on the site could be asked whether its
mail was working. For most newcomers that one email is the way in (2026-12-25).

The mail company here is a small real one on this machine. The site talks to it the way it talks to the
one in production, and each test decides how it answers."""

import ast
import os
import re
import secrets
import smtplib
import socketserver
import subprocess
import sys
import threading
import time
from html import unescape
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user
from django.core.cache import cache
from django.core.mail import send_mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.accounts.models import RecoveryCredential, User
from apps.audit.models import AuditLog
from apps.health import mail as mail_health
from apps.notifications.adapter import NotificationAdapter
from tests.conftest import CommunityFactory, MemberFactory, UserFactory, register_payload

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng-pass-word!"
TOKEN = "a-token-for-the-monitor"
CODE = re.compile(r"\b[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}\b")

SENT = "We've sent a confirmation link to your email."
WE_SENT_IT_TO = "We sent a link to {}."
MADE_BUT = "Your account is made, but the email with your link didn't go out."
COULD_NOT = (
    "We couldn't send the link to {} just now. If that address is wrong, change it in settings. "
    "If it's right, the trouble is on our side. Try again later, or don't wait for it: "
    "a coordinator can vouch for you in person."
)
NOT_THIS_TIME = "The email didn't go out this time. Try again later, or ask a coordinator to vouch for you."

# What the company refuses, and at which word of the conversation. Real answers repeat the address.
REFUSES = {
    "our key": ("AUTH", "535 wren@example.org: that key is not valid"),
    "our name": ("MAIL", "550 wren@example.org: that sender is not verified"),
    "the address": ("RCPT", "550 wren@example.org: nobody here by that name"),
    "the letter": ("DATA", "451 wren@example.org: daily limit reached"),
}


class _Desk(socketserver.StreamRequestHandler):
    def _say(self, line):
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self):
        company = self.server
        if company.mood == "silent":
            company.closing.wait(8)
            return
        refused_at, refusal = REFUSES.get(company.mood, ("", ""))
        self._say("220 mail.test")
        while line := self.rfile.readline():
            verb = line.split()[0].decode().upper() if line.strip() else ""
            company.heard.append(verb)
            if verb == "DATA":
                self._say("354 go on")
                letter = b""
                while not letter.endswith(b"\r\n.\r\n"):
                    letter += self.rfile.readline()
                if refused_at != "DATA":
                    company.letters.append(letter.decode())
            if verb == refused_at:
                self._say(refusal)
            elif verb == "EHLO":
                self._say("250-mail.test\r\n250 AUTH PLAIN")
            elif verb == "AUTH":
                self._say("235 come in")
            else:
                self._say("221 bye" if verb == "QUIT" else "250 fine")
            if verb == "QUIT":
                return


class MailCompany(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Desk)
        self.mood, self.heard, self.letters, self.closing = "takes letters", [], [], threading.Event()
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        """Nobody answers the door any more."""
        if not self.closing.is_set():
            self.closing.set()
            self.shutdown()
            self.server_close()

    def turns(self, mood):
        self.mood = mood
        if mood == "gone":
            self.close()


@pytest.fixture
def company(settings):
    company = MailCompany()
    settings.EMAIL_BACKEND = "apps.health.mail.EmailBackend"
    settings.EMAIL_HOST, settings.EMAIL_PORT = company.server_address
    settings.EMAIL_USE_TLS = settings.EMAIL_USE_SSL = False
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "the-site", "its-key"
    settings.EMAIL_TIMEOUT = 5
    yield company
    company.close()


@pytest.fixture(autouse=True)
def _a_clean_start(settings):
    settings.RATELIMIT_ENABLED = False
    settings.HEALTH_CHECK_TOKEN = TOKEN
    cache.clear()


EVERY_WAY_IT_FAILS = ["gone", *REFUSES]


def _words(response):
    main = response.content.decode().split("<main", 1)[1].split(">", 1)[1].split("</main>", 1)[0]
    return re.sub(r"\s+([.,])", r"\1", " ".join(unescape(strip_tags(main)).split()))


def _sign_up(n, username="wren", email="wren@example.org"):
    """Fill in the sign-up form and follow it to the page they end on."""
    browser = Client()
    answer = browser.post(
        reverse("register"),
        register_payload(username=username, email=email, password=PASSWORD, password_confirm=PASSWORD),
        REMOTE_ADDR=f"10.64.0.{n}",
    )
    assert answer.status_code == 302, "setup: the form was not taken"
    return browser, browser.get(answer["Location"], follow=True)


def _again(browser, n):
    return browser.post(reverse("verify-send"), REMOTE_ADDR=f"10.64.1.{n}", follow=True)


def _as(user):
    browser = Client()
    browser.force_login(user)
    return browser


def _ask(**query):
    """What the uptime monitor does."""
    return Client().get(reverse("mail-health"), query or {"token": TOKEN})


# ── signing up ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mood", EVERY_WAY_IT_FAILS)
def test_sign_up_says_so_when_the_email_did_not_go(company, caplog, mood):
    company.turns(mood)
    browser, page = _sign_up(1)
    words = _words(page)
    assert page.status_code == 200 and get_user(browser).username == "wren", "the account is theirs all the same"
    assert company.letters == []
    assert MADE_BUT in words and COULD_NOT.format("wren@example.org") in words
    assert SENT not in words and "We sent" not in words and "Try sending it again" in words
    assert "Tell a coordinator at church your username, wren" in words
    assert "mail delivery failed in send_registration_email" in caplog.text
    assert "wren@example.org" not in caplog.text, "a mail server's answer repeats the address it refused"


def test_sign_up_still_says_sent_when_it_was(company):
    _browser, page = _sign_up(2)
    words = _words(page)
    assert len(company.letters) == 1 and "/auth/email/confirm/" in company.letters[0].replace("=\r\n", "")
    assert SENT in words and WE_SENT_IT_TO.format("wren@example.org") in words and "Send the link again" in words
    assert "didn't go out" not in words and "couldn't send" not in words


@pytest.mark.parametrize("mood", ["takes letters", "the letter", "gone"])
def test_a_taken_address_reads_like_a_free_one(company, mood):
    """Whether an address has an account here is nobody else's business, in good weather or bad."""
    company.turns(mood)
    _browser, free = _sign_up(3, "wren")
    UserFactory(username="somebody", email="wren@example.org")
    _browser, taken = _sign_up(4, "finch")
    assert _words(free) == _words(taken).replace("finch", "wren")


def test_settings_does_not_say_it_was_sent_either(company):
    company.turns("the letter")
    browser, _page = _sign_up(5)
    words = _words(browser.get(reverse("account-settings")))
    assert "We couldn't send a link to wren@example.org just now." in words
    assert "We sent" not in words
    assert "type the address again and press Save changes" in words


# ── send the link again ───────────────────────────────────────────────────


@pytest.mark.parametrize("mood", EVERY_WAY_IT_FAILS)
def test_sending_it_again_never_ends_on_an_error_page(company, mood):
    browser, _page = _sign_up(6)
    company.turns(mood)
    page = _again(browser, 1)
    words = _words(page)
    assert page.status_code == 200 and page.redirect_chain[-1][0] == reverse("verify-pending")
    assert NOT_THIS_TIME in words and COULD_NOT.format("wren@example.org") in words
    assert "Confirmation link sent" not in words and "We sent" not in words


def test_once_it_goes_the_page_says_sent_again(company):
    company.turns("the letter")
    browser, _page = _sign_up(7)
    company.turns("takes letters")
    words = _words(_again(browser, 2))
    assert len(company.letters) == 1
    assert "Confirmation link sent. Check your inbox (and spam folder)." in words
    assert WE_SENT_IT_TO.format("wren@example.org") in words and "couldn't send" not in words
    assert "couldn't send" not in _words(browser.get(reverse("account-settings")))


@pytest.mark.parametrize(
    "verified, ends_on, says",
    [
        (False, "verify-pending", NOT_THIS_TIME),
        (True, "account-settings", "The email didn't go out this time. Try again later."),
    ],
)
def test_the_same_for_an_address_already_on_the_account(company, verified, ends_on, says):
    user = UserFactory(username="wren", email="wren@example.org")
    User.objects.filter(pk=user.pk).update(email_confirmed_at=None, verified_at=timezone.now() if verified else None)
    company.turns("the letter")
    page = _again(_as(User.objects.get(pk=user.pk)), 3)
    assert page.status_code == 200 and page.redirect_chain[-1][0] == reverse(ends_on)
    words = _words(page)
    assert says in words and "Confirmation link sent" not in words
    assert (NOT_THIS_TIME in words) is (not verified), "a coordinator has nothing left to do for someone verified"


# ── a helper signing someone up ───────────────────────────────────────────


def _helper_signs_up(helper, email="wren@example.org"):
    browser = _as(helper.user)
    page = browser.post(
        reverse("intake-register", args=[helper.community.slug]),
        {"username": "wren", "email": email, "password": PASSWORD, "password_confirm": PASSWORD},
        follow=True,
    )
    return browser, page


@pytest.mark.parametrize("mood", EVERY_WAY_IT_FAILS)
def test_a_helper_gets_a_paper_code_to_hand_over_instead(company, mood):
    company.turns(mood)
    helper = MemberFactory(community=CommunityFactory(), role="intake")
    browser, page = _helper_signs_up(helper)
    words = _words(page)
    wren = User.objects.get(username="wren")
    codes = set(CODE.findall(page.content.decode()))

    assert page.status_code == 200 and len(codes) == 1
    assert (
        "The account is made, but our email to them didn't go out. Give them this paper code, and vouch for them "
        "so they can join. Later they can add their email in their settings."
    ) in words
    assert "Your email isn't on your account yet, so this is your way back in." in words
    assert "You have no email" not in words and "A confirmation link went" not in words
    assert get_user(browser) == helper.user, "the helper stays signed in as themselves"
    assert [r.action for r in AuditLog.objects.filter(resource_id=wren.pk).order_by("timestamp")] == [
        "account.registered.intake",
        "account.recovery_code.issued",
    ]

    # The code opens the account it was printed for.
    back_in = Client().post(
        reverse("recovery-code-redeem"), {"username": "wren", "code": codes.pop()}, REMOTE_ADDR="10.64.2.1"
    )
    assert back_in.status_code == 200 and "Your new recovery code" in back_in.content.decode()


def test_someone_with_no_email_reads_nothing_about_one(company):
    helper = MemberFactory(community=CommunityFactory(), role="intake")
    words = _words(_helper_signs_up(helper, email="")[1])
    assert "You have no email on your account, so this is your way back in." in words
    assert "our email to them" not in words and company.heard == []


def test_a_failed_email_for_a_neighbor_is_not_the_helpers_own(company):
    """The helper's own address waits in the same browser. Nothing has gone wrong with that one."""
    helper = MemberFactory(community=CommunityFactory(), role="intake")
    browser = _as(helper.user)
    session = browser.session
    session["pending_email"] = "helper@example.org"
    session.save()
    company.turns("the letter")
    browser.post(
        reverse("intake-register", args=[helper.community.slug]),
        {"username": "wren", "email": "wren@example.org", "password": PASSWORD, "password_confirm": PASSWORD},
    )
    words = _words(browser.get(reverse("account-settings")))
    assert WE_SENT_IT_TO.format("helper@example.org") in words and "couldn't send" not in words


def test_a_helper_still_hears_that_the_link_went_when_it_did(company):
    helper = MemberFactory(community=CommunityFactory(), role="intake")
    _browser, page = _helper_signs_up(helper)
    assert "Account wren made. A confirmation link went to their email." in _words(page)
    assert len(company.letters) == 1 and not CODE.search(page.content.decode())
    assert not RecoveryCredential.objects.exists()


# ── the pages that must not say ───────────────────────────────────────────


def _new_address(browser, email):
    return browser.post(
        reverse("account-settings"), {"email": email, "phone": "", "current_password": PASSWORD}, follow=True
    )


def test_settings_keeps_quiet_about_an_address_it_did_not_write_to(company):
    """A taken address gets no letter there, so "it didn't go out" would say which ones are taken."""
    UserFactory(username="somebody", email="taken@example.org")
    answers = []
    for username, email in (("finch", "free@example.org"), ("robin", "taken@example.org")):
        user = UserFactory(username=username, email=None)
        user.set_password(PASSWORD)
        user.save()
        company.turns("the letter")
        page = _new_address(_as(user), email)
        answers.append(_words(page).replace(username, "NAME").replace(email, "ADDRESS"))
    assert answers[0] == answers[1]
    assert "We sent a link to ADDRESS." in answers[0] and "didn't go out" not in answers[0]


@pytest.mark.parametrize("typed", ["wren@example.org", "wren.new@example.org"])
def test_typing_an_address_in_settings_starts_clean(company, typed):
    company.turns("the letter")
    browser, _page = _sign_up(8)
    company.turns("takes letters")
    words = _words(_new_address(browser, typed))
    assert len(company.letters) == 1
    assert WE_SENT_IT_TO.format(typed) in words and "couldn't send" not in words


def test_a_failed_letter_speaks_for_its_own_address_only(company):
    """An address on the account and another one waiting: each has its own link."""
    user = UserFactory(username="wren", email="wren@example.org")
    user.set_password(PASSWORD)
    user.save()
    User.objects.filter(pk=user.pk).update(email_confirmed_at=None, verified_at=timezone.now())
    browser = _as(User.objects.get(pk=user.pk))
    _new_address(browser, "wren.new@example.org")
    company.turns("the letter")
    words = _words(_again(browser, 5))
    assert "The email didn't go out this time." in words
    assert WE_SENT_IT_TO.format("wren.new@example.org") in words and "couldn't send" not in words


def test_only_letters_that_always_go_may_say_they_did_not():
    """letter_went() may be asked about a sender only when every answer writes to the same address. For the
    others the answer would say which branch ran, so they stay with mail_quietly, which tells nobody."""
    asked, thrown_away = [], 0
    for path in Path("apps").rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "letter_went":
                asked.append(getattr(node.args[0], "id", "?"))
        thrown_away += sum(
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and getattr(node.value.func, "id", "") == "mail_quietly"
            for node in ast.walk(tree)
        )
    assert sorted(asked) == ["send_registration_email"] * 3 + ["send_verification_email"]
    assert thrown_away == 3, "mail_quietly's answer is never read"


# ── can a letter leave this server? ───────────────────────────────────────


def test_the_monitor_sees_an_open_door_and_no_letter_is_sent(company):
    answer = _ask()
    assert answer.status_code == 200
    assert answer.json() == {"status": "ok", "door": "open", "letters": "none refused"}
    assert company.heard == ["EHLO", "AUTH", "MAIL", "QUIT"] and company.letters == []


@pytest.mark.parametrize(
    "mood, why",
    [
        ("gone", "we could not get through"),
        ("silent", "we could not get through"),
        ("our key", "our sign-in was refused"),
        ("our name", "our sender address was refused"),
    ],
)
def test_the_monitor_sees_a_closed_door(company, monkeypatch, caplog, mood, why):
    monkeypatch.setattr(mail_health, "SECONDS", 0.3)
    company.turns(mood)
    asked_at = time.monotonic()
    answer = _ask()
    assert time.monotonic() - asked_at < 3, "it waits its own few seconds, not a letter's"
    assert answer.status_code == 503
    assert answer.json() == {"status": "failing", "door": f"closed: {why}", "letters": "none refused"}
    assert "ok" not in answer.content.decode(), "a monitor that looks for the word would think all is well"
    assert "mail door closed" in caplog.text and "wren@example.org" not in caplog.text


@pytest.mark.parametrize("kind", ["console", "dummy", "filebased", "locmem"])
def test_mail_that_only_goes_to_a_log_counts_as_closed(settings, kind):
    """What a server says when it was built without its mail settings: every page thinks the email went."""
    settings.EMAIL_BACKEND = f"django.core.mail.backends.{kind}.EmailBackend"
    answer = _ask()
    assert answer.status_code == 503 and answer.json()["door"] == "closed: mail is not set up"


def test_a_refused_letter_shows_until_one_goes(company):
    """Some refusals only come with a letter in hand, like a daily limit. The door alone looks fine."""
    company.turns("the letter")
    browser, _page = _sign_up(9)
    answer = _ask()
    assert answer.status_code == 503
    assert answer.json() == {"status": "failing", "door": "open", "letters": "refused"}
    assert "ok" not in answer.content.decode()

    company.turns("takes letters")
    assert _ask().status_code == 503, "an open door does not say letters are going again"
    _again(browser, 4)
    assert _ask().status_code == 200


def test_a_refusal_nobody_raised_shows_too(company):
    company.turns("the letter")
    assert send_mail("Hello", "Hello, Wren.", None, ["wren@example.org"], fail_silently=True) == 0
    assert _ask().json()["letters"] == "refused"


def test_a_refused_letter_is_forgotten_after_a_while(company, monkeypatch):
    kept = []
    real = cache.set
    monkeypatch.setattr(cache, "set", lambda key, value, timeout=None: kept.append(timeout) or real(key, value, 1))
    mail_health.note_letter(went=False)
    assert kept == [3600] and _ask().status_code == 503
    threading.Event().wait(1.1)
    assert _ask().status_code == 200


def test_a_notice_that_was_refused_shows_too(company):
    company.turns("the letter")
    neighbor = UserFactory(username="wren", email="wren@example.org", email_confirmed_at=timezone.now())
    NotificationAdapter.send(neighbor, "match_proposed", "They said yes", "Reach out kindly.", link="/hub/")
    assert _ask().status_code == 503
    company.turns("takes letters")
    NotificationAdapter.send(neighbor, "match_proposed", "They said yes", "Reach out kindly.", link="/hub/")
    assert _ask().status_code == 200


@pytest.mark.parametrize("page", ["username_recovery", "password_reset"])
def test_a_letter_whose_page_keeps_quiet_counts_too(company, page):
    """The page can't say it: that would tell a stranger whose address has an account. The monitor can."""
    UserFactory(username="wren", email="wren@example.org", email_confirmed_at=timezone.now())
    company.turns("the letter")
    known = Client().post(reverse(page), {"email": "wren@example.org"}, REMOTE_ADDR="10.64.3.1", follow=True)
    assert "DATA" in company.heard, "setup: a letter was tried"
    unknown = Client().post(reverse(page), {"email": "finch@example.org"}, REMOTE_ADDR="10.64.3.2", follow=True)
    assert _words(known) == _words(unknown)
    assert _ask().json()["letters"] == "refused"


@pytest.mark.parametrize("quietly", [True, False])
def test_a_sender_hears_what_it_always_heard(company, monkeypatch, quietly):
    """The note is ours. It changes no answer, and a note that can't be kept costs nobody their page."""

    def broken(*args, **kwargs):
        raise ConnectionError("cache down")

    monkeypatch.setattr(mail_health.cache, "set", broken)
    monkeypatch.setattr(mail_health.cache, "delete", broken)
    letter = ("Hello", "Hello, Wren.", None, ["wren@example.org"], quietly)
    assert send_mail(*letter) == 1
    company.turns("the letter")
    if quietly:
        assert send_mail(*letter) == 0
    else:
        with pytest.raises(smtplib.SMTPDataError):
            send_mail(*letter)


@pytest.mark.parametrize(
    "asked_for, used",
    [
        ("django.core.mail.backends.smtp.EmailBackend", "apps.health.mail.EmailBackend"),
        ("django.core.mail.backends.console.EmailBackend", "apps.health.mail.EmailBackend"),
        ("django.core.mail.backends.dummy.EmailBackend", "django.core.mail.backends.dummy.EmailBackend"),
    ],
)
def test_production_sends_every_letter_this_way(asked_for, used):
    """The production settings, loaded for real. Someone who names another way out still gets theirs."""
    env = dict(
        os.environ,
        SECRET_KEY=secrets.token_urlsafe(60),
        ENCRYPTION_KEY=Fernet.generate_key().decode(),
        BLIND_INDEX_KEY=Fernet.generate_key().decode(),
        ALLOWED_HOSTS="example.com",
        REDIS_URL="redis://127.0.0.1:6379/0",
        EMAIL_BACKEND=asked_for,
        EMAIL_HOST_USER="the-site",
    )
    show = "import config.settings.production as p; print(p.EMAIL_BACKEND)"
    out = subprocess.run([sys.executable, "-c", show], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip().splitlines()[-1] == used


@pytest.mark.parametrize("asked_with", [{"nothing": "1"}, {"token": "wrong"}, {"token": ""}])
def test_only_the_monitor_may_ask(company, asked_with):
    answer = _ask(**asked_with)
    assert answer.status_code == 403 and company.heard == []


def test_with_no_token_set_nobody_may_ask(company, settings):
    settings.HEALTH_CHECK_TOKEN = ""
    for query in ({"token": ""}, {"token": TOKEN}, {"nothing": "1"}):
        assert _ask(**query).status_code == 403
    assert company.heard == []


def test_the_site_itself_does_not_count_as_down(company):
    """/health/ restarts the app and wakes people. Mail being down is no reason for either."""
    company.turns("the letter")
    _sign_up(10)
    del company.heard[:]
    answer = Client().get(reverse("health-check"), {"token": TOKEN})
    assert answer.status_code == 200 and answer.json()["status"] == "ok"
    assert company.heard == [], "and it never talks to the mail company"

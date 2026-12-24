"""The server's logs say what happened, and leave out who it was.

Four programs write a log: the web server (docker/Caddyfile.prod), the site itself (config/logs.py, used by
every handler in config/settings/production.py), gunicorn, which runs the site, and the database
(apps/audit/database_log.py). The privacy page says what they leave out, so each promise on it is checked here
against the file that keeps it.
"""

import io
import json
import logging
import os
import re
import secrets
import shutil
import smtplib
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.urls import URLPattern, get_resolver, reverse
from django.utils.html import strip_tags

from apps.audit.database_log import RULES, leave_people_out
from config.logs import PRIVATE_LINKS, NoNames

from .conftest import UserFactory

REPO = Path(__file__).resolve().parent.parent
WEB_SERVER_FILES = ["docker/Caddyfile.prod", "docker/Caddyfile"]
PRIVATE = "Zq7-private-part_of.the:link"


# ── The web server ─────────────────────────────────────────────


def _uncommented(path):
    return "\n".join(line for line in (REPO / path).read_text().splitlines() if not line.lstrip().startswith("#"))


def _block(text, opening):
    """What sits between `opening {` and the brace that closes it."""
    start = re.search(rf"(?m)^[ \t]*{re.escape(opening)}[ \t]*\{{[ \t]*$" if opening else r"(?m)^\{[ \t]*$", text)
    assert start, f"no {opening or 'global'} block"
    depth, body = 1, []
    for line in text[start.end() :].lstrip("\n").splitlines():
        if line.rstrip().endswith("{"):
            depth += 1
        if line.strip() == "}":
            depth -= 1
            if not depth:
                return "\n".join(body)
        body.append(line)
    raise AssertionError(f"{opening or 'global'} block never closes")


def _fields(path):
    """{field: what is done to it}, from the file's own rules."""
    lines = _block(_block(_block(_uncommented(path), "(no_visitors)"), "format filter"), "fields").splitlines()
    return dict(line.split(None, 1) for line in map(str.strip, lines) if line)


def _cut(rule):
    """The rule as a function. Caddy reads Go's regular expressions; this one means the same in Python."""
    kind, pattern, instead = re.fullmatch(r'(\w+) "(.*)" "(.*)"', rule).groups()
    assert kind == "regexp"
    return lambda text: re.sub(pattern, re.sub(r"\$(\d)", r"\\\1", instead), text)


@pytest.mark.parametrize("path", WEB_SERVER_FILES)
def test_the_web_server_leaves_out_who_it_was(path):
    fields = _fields(path)
    for who in (
        "request>remote_ip",
        "request>remote_port",
        "request>client_ip",
        "request>headers",  # the browser, the page they came from, their cookies
        "request>tls",
        "resp_headers",
        "remote_addr",  # these two sit on the line about a certificate check, outside `request`
        "user_agent",
    ):
        assert fields.get(who) == "delete", f"{path} still writes down {who}"


@pytest.mark.parametrize("path", WEB_SERVER_FILES)
def test_everything_the_web_server_writes_goes_through_those_rules(path):
    """The global `log` covers its own messages; a site's `log` covers the visits. One without the other
    would still write down every address."""
    text = _uncommented(path)
    assert "import no_visitors" in _block(_block(text, ""), "log")
    logs = re.findall(r"(?m)^[ \t]*log[ \t]*\{", text)
    assert text.count("import no_visitors") == len(logs), "a `log` block without the rules"
    assert len(re.findall(r"(?m)^[ \t]*format\b", text)) == 1, "a `format` of its own would replace the rules"


@pytest.mark.parametrize("path", WEB_SERVER_FILES)
def test_a_call_that_drops_is_not_written_into_the_message(path):
    """When someone loses signal halfway through sending, the reason names their address in the message
    itself, where no field rule reaches. The visit is still logged, with its status."""
    assert re.search(r"(?m)^\s*exclude http\.log\.error$", _block(_block(_uncommented(path), ""), "log"))


@pytest.mark.parametrize("path", WEB_SERVER_FILES)
@pytest.mark.parametrize(
    "reason",
    [
        "writing: write tcp 10.0.0.5:443->203.0.113.77:42260: write: connection reset by peer",
        "read tcp [2001:db8::5]:443->[2001:db8:0:1::77]:42260: read: connection timed out",
        "read udp 203.0.113.77:5353: i/o timeout",
    ],
)
def test_an_error_loses_the_address_and_keeps_the_reason(path, reason):
    said = _cut(_fields(path)["error"])(reason)
    assert "203.0.113" not in said and "2001:db8" not in said
    assert said.startswith(reason.split()[0]) and said.endswith(reason.rsplit(": ", 1)[1])


@pytest.mark.parametrize("path", WEB_SERVER_FILES)
def test_the_site_still_gets_the_address_it_needs(path):
    """For the limits on wrong passwords, and the salted hash in the audit trail."""
    assert "header_up X-Real-IP {remote_host}" in _uncommented(path)


# ── Links with a private part ──────────────────────────────────


def _every_address(patterns=None, before="/"):
    for entry in get_resolver().url_patterns if patterns is None else patterns:
        route = before + str(entry.pattern).lstrip("^")
        if isinstance(entry, URLPattern):
            yield route, entry.pattern
        else:
            yield from _every_address(entry.url_patterns, route)


def _private_addresses():
    """Every address with a part that is not one of our own ids or slugs, filled in."""
    found = []
    for route, pattern in _every_address():
        if route.startswith("/admin/"):
            continue
        parts = re.findall(r"<(?:(\w+):)?(\w+)>", route)
        if any(kind not in ("uuid", "slug", "int") for kind, _name in parts):
            found.append(re.sub(r"<[^>]+>", PRIVATE, route))
    return sorted(set(found))


def test_the_address_list_holds_the_links_we_mail():
    """The control for the test below: an empty list would pass it."""
    found = _private_addresses()
    assert len(found) >= 3
    assert {p for p in PRIVATE_LINKS if any(a.startswith(p) for a in found)} == set(PRIVATE_LINKS)


@pytest.mark.parametrize("path", WEB_SERVER_FILES)
def test_the_web_server_cuts_every_private_link(path):
    cut = _cut(_fields(path)["request>uri"])
    for address in _private_addresses():
        for asked in (address, address + "?next=" + PRIVATE):
            assert PRIVATE not in cut(asked), f"{path} writes down {asked}"
            assert cut(asked).startswith("/auth/")
    for asked in ("/health/?token=" + PRIVATE, "/c/here/?q=" + PRIVATE, "/?next=/auth/verify/" + PRIVATE):
        assert PRIVATE not in cut(asked)
    for page in ("/", "/c/st-example/needs/6f0c5a0e-2d1c-4e57-9a51-0c4f6c1f7a11/", "/auth/login/", "/auth/verify/"):
        assert cut(page) == page, "which page was opened is what the log is for"


# ── The site's own log ─────────────────────────────────────────


def _line(message, *args, exc=None):
    record = logging.LogRecord("apps.accounts", logging.ERROR, "views.py", 1, message, args, exc)
    return NoNames("{levelname} {name} {message}", style="{").format(record)


def _raised(error):
    try:
        raise error
    except type(error):
        return sys.exc_info()


@pytest.mark.parametrize("address", ["ann@example.com", "ann.o'hara+aid@mail.example.co.uk", "josé@example.org"])
def test_an_email_address_is_cut_from_a_line_and_from_an_error(address):
    line = _line("mail to %s failed", address, exc=_raised(smtplib.SMTPRecipientsRefused({address: (550, b"no")})))
    assert address not in line and "@" not in line
    assert "mail to (cut) failed" in line
    assert "SMTPRecipientsRefused" in line and "550" in line, "what went wrong still has to be there"


def test_the_private_part_of_a_link_is_cut():
    for address in _private_addresses():
        line = _line("Internal Server Error: %s", address)
        assert PRIVATE not in line, line
        assert "Internal Server Error: /auth/" in line
    line = _line("Error handling request %s %s", "GET", "/c/here/?q=" + PRIVATE + "&code=" + PRIVATE)
    assert PRIVATE not in line and "GET /c/here/?(cut)" in line


CLASH = (
    'duplicate key value violates unique constraint "accounts_user_email_key"\n'
    "DETAIL:  Key (email, phone)=(someone, 555 0100) already exists.\n"
)
ROW = (
    'null value in column "title" of relation "needs_need" violates not-null constraint\n'
    "DETAIL:  Failing row contains (6f0c, Ride to the clinic (Tuesday).\n\n"
    "I live at 12 Elm Street (blue door).\n, null, open).\n"
)
TYPED = 'invalid input syntax for type uuid: "x"\nLINE 1: ...WHERE "display_name" = \'Maria Lopez\'\n    ^\n'


@pytest.mark.parametrize(
    "error,private,kept",
    [
        (CLASH, ["someone", "555 0100"], ["accounts_user_email_key", "Key (email, phone)="]),
        (ROW, ["clinic", "Elm Street", "blue door"], ["needs_need", "Failing row contains"]),
        (TYPED, ["Maria"], ["invalid input syntax", "LINE 1:"]),
    ],
)
def test_what_the_database_adds_under_a_refused_save_is_cut(error, private, kept):
    """Postgres prints the value that clashed, or the whole row, under the reason."""
    try:
        try:
            raise ValueError(error)
        except ValueError as first:
            raise RuntimeError(error) from first
    except RuntimeError:
        line = _line("save failed", exc=sys.exc_info())
    for word in private:
        assert word not in line, line
    for word in kept:
        assert line.count(word) == 2, "the reason stays, both times"
    assert "The above exception was the direct cause" in line and "RuntimeError" in line


@pytest.mark.parametrize(
    "ordinary",
    [
        "worker 7: processed apps.needs.tasks.expire_needs in 0.2s",
        "Forbidden (CSRF cookie not set.): /auth/login/",
        "person envelope backfill: needs.Need converted=3 failed=0",
        "Internal Server Error: /c/st-example/needs/6f0c5a0e-2d1c-4e57-9a51-0c4f6c1f7a11/",
        "is it up? yes",
    ],
)
def test_an_ordinary_line_is_left_alone(ordinary):
    assert _line(ordinary.replace("%", "%%")) == f"ERROR apps.accounts {ordinary}"


RUNNING_SITE = """
import json, logging, sys
import config.settings.production as p
for handler in p.LOGGING["handlers"].values():
    if "filename" in handler:
        handler["filename"] = sys.argv[1] + "/" + handler["filename"].rsplit("/", 1)[-1]
theirs = logging.getLogger("gunicorn.error")  # as gunicorn leaves it before it loads the site
theirs.addHandler(logging.StreamHandler()); theirs.propagate = False; theirs.setLevel("INFO")
import django
django.setup()
try:
    raise ValueError("DETAIL:  Key (email)=(ann@example.com) already exists.")
except ValueError:
    logging.getLogger("apps.accounts").exception("first line, for ann@example.com")
logging.getLogger("django.request").error("second line: %s", "/auth/verify/SECRET/")
theirs.error("third line: GET /auth/verify/SECRET/?next=SECRET")
logging.getLogger("django-q").error("fourth line: ann@example.com")
loggers = [logging.getLogger()] + [x for x in logging.root.manager.loggerDict.values() if isinstance(x, logging.Logger)]
silent = {"sentry_sdk.errors"}  # the error reporter's own faults, and only in its debug mode
bare = sorted({f"{x.name}: {type(h).__name__}" for x in loggers for h in x.handlers if x.name not in silent
               and not isinstance(h, logging.NullHandler) and type(h.formatter).__name__ != "NoNames"})
print(json.dumps(bare))
"""


def test_the_running_site_writes_nobody_down(tmp_path):
    """The production settings, started for real: every line anything writes, in every place it is kept."""
    env = dict(
        os.environ,
        DJANGO_SETTINGS_MODULE="config.settings.production",
        SECRET_KEY=secrets.token_urlsafe(60),
        ENCRYPTION_KEY=Fernet.generate_key().decode(),
        BLIND_INDEX_KEY=Fernet.generate_key().decode(),
        ALLOWED_HOSTS="example.com",
        REDIS_URL="redis://127.0.0.1:6379/0",
    )
    out = subprocess.run(
        [sys.executable, "-c", RUNNING_SITE, str(tmp_path)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr[-1500:]
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [], "a handler that skips the rules"
    kept = {"screen": out.stderr, "umi.log": "", "umi-errors.log": ""}
    for name in ("umi.log", "umi-errors.log"):
        kept[name] = (tmp_path / name).read_text()
    for place, text in kept.items():
        for line in ("first line", "second line", "third line", "fourth line"):
            assert text.count(line) == 1, f"{place}: {line}"
        assert "ann@example.com" not in text and "SECRET" not in text, place


# ── The database's own log ─────────────────────────────────────
# Left alone, PostgreSQL writes a refused save down whole: `Key (email)=(...) already exists`, then every value.

on_postgres = pytest.mark.skipif(connection.vendor != "postgresql", reason="only PostgreSQL keeps a log of its own")


def _kept_with_the_database():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT unnest(setconfig) FROM pg_db_role_setting WHERE setrole = 0"
            " AND setdatabase = (SELECT oid FROM pg_database WHERE datname = current_database())"
        )
        return dict(row[0].split("=", 1) for row in cursor.fetchall())


@on_postgres
@pytest.mark.django_db
def test_the_database_writes_down_the_reason_and_not_the_row():
    """Asked on a connection of its own, as every visit has: the rules are taken up when one opens."""
    visit = connection.copy()
    try:
        with visit.cursor() as cursor:
            for name, value in {"log_min_error_statement": "panic", "log_error_verbosity": "terse"}.items():
                cursor.execute(f"SHOW {name}")
                assert cursor.fetchone()[0] == value
    finally:
        visit.close()


@on_postgres
@pytest.mark.django_db
def test_every_migrate_puts_those_rules_back():
    """A backup doesn't carry them. A site rebuilt from one would have lost them, with nothing to show it."""
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER DATABASE {connection.ops.quote_name(connection.settings_dict['NAME'])} RESET ALL")
    assert _kept_with_the_database() == {}, "setup: as after a restore"
    call_command("migrate", verbosity=0)
    assert _kept_with_the_database() == RULES


@on_postgres
@pytest.mark.django_db
@pytest.mark.parametrize("set_by_hand", [False, True])
def test_a_database_that_refuses_the_rules_says_so_and_migrate_goes_on(set_by_hand):
    """A hosted database lets nobody set them this way. Whoever runs it can, and then there is nothing to say."""
    said, nobody = io.StringIO(), f"nobody_{secrets.token_hex(4)}"  # undone with the test
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE ROLE {nobody}")
        for name, value in RULES.items() if set_by_hand else ():
            cursor.execute(f"SET LOCAL {name} = '{value}'")
        cursor.execute(f"SET LOCAL ROLE {nobody}")
        leave_people_out(using="default", stdout=said)
        cursor.execute("RESET ROLE")  # the work around it still stands
    if set_by_hand:
        assert said.getvalue() == ""
    else:
        assert all(f"{name} = {value}" in said.getvalue() for name, value in RULES.items())


# ── The lines we write ourselves ───────────────────────────────


@pytest.mark.django_db
def test_a_notice_sent_by_email_is_logged_without_the_address(caplog, mailoutbox):
    from apps.notifications.adapter import NotificationAdapter

    ann = UserFactory(email="ann.lee@example.com")
    with caplog.at_level(logging.INFO, logger="apps.notifications"):
        NotificationAdapter.send(ann, "match_proposed", "Ben offered to help", "Open it to answer.")
        assert len(mailoutbox) == 1, "the control: the email went out"
        with mock.patch(
            "apps.notifications.adapter.EmailMultiAlternatives.send",
            side_effect=smtplib.SMTPDataError(554, b"rejected: ann.lee@example.com"),
        ):
            NotificationAdapter.send(ann, "match_proposed", "Ben offered to help", "Open it to answer.")
    sent, failed = [r.getMessage() for r in caplog.records if r.name == "apps.notifications.adapter"]
    assert str(ann.pk) in sent and "ann.lee" not in sent
    assert str(ann.pk) in failed and "ann.lee" not in failed
    assert "SMTPDataError" in failed and "554" in failed, "enough to fix the mail by"


# ── Gunicorn, and how much is kept ─────────────────────────────


@pytest.mark.parametrize("path", ["docker/Dockerfile", "Dockerfile"])
def test_gunicorn_keeps_no_list_of_visits(path):
    """The web server already keeps one, with the private parts cut. Gunicorn's would hold them whole."""
    last = (REPO / path).read_text().strip().splitlines()[-1]
    assert '"gunicorn"' in last and '"--error-logfile", "-"' in last
    assert "access-logfile" not in last


def _real_compose(tmp_path):
    has_docker = shutil.which("docker") is not None
    if not has_docker or subprocess.run(["docker", "compose", "version"], capture_output=True).returncode:
        pytest.skip("needs docker compose")
    (tmp_path / "docker").mkdir()
    shutil.copy(REPO / "docker" / "docker-compose.prod.yml", tmp_path / "docker")
    (tmp_path / ".env").write_text("DB_PASSWORD=fake\n")
    ask = "docker compose --env-file .env -f docker/docker-compose.prod.yml config --format json"
    out = subprocess.run(
        ask.split(),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["services"]


@pytest.mark.parametrize("service", ["caddy", "app", "worker"])
def test_the_logs_have_a_limit(tmp_path, service):
    """Docker keeps a container's log for good unless it is told how much to keep."""
    logs = _real_compose(tmp_path)[service].get("logging") or {}
    assert logs.get("driver") == "json-file"
    assert logs["options"] == {"max-size": "10m", "max-file": "3"}


# ── What people are told ───────────────────────────────────────


@pytest.mark.django_db
def test_the_privacy_page_says_what_the_log_keeps():
    words = " ".join(strip_tags(Client().get(reverse("privacy")).content.decode()).split())
    assert "The server's logs: which pages were opened and when, and what went wrong" in words
    assert "It leaves out your internet address, your email, what you searched for" in words
    assert "the private part of any link we send you" in words


def test_the_retention_schedule_says_it_too():
    """That page's own rule: it and the public one change together."""
    schedule = (REPO / "docs" / "privacy-retention.md").read_text()
    for keeps_it in ("docker/Caddyfile.prod", "config/logs.py", "apps/audit/database_log.py"):
        assert keeps_it in schedule

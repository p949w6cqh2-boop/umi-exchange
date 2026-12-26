"""scripts/go-back.sh: put the site back on the version that ran before, on the server, with no laptop.

The keys have been a file in the server's memory since 2026-11-02, so while the server has not
restarted it can start any version it has an image of. Until 2026-12-26 our own papers said it
could not. The person running this may be on a phone, at night, with the site down, so the script
looks first, says what it would do, and changes nothing until it is told yes.

The `docker` here is a stand-in with a memory: names, images and containers. How it answers was read
off a scratch server on 2026-12-26 (Docker 29.8.0, Compose v5.5.1), where the same script was run for
real, both ways.
"""

import fcntl
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import pytest
from django.db import connection

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "go-back.sh"

NEW, OLD, OLDER = "sha256:" + "c" * 64, "sha256:" + "b" * 64, "sha256:" + "a" * 64
FITS = "FIT ready\n"

FAKE_DOCKER = r"""#!/usr/bin/env python3
import json, pathlib, sys, time
home = pathlib.Path(__file__).resolve().parent.parent
state = home / "docker.json"
s = json.loads(state.read_text())
a = sys.argv[1:]
line = " ".join(x if "\n" not in x else "<code>" for x in a)
with open(home / "calls.log", "a") as f:
    f.write(line + "\n")

def out(text="", rc=0, err=""):
    state.write_text(json.dumps(s))
    if text: print(text)
    if err: print(err, file=sys.stderr)
    sys.exit(rc)

def image(ref):
    return ref if ref in s["images"] else s["tags"].get(ref.removeprefix("umi-exchange:"))

if a[0] == "compose":
    rest = a[a.index("docker/docker-compose.prod.yml") + 1:]
    override = None
    if rest[0] == "-f":
        override = pathlib.Path(rest[1]).read_text(); rest = rest[2:]
    if rest[0] == "ps":
        c = s["containers"].get(rest[-1])
        out(rest[-1] + "-id" if c and (c["status"] == "running" or "-a" in rest) else "")
    if rest[0] == "run":
        sys.stdin.read()  # the real one takes the terminal's input too, and waits on it
        s["checked"] = override.split("image: umi-exchange:")[1].strip()
        out(s["fit"].rstrip("\n"), s["fit_rc"], " Container docker-app-run-1 Created")
    if rest[0] == "up":
        if s["up_rc"]: out(rc=s["up_rc"], err="Error response from daemon: no")
        for _ in range(600 if s["slow"] else 0):  # until the test says go on
            if (home / "go-on").exists(): break
            time.sleep(0.1)
        for name in ("app", "worker"):
            if name in rest:
                i = s["tags"]["local"]
                s["containers"][name] = {
                    "image": i, "commit": s["images"][i]["commit"], "status": "running", "health": s["health_after"]
                }
        out(err=" Container docker-app-1 Started")
if a[0] == "inspect":
    c = s["containers"][a[-1].removesuffix("-id")]
    fmt = a[a.index("-f") + 1]
    if ".Config.Env" in fmt: out("PATH=/usr/bin\nGIT_SHA=" + c["commit"] + "\n")
    fmt = fmt.replace("{{if .State.Health}}{{.State.Health.Status}}{{end}}", c["health"])
    out(fmt.replace("{{.Image}}", c["image"]).replace("{{.State.Status}}", c["status"]))
if a[:2] == ["image", "ls"]:
    out("\n".join(s["tags"]))
if a[:2] == ["image", "inspect"]:
    i = image(a[-1])
    if not i: out("\n", 1, "Error response from daemon: No such image: " + a[-1])
    fmt, m = a[a.index("-f") + 1], s["images"][i]
    if ".Config.Env" in fmt: out("PATH=/usr/bin\nGIT_SHA=" + m["commit"] + "\n")
    out(fmt.replace("{{.Id}}", i).replace("{{.Created}}", m["created"]))
if a[0] == "tag":
    s["tags"][a[2].removeprefix("umi-exchange:")] = image(a[1]); out()
out(rc=99, err="the stand-in does not know: " + line)
"""


class Server:
    """The site is on `new`; `old` and `older` are saved. Change `state` before `go()` for the rest."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.locked = tmp_path / "locked"
        for d in ("locked", "bin", "repo/scripts", "repo/docker"):
            (tmp_path / d).mkdir(parents=True)
        (tmp_path / "repo/.env").write_text("DEBUG=False\n")
        self.keys = self.locked / "keys.env"
        self.keys.write_text("SECRET_KEY=x\n")
        docker = tmp_path / "bin/docker"
        docker.write_text(FAKE_DOCKER)
        docker.chmod(0o755)
        running = {"image": NEW, "commit": "new00001" + "0" * 32, "status": "running", "health": "healthy"}
        self.state = {
            "tags": {"local": NEW, "rollback-older001": OLDER, "rollback-old00001": OLD},
            "images": {
                NEW: {"commit": "new00001" + "0" * 32, "created": "2026-12-25T16:45:19.1Z"},
                OLD: {"commit": "old00001" + "0" * 32, "created": "2026-12-25T15:15:45.3Z"},
                OLDER: {"commit": "older001" + "0" * 32, "created": "2026-12-25T03:34:42.9Z"},
            },
            "containers": {"app": dict(running), "worker": dict(running)},
            "fit": FITS,
            "fit_rc": 0,
            "up_rc": 0,
            "slow": False,
            "health_after": "healthy",
        }
        # The same script, with the one path outside the checkout moved into tmp, and no long wait.
        text = SCRIPT.read_text()
        assert text.count("\nWAIT=") == 1
        here = tmp_path / "repo/scripts/go-back.sh"
        here.write_text(re.sub(r"\nWAIT=\d+", "\nWAIT=1", text).replace("/run/umi-keys", str(self.locked)))
        self.here = here

    def answer_within(self, seconds):
        """The five minutes a person has to answer, made shorter."""
        text = self.here.read_text()
        assert text.count("\nANSWER=300 ") == 1, "five minutes, as docs/going-back.md says"
        self.here.write_text(text.replace("\nANSWER=300 ", f"\nANSWER={seconds} "))

    def start(self, *args):
        (self.tmp / "docker.json").write_text(json.dumps(self.state))
        return subprocess.Popen(
            ["bash", str(self.here), *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env={"PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin"},
            start_new_session=True,  # a terminal of its own, so a test can close it
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),  # a job started with `&` has Ctrl-C off
        )

    def go(self, *args, answer="yes\n"):
        p = self.start(*args)
        out, _ = p.communicate(answer, timeout=60)
        self.read()
        return p.returncode, out

    def read(self):
        self.state = json.loads((self.tmp / "docker.json").read_text())

    @property
    def calls(self):
        log = self.tmp / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def ended(self):
        """How the change ended, once it has said so."""
        said = self.locked / "release.exit"
        return said.read_text() if said.exists() else ""

    def changed_anything(self):
        return [c for c in self.calls if c.startswith("tag ") or " up " in f" {c} "]

    def site(self):
        return self.state["containers"]["app"]["image"]


@pytest.fixture()
def server(tmp_path):
    return Server(tmp_path)


def test_it_goes_back_to_the_version_that_ran_before(server):
    rc, out = server.go()

    assert rc == 0, out
    assert server.site() == OLD == server.state["tags"]["local"]
    assert server.state["containers"]["worker"]["image"] == OLD
    up = next(c for c in server.calls if " up " in c)
    assert up.endswith("--env-file .env -f docker/docker-compose.prod.yml up -d --no-deps --force-recreate app worker")
    assert "DONE" in out and "old00001" in out
    assert server.state["checked"] == "rollback-old00001", "it tried the older version before it changed anything"
    first_change = server.calls.index(server.changed_anything()[0])
    assert any(" run --rm --no-deps -T app " in c for c in server.calls[:first_change])


def test_it_never_touches_the_database_the_keys_or_the_checkout(server):
    before = server.keys.read_text()
    server.go()
    assert server.keys.read_text() == before
    allowed = ("compose ", "inspect ", "image ls", "image inspect", "tag ")
    assert not [c for c in server.calls if not c.startswith(allowed)]
    for word in ("migrate", "psql", "down", "volume", "prune", "rmi", " rm "):
        assert not [c for c in server.calls if word in c.replace("run --rm", "")], word


@pytest.mark.parametrize("answer", ["", "no\n", "\n", "y\n"], ids=["nothing", "no", "enter", "y"])
def test_it_changes_nothing_without_the_word_yes(server, answer):
    rc, out = server.go(answer=answer)
    assert rc != 0
    assert not server.changed_anything()
    assert "Nothing was changed" in out
    assert "new00001" in out and "old00001" in out, "it had said from what to what"


@pytest.mark.parametrize("typed", ["", "yes"], ids=["nothing", "yes, and no Enter"])
def test_a_window_nobody_answers_lets_go(server, typed):
    """A phone that loses its line leaves the question open, and the question holds the lock. Nobody could go
    back from any other window until somebody found that one (2026-12-26)."""
    server.answer_within(2)
    silent = server.start()
    try:
        silent.stdin.write(typed)
        silent.stdin.flush()
        rc = silent.wait(timeout=30)  # the input stays open, as a dropped line leaves it
        out = silent.stdout.read()
    finally:
        silent.kill()
    server.read()
    assert rc != 0
    assert "Nothing was changed" in out and "Nobody answered for five minutes" in out
    assert not server.changed_anything()

    rc, out = server.go()
    assert rc == 0, out
    assert server.site() == OLD


@pytest.mark.parametrize(
    "status, health, words",
    [
        ("running", "healthy", "It is running, and well."),
        ("running", "unhealthy", "It is running, but not well."),
        ("running", "starting", "It is running, and has not said yet whether it is well."),
        ("exited", "unhealthy", "It is not running."),
    ],
)
def test_it_says_in_words_how_the_site_is(server, status, health, words):
    server.state["containers"]["app"].update(status=status, health=health)
    _, out = server.go(answer="no\n")
    assert words in out


def test_yes_can_be_given_with_the_command(server):
    rc, out = server.go("--yes", answer="")
    assert rc == 0, out
    assert server.site() == OLD


@pytest.mark.parametrize("what", ["missing", "a folder"])
def test_it_stops_when_the_keys_are_gone(server, what):
    """After a restart Docker leaves a FOLDER where the key file was, and a folder "exists" and "is not
    empty" to the tests people reach for first. Going on would take a working hour from someone and
    leave the site as down as before."""
    server.keys.unlink()
    if what == "a folder":
        server.keys.mkdir()
    rc, out = server.go()
    assert rc != 0
    assert "Nothing was changed" in out
    assert "laptop" in out and "docs/going-back.md" in out
    assert server.calls == [], "a compose call would make that folder"


def test_it_waits_for_a_release_that_is_running(server):
    with open(server.locked / "release.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        rc, out = server.go()
    assert rc != 0
    assert "already being changed" in out
    assert not server.changed_anything()


def test_it_says_when_no_earlier_version_is_saved(server):
    server.state["tags"] = {"local": NEW}
    rc, out = server.go()
    assert rc != 0
    assert "No earlier version is saved" in out
    assert not server.changed_anything()


def test_run_again_it_does_not_slide_further_back(server):
    """The site is on the last saved version now. A second try by someone frightened must not take it to
    the one before that, and must not lose the name of the newer one."""
    assert server.go()[0] == 0
    rc, out = server.go()
    assert rc != 0
    assert "already on old00001" in out
    assert "older001" in out, "it lists what else is saved, for someone who means it"
    assert server.site() == OLD
    assert server.state["tags"]["kept-new00001"] == NEW


def test_if_the_site_is_stopped_on_the_saved_version_it_is_started(server):
    """A release that built the new version and died before the restart: the old one is still the one to start."""
    server.state["containers"]["app"].update(image=OLD, commit="old00001", status="exited", health="unhealthy")
    rc, out = server.go()
    assert rc == 0, out
    assert server.site() == OLD
    assert server.state["tags"]["kept-new00001"] == NEW


def test_it_names_the_site_as_it_is_even_when_its_image_is_gone(server):
    """A build that nobody saved a name before leaves the running version with no image on this server."""
    server.state["containers"]["app"].update(image="sha256:" + "e" * 64, commit="lost0001")
    rc, out = server.go()
    assert rc == 0, out
    now = next(line for line in out.splitlines() if "the site now:" in line)
    assert "lost0001" in now
    assert "built" not in now, "there is no telling when, so it does not"


def test_it_works_with_no_site_container_at_all(server):
    server.state["containers"] = {}
    rc, out = server.go()
    assert rc == 0, out
    assert server.site() == OLD


@pytest.mark.parametrize("name", ["older001", "older0010000", "rollback-older001"])
def test_a_version_can_be_named(server, name):
    rc, out = server.go(name)
    assert rc == 0, out
    assert server.site() == OLDER


def test_an_unknown_version_is_refused_with_the_list(server):
    rc, out = server.go("deadbeef")
    assert rc != 0
    assert "deadbeef" in out and "old00001" in out and "older001" in out
    assert not server.changed_anything()


def test_and_forward_again(server):
    warning = "What only the newer version could do is gone"
    assert warning in server.go()[1]
    rc, out = server.go("kept-new00001")
    assert rc == 0, out
    assert server.site() == NEW
    assert warning not in out
    assert not [t for t in server.state["tags"] if t.startswith("kept-old")], "it already had a name"


def test_no_version_is_left_without_a_name(server):
    """This server drops an image nothing names any more (measured 2026-12-14)."""
    before = set(server.state["tags"].values())
    server.go()
    server.go("older001")
    assert set(server.state["tags"].values()) >= before


def test_a_kept_name_is_never_moved_to_another_image(server):
    again = "sha256:" + "d" * 64
    server.state["images"][again] = dict(server.state["images"][NEW])
    server.state["tags"]["kept-new00001"] = again  # built before from the same commit
    rc, out = server.go()
    assert rc == 0, out
    assert server.state["tags"]["kept-new00001"] == again
    assert NEW in server.state["tags"].values()


def test_it_stops_when_the_older_version_cannot_start(server):
    server.state.update(fit="django.core.exceptions.ImproperlyConfigured: no key\n", fit_rc=1)
    rc, out = server.go()
    assert rc != 0
    assert "did not start" in out and "ImproperlyConfigured: no key" in out
    assert "Nothing was changed" in out
    assert not server.changed_anything()

    rc, out = server.go("--anyway")  # for someone who knows why
    assert rc == 0, out
    assert server.site() == OLD


def test_it_stops_when_the_database_has_moved_on_too_far(server):
    server.state["fit"] = "FIT newer needs.0042_split\nFIT bad needs_need.title is gone\nFIT ready\n"
    rc, out = server.go()
    assert rc != 0
    assert "needs_need.title is gone" in out and "needs.0042_split" in out
    assert "Nothing was changed" in out
    assert not server.changed_anything()
    assert server.go("--anyway")[0] == 0


def test_a_database_change_that_still_fits_is_named_and_does_not_stop_it(server):
    server.state["fit"] = "FIT newer matches.0006_two_empty_columns\nFIT ready\n"
    rc, out = server.go()
    assert rc == 0, out
    assert "matches.0006_two_empty_columns" in out


def test_it_says_so_when_the_site_does_not_come_back(server):
    server.state["health_after"] = "unhealthy"
    rc, out = server.go()
    assert rc != 0
    assert "DONE" not in out
    assert "docker logs --tail 40 docker-app-1" in out
    assert "kept-new00001" in out


def test_it_says_so_when_docker_refuses(server):
    server.state["up_rc"] = 1
    rc, out = server.go()
    assert rc != 0
    assert "DONE" not in out and "Nothing was changed" not in out
    assert "Error response from daemon: no" in out
    assert "is started" not in out and "was started" not in out, "it never was"


def _wait(what, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return
        time.sleep(0.05)
    raise AssertionError("it never happened")


@pytest.mark.parametrize("how", [signal.SIGHUP, signal.SIGINT], ids=["the window closes", "Ctrl-C"])
def test_once_told_yes_it_finishes_whatever_happens_to_the_window(server, how):
    """The person may be in a browser on a phone. The seconds in which the site is being replaced are
    the ones in which a dropped window used to leave a release half done and the site down."""
    server.state["slow"] = True
    p = server.start()
    p.stdin.write("yes\n")
    p.stdin.flush()
    _wait(lambda: any(" up -d " in c for c in server.calls))
    os.killpg(p.pid, how)  # everything in that terminal gets it
    p.wait(timeout=30)
    assert not server.ended(), "it was still going on when the window went"

    (server.tmp / "go-on").touch()
    _wait(server.ended)
    server.read()
    assert server.site() == OLD == server.state["tags"]["local"]
    assert server.ended() == "0\n"
    assert "DONE" in (server.locked / "release.log").read_text()


def test_nobody_else_can_change_the_site_while_it_goes_on(server):
    (server.locked / "release.exit").write_text("3\n")
    server.state["slow"] = True
    p = server.start("--yes")
    _wait(lambda: any(" up -d " in c for c in server.calls))
    os.killpg(p.pid, signal.SIGHUP)
    p.wait(timeout=30)
    with open(server.locked / "release.lock") as lock, pytest.raises(BlockingIOError):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert not server.ended(), "how the last one ended must not pass for this one's answer"
    (server.tmp / "go-on").touch()
    _wait(server.ended)
    assert server.ended() == "0\n"


def test_it_adds_to_the_log_of_the_release_it_undoes(server):
    """The laptop's `follow` reads this log and this exit code, whichever of the two held the lock last."""
    (server.locked / "release.log").write_text("the release that went wrong\n")
    (server.locked / "release.exit").write_text("3\n")
    rc, out = server.go()
    assert rc == 0, out
    assert "the release that went wrong" not in out
    log = (server.locked / "release.log").read_text()
    assert log.startswith("the release that went wrong\n") and "old00001" in log and "DONE" in log
    assert (server.locked / "release.exit").read_text() == "0\n"


def test_an_unknown_option_does_nothing(server):
    rc, out = server.go("--force")
    assert rc == 2
    assert server.calls == []


# ── The papers and the script agree ───────────────────────────────────────────

PAGE = REPO / "docs/going-back.md"


@pytest.mark.parametrize(
    "words",
    [
        "The keys are not on this server",
        "The site is already being changed",
        "The site is already on",
        "did not start",
        "no longer fit",
        "has not said it is well",
    ],
)
def test_the_page_explains_each_thing_the_script_can_say(words):
    assert words in SCRIPT.read_text()
    assert words in PAGE.read_text()


def test_every_place_the_scripts_point_to_is_there():
    assert "\n## Part 2." in PAGE.read_text()
    runbook = (REPO / "docs/deploy-runbook.md").read_text()
    assert "\n## Rollback\n" in runbook and "\n# 3b. " in runbook
    assert "\n## Ninth entry" in (REPO / "docs/key-custody-design.md").read_text()


def test_a_release_saves_the_running_version_before_it_builds_the_next():
    """The server drops an image nothing names any more, and the build takes the only name it had."""
    runbook = (REPO / "docs/deploy-runbook.md").read_text()
    save = 'docker tag "$(docker inspect -f \'{{.Image}}\' docker-app-1)" \\\n  "umi-exchange:rollback-'
    assert runbook.index(save) < runbook.index("\ndocker build ")


# ── Does the database still fit the older version? ────────────────────────────
#
# docs/deploy-runbook.md has the rule: if a release only added columns that may stay empty, leave the
# database alone, because the older code ignores a column it does not know. This asks the database itself.

postgres_only = pytest.mark.skipif(connection.vendor != "postgresql", reason="asks Postgres's own catalog")


def _fit(capsys):
    code = SCRIPT.read_text().split("<<'FIT'\n", 1)[1].split("\nFIT\n", 1)[0]
    # A name in <angle brackets> is not a file. `coverage report`, which CI runs next, stops at a file it can't open.
    exec(compile(code, "<go-back.sh FIT>", "exec"), {})
    return [line.removeprefix("FIT ") for line in capsys.readouterr().out.splitlines() if line.startswith("FIT ")]


def _sql(*statements):
    with connection.cursor() as c:
        for s in statements:
            c.execute(s)


@postgres_only
@pytest.mark.django_db
def test_an_unchanged_database_fits(capsys):
    assert _fit(capsys) == ["ready"]


@postgres_only
@pytest.mark.django_db
@pytest.mark.parametrize("column", ["extra text", "extra text NOT NULL DEFAULT ''"])
def test_a_column_the_older_version_can_leave_alone_fits(capsys, column):
    _sql(
        f"ALTER TABLE needs_need ADD COLUMN {column}",
        "INSERT INTO django_migrations (app, name, applied) VALUES ('needs', '9999_extra', now())",
    )
    assert _fit(capsys) == ["newer needs.9999_extra", "ready"]


@postgres_only
@pytest.mark.django_db
@pytest.mark.parametrize(
    "change, said",
    [
        ("ADD COLUMN extra text NOT NULL", "needs_need.extra has to be filled in, and this version does not know it"),
        ("DROP COLUMN title CASCADE", "needs_need.title is gone"),
        ("RENAME COLUMN title TO heading", "needs_need.title is gone"),
    ],
)
def test_a_change_the_older_version_would_trip_on_does_not_fit(capsys, change, said):
    _sql(f"ALTER TABLE needs_need {change}")
    lines = _fit(capsys)
    assert f"bad {said}" in lines
    assert lines[-1] == "ready"


@postgres_only
@pytest.mark.django_db
def test_a_version_whose_own_changes_were_never_made_does_not_fit(capsys):
    """A release whose database step failed leaves its newest change undone, so it is no place to go."""
    newest = max(path.stem for path in (REPO / "apps/needs/migrations").glob("0*.py"))
    _sql(f"DELETE FROM django_migrations WHERE app = 'needs' AND name = '{newest}'")
    assert f"bad needs.{newest} is a database change it needs, and it was never made" in _fit(capsys)

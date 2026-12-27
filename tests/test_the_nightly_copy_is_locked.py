"""
The copy of the database made each night is locked before it is written anywhere.

`scripts/backup.sh` sends the dump through gzip into age as one stream. Only the locked file touches a
disk, on the server or off it, and the server holds nothing that opens it: the public half of the key
locks, and the other half lives with the steward and in the sealed envelope
(docs/key-custody-design.md, Tenth entry).

Most of these run the real script with a stand-in for age, because GitHub's machines don't carry it.
The stand-in hides nothing. It marks what went through it, which is enough to see a copy that did not.
The last ones use the real age, where it is installed. They are all here for the same reason: the day
somebody takes the lock off, or it stops locking, a test says so.
"""

import gzip
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from django.conf import settings
from psycopg import sql

REPO = Path(__file__).resolve().parent.parent
BACKUP = REPO / "scripts" / "backup.sh"
RESTORE = REPO / "scripts" / "restore.sh"
REHEARSE = REPO / "scripts" / "dr_sim.sh"

SOMEBODY = b"neighbor@example.org"
LAST_WORDS = b"--\n-- PostgreSQL database dump complete\n--\n\n\\unrestrict Zm9v\n\n"
DUMP = (
    b"--\n-- PostgreSQL database dump\n--\n\n\\restrict Zm9v\n\n"
    b"COPY public.accounts_user (id, email) FROM stdin;\n1\t" + SOMEBODY + b"\n\\.\n\n" + LAST_WORDS
)
LOCKED = b"age-encryption.org/v1"
GZIPPED = b"\x1f\x8b"
PUBLIC_HALF = "age1standinstandinstandinstandinstandinstandinstandinstandinstan\n"

# age, as far as these tests need it. When it has read everything, it keeps a picture of the folders a
# readable copy could be lying in at that moment.
STAND_IN = """#!/bin/sh
if [ "$1" = -R ]; then
  grep -q '^age1' "$2" || { echo "age: error: no recipients found" >&2; exit 1; }
  echo "age-encryption.org/v1"
  base64
  if [ -n "$PICTURE" ]; then mkdir -p "$PICTURE/$$" && cp -r "$BACKUP_DIR" "$TMPDIR" "$PICTURE/$$/"; fi
elif [ "$1" = -d ] && [ "$2" = -i ]; then
  grep -q '^AGE-SECRET-KEY-' "$3" || { echo "age: error: no identity matched" >&2; exit 1; }
  tail -n +2 "$4" | base64 -d
else
  echo "the stand-in knows -R and -d -i" >&2; exit 2
fi
"""


def _tool(folder, name, text):
    path = folder / name
    path.write_text(text)
    path.chmod(0o755)
    return path


def _night(tmp_path, dump=DUMP, dump_exit=0, age=STAND_IN, public_half=PUBLIC_HALF, env=None, before=None, path=None):
    """One night: the real script against a pretend database, a pretend bucket and a pretend alarm."""
    tools = tmp_path / "tools"
    tools.mkdir()
    (tmp_path / "dump.sql").write_bytes(dump)
    asked, sent, rang = tmp_path / "asked.log", tmp_path / "sent.log", tmp_path / "rang.log"
    _tool(
        tools,
        "docker",
        f'#!/bin/sh\n[ "$1" = ps ] && {{ echo abc123; exit 0; }}\necho "$*" >> {asked}\n'
        f"cat {tmp_path}/dump.sql\nexit {dump_exit}\n",
    )
    _tool(tools, "aws", f'#!/bin/sh\necho "$*" >> {sent}\n')
    _tool(tools, "curl", f"#!/bin/sh\necho rang >> {rang}\n")
    if age:
        _tool(tools, "age", age)
    backups, temporary = tmp_path / "backups", tmp_path / "temporary"
    backups.mkdir()
    temporary.mkdir()
    if public_half is not None:
        (backups / "age-recipients.txt").write_text(public_half)
    if before:
        before(backups)
    result = subprocess.run(  # noqa: S603
        ["bash", str(BACKUP)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(REPO),
        env={
            "PATH": f"{tools}:{path or '/usr/bin:/bin'}",
            "ENV_FILE": "/nonexistent/.env",
            "BACKUP_DIR": str(backups),
            "TMPDIR": str(temporary),
            "BACKUP_BUCKET": "bkt",
            "BACKUP_ACCESS_KEY": "id",
            "BACKUP_SECRET_KEY": "secret",
            "BACKUP_HEARTBEAT_URL": "https://heartbeat.invalid/ping",
            "PICTURE": str(tmp_path / "picture"),
            **(env or {}),
        },
    )
    return SimpleNamespace(
        code=result.returncode,
        said=result.stdout + result.stderr,
        backups=backups,
        copies=sorted(p for p in backups.iterdir() if p.name.startswith("umi-")),
        asked=asked.read_text() if asked.exists() else "",
        sent=sent.read_text() if sent.exists() else "",
        rang=rang.exists(),
        temporary=temporary,
        picture=tmp_path / "picture",
    )


def _nothing_was_kept(night):
    assert night.code != 0, night.said
    assert night.copies == []
    assert night.sent == ""
    assert not night.rang, "the alarm was told the night went well"


# ── A good night ─────────────────────────────────────────────────────────────


def test_the_only_copy_is_a_locked_one_and_that_is_what_leaves_the_server(tmp_path):
    night = _night(tmp_path)

    assert night.code == 0, night.said
    assert len(night.copies) == 1, night.copies
    copy = night.copies[0]
    assert copy.name.endswith(".sql.gz.age")
    assert copy.read_bytes().startswith(LOCKED)
    assert (copy.stat().st_mode & 0o777) == 0o600
    assert f"s3 cp {copy} s3://bkt/umi-backups/{copy.name}" in night.sent
    assert f"--key umi-backups/{copy.name}" in night.sent  # asked for by name afterwards: it is really there
    assert night.rang


def test_no_readable_copy_lies_anywhere_while_the_lock_closes(tmp_path):
    """Locking a file that was first written open leaves the open one on the disk, deleted or not."""
    night = _night(tmp_path)

    assert night.code == 0, night.said
    seen = [p for p in night.picture.rglob("*") if p.is_file()]
    assert any(p.name.startswith("umi-") for p in seen), "control: the picture was taken with the copy half made"
    for path in [*seen, *night.backups.rglob("*"), *night.temporary.rglob("*")]:
        if path.is_file():
            data = path.read_bytes()
            assert SOMEBODY not in data, f"{path} can be read"
            assert not data.startswith(GZIPPED), f"{path} only has to be unzipped to be read"


def test_the_copy_opens_again_and_nothing_in_it_changed(tmp_path):
    night = _night(tmp_path)

    opened = subprocess.run(  # noqa: S603
        ["bash", "-c", f"tail -n +2 {night.copies[0]} | base64 -d | gunzip -c"], capture_output=True, timeout=20
    )
    assert opened.stdout == DUMP


# ── It is locked, or it is not made ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("public_half", "says"),
    [
        (None, "no public key"),
        ("", "no public key"),
        ("hello\n", "cannot lock"),
        ("# created: today\nAGE-SECRET-KEY-1NOTAREALONE\n", "PRIVATE"),
    ],
    ids=["none", "empty", "not-a-key", "the-private-half"],
)
def test_without_a_public_half_to_lock_to_no_copy_is_made(tmp_path, public_half, says):
    night = _night(tmp_path, public_half=public_half)

    _nothing_was_kept(night)
    assert says in night.said
    assert night.asked == "", "the database was read before anyone knew whether the copy could be locked"
    assert "NOTAREALONE" not in night.said, "a private key was written into the log"


def test_without_age_no_copy_is_made_and_it_says_how_to_get_it(tmp_path):
    everything_else = tmp_path / "usr-bin"
    everything_else.mkdir()
    for folder in ("/usr/bin", "/bin"):
        for tool in Path(folder).iterdir():
            link = everything_else / tool.name
            if tool.name != "age" and not link.is_symlink():
                link.symlink_to(tool)

    night = _night(tmp_path, age=None, path=str(everything_else))

    _nothing_was_kept(night)
    assert night.asked == ""
    assert "apt-get install" in night.said


def test_there_is_no_setting_that_asks_for_an_open_copy():
    """One way out of the script with a copy in hand: through the lock."""
    code = [line for line in BACKUP.read_text().splitlines() if not line.lstrip().startswith("#")]
    into_the_folder = [line for line in code if "> " in line and "$PART" in line]

    assert len(into_the_folder) == 1, into_the_folder
    assert "| age -R" in into_the_folder[0]
    assert not [line for line in code if "gzip >" in line]


# ── A night that goes wrong ──────────────────────────────────────────────────

# Says yes when it is asked beforehand, with nothing to lock, and breaks once the real thing comes.
BREAKS_HALF_WAY = STAND_IN.replace("  base64\n", '  [ "$(wc -c)" = 0 ] || { echo "age: error: broke" >&2; exit 1; }\n')


@pytest.mark.parametrize(
    ("how", "says"),
    [
        ({"dump": DUMP[: -len(LAST_WORDS)]}, "not whole"),
        ({"dump": DUMP[: -len(LAST_WORDS)], "dump_exit": 1}, "dump failed"),
        ({"dump": DUMP, "dump_exit": 1}, "dump failed"),
        ({"dump": DUMP.replace(SOMEBODY, b"k3y-v4lue"), "env": {"ENCRYPTION_KEY": "k3y-v4lue"}}, "ENCRYPTION_KEY"),
        ({"dump": DUMP.replace(SOMEBODY, b"k3y-v4lue"), "env": {"ENCRYPTION_KEYS": "k3y-v4lue"}}, "ENCRYPTION_KEYS"),
        ({"dump": DUMP.replace(SOMEBODY, b"k3y-v4lue"), "env": {"SECRET_KEY": "k3y-v4lue"}}, "SECRET_KEY"),
        ({"age": BREAKS_HALF_WAY}, "could not be locked"),
        ({"age": "#!/bin/sh\ncat\n"}, "not locked"),
    ],
    ids=["cut-short", "died", "died-at-the-end", "key", "keys", "secret-key", "lock-broke", "locks-nothing"],
)
def test_a_night_that_goes_wrong_keeps_nothing_and_says_why(tmp_path, how, says):
    night = _night(tmp_path, **how)

    _nothing_was_kept(night)
    assert says in night.said
    assert "k3y-v4lue" not in night.said, "a key was written into the log"


def test_a_key_that_is_not_in_the_dump_stops_nothing(tmp_path):
    """The control for the three above: the keys being known here is not the fault, a dump holding one is."""
    night = _night(tmp_path, env={"ENCRYPTION_KEY": "k3y-v4lue", "SECRET_KEY": "0ther"})

    assert night.code == 0, night.said
    assert len(night.copies) == 1


def test_somebody_writing_the_last_words_in_a_post_does_not_make_a_short_dump_whole(tmp_path):
    posted = b"-- PostgreSQL database dump complete\n" + b"2\tanother row\n" * 40
    night = _night(tmp_path, dump=DUMP[: -len(LAST_WORDS)] + posted)

    _nothing_was_kept(night)
    assert "not whole" in night.said


# ── Growing old ──────────────────────────────────────────────────────────────


def test_old_copies_go_whether_they_were_locked_or_not_and_the_key_files_stay(tmp_path):
    old = time.time() - 40 * 86400
    goes = ["umi-20200101-030000.sql.gz", "umi-20200102-030000.sql.gz.age", "umi-20200103-030000.sql.gz.age.part"]
    stays = ["age-recipients.txt", "keys.env.age"]

    def before(backups):
        (backups / "keys.env.age").write_text("age-encryption.org/v1\n")
        for name in goes:
            (backups / name).write_text("old")
        for name in goes + stays:
            os.utime(backups / name, (old, old))

    night = _night(tmp_path, before=before)

    assert night.code == 0, night.said
    assert not [name for name in goes if (night.backups / name).exists()]
    assert all((night.backups / name).exists() for name in stays)
    assert [p.name.endswith(".sql.gz.age") for p in night.copies].count(True) == 1  # tonight's


# ── Getting back in: restore.sh and the rehearsal ────────────────────────────


def _restore(tmp_path, *args, tools=None):
    return subprocess.run(  # noqa: S603
        ["bash", str(RESTORE), *args],
        capture_output=True,
        text=True,
        timeout=20,
        cwd=str(tmp_path),
        input="RESTORE\n",
        env={"PATH": f"{tools or tmp_path}:/usr/bin:/bin", "BACKUP_DIR": str(tmp_path)},
    )


def test_restore_lists_both_kinds_of_copy(tmp_path):
    for name in ("umi-20261201-030000.sql.gz", "umi-20261228-030000.sql.gz.age"):
        (tmp_path / name).write_text("x")

    result = _restore(tmp_path)

    assert "umi-20261201-030000.sql.gz" in result.stdout
    assert "umi-20261228-030000.sql.gz.age" in result.stdout
    assert "No backups found" not in result.stdout


def test_restore_on_the_server_says_where_a_locked_copy_can_be_opened_and_touches_nothing(tmp_path):
    touched = tmp_path / "touched"
    _tool(tmp_path, "docker", f"#!/bin/sh\ntouch {touched}\n")
    _tool(tmp_path, "psql", f"#!/bin/sh\ntouch {touched}\n")
    locked = tmp_path / "umi-20261228-030000.sql.gz.age"
    locked.write_bytes(LOCKED + b"\nwhatever")

    result = _restore(tmp_path, str(locked))

    assert result.returncode != 0
    assert not touched.exists(), "it stopped the site, or poured something into the database"
    assert "locked" in result.stdout
    assert f"age -d -i ~/.config/umi/age-identity.txt {locked.name}" in result.stdout
    assert str(locked) in result.stdout  # where to fetch it from
    assert "ON_ERROR_STOP=1" in result.stdout


def _rehearse(tmp_path, env, identity="AGE-SECRET-KEY-1NOTAREALONE\n", pretend_database=True, also=()):
    """The rehearsal in its simplest form, with a pretend database that writes down what it is told."""
    tools = tmp_path / "rehearsal-tools"
    tools.mkdir(parents=True)
    told, poured = tmp_path / "told.log", tmp_path / "poured.sql"
    _tool(tools, "age", STAND_IN)
    if pretend_database:
        _tool(
            tools,
            "psql",
            f'#!/bin/sh\necho "$*" >> {told}\ncase "$*" in *DROP*) ;; *count*) echo 3 ;; *) cat > {poured} ;; esac\n',
        )
    _tool(tools, "python3", "#!/bin/sh\nexit 0\n")
    for name, script in also:
        _tool(tools, name, script)
    if identity:
        (tmp_path / "identity.txt").write_text(identity)
    result = subprocess.run(  # noqa: S603
        ["bash", str(REHEARSE)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(REPO),
        env={
            "PATH": f"{tools}:/usr/bin:/bin",
            "DR_CONFIRM": "yes-restore-into-scratch",
            "DR_DATABASE_URL": "postgres://umi:pw@localhost:5433/umi_scratch",
            "UMI_AGE_IDENTITY": str(tmp_path / "identity.txt"),
            **env,
        },
    )
    return SimpleNamespace(
        code=result.returncode,
        said=result.stdout + result.stderr,
        told=told.read_text() if told.exists() else "",
        poured=poured.read_bytes() if poured.exists() else b"",
        tools=tools,
    )


def _word_and_copy(poured):
    """The word the rehearsal says to psql first, and then what it poured."""
    first, _, copy = poured.partition(b"\n")
    said = re.fullmatch(rb"\\restrict ([0-9a-f]{32})", first)
    assert said, f"psql was not told to take the copy as data: {first[:80]!r}"
    return said[1], copy


# pg_dump begins and ends its file with a pair of its own. Those two lines are not part of the data.
WITHOUT_ITS_PAIR = DUMP.replace(b"\\restrict Zm9v\n", b"").replace(b"\\unrestrict Zm9v\n", b"")


@pytest.fixture
def two_nights(tmp_path):
    """An older open copy and a newer locked one, the way a server looks in the first month."""
    night = _night(tmp_path)
    newest = night.copies[0].rename(night.backups / "umi-20261228-030000.sql.gz.age")
    older = night.backups / "umi-20261201-030000.sql.gz"
    older.write_bytes(gzip.compress(b"-- the old one\n"))
    os.utime(older, (time.time() - 86400, time.time() - 86400))
    return SimpleNamespace(backups=night.backups, newest=newest, older=older)


def test_the_rehearsal_takes_the_newest_copy_also_when_that_one_is_locked(tmp_path, two_nights):
    done = _rehearse(tmp_path, {"BACKUP_DIR": str(two_nights.backups)})

    assert done.code == 0, done.said
    assert two_nights.newest.name in done.said
    assert _word_and_copy(done.poured)[1] == WITHOUT_ITS_PAIR


def test_the_rehearsal_takes_the_newest_copy_from_the_bucket_too(tmp_path, two_nights):
    tools = tmp_path / "bucket"
    tools.mkdir()
    _tool(
        tools,
        "aws",
        f"""#!/bin/sh
if [ "$2" = ls ]; then
  for f in {two_nights.backups}/umi-*; do echo "2026-12-28 03:00:00 1 $(basename "$f")"; done
  echo "2026-12-29 03:00:00 1 umi-20261229-030000.keys.env.age"
else cp "{two_nights.backups}/$(basename "$3")" "$4"; fi
""",
    )
    done = _rehearse(
        tmp_path,
        {
            "PATH": f"{tools}:{tmp_path}/rehearsal-tools:/usr/bin:/bin",
            "DR_BUCKET": "bkt",
            "DR_ACCESS_KEY": "id",
            "DR_SECRET_KEY": "secret",
        },
    )

    assert done.code == 0, done.said
    assert f"B2 s3://bkt/umi-backups/{two_nights.newest.name}" in done.said
    assert _word_and_copy(done.poured)[1] == WITHOUT_ITS_PAIR


def test_an_open_copy_can_still_be_rehearsed(tmp_path, two_nights):
    done = _rehearse(tmp_path, {"DR_BACKUP_FILE": str(two_nights.older)}, identity=None)

    assert done.code == 0, done.said
    assert _word_and_copy(done.poured)[1] == b"-- the old one\n"


@pytest.mark.parametrize(
    ("identity", "says"),
    [(None, "is not on this machine"), ("not a key\n", "does not open")],
    ids=["no-key-here", "the-wrong-key"],
)
def test_a_locked_copy_that_cannot_be_opened_here_stops_before_anything_is_wiped(tmp_path, two_nights, identity, says):
    done = _rehearse(tmp_path, {"DR_BACKUP_FILE": str(two_nights.newest)}, identity=identity)

    assert done.code != 0
    assert says in done.said
    assert done.told == "", "the scratch database was emptied for a copy that could not go in"


# ── A copy goes in as data ───────────────────────────────────────────────────
# A locked copy can only be opened on the computer that holds the key, and what is opened there was
# written somewhere else. So psql takes it in as data, and obeys nothing in it.


def test_the_word_is_a_new_one_each_time(tmp_path, two_nights):
    words = {
        _word_and_copy(_rehearse(tmp_path / each, {"DR_BACKUP_FILE": str(two_nights.newest)}).poured)[0]
        for each in ("once", "again")
    }

    assert len(words) == 2
    assert b"Zm9v" not in words


FAR = b"--\n" * 30


@pytest.mark.parametrize(
    ("copy", "arrives"),
    [
        (
            b"--\n\\restrict Ab1\n" + FAR + b"\\restrict Ab1\n\\unrestrict Cd2\n" + FAR + b"\\unrestrict Ab1\n",
            b"--\n" + FAR + b"\\restrict Ab1\n\\unrestrict Cd2\n" + FAR,
        ),
        (FAR + b"\\restrict Ab1\n\\unrestrict Ab1\n", FAR + b"\\restrict Ab1\n\\unrestrict Ab1\n"),
    ],
    ids=["a-pair-at-the-top", "no-pair-at-the-top"],
)
def test_only_the_dumps_own_pair_steps_aside(tmp_path, copy, arrives):
    """A line that looks like one of the two, further down, is somebody's data and arrives as it was."""
    (tmp_path / "umi-20261228-030000.sql.gz").write_bytes(gzip.compress(copy))
    done = _rehearse(tmp_path, {"DR_BACKUP_FILE": str(tmp_path / "umi-20261228-030000.sql.gz")})

    assert _word_and_copy(done.poured)[1] == arrives


@pytest.fixture
def real_scratch_database():
    """An empty database of its own beside the test one, on a real Postgres, for the real psql."""
    at = settings.DATABASES["default"]
    if "postgresql" not in at["ENGINE"] or shutil.which("psql") is None:
        pytest.skip("needs Postgres and psql")
    server = f"postgres://{at['USER']}:{at['PASSWORD']}@{at['HOST']}:{at['PORT'] or 5432}"
    name = f"umi_scratch_{os.getpid()}"
    with psycopg.connect(f"{server}/postgres", autocommit=True) as steward:
        steward.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            knows = subprocess.run(  # noqa: S603
                ["psql", f"{server}/{name}", "-q", "-v", "ON_ERROR_STOP=1"],
                input="\\restrict a\n\\unrestrict a\n",
                text=True,
                capture_output=True,
            )
            if knows.returncode:
                pytest.skip("this psql is from before August 2025 and can't take a copy as data only")
            yield f"{server}/{name}"
        finally:
            steward.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


TABLES = "".join(
    f"CREATE TABLE public.{table} (id integer, words text);\n"
    f"COPY public.{table} (id, words) FROM stdin;\n1\ttwo\\nlines\n\\.\n"
    for table in ("communities_community", "communities_member", "needs_need", "offers_offer", "audit_auditlog")
)


def test_with_a_real_database_nothing_in_a_copy_is_obeyed(tmp_path, real_scratch_database):
    obeyed = tmp_path / "obeyed"
    order = f"\\! touch {obeyed}\n"
    whole = f"--\n\\restrict Ab1\n{TABLES}\\unrestrict Ab1\n"

    def rehearse(folder, dump):
        folder.mkdir()
        copy = folder / "umi-20261228-030000.sql.gz"
        copy.write_bytes(gzip.compress(dump.encode()))
        return _rehearse(
            folder,
            {"DR_BACKUP_FILE": str(copy), "DR_DATABASE_URL": real_scratch_database},
            pretend_database=False,
        )

    good = rehearse(tmp_path / "good", whole)
    assert good.code == 0, good.said
    with psycopg.connect(real_scratch_database) as look:
        assert look.execute("SELECT id, words FROM needs_need").fetchall() == [(1, "two\nlines")]

    # Outside the dump's own pair, or with no such pair at all: the word it can't know still holds.
    for folder, dump in (("after", whole + order), ("without", TABLES + order)):
        bad = rehearse(tmp_path / folder, dump)
        assert not obeyed.exists(), folder
        assert bad.code != 0, bad.said
        assert "restore failed" in bad.said

    # The same line does work where psql wasn't told, or the lines above would prove nothing.
    subprocess.run(["psql", real_scratch_database, "-q"], input=order, text=True, check=True)  # noqa: S603, S607
    assert obeyed.exists()


# ── Onto a server that has nothing yet ───────────────────────────────────────


def _server():
    at = settings.DATABASES["default"]
    if "postgresql" not in at["ENGINE"] or shutil.which("psql") is None:
        pytest.skip("needs Postgres and psql")
    return f"postgres://{at['USER']}:{at['PASSWORD']}@{at['HOST']}:{at['PORT'] or 5432}"


@pytest.fixture
def strangers():
    """Three database users this server never heard of. Ask for them before the scratch database: it has to go first."""
    server = _server()
    names = SimpleNamespace(
        app=f"umi_app_{os.getpid()}", owner=f"umi-owner-{os.getpid()}", nobody=f"umi_nobody_{os.getpid()}"
    )
    yield names
    with psycopg.connect(f"{server}/postgres", autocommit=True) as steward:
        for name in vars(names).values():
            steward.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))


def _users(at, names):
    """Of these names, the ones the server has: may they sign in, may they do everything."""
    with psycopg.connect(at) as look:
        found = look.execute(
            "SELECT rolname, rolcanlogin, rolsuper FROM pg_roles WHERE rolname = ANY(%s)", [list(vars(names).values())]
        )
        return {name: (signs_in, does_all) for name, signs_in, does_all in found}


def _what_each_may_do(names):
    """The end of a copy, as pg_dump writes it. A name that isn't plain comes in quote marks."""
    return (
        f'ALTER TABLE public.needs_need OWNER TO "{names.owner}";\n'
        f"GRANT SELECT,INSERT ON TABLE public.needs_need TO {names.app};\n"
        f"REVOKE ALL ON TABLE public.audit_auditlog FROM {names.app};\n"
        "GRANT USAGE ON SCHEMA public TO PUBLIC;\n"
        f'ALTER DEFAULT PRIVILEGES FOR ROLE "{names.owner}" IN SCHEMA public '
        f"GRANT SELECT ON TABLES TO {names.app} WITH GRANT OPTION;\n"
    )


def _copy_of(folder, dump):
    folder.mkdir(exist_ok=True)
    copy = folder / "umi-20261228-030000.sql.gz"
    copy.write_bytes(gzip.compress(dump.encode()))
    return str(copy)


def test_a_copy_goes_whole_onto_a_server_that_never_heard_of_its_users(tmp_path, strangers, real_scratch_database):
    """
    The rows were all in, and then it stopped: a new Postgres doesn't have the site's own database user, and
    the copy ends by saying what that user may do. So a rebuilt server got every word back and no way to go on.
    """
    copy = _copy_of(tmp_path, TABLES + _what_each_may_do(strangers))
    assert _users(real_scratch_database, strangers) == {}

    done = _rehearse(
        tmp_path, {"DR_BACKUP_FILE": copy, "DR_DATABASE_URL": real_scratch_database}, pretend_database=False
    )

    assert done.code == 0, done.said
    # They're there as names only: nobody can sign in with one, and neither may do more than the copy says.
    assert _users(real_scratch_database, strangers) == {strangers.app: (False, False), strangers.owner: (False, False)}
    assert strangers.app in done.said and strangers.owner in done.said
    with psycopg.connect(real_scratch_database) as look:
        may = "SELECT has_table_privilege(%s, %s, 'INSERT')"
        assert look.execute(may, [strangers.app, "needs_need"]).fetchone() == (True,)
        assert look.execute(may, [strangers.app, "audit_auditlog"]).fetchone() == (False,)
        assert look.execute("SELECT tableowner FROM pg_tables WHERE tablename = 'needs_need'").fetchone() == (
            strangers.owner,
        )


def test_what_somebody_wrote_never_makes_a_database_user(tmp_path, strangers, real_scratch_database):
    """A post can hold any words, also ones that look like the end of a copy."""
    wrote = f"GRANT ALL ON TABLE public.needs_need TO {strangers.nobody};"
    post = f"CREATE TABLE public.posts (words text);\nCOPY public.posts (words) FROM stdin;\n{wrote}\n\\.\n"
    copy = _copy_of(tmp_path, post + TABLES + _what_each_may_do(strangers))

    done = _rehearse(
        tmp_path, {"DR_BACKUP_FILE": copy, "DR_DATABASE_URL": real_scratch_database}, pretend_database=False
    )

    assert done.code == 0, done.said
    assert strangers.nobody not in _users(real_scratch_database, strangers)
    with psycopg.connect(real_scratch_database) as look:
        assert look.execute("SELECT words FROM posts").fetchall() == [(wrote,)]


def test_a_user_the_server_already_has_is_left_as_it_is(tmp_path, strangers, real_scratch_database):
    with psycopg.connect(real_scratch_database, autocommit=True) as steward:
        for name in (strangers.app, strangers.owner):
            steward.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(name)))
    copy = _copy_of(tmp_path, TABLES + _what_each_may_do(strangers))

    done = _rehearse(
        tmp_path, {"DR_BACKUP_FILE": copy, "DR_DATABASE_URL": real_scratch_database}, pretend_database=False
    )

    assert done.code == 0, done.said
    assert _users(real_scratch_database, strangers) == {strangers.app: (True, False), strangers.owner: (True, False)}
    assert strangers.app not in done.said


@pytest.mark.parametrize(
    ("line", "asks_for"),
    [
        ("ALTER TABLE public.needs_need OWNER TO first;", ["first"]),
        ("GRANT SELECT ON TABLE public.needs_need TO second WITH GRANT OPTION;", ["second"]),
        ("REVOKE ALL ON TABLE public.needs_need FROM third;", ["third"]),
        ("ALTER DEFAULT PRIVILEGES FOR ROLE fourth IN SCHEMA public GRANT SELECT ON TABLES TO PUBLIC;", ["fourth"]),
        ("""ALTER TABLE public.needs_need OWNER TO "o'brien ""the"" fifth";""", ["""\"o''brien ""the"" fifth\""""]),
        ("GRANT USAGE ON SCHEMA public TO PUBLIC;", []),
        ("COMMENT ON TABLE public.needs_need IS 'given TO nobody';", []),
    ],
)
def test_each_way_a_copy_names_a_user(tmp_path, line, asks_for):
    copy = _copy_of(tmp_path, TABLES + line + "\n")

    done = _rehearse(tmp_path, {"DR_BACKUP_FILE": copy})

    assert re.findall(r"to_regrole\('(.*)'\)", done.told) == asks_for


# In docker mode psql runs inside the live server's own container: the rest of the line, run here.
AS_IF_IN_THE_CONTAINER = '#!/bin/sh\nwhile [ $# -gt 0 ] && [ "$1" != psql ]; do shift; done\n[ $# = 0 ] || exec "$@"\n'


def test_on_the_live_server_no_user_is_made_and_nothing_is_wiped(tmp_path, strangers, real_scratch_database):
    """Database users belong to the whole server, not to the scratch database beside the real one."""
    with psycopg.connect(real_scratch_database, autocommit=True) as steward:
        steward.execute("CREATE TABLE still_here (id integer)")
    env = {
        "DR_DOCKER": "1",
        "DR_DATABASE_URL": real_scratch_database,
        "DR_BACKUP_FILE": _copy_of(tmp_path, TABLES + _what_each_may_do(strangers)),
    }
    inside = [("docker", AS_IF_IN_THE_CONTAINER)]

    stopped = _rehearse(tmp_path, env, pretend_database=False, also=inside)

    assert stopped.code != 0
    assert strangers.owner in stopped.said and "live server" in stopped.said
    assert _users(real_scratch_database, strangers) == {}
    with psycopg.connect(real_scratch_database, autocommit=True) as steward:
        assert steward.execute("SELECT to_regclass('still_here') IS NOT NULL").fetchone() == (True,)
        # With the users there, as they are on the live server, the same copy goes in as it always did.
        for name in (strangers.app, strangers.owner):
            steward.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(name)))

    (tmp_path / "again").mkdir()
    done = _rehearse(tmp_path / "again", env, pretend_database=False, also=inside)
    assert done.code == 0, done.said


@pytest.mark.parametrize(
    ("asked", "says"),
    [("*to_regrole*) exit 2", "could not ask"), ("*to_regrole*) echo 0 ;; *CREATE*ROLE*) exit 1", "could not make")],
    ids=["it-cannot-ask", "it-may-not-make-one"],
)
def test_a_user_it_cannot_make_stops_it_before_anything_is_wiped(tmp_path, asked, says):
    told = tmp_path / "told.log"
    psql = f'#!/bin/sh\necho "$*" >> {told}\ncase "$*" in {asked} ;; esac\n'
    copy = _copy_of(tmp_path, TABLES + "GRANT SELECT ON TABLE public.needs_need TO umi_app;\n")

    done = _rehearse(tmp_path, {"DR_BACKUP_FILE": copy}, also=[("psql", psql)])

    assert done.code != 0
    assert says in done.said
    assert "umi_app" in done.said
    assert "to_regrole" in done.told
    assert "DROP" not in done.told


def test_a_copy_that_ends_too_soon_is_found_before_anything_is_wiped(tmp_path):
    whole = gzip.compress((TABLES * 200).encode())
    short = tmp_path / "umi-20261228-030000.sql.gz"
    short.write_bytes(whole[: len(whole) // 2])

    done = _rehearse(tmp_path, {"DR_BACKUP_FILE": str(short)})

    assert done.code != 0
    assert "to its end" in done.said
    assert "DROP" not in done.told


# The guide for that day, docs/deploy/vps-runbook.md §9.3. Its lines are pasted by somebody who needs them once.
def _the_guides_blocks():
    guide = (REPO / "docs" / "deploy" / "vps-runbook.md").read_text(encoding="utf-8")
    part = guide.split("\n### §9.3", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^```bash\n(.*?)^```", part, re.S | re.M)


def test_the_guides_own_lines_put_a_copy_in_whole(tmp_path, strangers, real_scratch_database):
    """The blocks up to the copy itself, in the guide's order, with this Postgres as the new server's."""
    hands, server, copy = tmp_path / "hands", tmp_path / "server", tmp_path / "copy.sql.gz.age"
    hands.mkdir()
    server.mkdir()
    (server / ".env").write_text("DB_PASSWORD=x\n")
    copy.write_bytes(gzip.compress((TABLES + _what_each_may_do(strangers)).encode()))
    _tool(hands, "docker", '#!/bin/sh\ncase "$*" in *" psql "*) exec psql "$NEW" -v ON_ERROR_STOP=1 -q ;; esac\n')
    _tool(hands, "ssh", '#!/bin/sh\nshift\nexec sh -c "$*"\n')
    _tool(hands, "age", '#!/bin/sh\nfor last; do :; done\nexec cat "$last"\n')
    with psycopg.connect(real_scratch_database, autocommit=True) as steward:
        # The copy's owner is `umi`, whom a new server does have. Here that's a name of its own.
        steward.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(strangers.owner)))

    blocks = _the_guides_blocks()
    pours = next(i for i, block in enumerate(blocks) if "| ssh root@" in block)
    for block in blocks[: pours + 1]:
        here = {"/opt/umi-exchange": server, "umi_app": strangers.app, "~/umi-<timestamp>.sql.gz.age": copy}
        lines = block.replace("<server>", "server")
        for there, instead in here.items():
            lines = lines.replace(there, str(instead))
        done = subprocess.run(  # noqa: S603
            ["bash", "-o", "pipefail", "-c", lines],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=server,
            env={"PATH": f"{hands}:{os.environ['PATH']}", "HOME": str(tmp_path), "NEW": real_scratch_database},
        )
        assert done.returncode == 0, f"{block}\n{done.stdout}{done.stderr}"

    kept = dict(line.split("=", 1) for line in (server / ".env").read_text().splitlines())
    assert kept["APP_DB_USER"] == strangers.app
    assert len(kept["APP_DB_PASSWORD"]) > 30
    assert _users(real_scratch_database, strangers)[strangers.app] == (True, False)
    with psycopg.connect(real_scratch_database, user=strangers.app, password=kept["APP_DB_PASSWORD"]) as site:
        assert site.execute("SELECT count(*) FROM needs_need").fetchone() is not None
        assert site.execute("SELECT has_table_privilege('audit_auditlog', 'INSERT')").fetchone() == (False,)


def test_the_guide_starts_the_site_with_the_script_that_brings_the_keys():
    """Nothing else can: they aren't in the copy or on a new server, and production won't start without them."""
    lines = "\n".join(_the_guides_blocks())
    order = ["up -d db", "CREATE ROLE umi_app", "| ssh root@", "with-keys.sh deploy", "collectstatic", "up -d caddy"]
    at = [lines.find(step) for step in order]
    assert -1 not in at, dict(zip(order, at, strict=True))
    assert at == sorted(at)
    assert "run --rm app" not in lines
    assert not re.search(r"up -d$", lines, re.M), "the whole stack, before the keys are there"


# ── With the real age ────────────────────────────────────────────────────────

AGE = shutil.which("age")
needs_age = pytest.mark.skipif(AGE is None, reason="age is not installed here (GitHub's machines don't carry it)")


REAL_AGE = f'#!/bin/sh\nexec {AGE} "$@"\n'


def _key_pair(path):
    made = subprocess.run(["age-keygen", "-o", str(path)], capture_output=True, text=True, timeout=20)
    return made.stderr.strip().split()[-1] + "\n"  # "Public key: age1..."


@needs_age
def test_really_locked_and_really_opened_byte_for_byte(tmp_path):
    """Everything a dump can hold: other alphabets, a carriage return, a control character, one very long line."""
    row = "2\tJosé 主啊\r\t\x01\\\\N ".encode() + b"\xff\xfe" + b"x" * 400_000 + b"\n"
    dump = DUMP.replace(b"\\.\n", row + b"\\.\n")
    first, second, other = tmp_path / "first.txt", tmp_path / "second.txt", tmp_path / "other.txt"
    public = _key_pair(first) + _key_pair(second)
    _key_pair(other)

    night = _night(tmp_path, dump=dump, age=REAL_AGE, public_half=public)

    assert night.code == 0, night.said
    copy = night.copies[0]
    assert copy.read_bytes().startswith(LOCKED + b"\n-> X25519 ")
    assert subprocess.run(["gunzip", "-t"], stdin=copy.open("rb"), capture_output=True, timeout=20).returncode != 0

    def opened(identity):
        return subprocess.run(  # noqa: S603
            ["bash", "-o", "pipefail", "-c", f"{AGE} -d -i {identity} {copy} | gunzip -c"],
            capture_output=True,
            timeout=30,
        )

    assert opened(first).stdout == dump
    assert opened(second).stdout == dump, "a second line in the file is a second key that opens it"
    assert opened(other).returncode != 0
    assert opened(other).stdout == b""


@needs_age
def test_the_lines_restore_prints_are_lines_that_work(tmp_path):
    """They are read on a bad night by somebody who has never needed them before."""
    identity = tmp_path / ".config" / "umi" / "age-identity.txt"
    identity.parent.mkdir(parents=True)
    night = _night(tmp_path, age=REAL_AGE, public_half=_key_pair(identity))
    poured = tmp_path / "poured.sql"
    hands = tmp_path / "hands"
    hands.mkdir()
    _tool(hands, "scp", '#!/bin/sh\ncp "${1#*:}" "$2"\n')
    _tool(hands, "ssh", '#!/bin/sh\nshift\nexec sh -c "$*"\n')
    _tool(hands, "docker", f"#!/bin/sh\necho \"$*\" | grep -q 'psql -U umi -d umi_exchange' && cat > {poured}\n")
    laptop = tmp_path / "laptop"
    laptop.mkdir()

    said = _restore(tmp_path, str(night.copies[0])).stdout
    lines = [line.strip() for line in said.splitlines() if line.startswith("  ")]
    assert len(lines) == 2, said
    for line in lines:
        subprocess.run(  # noqa: S603
            ["bash", "-o", "pipefail", "-c", line.replace("<this server>", "server")],
            check=True,
            timeout=30,
            cwd=laptop,
            env={"PATH": f"{hands}:{Path(AGE).parent}:/usr/bin:/bin", "HOME": str(tmp_path)},
        )

    assert poured.read_bytes() == DUMP
    assert [p.name for p in laptop.iterdir()] == [night.copies[0].name], "something open was left on the laptop"

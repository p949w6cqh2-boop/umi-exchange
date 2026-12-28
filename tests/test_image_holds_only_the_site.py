"""A finished copy of the site (the Docker image) holds what the site runs on, and nothing else.

`.dockerignore` lets things in by name. A list of what stays out lets in whatever nobody thought of. Docker reads that
list and this file only imitates it, so CI opens the real copy too (.github/workflows/ci.yml).
"""

import re
from fnmatch import fnmatch
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def goes_in(path, rules=None):
    """Docker's rule: the last line that fits a file, or a folder above it, decides."""
    if rules is None:
        rules = (REPO / ".dockerignore").read_text().splitlines()
    parts = path.split("/")
    above = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    inside = True
    for rule in (line.strip() for line in rules):
        if rule and not rule.startswith("#"):
            what = rule.lstrip("!").rstrip("/")
            names = parts if what.startswith("**/") else above
            if any(fnmatch(name, what.removeprefix("**/")) for name in names):
                inside = rule.startswith("!")
    return inside


def test_the_imitation_knows_dockers_rule():
    rules = ["*", "!apps", "**/tests", "!docs/one.md"]
    assert goes_in("apps/needs/models.py", rules) and goes_in("docs/one.md", rules)
    assert not any(goes_in(path, rules) for path in ("apps/needs/tests/a.py", "docs/two.md", "new-folder/a.txt"))


@pytest.mark.parametrize(
    "path",
    [
        "manage.py",
        "requirements.txt",
        "LICENSE",
        "config/wsgi.py",
        "apps/needs/models.py",
        "templates/base.html",
        "static/css/output.css",
        "root_files/favicon.ico",
        "docs/protocol/spec.md",
    ],
)
def test_what_the_site_runs_on_goes_in(path):
    assert (REPO / path).exists(), "the path moved"
    assert goes_in(path)


@pytest.mark.parametrize(
    "path",
    [
        "tests/conftest.py",
        "apps/casework/tests/conftest.py",
        "docs/governance.md",
        "scripts/backup.sh",
        "STATE.md",
        ".git/config",
        ".github/workflows/ci.yml",
        ".env",
        "docker/.env",
        "apps/.env.production",
        "secrets/anything.txt",
        "dump.sql.gz",
        "a-folder-made-next-year/anything.txt",
    ],
)
def test_everything_else_stays_out(path):
    assert not goes_in(path)


def test_every_file_the_site_opens_by_name_goes_in():
    opened = set()
    for path in [*(REPO / "apps").rglob("*.py"), *(REPO / "config").rglob("*.py")]:
        if "tests" not in path.parts:
            for chain in re.findall(r"BASE_DIR\)?((?:\s*/\s*\"[^\"]+\")+)", path.read_text(encoding="utf-8")):
                opened.add("/".join(re.findall(r'"([^"]+)"', chain)))
    assert {"templates", "static", "docs/protocol/spec.md"} <= opened, "the search went blind"
    made_while_running = {".env", "staticfiles", "logs"}
    assert [name for name in sorted(opened - made_while_running) if not goes_in(name)] == []

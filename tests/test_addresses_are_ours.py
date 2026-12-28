"""Somebody follows our guides line by line, on a new server, with every right there is.

So an address in them is ours, or a maker's we chose, or a name that nobody can own: example.org, or anything that ends
in .example (RFC 2606). Whoever owns a name decides what comes from it.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
OURS = "p949w6cqh2-boop"
MAKERS = {"filosottile"}  # age, the locking program
READS_AS_ROOT = [REPO / "docs", REPO / "docker", REPO / "scripts", REPO / "config", REPO / ".github" / "workflows"]
SINGLE = ["README.md", "DEPLOY.md", "Dockerfile", "docker-compose.yml", ".env.example"]
HISTORY = {"docs/community-identity-pipeline.md"}  # says which made-up addresses were taken out, and why

OWNER = re.compile(r"(?:github\.com[:/]|ghcr\.io/|raw\.githubusercontent\.com/)([A-Za-z0-9_.<>-]+)", re.I)
MADE_UP = re.compile(
    r"\b(?:[a-z0-9-]+\.)*(?:your-?[a-z0-9]+|my-?(?:parish|domain|site)|domain|umifoundation|umi-protocol|umi-exchange)"
    r"\.(?:org|com|net|io|dev|app)\b",
    re.I,
)


def strangers(text):
    """Accounts and web addresses in a text that somebody else has, or could take."""
    owners = [name for name in OWNER.findall(text) if name.lower() not in {OURS, "<owner>", *MAKERS}]
    return owners + MADE_UP.findall(text)


def lines_to_follow():
    files = [path for folder in READS_AS_ROOT for path in sorted(folder.rglob("*"))] + [REPO / name for name in SINGLE]
    for path in files:
        name = path.relative_to(REPO).as_posix()
        if (
            path.is_file()
            and path.suffix not in {".png", ".jpg", ".webp", ".pdf", ".pyc", ".gz"}
            and name not in HISTORY
        ):
            for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                yield f"{name}:{number}", line


def test_every_address_in_a_guide_is_ours_or_nobodys():
    lines = list(lines_to_follow())
    assert len(lines) > 5_000 and any(where.startswith("README.md") for where, _ in lines), "the search looked nowhere"
    assert [(where, found) for where, line in lines if (found := strangers(line))] == []


def test_the_guides_do_name_our_own_address():
    clones = [line for _, line in lines_to_follow() if "git clone https://" in line]
    assert len(clones) >= 4
    assert all(f"https://github.com/{OURS}/umi-exchange.git" in line for line in clones)


@pytest.mark.parametrize(
    "line",
    [
        "git clone https://github.com/some-org/umi-exchange.git",
        "git clone git@github.com:somebody/umi-exchange.git",
        "image: ghcr.io/some-org/umi-exchange:latest",
        "EMAIL_HOST=smtp.yourdomain.org",
        "curl https://app.yourparish.org/health/",
        "noreply@umifoundation.org",
    ],
)
def test_the_check_sees_a_strangers_address(line):
    assert strangers(line)


@pytest.mark.parametrize(
    "line", ["https://app.yourparish.example/", "noreply@example.org", f"github.com/{OURS}/umi-exchange"]
)
def test_an_address_nobody_can_own_is_fine(line):
    assert not strangers(line)

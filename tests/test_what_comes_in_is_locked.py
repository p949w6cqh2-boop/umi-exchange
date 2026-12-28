"""What the site is built from is locked: every package in one version with its fingerprints, and so are GitHub's
helpers and the image the site stands on. A build used to take whatever was newest that minute, so what went live was
never quite what the tests had run on. Now the two are the same, and only a change somebody can read moves them on
(scripts/renew-lock.sh, and once a month .github/dependabot.yml)."""

import json
import re
from importlib.metadata import PackageNotFoundError, requires
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

LISTS = ["requirements", "requirements-dev", "requirements-scan", "requirements-windows"]
WORKFLOWS = sorted(Path(".github/workflows").glob("*.yml"))
DOCKERFILES = [Path("Dockerfile"), Path("docker/Dockerfile")]
FINGERPRINT = re.compile(r"--hash=sha256:[0-9a-f]{64}(?![0-9a-f])")
A_SHA512 = "sha512-" + "a" * 86 + "=="
COMPUTERS = {
    "linux": {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix"},
    "mac": {"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix"},
    "windows": {"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt"},
}


def unlocked(text):
    """What a list holds that is not one version with a fingerprint."""
    entries = re.split(r"\n(?=\S)", text.strip())
    exact = re.compile(r"[A-Za-z0-9._-]+(\[[a-z0-9,_-]+\])?==[^\s\\;*]+(\s*;[^\\]+)?\s*\\\n")
    return [e.split("\n")[0] for e in entries if not (e.startswith("#") or exact.match(e) and FINGERPRINT.search(e))]


def versions(name):
    lines = re.findall(r"^([A-Za-z0-9._-]+)(?:\[[^\]]+\])?==([^\s\\;]+)", Path(f"{name}.txt").read_text(), re.M)
    return {canonicalize_name(package): version for package, version in lines}


def asked_for(name):
    lines = [line.split(" #")[0].strip() for line in Path(f"{name}.in").read_text().splitlines()]
    return [Requirement(line) for line in lines if line and not line.startswith(("#", "-"))]


def loose_installs(text):
    """Every `pip install` that would take something without looking at its fingerprint."""
    commands = [re.split(r"&&|\|\||;|\n", rest)[0] for rest in re.split(r"\bpip3? install\b", text)[1:]]
    good = re.compile(r"(?=.*--require-hashes)(\s+(-r \S*requirements\S*\.txt|--?[a-z][\w-]*(=\S+)?))+\s*")
    return [command.strip() for command in commands if not good.fullmatch(command)]


def loose_helpers(text):
    return [
        name for name in re.findall(r"uses:\s*(.+)", text) if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d\S*", name)
    ]


def loose_images(text):
    names = re.findall(r"^FROM\s+(\S+)", text, re.M)
    return [name for name in names if not re.fullmatch(r"\S+@sha256:[0-9a-f]{64}", name)]


def unlocked_parts(parts):
    """What the list for the style sheet's tools holds without a fingerprint, or from somewhere else than npm."""
    good = re.compile(r"https://registry\.npmjs\.org/\S+ sha512-[A-Za-z0-9+/]{86}==")
    said = {name: f"{part.get('resolved')} {part.get('integrity')}" for name, part in parts.items() if name}
    return [name for name, where in said.items() if not good.fullmatch(where)]


def loose_tools(text):
    """Every way to make the style sheet that can fetch a tool. `npm run css` only takes the one on the list."""
    return re.findall(r"\b(?:npx|npm exec|npm install|npm i)\b[^`\n]*?tailwindcss\S*", text)


@pytest.mark.parametrize("name", LISTS)
def test_every_package_is_one_version_with_its_fingerprint(name):
    assert versions(name), "read"
    assert unlocked(Path(f"{name}.txt").read_text()) == []


@pytest.mark.parametrize("name", LISTS)
def test_the_lock_holds_what_was_asked_for(name):
    held = versions(name)
    asked = asked_for(name)
    assert asked, "read"
    for one in asked:
        version = held.get(canonicalize_name(one.name))
        assert version and one.specifier.contains(version), (
            f"{one} is not in {name}.txt: bash scripts/renew-lock.sh --keep"
        )


@pytest.mark.parametrize("computer", COMPUTERS)
@pytest.mark.parametrize("lists", [LISTS[:1], LISTS[:2]], ids=["site", "site and tests"])
def test_the_list_is_whole_on_whatever_computer_somebody_tries_it(lists, computer):
    """pip turns the whole list down when a package in it asks for one that isn't, and some ask only on Windows."""
    more = ["requirements-windows"] if computer == "windows" else []
    held = {package for name in [*lists, *more] for package in versions(name)}
    here = COMPUTERS[computer] | {"extra": ""}
    read, missing = 0, []
    for package in sorted(held):
        try:
            needs = [Requirement(need) for need in requires(package) or []]
        except PackageNotFoundError:  # one that only another kind of computer installs
            continue
        read += 1
        wanted = [need for need in needs if need.marker is None or need.marker.evaluate(here)]
        missing += [f"{package} needs {need}" for need in wanted if canonicalize_name(need.name) not in held]
    assert read > len(held) / 2, "read"
    assert missing == []


def test_the_tests_run_on_what_the_site_runs_on():
    site, tests = versions("requirements"), versions("requirements-dev")
    assert {p: (site[p], tests[p]) for p in site.keys() & tests.keys() if site[p] != tests[p]} == {}


def test_the_tools_stay_out_of_the_site():
    site = versions("requirements")
    assert [one.name for one in asked_for("requirements-dev") if canonicalize_name(one.name) in site] == []
    for dockerfile in DOCKERFILES:
        assert re.findall(r"pip install .*-r (\S+)", dockerfile.read_text()) == ["requirements.txt"], dockerfile


def test_nothing_is_installed_without_looking():
    assert WORKFLOWS, "read"
    for path in [*WORKFLOWS, *DOCKERFILES]:
        assert loose_installs(path.read_text()) == [], path


def test_githubs_helpers_are_the_ones_somebody_read():
    for path in WORKFLOWS:
        assert "uses:" in path.read_text() and loose_helpers(path.read_text()) == [], path


def test_the_site_stands_on_one_image_and_it_is_named_exactly():
    images = set()
    for path in DOCKERFILES:
        assert loose_images(path.read_text()) == [], path
        images |= set(re.findall(r"^FROM\s+(\S+)", path.read_text(), re.M))
    assert len(images) == 1, images


def test_the_style_sheet_is_made_with_the_tools_on_the_list():
    parts = json.loads(Path("package-lock.json").read_text())["packages"]
    assert len(parts) > 50, "read"
    assert unlocked_parts(parts) == []
    made_with = re.search(r"tailwindcss v(\S+)", Path("static/css/output.css").read_text())[1]
    assert made_with == parts["node_modules/tailwindcss"]["version"], "npm ci --ignore-scripts && npm run css"
    how = json.loads(Path("package.json").read_text())["scripts"]["css"]
    assert how == "tailwindcss -i static/css/input.css -o static/css/output.css --minify"


def test_our_papers_take_the_tool_from_the_list():
    papers = [*Path(".").glob("*.md"), *Path("docs").rglob("*.md")]
    papers = {p: p.read_text() for p in papers if "superpowers" not in p.parts}  # old plans stay as they were written
    assert sum("npm run css" in text for text in papers.values()) >= 3, "read"
    assert {str(p): loose_tools(text) for p, text in papers.items() if loose_tools(text)} == {}


def test_somebody_is_asked_to_move_it_on_every_month():
    asks = Path(".github/dependabot.yml").read_text()
    for kind in ("pip", "npm", "github-actions", "docker"):
        part = asks.split(f"package-ecosystem: {kind}\n")
        assert len(part) == 2 and "interval: monthly" in part[1].split("package-ecosystem:")[0], kind


def test_what_it_suggests_is_a_small_step():
    """Everything in one pull request, with a new generation of Django in it, is a suggestion nobody can say yes to. And
    "django<6.0" in requirements.in doesn't hold it back: it moves that line too."""
    asks = Path(".github/dependabot.yml").read_text()
    for kind, stays in (("pip", "django"), ("npm", "tailwindcss")):
        part = asks.split(f"package-ecosystem: {kind}\n")[1].split("package-ecosystem:")[0]
        assert 'update-types: ["minor", "patch"]' in part, kind
        assert f'dependency-name: {stays}\n        update-types: ["version-update:semver-major"]' in part, kind
    alone = re.search(r"exclude-patterns: \[(.+)\]", asks)[1]
    assert {"markdown", "nh3"} <= set(re.findall(r"[\w-]+", alone)), "what turns a page's text into a page moves alone"


def test_it_leaves_out_what_does_not_start_here():
    """The tools that take pictures of our pages want a newer Node than the computer has that runs them."""
    npm = Path(".github/dependabot.yml").read_text().split("package-ecosystem: npm\n")[1].split("package-ecosystem:")[0]
    ignored = npm.split("ignore:")[1]
    assert {"playwright", '"@axe-core/playwright"'} <= set(re.findall(r"dependency-name: (\S+)", ignored))


def test_a_list_it_wrote_is_read_like_our_own(tmp_path):
    """Our script writes psycopg==3.3.10 and GitHub's robot psycopg[binary]==3.3.10. pip takes both. While only ours was
    read, every suggestion it made for the site's packages was red, whatever was in it."""
    fingerprint = " \\\n    --hash=sha256:" + "a" * 64
    text = f"psycopg[binary]==3.3.10{fingerprint}\n    # via -r x\nsentry-sdk[django]==3.1.0{fingerprint}\n"
    (tmp_path / "its.txt").write_text(text)
    assert unlocked(text) == []
    assert versions(tmp_path / "its") == {"psycopg": "3.3.10", "sentry-sdk": "3.1.0"}


@pytest.mark.parametrize(
    "look, text",
    [
        (unlocked, "django>=5.0"),
        (unlocked, "django==5.2.20"),
        (unlocked, "django==5.* \\\n    --hash=sha256:" + "a" * 64),
        (unlocked, "psycopg[binary]>=3.1 \\\n    --hash=sha256:" + "a" * 64),
        (unlocked, "psycopg[binary]==3.3.10"),
        (unlocked, "django==5.2.20 \\\n    --hash=sha256:abc"),
        (unlocked, "git+https://example.org/django"),
        (loose_installs, "      - run: pip install -r requirements.txt"),
        (loose_installs, "      - run: pip install --require-hashes -r requirements.txt django"),
        (loose_installs, "      - run: pip install semgrep && semgrep ci"),
        (loose_installs, "RUN pip3 install --no-cache-dir gunicorn"),
        (loose_helpers, "- uses: actions/checkout@v4"),
        (loose_helpers, "- uses: actions/checkout@" + "a" * 39),
        (loose_images, "FROM python:3.12-slim AS builder"),
        (unlocked_parts, {"": {}, "node_modules/x": {"resolved": "https://registry.npmjs.org/x/-/x-1.0.0.tgz"}}),
        (unlocked_parts, {"node_modules/x": {"resolved": "https://example.org/x.tgz", "integrity": A_SHA512}}),
        (loose_tools, "`npx tailwindcss@3.4.14 -i in.css`"),
        (loose_tools, "npx --yes tailwindcss -i in.css"),
    ],
)
def test_these_would_notice(look, text):
    assert len(look(text)) == 1


def test_and_these_pass():
    a = "a" * 64
    assert (
        unlocked(f"# made by\ndjango==5.2.20 \\\n    --hash=sha256:{a} \\\n    --hash=sha256:{a}\n    # via -r x\n")
        == []
    )
    assert (
        loose_installs("RUN pip install --no-cache-dir --require-hashes --prefix=/install -r requirements.txt\n") == []
    )
    assert (
        loose_installs("pip install --require-hashes -r requirements.txt -r requirements-dev.txt && ruff check .") == []
    )
    assert loose_helpers("- uses: actions/checkout@" + "a" * 40 + " # v4.4.0\n") == []
    npm = "https://registry.npmjs.org/x/-/x-1.0.0.tgz"
    assert unlocked_parts({"": {"name": "us"}, "node_modules/x": {"resolved": npm, "integrity": A_SHA512}}) == []
    assert loose_tools("npm ci --ignore-scripts && npm run css, that is tailwindcss") == []
    assert loose_images(f"FROM python:3.12-slim@sha256:{a} AS builder\n") == []

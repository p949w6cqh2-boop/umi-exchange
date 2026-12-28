"""GitHub's machines test our code. They send no copy of it anywhere.

This lists what a job may use, not what it may not. A step that nobody has looked at turns it red, and a list of
forbidden ones never would.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.y*ml"))

# Adding one here is a decision: what does it send, and who can read it there?
MAY_USE = {
    "actions/checkout",
    "actions/setup-python",
    "docker/setup-buildx-action",
    "docker/build-push-action",  # only to see that it builds: push: false
    "actions/upload-artifact",  # only the list of lines the tests reached: coverage.xml
}
SENDS = re.compile(
    r"\b(?:docker (?:login|push)|git push|gh (?:api|release|workflow)|npm publish)\b"
    r"|\b(?:ssh|scp|sftp|rsync|aws|curl|wget|twine)\b|ghcr\.io"
)
ONLY_READS = "permissions:\n  contents: read\n"


def what_could_leave(text):
    """Every way out of one workflow, in words. An empty list is the good answer."""
    code = "\n".join(re.sub(r"(^|\s)#.*", "", line).rstrip() for line in text.splitlines()) + "\n"
    found = [f"uses {name}" for name in re.findall(r"\buses:\s*[\"']?([^\s@\"']+)", code) if name not in MAY_USE]
    found += [f"runs {hit.group(0)}" for hit in SENDS.finditer(code)]
    found += [f"asks for {line.strip()}" for line in code.splitlines() if re.search(r":\s*[\"']?write(-all)?\b", line)]
    if "secrets." in code:
        found.append("reads a secret")
    if not re.search(rf"(?m)^{ONLY_READS}(?!  \S)", code):
        found.append("doesn't say that its pass may only read")
    if code.count("docker/build-push-action") != len(re.findall(r"(?m)^\s+push: false$", code)):
        found.append("builds without push: false")
    for step in code.split("actions/upload-artifact")[1:]:
        kept = re.search(r"path:\s*(.*)", step)
        if not kept or kept[1] != "coverage.xml":
            found.append("keeps more than coverage.xml")
    return found


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_a_job_on_github_sends_no_copy_of_the_site_anywhere(workflow):
    assert what_could_leave(workflow.read_text()) == []


def test_there_is_a_workflow_to_look_at():
    assert "ci.yml" in {path.name for path in WORKFLOWS}


GOOD = f"{ONLY_READS}\njobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n"


@pytest.mark.parametrize(
    "added, seen",
    [
        ("      - uses: docker/login-action@v3\n", "uses docker/login-action"),
        ("      - uses: somebody/new-thing@v1\n", "uses somebody/new-thing"),
        ("      - run: docker push somewhere\n", "runs docker push"),
        ("      - run: curl -T all.tar https://example.org\n", "runs curl"),
        (
            "      - uses: docker/build-push-action@v6\n        with:\n          push: true\n",
            "builds without push: false",
        ),
        ("      - uses: docker/build-push-action@v6\n", "builds without push: false"),
        (
            "      - uses: actions/upload-artifact@v4\n        with:\n          path: .\n",
            "keeps more than coverage.xml",
        ),
        ("    permissions:\n      packages: write\n", "asks for packages: write"),
        ("    permissions: write-all\n", "asks for permissions: write-all"),
        ("    env:\n      KEY: ${{ secrets.KEY }}\n", "reads a secret"),
    ],
)
def test_the_check_sees_every_way_out(added, seen):
    assert what_could_leave(GOOD) == []
    assert seen in what_could_leave(GOOD + added)


def test_the_check_sees_a_pass_that_could_write():
    assert what_could_leave(GOOD.replace(ONLY_READS, "")) == ["doesn't say that its pass may only read"]
    assert what_could_leave(GOOD.replace(ONLY_READS, ONLY_READS + "  packages: write\n")) != []

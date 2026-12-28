"""App-wide AA guards (the founder's follow-up order, 2026-07-17).

The muted ink family sits at 70%: axe measured 60% compositing to 4.2:1 on
the stone surface — under WCAG AA's 4.5:1 for small text — and 45/55 lower
still. The re-tint closed the last six pre-existing contrast spots; this
guard keeps the sub-AA tiers from creeping back into any template."""

import re
from pathlib import Path

import pytest

SUB_AA_MUTED_INK = re.compile(r"text-parish-ink/(45|50|55|60)\b")


def test_no_sub_aa_muted_ink_in_templates():
    offenders = []
    for path in Path("templates").rglob("*.html"):
        for match in SUB_AA_MUTED_INK.finditer(path.read_text()):
            offenders.append(f"{path}: {match.group(0)}")
    assert offenders == [], "sub-AA muted ink returned:\n" + "\n".join(offenders)


def test_a_link_in_the_middle_of_a_sentence_is_underlined():
    """Color alone doesn't tell somebody who can't see it (WCAG 1.4.1)."""
    for page, address in [
        ("communities/join.html", "community-directory"),
        ("communities/settings.html", "community-directory"),
        ("communities/settings.html", "intake-register"),
        ("communities/vouch.html", "intake-register"),
    ]:
        source = (Path("templates") / page).read_text()
        links = re.findall(rf"<a href=\"{{% url '{address}'[^%]*%}}\" class=\"([^\"]*)\"", source)
        assert links and all("underline" in link.split() for link in links), (page, address)


@pytest.mark.parametrize("page", ["pages/why_umi.html", "pages/privacy.html", "dashboard/index.html"])
def test_a_table_wider_than_the_screen_can_be_moved_with_the_keys(page):
    source = (Path("templates") / page).read_text()
    boxes = re.findall(r"<div[^>]*overflow-x-auto[^>]*>", source)
    assert boxes
    for box in boxes:
        assert 'tabindex="0"' in box and 'role="region"' in box and re.search(r'aria-label="[^"]+"', box), box

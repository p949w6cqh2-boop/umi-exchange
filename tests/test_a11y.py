"""App-wide AA guards (the founder's follow-up order, 2026-07-17).

The muted ink family sits at 70%. WCAG AA asks 4.5:1 of small text: 65% ink still gives 4.9:1 on the darkest
of the site's papers, 60% only 4.2:1. This guard keeps anything paler from creeping back into any template."""

import re
from pathlib import Path

import pytest

MUTED_INK = re.compile(r"(?<![\w:-])text-parish-ink/(\d+)\b")


def _pale(source):
    """Every tag whose own words or picture are paler than 65%, unless it says it is only decoration."""
    tags = re.findall(r"<[a-z][^<>]*>", source)
    return [t for t in tags if any(int(n) < 65 for n in MUTED_INK.findall(t)) and 'aria-hidden="true"' not in t]


def test_no_sub_aa_muted_ink_in_templates():
    offenders = [f"{path}: {tag}" for path in Path("templates").rglob("*.html") for tag in _pale(path.read_text())]
    assert offenders == [], "sub-AA muted ink returned:\n" + "\n".join(offenders)


def test_what_counts_as_too_pale():
    assert _pale('<p class="text-sm text-parish-ink/40">Accepted</p><button class="text-parish-ink/60">Leave</button>')
    assert not _pale('<p class="text-parish-ink/65 hover:text-parish-ink/40 decoration-parish-ink/30">Done</p>')
    assert not _pale('<span class="text-parish-ink/30" aria-hidden="true">&middot;</span>')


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


@pytest.mark.parametrize("page", ["pages/why_umi.html", "pages/privacy.html", "dashboard/_asks_table.html"])
def test_a_table_wider_than_the_screen_can_be_moved_with_the_keys(page):
    source = (Path("templates") / page).read_text()
    boxes = re.findall(r"<div[^>]*overflow-x-auto[^>]*>", source)
    assert boxes
    for box in boxes:
        assert 'tabindex="0"' in box and 'role="region"' in box and re.search(r'aria-label="[^"]+"', box), box

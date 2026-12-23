"""
Public copy may not promise more privacy than the code delivers.

This exists because the failure has now happened twice, the same way both times.

1. `/about/` said the software "can actually forget them" while
   `docs/ethics-and-safety.md` already named that exact unscoped claim a
   self-deception: display names, account contact details and free-text need
   titles are stored in plain columns. Fixed in #133 — on that one page. The
   identical claim stayed live on the landing page, because nobody swept.

2. Five surfaces told a neighbor their contact details go to the other party
   ALONE. `Match.get_contact_info_for()` reveals them to any coordinator of the
   community, party or not, for oversight. `STATE.md` recorded this correctly
   the whole time; only the copy was wrong.

The pattern is the point: a doc that records the truth does not stop copy from
outrunning it, and a fix applied to one page does not reach its siblings. A test
does both. It fails on the sentence, wherever the sentence is.

These are static assertions over the templates on purpose. They need no database
and no client, so they cannot be skipped for being slow, and they read as prose a
reviewer can check against the code themselves.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TEMPLATES = REPO / "templates"


def _visible_text(html: str) -> str:
    """What a neighbor actually reads. Comments and template logic are not promises."""
    for pattern in (
        r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}",
        r"\{#.*?#\}",
        r"<!--.*?-->",
    ):
        html = re.sub(pattern, " ", html, flags=re.S)
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    html = re.sub(r"\{%.*?%\}", " ", html, flags=re.S)
    html = re.sub(r"\{\{.*?\}\}", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html, flags=re.S))


def _all_visible_copy():
    return {p: _visible_text(p.read_text(encoding="utf-8", errors="replace")) for p in TEMPLATES.rglob("*.html")}


def _offenders(*phrases):
    hits = []
    for path, text in _all_visible_copy().items():
        low = text.lower()
        for phrase in phrases:
            if phrase.lower() in low:
                hits.append(f"{path.relative_to(REPO)}: {phrase!r}")
    return hits


def test_no_page_claims_contact_goes_only_to_the_other_party():
    """A coordinator sees both parties' contact details. Saying otherwise is a
    privacy promise the code does not keep, and people act on those."""
    hits = _offenders(
        "two of you alone",
        "only between the two of you",
        "only with the neighbor you accepted",
        "revealed only to the person you agreed",
        # Coordinators see an ask's or offer's contact before any match (needs/views.py, 2026-12-23).
        "nothing about you is shared",
        "private until you accept",
        "shared only after both",
        "revealed only after you both",
        "shared after you say yes",
    )

    assert not hits, (
        "Public copy says contact is shared with the other party alone, but "
        "Match.get_contact_info_for() reveals it to any coordinator of the "
        "community for oversight. Name the coordinator, or change the code:\n  " + "\n  ".join(hits)
    )


def test_the_coordinator_is_named_wherever_contact_sharing_is_explained():
    """Not enough to delete the false claim. The surfaces that explain contact
    sharing have to say who actually sees it."""
    surfaces = [
        TEMPLATES / "pages" / "privacy.html",
        TEMPLATES / "pages" / "terms.html",
        TEMPLATES / "matches" / "detail.html",
    ]
    missing = [
        str(p.relative_to(REPO))
        for p in surfaces
        if "coordinator" not in _visible_text(p.read_text(encoding="utf-8")).lower()
    ]

    assert not missing, (
        f"These surfaces explain contact sharing without naming the coordinator who can see it: {missing}"
    )


def test_the_code_still_reveals_contact_to_coordinators():
    """The coupling that makes the tests above honest rather than superstitious.

    If someone later restricts contact revelation to participants only, this fails
    and tells them the copy may go back to the stronger promise. A copy assertion
    that never re-checks its premise is how the first false claim survived."""
    source = (REPO / "apps" / "matches" / "models.py").read_text(encoding="utf-8")

    assert "is_coordinator = requesting_member.is_coordinator" in source, (
        "Match.get_contact_info_for() no longer grants coordinators contact "
        "access. If that is deliberate, the public copy in privacy.html, "
        "terms.html, matches/detail.html, hub/_first_steps.html and "
        "pages/landing.html can go back to promising the two parties alone."
    )


def test_no_page_promises_that_a_coordinator_makes_every_introduction():
    """Any member can offer to help on an open ask, and only the asker and the helper say yes
    (matches/views.py). So "a coordinator makes the introduction" is true only where one person
    does it every time, and no code makes anyone do it. The front page, every link preview and
    the share picture promised it until 2026-12-23. A coordinator still can pair an ask with an
    offer, and is told when a helper has not been vouched for: say that instead."""
    hits = _offenders("makes the introduction", "a person matches it", "a coordinator you know pairs")
    # Neither of these is a page's visible text: the preview line sits in a template tag, and the
    # share picture's source sits in docs/.
    for path in (TEMPLATES / "base.html", REPO / "docs" / "assets" / "og-card.html"):
        if "makes the introduction" in path.read_text(encoding="utf-8"):
            hits.append(f"{path.relative_to(REPO)}: 'makes the introduction'")

    assert not hits, (
        "Public copy promises that a coordinator makes the introduction, but two neighbors can "
        "match without one. Say who can answer, or change the code:\n  " + "\n  ".join(hits)
    )


def test_no_page_claims_the_software_can_simply_forget_someone():
    """#133 scoped this on /about/ and it stayed live on the landing page.
    Crypto-shred covers case notes, the identity behind a request and on-behalf-of
    names. It does not cover display names, emails, or the title of an ask."""
    hits = _offenders(
        "software itself can forget",
        "can actually forget them",
        "encrypted so thoroughly",
    )

    assert not hits, (
        "Copy claims unscoped erasure. docs/ethics-and-safety.md names that exact "
        "claim a self-deception: display names, account contact details and "
        "free-text need titles are plain columns.\n  " + "\n  ".join(hits)
    )


def test_no_copy_says_email_is_something_you_opt_into():
    """Email is on by default: a member with a confirmed address is emailed until they turn
    it off, as the settings page says. "Only if they opted in" promises fewer emails than the
    code sends. On 2026-10-18 that claim sat in STATE.md, in the CHANGELOG members read and in
    a code comment at once, so the notes are checked here alongside the pages."""
    phrases = ("if they opted in", "if you opted in", "if you chose to get them")
    hits = _offenders(*phrases)
    for path in (REPO / "CHANGELOG.md", REPO / "STATE.md"):
        text = re.sub(r"\s+", " ", path.read_text(encoding="utf-8")).lower()
        hits += [f"{path.name}: {phrase!r}" for phrase in phrases if phrase in text]

    assert not hits, (
        "Copy says email is opt-in, but User.email_notifications defaults to on: everyone "
        "with a confirmed address is emailed until they turn it off.\n  " + "\n  ".join(hits)
    )


def test_email_notifications_are_still_on_by_default():
    """The premise of the test above. If the default ever flips to off, the copy may say opt-in."""
    source = (REPO / "apps" / "accounts" / "models.py").read_text(encoding="utf-8")

    assert "email_notifications = models.BooleanField(default=True)" in source, (
        "User.email_notifications no longer defaults to on. If that is deliberate, the copy may "
        "now say members get email only if they choose it."
    )

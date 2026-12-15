"""Option 380: a review-queue row's panels must not cover the row's own buttons.

Each panel (verify, reject, revoke) used to be positioned against its own button's wrapper, so
the open Verify panel dropped straight over the Reject button: a coordinator had to click away
before they could reach it (found by the CSP stage 2 browser pass, 2026-12-14). The panels now
hang from the whole button column, so they open below every button in it.
"""

from html.parser import HTMLParser
from pathlib import Path

ROW = Path(__file__).resolve().parent.parent / "templates" / "tags" / "_queue_row.html"
PANELS = {"verifyOpen", "rejectOpen", "revokeOpen"}


class _Positioning(HTMLParser):
    """For each panel, record the nearest open ancestor that is a positioning context."""

    VOID = {"input", "br", "img", "hr", "meta", "link", "path"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.anchors = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        node = {
            "tag": tag,
            "classes": (attrs.get("class") or "").split(),
            "x_data": attrs.get("x-data"),
        }
        if attrs.get("x-show") in PANELS:
            anchor = next((n for n in reversed(self.stack) if "relative" in n["classes"]), None)
            self.anchors[attrs["x-show"]] = (anchor, node["classes"])
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                break


def _anchors():
    parser = _Positioning()
    parser.feed(ROW.read_text(encoding="utf-8"))
    return parser.anchors


def test_the_scan_finds_all_three_panels():
    # Control: a parser that found nothing would pass the test below by default.
    assert set(_anchors()) == PANELS


def test_no_comment_in_the_row_spans_lines():
    # {# #} only comments to the end of its line (CLAUDE.md). The first draft of this fix wrapped
    # one over two lines and the second line rendered as text in the queue (seen 2026-12-14).
    for number, line in enumerate(ROW.read_text(encoding="utf-8").splitlines(), 1):
        if "{#" in line:
            assert "#}" in line.split("{#", 1)[1], f"line {number} opens {{# without closing it"


def test_every_panel_hangs_from_the_button_column_not_its_own_button():
    for panel, (anchor, classes) in _anchors().items():
        assert anchor is not None, f"{panel} has no positioning ancestor"
        assert anchor["x_data"] == "queueRow", f"{panel} is positioned against {anchor['classes']}"
        assert "top-full" in classes, f"{panel} does not open below the column: {classes}"

"""The board spells it "neighbor", the American way, everywhere (the founder's word, 2026-12-15).

His ask: every British spelling becomes "neighbor", front end, back end, everything. This walks
every text file the repo tracks and fails on the British spelling in any case, so it cannot creep back
through a template, a message, a test or a doc.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRITISH = re.compile("neighb" + "our", re.IGNORECASE)  # split so this file does not match itself
TEXT_SUFFIXES = {".py", ".html", ".txt", ".md", ".js", ".css", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini"}


def _tracked_text_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for name in out.splitlines():
        path = ROOT / name
        if path.suffix in TEXT_SUFFIXES and path.is_file():
            yield path


def test_the_walk_reads_templates_code_and_docs():
    """A control: a walk that found nothing would pass the check below for the wrong reason."""
    files = {p.relative_to(ROOT).as_posix() for p in _tracked_text_files()}
    assert len(files) > 300
    for expected in ("templates/base.html", "apps/matches/views.py", "CHANGELOG.md", "docs/ethics-and-safety.md"):
        assert expected in files


def test_no_british_spelling_of_neighbor_anywhere():
    hits = []
    for path in _tracked_text_files():
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if BRITISH.search(line):
                hits.append(f"{path.relative_to(ROOT).as_posix()}:{number}")
    assert not hits, f"{len(hits)} lines use the British spelling, e.g. {hits[:5]}"

"""A small stand-in for a phone's browser: enough page, storage and network to run visit_offline.js in node.

The page is the real one. Its HTML is parsed here and handed over as a tree, so a script that looks for a box the
template doesn't have fails the way it would on a phone.
"""

import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings

SCRIPT = Path(settings.BASE_DIR) / "static" / "casework" / "visit_offline.js"
NODE = shutil.which("node")
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = ["html", {}, []]
        self.open = [self.root]

    def handle_starttag(self, tag, attrs):
        node = [tag, {k: v or "" for k, v in attrs}, []]
        self.open[-1][2].append(node)
        if tag not in VOID:
            self.open.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.open) - 1, 0, -1):
            if self.open[i][0] == tag:
                del self.open[i:]
                return

    def handle_data(self, data):
        self.open[-1][2].append(data)


BROWSER = (Path(__file__).parent / "little_page.js").read_text()


def tree(html):
    """The page as the stand-in browser takes it."""
    built = _Tree()
    built.feed(html)
    return built.root


def run(html, steps, **given):
    """Run `steps` (JavaScript) on this page. They end with `say(...)`, and what they said comes back."""
    done = subprocess.run(
        [NODE, "-e", BROWSER + steps + "\n})().catch(e => { console.error(e); process.exit(1); });"],
        input=json.dumps([tree(html), SCRIPT.read_text(), given]),
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert done.returncode == 0, done.stderr[-2500:]
    return json.loads(done.stdout.splitlines()[-1])

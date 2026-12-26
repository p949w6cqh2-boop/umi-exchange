"""Key 681 (2026-12-26): the box that asks "are you sure?" can always be answered.

With large text on a phone the box was taller than the screen and nothing in it moved, so its buttons were out of
reach: nobody could accept a match. The one in the top bar lost its title at any size, because the bar's blur made
"fixed" mean fixed to the bar. All of them are the browser's own <dialog> now. It sits above the whole page, scrolls
when it has to, closes with Escape, and tells a screen reader that it opened.

A test can't measure a page. These hold what the pages were measured with, in a browser, on three phones' screens at
100 to 200 percent.
"""

import json
import re
import shutil
import subprocess
from html import unescape
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from apps.accounts.models import User
from apps.communities.models import Vouch
from tests.conftest import CategoryFactory, CommunityFactory, MatchFactory, MemberFactory, NeedFactory

ROOT = Path(settings.BASE_DIR)
TEMPLATES = ROOT / "templates"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@pytest.fixture
def world(db):
    """Ada asked and Ben said he can help. Cora coordinates and has vouched for him. Ada has a phone and an email she
    hasn't shared."""

    class World:
        def __init__(self):
            self.community = CommunityFactory()
            self.cora = MemberFactory(community=self.community, display_name="Cora", role="coordinator")
            self.ada = MemberFactory(community=self.community, display_name="Ada")
            self.ben = MemberFactory(community=self.community, display_name="Ben")
            User.objects.filter(pk=self.ada.user_id).update(
                phone="555-0101", email="ada@example.org", email_confirmed_at=timezone.now()
            )
            Vouch.objects.create(community=self.community, user=self.ben.user, vouched_by=self.cora.user)
            need = NeedFactory(
                community=self.community,
                category=CategoryFactory(community=self.community),
                requester=self.ada,
                contact_pref="in_app",
            )
            self.match = MatchFactory(need=need, offer=None, proposed_by=self.ben, status="proposed")

        def page(self, who, name, *args):
            client = Client()
            client.force_login(User.objects.get(pk=getattr(self, who).user_id))
            answer = client.get(reverse(name, args=args))
            assert answer.status_code == 200
            return answer.content.decode()

        def match_page(self, who):
            return self.page(who, "match-detail", self.community.slug, self.match.pk)

    return World()


def _boxes(html):
    """Every <dialog> on the page, as (its opening tag's attributes, what is in it)."""
    return re.findall(r"<dialog\b([^>]*)>(.*?)</dialog>", html, re.S)


def _words(html):
    return " ".join(unescape(strip_tags(html)).split())


def _title(attrs, inside):
    """The words the box is announced with: the one element its aria-labelledby points at."""
    name = re.search(r'aria-labelledby="([^"]+)"', attrs).group(1)
    (tag, words), *more = re.findall(rf'(<h3\b[^>]*\bid="{re.escape(name)}"[^>]*>)(.*?)</h3>', inside, re.S)
    assert not more and 'tabindex="-1"' in tag, "reading starts here, so it has to be able to take the focus"
    return _words(words)


def _check(html, titles):
    boxes = _boxes(html)
    assert [_title(*box) for box in boxes] == titles
    assert html.count('x-data="confirmDialog"') == len(titles), "one box each, and every box one of these"
    for attrs, inside in boxes:
        assert 'x-ref="box"' in attrs and '@click.self="hide"' in attrs
        assert "umi-confirm" in re.search(r'class="([^"]+)"', attrs).group(1).split()
        no, yes = re.findall(r"<button\b([^>]*)>", inside)
        assert 'type="button"' in no and '@click="hide"' in no and 'type="submit"' in yes
        assert '<div class="flex flex-wrap gap-3 mt-6 justify-end">' in inside, "side by side only when they fit"
    forms = [form for form in re.findall(r"<form\b.*?</form>", html, re.S) if "<dialog" in form]
    assert len(forms) == len(titles), "outside a form, the yes would send nothing"
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert sorted(ids) == sorted(set(ids)), "a name used twice would announce the wrong box"


def test_saying_yes_to_a_match(world):
    _check(world.match_page("ada"), ["Sign out?", "Accept this match?", "Block Ben?"])


def test_sharing_a_number_and_ending_a_match(world):
    world.match.transition_to("accepted")
    titles = ["Share your phone number with Ben?", "Share your email with Ben?", "Cancel this match?", "Block Ben?"]
    _check(world.match_page("ada"), ["Sign out?", *titles])


def test_a_coordinator_ending_one_for_them(world):
    _check(world.match_page("cora"), ["Sign out?", "End this match?"])


def test_signing_out_from_the_bar_and_from_settings(world):
    _check(world.page("ada", "account-settings"), ["Sign out?", "Sign out?"])


def test_no_page_builds_its_own_box_over_the_screen():
    """A box that is only pinned to the screen can't scroll, and inside the top bar it is pinned to the bar."""
    pages = {path: path.read_text(encoding="utf-8") for path in TEMPLATES.rglob("*.html")}
    assert len(pages) > 80 and sum("<dialog" in text for text in pages.values()) == 5, "control: it reads them all"
    assert [path.name for path, text in pages.items() if "fixed inset-0" in text] == []


def test_the_box_is_never_taller_than_the_screen_and_scrolls():
    css = (ROOT / "static/css/output.css").read_text()
    # On its own, because a browser that doesn't know :modal drops every selector written beside it.
    (plain,) = re.findall(r"(?<=\})\.umi-confirm\{([^}]*)\}", css)
    (modal,) = re.findall(r"(?<=\})\.umi-confirm:modal\{([^}]*)\}", css)
    assert "overflow:auto" in plain and "max-height:calc(100vh - 8rem)" in plain
    assert "max-height:calc(100% - 2rem)" in modal and "overflow" not in modal
    assert "margin:auto!important" in modal, "a card that spaces its children out pushed one box to the top"
    assert re.search(r"(?<=\})\.umi-confirm:not\(\[open\]\)\{display:none\}", css), "a browser without <dialog>"


def _run(script, *args):
    """Our own script, run for real in node (hence its eval) on a page made of stand-ins."""
    run = subprocess.run(["node", "-e", script, *args], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@needs_node
@pytest.mark.parametrize(
    "phone, did",
    [
        ("today", ["showModal", "reads from the title", "close", "back on the button"]),
        ("old", ["open on", "reads from the title", "open off", "back on the button"]),
    ],
)
def test_it_opens_at_its_title_and_goes_back_to_the_button(phone, did):
    """The browser would start at the first button, and with large text that is far below the words. A phone too old
    to know showModal gets a box too."""
    script = """
      const did = [], parts = {};
      let ready;
      const at = { title: { focus: () => did.push("reads from the title") } };
      const box = { getAttribute: (n) => (n === "aria-labelledby" ? "title" : null),
        setAttribute: (n) => did.push(n + " on"), removeAttribute: (n) => did.push(n + " off") };
      if (process.argv[2] === "today") Object.assign(box, { showModal: () => did.push("showModal"),
        close: () => did.push("close") });
      global.window = { Alpine: { data: (name, make) => (parts[name] = make) } };
      global.document = { addEventListener: (name, f) => (ready = f), getElementById: (id) => at[id] };
      eval(process.argv[1]);
      ready();
      const it = Object.assign(parts.confirmDialog(), { $refs: { box } });
      it.show({ currentTarget: { focus: () => did.push("back on the button") } });
      it.hide();
      console.log(JSON.stringify(did));
    """
    assert _run(script, (ROOT / "static/js/alpine-components.js").read_text(), phone) == did


@needs_node
@pytest.mark.parametrize("phone, put_away", [("today", "close"), ("old", "open off")])
def test_the_question_still_there_is_never_under_an_open_box(phone, put_away):
    """An open box lies over everything else on the page, and nothing under it can be pressed. Someone who walked
    away would be signed out without having been able to say "I'm still here"."""
    script = """
      const did = [];
      let tick, now = 0;
      const box = { removeAttribute: (n) => did.push(n + " off") };
      if (process.argv[2] === "today") box.close = () => did.push("close");
      const tag = { "data-idle-seconds": "900", "data-idle-ping": "/still-here/" };
      Date.now = () => now;
      global.window = { addEventListener() {}, location: {} };
      global.fetch = () => ({ then() { return this; }, catch() { return this; } });
      global.setInterval = (f) => { tick = f; };
      global.document = { currentScript: { getAttribute: (n) => tag[n] },
        querySelectorAll: (what) => (what === "dialog[open]" ? [box] : []),
        body: { appendChild: () => did.push("the question shows") },
        createElement: () => ({ style: {}, setAttribute() {}, appendChild() {}, remove() {}, addEventListener() {},
          focus: () => did.push("and can be answered") }) };
      eval(process.argv[1]);
      for (now of [845e3, 850e3]) tick();
      console.log(JSON.stringify(did));
    """
    did = _run(script, (ROOT / "static/js/idle-timeout.js").read_text(), phone)
    assert did == [put_away, "the question shows", "and can be answered"]

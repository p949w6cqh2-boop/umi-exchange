"""Key 695 (2026-12-26): a tap on "I'm still here" is an answer, and nothing else.

The warning went away as the finger came down. The browser then gave that same tap to whatever lay under the warning:
on a phone it could pick another kind of help on a half-written ask, or press "Mark fulfilled", which nobody can take
back. A press on the warning belongs to the warning now, until it is over. Whatever the person was in the middle of
gets the keyboard back.

The script runs for real here, in node, on a page made of stand-ins. What browsers do with a finger, a mouse and a
key was watched in Chromium and WebKit on the day.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from django.conf import settings

SCRIPT = Path(settings.BASE_DIR) / "static/js/idle-timeout.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

PAGE = """
  const heard = {}, told = [];
  let tick, now = 0;
  const thing = (name) => ({
    name, style: {}, in: null, hears: {},
    setAttribute() {}, appendChild(it) { it.in = this; if (it.name === "button") button = it; },
    remove() { this.in = null; if (document.activeElement.in === this) document.activeElement = document.body; },
    contains(it) { for (; it; it = it.in) if (it === this) return true; return false; },
    addEventListener(type, f) { (this.hears[type] ||= []).push(f); },
    focus() { document.activeElement = this; },
    click() { happens("click", this); },
  });
  let button = null, warning = null;
  const tag = { "data-idle-seconds": "900", "data-idle-ping": "/still-here/" };
  Date.now = () => now;
  global.window = { addEventListener: (type, f) => (heard[type] ||= []).push(f), location: {} };
  let left = null; // seconds, by the server's clock
  const said = (what) => ({ then: (f) => said(f(what)), catch() {} });
  global.fetch = (url, how) => { told.push(how.headers["X-Umi-Background"] ? "asked" : "I'm here");
    return said({ status: 200, json: () => ({ remaining: left }) }); };
  global.setInterval = (f) => { tick = f; };
  global.document = { currentScript: { getAttribute: (n) => tag[n] }, querySelectorAll: () => [],
    createElement: thing, hears: {} };
  document.body = thing("body");
  const ask = thing("the ask"), other = thing("another button");
  document.body.appendChild(ask); document.body.appendChild(other);
  const add = document.body.appendChild;
  document.body.appendChild = function (it) { warning = it; add.call(this, it); };
  // The window hears everything first, then the thing itself and all it sits in.
  const happens = (type, target, more = {}) => {
    const event = { type, target, stopped: false, preventDefault() { event.stopped = true; }, ...more };
    (heard[type] || []).forEach((f) => f(event));
    for (let it = target; it; it = it.in) (it.hears[type] || []).forEach((f) => f(event));
    return event;
  };
  ask.focus();
  eval(process.argv[1]);
  for (now of [845e3, 850e3]) tick();
  told.length = 0;
  const state = () => [warning.in ? "there" : "gone", told.join(), document.activeElement.name];
"""


def _run(steps):
    """After each step: is the warning there, what was the server told, and who has the keyboard."""
    run = subprocess.run(
        ["node", "-e", PAGE + f"const did = [state()]; {steps}; console.log(JSON.stringify(did));", SCRIPT.read_text()],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, run.stderr
    before, *did = json.loads(run.stdout)
    assert before == ["there", "", "button"], "the warning shows, and has the keyboard"
    return did


ANSWERED = ["gone", "I'm here", "the ask"]
STILL = ["there", "", "button"]


@pytest.mark.parametrize("where", ["button", "warning"])
def test_a_finger_on_it_is_an_answer_when_the_tap_is_over(where):
    """Not while the finger is down: the browser gives the tap to whatever is under it when it comes up."""
    did = _run(
        f"happens('pointerdown', {where}); did.push(state()); happens('touchstart', {where}); did.push(state());"
        f"happens('click', {where}); did.push(state())"
    )
    assert did == [STILL, STILL, ANSWERED]


def test_enter_is_an_answer_when_the_key_comes_up():
    """The keyboard goes back to what the person was doing, and an Enter still held down would press that too."""
    did = _run(
        "const down = happens('keydown', button, { key: 'Enter' }); did.push(down.stopped, state());"
        "happens('keyup', button, { key: 'Enter' }); did.push(state())"
    )
    assert did == [True, STILL, ANSWERED]


def test_space_is_the_buttons_own():
    """A browser presses a button when the space bar comes up."""
    did = _run("const down = happens('keydown', button, { key: ' ' }); did.push(down.stopped, state())")
    assert did == [False, STILL]


def test_someone_who_goes_on_typing_goes_on_typing():
    """Their next letter goes where they were writing, not nowhere."""
    assert _run("happens('keydown', button, { key: 'h' }); did.push(state())") == [ANSWERED]


def test_it_gives_the_keyboard_back_when_it_goes_by_itself():
    """Busy in another tab, they are not idle, and the warning here goes away."""
    did = _run("left = 900; now = 871e3; tick(); did.push(state()); now = 876e3; tick(); did.push(state())")
    assert did == [["there", "asked", "button"], ["gone", "asked", "the ask"]]


def test_a_tap_anywhere_else_still_answers_at_once():
    did = _run("happens('pointerdown', other); did.push(state())")
    assert did == [["gone", "I'm here", "body"]]
    assert _run("happens('scroll', document); did.push(state())") == [["gone", "I'm here", "body"]]

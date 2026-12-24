"""The same ask or offer, sent twice, goes up once.

A second send is not always a second tap. When the answer to the first is lost on the way back, the page
tells the person to try again, and a browser on an open connection sends the form again by itself and
says nothing about it. So the server decides, by what was sent and by whom.
"""

import json
import re
import shutil
import subprocess
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.moderation.models import Flag
from apps.needs.models import Need
from apps.offers.models import Offer
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory

POSTED = {"need": "Your need has been posted!", "offer": "Your offer has been posted!"}
MODEL = {"need": Need, "offer": Offer}
both = pytest.mark.parametrize("kind", ["need", "offer"])


@pytest.fixture
def w(db):
    class W:
        pass

    w = W()
    w.community = CommunityFactory()
    w.cat = CategoryFactory(community=w.community)
    w.ann = MemberFactory(community=w.community, display_name="Ann")
    User.objects.filter(pk=w.ann.user_id).update(
        email="ann@example.org", email_confirmed_at=timezone.now(), email_notifications=True
    )
    w.browser = Client()
    w.browser.force_login(User.objects.get(pk=w.ann.user_id))
    w.board = reverse("community-feed", args=[w.community.slug])
    return w


def _send(w, kind, browser=None, in_the_background=False, **changes):
    data = {
        "title": "A ride to church",
        "description": "Ten in the morning.",
        "category": str(w.cat.pk),
        "contact_pref": "in_app",
        "neighborhood": "",
        **({"urgency": "medium"} if kind == "need" else {"radius_miles": "5"}),
        **changes,
    }
    extra = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TARGET": "body"} if in_the_background else {}
    return (browser or w.browser).post(reverse(f"{kind}-create", args=[w.community.slug]), data, **extra)


@pytest.mark.parametrize("kind, in_the_background", [("need", True), ("need", False), ("offer", False)])
def test_sent_twice_it_goes_up_once_and_says_so(w, kind, in_the_background):
    first, second = (_send(w, kind, in_the_background=in_the_background) for _ in range(2))
    assert MODEL[kind].objects.count() == 1
    assert AuditLog.objects.filter(action=f"{kind}.created").count() == 1
    where = "HX-Redirect" if in_the_background else "Location"
    assert (first.status_code, first.headers[where]) == (second.status_code, second.headers[where])
    assert second.headers[where] == w.board
    assert POSTED[kind] in w.browser.get(w.board).content.decode()


def test_with_no_email_yet_the_second_answer_goes_to_the_same_ask(w):
    User.objects.filter(pk=w.ann.user_id).update(email=None, email_confirmed_at=None)
    first, second = _send(w, "need"), _send(w, "need")
    page = reverse("need-detail", args=[w.community.slug, Need.objects.get().pk])
    assert first.headers["Location"] == second.headers["Location"] == page


DIFFERENT = [
    ("need", {"title": "A ride home from church"}),
    ("need", {"description": "Eleven in the morning."}),
    ("need", {"urgency": "high"}),
    ("need", {"neighborhood": "Westside"}),
    ("need", {"contact_pref": "any"}),
    ("need", {"category": "another"}),
    ("offer", {"title": "A ride home from church"}),
    ("offer", {"description": "Eleven in the morning."}),
    ("offer", {"radius_miles": "20"}),
    ("offer", {"radius_miles": ""}),
    ("offer", {"neighborhood": "Westside"}),
    ("offer", {"contact_pref": "any"}),
    ("offer", {"category": "another"}),
]


@pytest.mark.parametrize("kind, changed", DIFFERENT, ids=lambda v: v if isinstance(v, str) else str(v))
def test_one_that_differs_in_anything_is_another_one(w, kind, changed):
    if "category" in changed:
        changed = {"category": str(CategoryFactory(community=w.community).pk)}
    _send(w, kind)
    _send(w, kind, **changed)
    assert MODEL[kind].objects.count() == 2


@both
def test_the_same_words_from_another_neighbor_are_their_own(w, kind):
    _send(w, kind)
    bea = Client()
    bea.force_login(MemberFactory(community=w.community, display_name="Bea").user)
    _send(w, kind, browser=bea)
    assert MODEL[kind].objects.count() == 2


@both
def test_the_same_words_in_another_community_are_their_own(w, kind):
    _send(w, kind)
    w.community = CommunityFactory()
    w.cat = CategoryFactory(community=w.community)
    MemberFactory(community=w.community, user=w.ann.user, display_name="Ann")
    _send(w, kind)
    assert MODEL[kind].objects.count() == 2


@both
@pytest.mark.parametrize("why", ["ten minutes later", "taken down", "done", "hidden by a coordinator"])
def test_the_same_one_later_or_once_it_is_over_is_a_new_one(w, kind, why):
    _send(w, kind)
    MODEL[kind].objects.update(
        **{
            "ten minutes later": {"created_at": timezone.now() - timedelta(minutes=11)},
            "taken down": {"status": "closed" if kind == "need" else "withdrawn"},
            "done": {"status": "fulfilled"},
            "hidden by a coordinator": {"moderation_hidden": True},
        }[why]
    )
    _send(w, kind)
    assert MODEL[kind].objects.count() == 2


@both
def test_a_second_send_puts_no_second_note_in_front_of_the_coordinators(w, kind):
    words = {"description": "To the pharmacy, for my prescription drugs."}
    _send(w, kind, **words)
    assert Flag.objects.count() == 1, "setup: a word on the review list"
    _send(w, kind, **words)
    assert (MODEL[kind].objects.count(), Flag.objects.count()) == (1, 1)
    assert "is on the board." in w.browser.get(w.board).content.decode()


@both
@pytest.mark.django_db(transaction=True)
def test_two_that_arrive_at_the_same_moment_are_still_one(w, kind, monkeypatch):
    """The second waits for the first to be saved. Without that, neither finds the other."""
    if connection.vendor != "postgresql":
        pytest.skip("sqlite takes no row locks")
    model, together, answers = MODEL[kind], threading.Barrier(2), []
    save = model.save

    def slowly(self, *args, **kwargs):
        time.sleep(0.4)
        return save(self, *args, **kwargs)

    monkeypatch.setattr(model, "save", slowly)

    def send():
        browser = Client()
        browser.force_login(w.ann.user)
        together.wait(timeout=10)
        try:
            answers.append(_send(w, kind, browser=browser).status_code)
        finally:
            connection.close()

    sends = [threading.Thread(target=send) for _ in range(2)]
    for one in sends:
        one.start()
    for one in sends:
        one.join(timeout=20)
    assert answers == [302, 302] and model.objects.count() == 1


# ── and in the browser, no second send in the first place ──────


def test_the_ask_form_drops_a_tap_made_while_the_first_is_on_its_way(w):
    """Without this the browser keeps the second tap and sends it as soon as the first is answered."""
    page = w.browser.get(reverse("need-create", args=[w.community.slug])).content.decode()
    assert 'hx-sync="this:drop"' in re.search(r"<form[^>]*hx-post[^>]*>", page).group(0)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("answer, stopped", [("/c/st-brigids/", True), (None, False)], ids=["go there", "stay here"])
def test_once_the_browser_is_on_its_way_to_the_next_page_the_form_is_done(answer, stopped):
    """The form is still on the screen until that page comes. A tap just then sent it again, and the word
    that it was posted could show twice, or be used up before anyone saw it."""
    script = """
      const L = {}; global.window = { addEventListener() {}, confirm: () => true };
      const form = { a: {}, tagName: "FORM", getAttribute(k) { return k in this.a ? this.a[k] : null; },
        hasAttribute(k) { return k in this.a; }, setAttribute(k, v) { this.a[k] = v; },
        removeAttribute(k) { delete this.a[k]; } };
      global.document = { addEventListener: (n, f) => (L[n] = f), querySelectorAll: () => [form] };
      eval(require("fs").readFileSync(process.argv[1], "utf8"));
      const tap = () => { let stopped = false;
        L.submit({ target: form, preventDefault: () => (stopped = true), stopPropagation() {} }); return stopped; };
      const answer = JSON.parse(process.argv[2]), first = tap();
      (L["htmx:afterRequest"] || (() => {}))({ target: form,
        detail: { xhr: { getResponseHeader: (name) => (name === "HX-Redirect" ? answer : null) } } });
      console.log(JSON.stringify([first, tap()])); process.exit(0);
    """
    actions = Path(__file__).resolve().parent.parent / "static/js/actions.js"
    run = subprocess.run(
        ["node", "-e", script, str(actions), json.dumps(answer)], capture_output=True, text=True, timeout=30
    )
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [False, stopped]

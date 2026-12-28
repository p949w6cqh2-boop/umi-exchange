"""One bar of signal: the phone says it's online, and the note never arrives, or the answer to it doesn't.

So a visit note goes onto the phone first, locked, and comes off it once the server has answered about it. Whatever
happens in between (no answer, the sign-in page, the site down for a minute), it goes in the next time the page is
open. Sent twice under one number, it is one note. These run the real script on the real page (little_page.py).
"""

import uuid

import pytest

from apps.accounts.idle import BACKGROUND_HEADER
from apps.casework.models import CaseNote
from apps.casework.tests import little_page

pytestmark = pytest.mark.django_db
needs_node = pytest.mark.skipif(little_page.NODE is None, reason="node is not installed")

# Saved with a signal, or what the phone takes for one.
SAVED = """
  const p = await visit(), CASE = p.box("case").options[1].value, ID = p.box("client_uuid").value;
  await p.write({ case: CASE, body: "Brought groceries.", actions: ["prayer"], finalize: true });
"""


@pytest.fixture
def page(world, auth, u):
    html = auth(world.coord_u).get(u("visit")).content.decode()

    def run(steps, **given):
        return little_page.run(html, steps, path=u("visit"), **given)

    return run


NUMBER = "0b6f1a52-3c1d-4e0e-9a57-2f1f6f0a7c11"


def _form(world, **over):
    return {
        "case": str(world.case.pk),
        "kind": "visit",
        "occurred_at": "2026-06-12T15:04",
        "location_kind": "home",
        "body": "Brought groceries.",
        "client_uuid": str(uuid.uuid4()),
        **over,
    }


# ---- on the way there --------------------------------------------------------------------------------------------


@needs_node
def test_a_note_is_on_the_phone_before_it_leaves(page):
    sent, there, names, body, number = page(
        SAVED
        + """
      const [one] = waiting();
      say([p.form.sent, p.form.onPhone, Object.keys(one), one.body ?? null, one.client_uuid === ID]);
    """
    )
    assert (sent, there) == (1, 1), "sent once, and the phone had it by then"
    assert "body_ct" in names and body is None, "locked"
    assert number


@needs_node
@pytest.mark.parametrize("finalize", [True, False])
def test_the_form_still_says_which_button_was_pressed(page, world, finalize):
    took = page(SAVED.replace("finalize: true", f"finalize: {str(finalize).lower()}") + "say({ ...p.form.took, ID });")
    assert took.get("finalize") == ("1" if finalize else None)
    assert (took["case"], took["body"], took["client_uuid"]) == (str(world.case.pk), "Brought groceries.", took["ID"])


@needs_node
@pytest.mark.parametrize("finalize", [True, False])
def test_so_does_it_on_an_iphone_that_does_not_tell_us(page, finalize):
    """Before iOS 15.4 a form's submit doesn't say by which button. A finished note must not turn into a draft."""
    said = "finalize: true" if finalize else "finalize: false"
    online = page(SAVED.replace("finalize: true", said + ", tells: false") + "say('finalize' in p.form.took);")
    offline = page(f"""
      const p = await visit({{ online: false }});
      await p.write({{ case: p.box("case").options[1].value, body: "One.", {said}, tells: false }});
      say(waiting()[0].finalize);
    """)
    assert (online, offline) == (finalize, finalize)


@needs_node
def test_once_the_phone_has_it_the_form_is_empty(page):
    """However a browser comes back to this page, as it was left or filled in again, the note isn't there twice."""
    body, case, new_number, asleep, labels = page(
        SAVED
        + """
      say([p.box("body").value, p.box("case").value, p.box("client_uuid").value !== ID, !!p.form.inert,
           [p.label(true), p.label(false)]]);
    """
    )
    assert (body, case, new_number) == ("", "", True)
    assert asleep, "and nobody starts the next one on a page that's about to go"
    assert labels == ["Saving\u2026", "Save draft"]


@needs_node
def test_half_a_note_that_a_browser_fills_in_again_stays(page):
    """The page was let go of, or loaded again, before it was saved. These are the only words there are."""
    got = page("""
      const p = await visit({ filled: { body: "Half a note" } });
      await p.back();
      say(p.box("body").value);
    """)
    assert got == "Half a note"


@needs_node
def test_pressing_twice_sends_it_once(page):
    """The second press would send the empty form instead, and the first one might not get there."""
    sent, there, body = page("""
      const p = await visit(), press = () => p.form.fire("submit", { submitter: p.button(true) });
      p.box("case").value = p.box("case").options[1].value; p.box("body").value = "Once.";
      press(); press(); await rest(); press(); await rest();
      say([p.form.sent, waiting().length, p.form.took.body]);
    """)
    assert (sent, there, body) == (1, 1, "Once.")


@needs_node
def test_a_draft_after_a_finished_note_is_a_draft(page):
    """The same page again, brought back by the phone's Back button."""
    again = 'await p.back(); await p.write({ case: CASE, body: "Not done yet.", finalize: false }); say(p.form.took);'
    took = page(SAVED + again)
    assert "finalize" not in took and took["body"] == "Not done yet."


@needs_node
def test_it_leaves_all_the_same_when_the_phone_cannot_keep_it(page):
    full, slow, after, again = page("""
      const steps = async set => {
        const p = await visit(); Object.assign(phone, set);
        await p.write({ case: p.box("case").options[1].value, body: "One." });
        const at_once = p.form.sent || 0; await p.later(2000);
        Object.assign(phone, { broken: false, hangs: false });
        const words = p.box("body").value; await p.later(9000);
        return [at_once, p.form.sent || 0, words, !!p.form.inert, p.stopped()];
      };
      const full = await steps({ broken: true }), slow = await steps({ hangs: true });
      const p = await visit(); Object.assign(phone, { broken: true });
      await p.write({ case: p.box("case").options[1].value, body: "One." });
      await p.write({}); await p.later(2000);
      say([full, slow, waiting().length, p.form.sent]);
    """)
    stays = ["One.", False, 0]  # its words are only in the form, so there they stay, and nothing is cut short
    assert full == [1, 1, *stays], "no room for it"
    assert slow == [0, 1, *stays], "a phone that never answers is waited for, but not for long"
    assert after == 0
    assert again == 2, "and the button still works, for whoever stopped the browser"


@needs_node
def test_with_a_signal_a_note_that_cannot_be_locked_is_not_put_there(page):
    got = page("""
      const p = await visit({ locks: false });
      await p.write({ case: p.box("case").options[1].value, body: "One." });
      say([p.form.sent, waiting().length]);
    """)
    assert got == [1, 0]


@needs_node
def test_when_no_answer_comes_the_page_stops_waiting_and_the_phone_sends_it(page):
    """Nobody is held up by a line that says nothing: the form is there for the next note."""
    before, during, after, heard, focus = page(
        SAVED
        + """
      const now = () => [p.stopped(), posted.flatMap(b => b.drafts.map(d => d.client_uuid === ID)), p.says(),
                         !!p.form.inert, p.label(true)];
      const before = now(), heard = p.listen();
      let there;
      answer = drafts => new Promise(done => { there = () => done(every({ status: "duplicate" })(drafts)); });
      await p.later(5000);
      const during = now();
      there(); await rest();
      say([before, during, now(), heard, active.id]);
    """
    )
    assert before == [0, [], "", True, "Saving\u2026"]
    assert during == [1, [True], "Sending 1 note\u2026", False, "Save & finalize"]
    assert after == [1, [True], "1 note went in.", False, "Save & finalize"]
    assert heard == ["Sending 1 note\u2026", "1 note went in."], "never that it failed: nobody knows that"
    assert focus == "offline-banner", "the button is at the bottom of a phone's page, and the news at the top"


@needs_node
def test_a_form_saved_without_a_button_is_a_draft_and_nothing_breaks(page):
    """The Enter key, on a browser that doesn't press the first button for it."""
    got = page("""
      const p = await visit();
      p.box("case").value = p.box("case").options[1].value; p.box("body").value = "One.";
      p.form.fire("submit"); await rest(); await p.later(5000);
      say([p.form.sent, "finalize" in p.form.took, p.stopped(), !!p.form.inert, p.label(true), p.label(false)]);
    """)
    assert got == [1, False, 1, False, "Save & finalize", "Save draft"]


@needs_node
def test_back_on_the_page_after_no_answer_the_note_goes_in_from_the_phone(page):
    """The Back button brings the page as it was left. What never got there leaves the form, as with no signal."""
    posted, mine, body, number, says, left, timers = page(
        SAVED
        + """
      answer = every({ status: "created" });
      await p.back();
      say([posted.flatMap(b => b.drafts.map(d => d.client_uuid)), ID, p.box("body").value, p.box("client_uuid").value,
           p.says(), waiting().length, p.timers().filter(ms => ms > 1500)]);
    """
    )
    assert posted == [mine] and left == 0
    assert (body, says) == ("", "1 note went in.") and number != mine
    assert timers == [], "nothing still to come about a slow save"


@needs_node
def test_back_on_the_page_what_was_changed_in_an_opened_note_stays(page):
    """It never left the form, so the phone only has the words from before."""
    body, says = page("""
      const p = await visit({ online: false });
      await p.write({ case: p.box("case").options[1].value, body: "Brought grocries." });
      answer = every({ status: "error", error: "invalid occurred_at" });
      await p.signal(true); await p.press("open");
      p.box("body").value = "Brought groceries.";
      await p.back();
      say([p.box("body").value, p.says()]);
    """)
    assert body == "Brought groceries."
    assert says == "1 note didn't go in:"


@needs_node
def test_back_on_the_page_after_a_good_save_it_is_ready_for_the_next_note(page):
    """It used to have the saved one in it still, and whoever pressed Save again was told off."""
    got = page(
        SAVED
        + """
      await visit({ search: "?saved=AB12" });
      await p.back(); await p.later(9000);
      say([posted.length, p.box("body").value, p.says(), !!p.form.inert, p.label(true), p.stopped()]);
    """
    )
    assert got == [0, "", "", False, "Save & finalize", 0]


# ---- the answer --------------------------------------------------------------------------------------------------


@needs_node
def test_visit_saved_takes_it_off_the_phone(page):
    left, posted, says = page(
        SAVED
        + """
      const after = await visit({ search: "?saved=AB12" });
      say([waiting().length, posted.length, after.says()]);
    """
    )
    assert (left, posted, says) == (0, 0, "")


@needs_node
def test_so_does_the_form_coming_back_with_something_to_put_right(page, world, auth, u):
    """The words are in the form again, so the copy goes. It would have gone in as it was, without what they change."""
    wrong = auth(world.coord_u).post(u("visit"), _form(world, duration_minutes="9000", client_uuid=NUMBER))
    assert wrong.status_code == 200
    left, posted, body = page(
        SAVED.replace("await visit(),", f"await visit({{ number: '{NUMBER}' }}),")
        + """
      const again = await visit({ tree: GIVEN.again });
      say([waiting().length, posted.length, again.box("body").value]);
    """,
        again=little_page.tree(wrong.content.decode()),
    )
    assert (left, posted, body) == (0, 0, "Brought groceries.")


@needs_node
def test_a_form_that_came_back_about_another_note_settles_nothing(page, world, auth, u):
    other = auth(world.coord_u).post(u("visit"), _form(world, duration_minutes="9000"))
    left, posted = page(
        SAVED + "await visit({ tree: GIVEN.other }); say([waiting().length, posted.length]);",
        other=little_page.tree(other.content.decode()),
    )
    assert left == 1 and posted == 1, "still on the phone, and on its way again"


@needs_node
@pytest.mark.parametrize("status", ["created", "duplicate"])
def test_with_no_answer_it_goes_in_the_next_time_the_page_is_open(page, status):
    """`duplicate`: it had arrived, and only the answer was lost."""
    ids, mine, left, says = page(
        SAVED
        + f"""
      answer = every({{ status: "{status}" }});
      const next = await visit();
      say([posted.flatMap(b => b.drafts.map(d => d.client_uuid)), ID, waiting().length, next.says()]);
    """
    )
    assert ids == [mine] and left == 0
    assert says == "1 note went in."


@needs_node
def test_it_is_not_sent_a_second_time_while_the_first_is_on_its_way(page):
    got = page(SAVED + "await p.look(); await p.signal(true); say([posted.length, waiting().length, p.says()]);")
    assert got == [0, 1, "Sending 1 note\u2026"]


# ---- while the page is open --------------------------------------------------------------------------------------

STUCK = """
  const p = await visit({ online: false });
  await p.write({ case: p.box("case").options[1].value, body: "One." });
  answer = () => { throw new TypeError("Failed to fetch"); };
  await p.signal(true);
"""


@needs_node
def test_it_keeps_trying_while_the_page_is_open(page):
    first, says, second, after, left, timers = page(
        STUCK
        + """
      const first = posted.length, says = p.says();
      await p.later(31000);
      const second = posted.length;
      answer = every({ status: "created" });
      await p.later(31000);
      say([first, says, second, p.says(), waiting().length, p.timers()]);
    """
    )
    assert (first, second) == (1, 2)
    assert "didn't go through just now. We'll try again in a moment" in says
    assert (after, left, timers) == ("1 note went in.", 0, []), "and then it stops"


@needs_node
@pytest.mark.parametrize(
    "reply", ["redirected: true, status: 200", "status: 403, json: async () => ({ reauth: true })"]
)
def test_it_does_not_keep_trying_when_somebody_has_to_do_something(page, reply):
    stuck = STUCK.replace('throw new TypeError("Failed to fetch")', f"return {{ whole: true, {reply} }}")
    timers = page(stuck + "say(p.timers());")
    assert timers == []


@needs_node
def test_what_it_sends_by_itself_keeps_nobody_signed_in(page):
    """No one has to be there for it, so it's no sign that somebody is: a phone left lying still signs itself out."""
    by_itself, by_hand = page(
        STUCK
        + f"""
      await p.later(31000); await p.look(); await p.signal(false); await p.signal(true);
      const by_itself = asks.map(a => [a.notes, a.headers["{BACKGROUND_HEADER}"]]);
      answer = every({{ status: "error", error: "case_closed" }}); await p.look();
      asks.length = 0; answer = () => ({{}}); await p.press("open");
      say([by_itself, asks.map(a => [a.notes, a.headers["{BACKGROUND_HEADER}"] ?? null])]);
    """
    )
    assert by_itself == [[1, "1"]] * 4, "as it's opened, half a minute later, out of the pocket, the signal back"
    assert by_hand == [[0, None]], "and somebody who opens a note is there"


@needs_node
def test_a_send_that_says_nothing_is_given_up_after_a_minute(page):
    """Or the page would say "Sending" for good, and nothing else could go."""
    during, after, timers = page(
        STUCK.replace('throw new TypeError("Failed to fetch")', "return new Promise(() => {})")
        + """
      const during = p.says();
      await p.later(61000);
      say([during, p.says(), p.timers()]);
    """
    )
    assert during.startswith("Sending 1 note")
    assert "didn't go through just now" in after
    assert timers == [30000]


@needs_node
def test_it_tries_when_the_phone_is_taken_out_again(page):
    """A phone in a pocket isn't told that the signal came back."""
    got = page(
        STUCK
        + """
      answer = every({ status: "created" }); posted.length = 0;
      await p.look(false);
      const pocket = posted.length;
      await p.look();
      say([pocket, posted.length, waiting().length]);
    """
    )
    assert got == [0, 1, 0]


# ---- the server's half: one number, one note ---------------------------------------------------------------------


def _send(auth, u, who, note):
    item = {k: v for k, v in note.items() if k != "case"} | {"case_id": note["case"]}
    [result] = auth(who).post(u("sync"), {"drafts": [item]}, content_type="application/json").json()["results"]
    return result


def test_the_answer_says_who_is_signed_in(world, auth, u):
    """So the page can tell whether the person who wrote a waiting note is the one who's here now."""
    said = auth(world.coord_u).post(u("sync"), {"drafts": []}, content_type="application/json").json()
    assert said == {"results": [], "author": str(world.coord_u.pk)}


LINES = "First line.\nSecond line."


def test_the_form_first_and_the_phones_copy_after_it_is_one_note(world, auth, u):
    """A form sends its line breaks as two characters, and the phone sends them as one."""
    note = _form(world, body=LINES)
    assert auth(world.coord_u).post(u("visit"), note | {"body": LINES.replace("\n", "\r\n")}).status_code == 302
    assert _send(auth, u, world.coord_u, note)["status"] == "duplicate"
    assert CaseNote.objects.filter(case=world.case).count() == 1


def test_the_phones_copy_first_and_the_form_after_it_is_one_note(world, auth, u):
    note = _form(world, body=LINES)
    assert _send(auth, u, world.coord_u, note)["status"] == "created"
    late = auth(world.coord_u).post(u("visit"), note | {"body": LINES.replace("\n", "\r\n")})
    assert late.status_code == 302 and "saved=" in late["Location"]
    assert CaseNote.objects.filter(case=world.case).count() == 1


def test_other_words_under_the_same_number_are_never_dropped(world, auth, u):
    """Changed after it had arrived, with no signal: it used to be taken off the phone, and the change was gone."""
    note = _form(world)
    assert _send(auth, u, world.coord_u, note)["status"] == "created"
    changed = _send(auth, u, world.coord_u, note | {"body": "She needs the utility referral, not groceries."})
    assert (changed["status"], changed["error"]) == ("error", "sent before")
    assert CaseNote.objects.get(client_uuid=note["client_uuid"]).body == "Brought groceries."


def test_a_note_whose_words_were_erased_is_not_asked_for_again(world, auth, u):
    note = _form(world)
    _send(auth, u, world.coord_u, note)
    CaseNote.objects.filter(client_uuid=note["client_uuid"]).update(body_enc=None, body_enc_dek=None)
    assert _send(auth, u, world.coord_u, note)["status"] == "duplicate"


def test_somebody_elses_words_are_not_given_away_by_the_answer(world, auth, u):
    """The answer to a number that's somebody else's says nothing about what they wrote."""
    note = _form(world)
    _send(auth, u, world.coord_u, note)
    answers = {_send(auth, u, world.admin_u, note | {"body": body})["status"] for body in (note["body"], "A guess.")}
    assert len(answers) == 1

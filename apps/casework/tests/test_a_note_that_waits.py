"""A visit note made with no signal, and what the phone tells the person who wrote it.

A note the server would not take stayed on the phone, and the page said "syncing…" about it for good: no reason, no
way to read it again, no way to be rid of it. These run the real script on the real page (little_page.py).
"""

import re
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.utils.html import strip_tags

from apps.casework.models import CaseNote
from apps.casework.tests import little_page
from tests.conftest import CommunityFactory, MemberFactory

pytestmark = pytest.mark.django_db
needs_node = pytest.mark.skipif(little_page.NODE is None, reason="node is not installed")

# One note, written in full with no signal. Most of what follows starts here.
WROTE = """
  const p = await visit({ online: false });
  const CASE = p.box("case").options[1].value, ANNE = p.box("co_visitor").options[1].value;
  await p.write({ case: CASE, kind: "aid", occurred_at: "2025-12-27T18:30", duration_minutes: "25",
                  location_kind: "office", aid_amount: "12.50", co_visitor: ANNE, body: "Brought groceries.",
                  actions: ["food_provided", "prayer"] });
"""
REFUSED = (
    WROTE
    + """
  answer = every({ status: "error", error: WHY });
  await p.signal(true);
"""
)


@pytest.fixture
def page(world, auth, u):
    html = auth(world.coord_u).get(u("visit")).content.decode()

    def run(steps, **given):
        return little_page.run(html, steps, path=u("visit"), **given)

    return run


def _case(world):
    return f"Case {world.case.short_code}"


# ---- a note that can't go in -------------------------------------------------------------------------------------


@needs_node
def test_it_says_which_note_and_why(page, world):
    got = page('const WHY = "case_closed";' + REFUSED + "say([p.says(), p.stuck(), waiting().length]);")
    says, stuck, waiting = got
    assert "yncing" not in says and "Sending" not in says
    assert says == "1 note didn't go in:"
    assert len(stuck) == 1 and waiting == 1
    assert stuck[0].startswith(f"{_case(world)}, Dec 27, 6:30 PM. This case is closed")


@needs_node
def test_it_still_says_so_when_the_page_is_opened_again(page):
    got = page(
        'const WHY = "consent_revoked";'
        + REFUSED
        + """
      const again = await visit({ online: false });
      say([again.stuck().length, again.stuck()[0].includes("onsent")]);
    """
    )
    assert got == [1, True]


def _reasons_the_server_gives():
    """Every `"error": "…"` SyncView can answer one note with."""
    source = (Path(settings.BASE_DIR) / "apps/casework/views.py").read_text()
    view = source[source.index("class SyncView") : source.index("\nclass ", source.index("class SyncView") + 10)]
    return set(re.findall(r'"status": "error", "error": "([^"]+)"', view))


# The script never sends a note it could be told these about: it sends only the signed-in person's own, each with an id.
NEVER = {"invalid item", "client_uuid required", "invalid client_uuid", "wrong_author"}


@needs_node
def test_every_reason_has_words_of_its_own(page):
    reasons = sorted(_reasons_the_server_gives() - NEVER)
    assert {"case_closed", "forbidden", "not saved", "duplicate client_uuid"} <= set(reasons)
    said = page(
        "const out = {};"
        f"for (const WHY of {reasons!r}) {{ phone.drafts.clear();" + REFUSED + "out[WHY] = p.stuck()[0]; } say(out);"
    )
    words = {why: line.split("PM. ", 1)[1] for why, line in said.items()}
    assert len(set(words.values())) == len(reasons), "two reasons in the same words, or one with none"
    for why, line in words.items():
        assert "_" not in line and "uuid" not in line and "—" not in line, (why, line)


@needs_node
def test_a_reason_nobody_wrote_words_for_is_still_a_sentence(page):
    [line] = page('const WHY = "something_new";' + REFUSED + "say(p.stuck());")
    assert "something_new" not in line and line.endswith(".")


@needs_node
def test_it_can_be_opened_put_right_and_saved(page):
    """It comes back into the form whole, under its own number, with the box that needs changing ready to type in."""
    got = page(
        'const WHY = "invalid occurred_at";'
        + REFUSED
        + """
      const id = waiting()[0].client_uuid;
      await p.press("open");
      const back = p.values(), ticked = p.ticked(), focused = p.focused();
      await p.write({ occurred_at: "2025-12-27T18:00" });
      const native = p.form.sent === 1;
      answer = every({ status: "created" }); posted.length = 0;
      const after = await visit({ search: "?saved=AB12" });
      say({ back, ticked, focused, same: back.client_uuid === id, CASE, ANNE, native,
            left: waiting().length, posted: posted.length, says: after.says() });
    """
    )
    assert got["back"] == {
        "case": got["CASE"],
        "kind": "aid",
        "occurred_at": "2025-12-27T18:30",
        "duration_minutes": "25",
        "location_kind": "office",
        "aid_amount": "12.50",
        "co_visitor": got["ANNE"],
        "body": "Brought groceries.",
        "client_uuid": got["back"]["client_uuid"],
    }
    assert got["ticked"] == ["food_provided", "prayer"]
    assert got["same"] and got["focused"] == "occurred_at"
    assert got["native"], "with a signal the form goes the ordinary way"
    assert (got["left"], got["posted"], got["says"]) == (0, 0, ""), "the old one is not sent after it"


@needs_node
def test_put_right_with_no_signal_it_takes_the_old_ones_place(page):
    got = page(
        'const WHY = "invalid duration_minutes";'
        + REFUSED
        + """
      await p.press("open");
      await p.signal(false);
      await p.write({ duration_minutes: "30" });
      const [one] = waiting();
      say([waiting().length, one.duration_minutes, one.why || null, p.stuck().length, p.says()]);
    """
    )
    assert got[:4] == [1, "30", None, 0]
    assert "1 note is saved on this phone" in got[4]


@needs_node
@pytest.mark.parametrize(
    "meanwhile, words, link",
    [
        (
            "answer = () => ({ whole: true, status: 403, json: async () => ({ reauth: true }) });",
            "The note is still on this phone.",
            "Confirm your password to open it",
        ),
        (
            "answer = () => ({ whole: true, status: 200, redirected: true });",
            "The note is still on this phone.",
            "Sign in to open it",
        ),
        ('signed_in = "somebody else";', "The note is still on this phone.", "Sign in to open it"),
        ("answer = () => ({ author: undefined });", "The note is still on this phone.", "Sign in to open it"),
        ("answer = () => ({ whole: true, status: 502 });", "That didn't go through. Try again in a moment.", None),
        ("await p.signal(false);", "You can open it when you're back online.", None),
    ],
)
def test_its_words_are_only_shown_to_whoever_the_server_says_is_there(page, meanwhile, words, link):
    """Signed in, as the one who wrote it, with the password given lately: as on every other page of a case."""
    got = page(
        'const WHY = "invalid occurred_at";'
        + REFUSED
        + meanwhile
        + """
      await p.press("open");
      const shut = [p.box("body").value, p.says(), p.link(), waiting().length];
      answer = every({ status: "error", error: WHY }); signed_in = p.form.dataset.userId;
      await p.signal(true); await p.press("open");
      say([shut, p.box("body").value]);
    """
    )
    assert got == [["", words, link, 1], "Brought groceries."]


@needs_node
def test_when_somebody_else_has_signed_in_meanwhile_it_waits_for_its_writer(page):
    """A shared tablet: this page is still the writer's, and the next person signed in on another tab."""
    says, link, stuck, why = page(
        WROTE
        + """
      signed_in = "somebody else"; answer = every({ status: "error", error: "wrong_author" });
      await p.signal(true);
      say([p.says(), p.link(), p.stuck().length, waiting()[0].why ?? null]);
    """
    )
    assert says == "1 note is waiting on this phone."
    assert link == "Sign in to send it"
    assert (stuck, why) == (0, None), "nothing is wrong with the note"


@needs_node
def test_opening_one_never_wipes_what_is_being_written(page):
    got = page(
        'const WHY = "case_closed";'
        + REFUSED
        + """
      p.box("body").value = "Half a note";
      await p.press("open");
      const before = [p.box("body").value, p.says()];
      p.box("body").value = "";
      answer = () => { p.box("body").value = "Typed while it was asking"; return {}; };
      await p.press("open");
      say([before, [p.box("body").value, p.says()]]);
    """
    )
    for (kept, says), typed in zip(got, ["Half a note", "Typed while it was asking"], strict=True):
        assert kept == typed and "Save the note you're writing first" in says


@needs_node
def test_the_one_being_changed_is_not_sent_meanwhile(page):
    got = page(
        'const WHY = "case_closed";'
        + REFUSED
        + """
      await p.press("open");
      posted.length = 0;
      await p.signal(false); await p.signal(true);
      say([posted.length, waiting().length]);
    """
    )
    assert got == [0, 1]


@needs_node
@pytest.mark.parametrize("yes", [True, False])
def test_it_can_be_taken_off_the_phone_after_a_question(page, yes):
    got = page(
        f"""
      const WHY = "case_closed";
      phone.yes = {str(yes).lower()};"""
        + REFUSED
        + """
      const q = await visit({ online: false, yes: phone.yes });
      await q.press("drop");
      say([q.asked.length, q.asked[0], waiting().length, q.stuck().length]);
    """
    )
    assert got[0] == 1 and "isn't saved anywhere else" in got[1]
    assert got[2:] == ([0, 0] if yes else [1, 1])


@needs_node
def test_put_right_and_saved_the_old_one_stays_until_the_page_says_so(page):
    """The save itself can be refused too, or never arrive."""
    got = page(
        'const WHY = "invalid occurred_at";'
        + REFUSED
        + """
      await p.press("open");
      await p.write({ occurred_at: "2025-12-27T18:00" });
      const after = await visit();
      say([waiting().length, after.stuck().length]);
    """
    )
    assert got == [1, 1]


@needs_node
def test_one_taken_off_the_phone_while_it_was_on_its_way_stays_off(page):
    got = page(
        WROTE
        + """
      answer = drafts => { phone.drafts.clear(); return every({ status: "error", error: "case_closed" })(drafts); };
      await p.signal(true);
      say([posted.length, waiting().length, p.stuck().length]);
    """
    )
    assert got == [1, 0, 0]


@needs_node
def test_it_is_tried_again_and_goes_in_when_it_can(page):
    """The case is open again: nobody has to do anything on the phone."""
    got = page(
        'const WHY = "case_closed";'
        + REFUSED
        + """
      answer = every({ status: "created" });
      const again = await visit();
      say([waiting().length, again.stuck().length, again.says()]);
    """
    )
    assert got == [0, 0, "1 note went in."]


@needs_node
def test_one_that_cannot_go_in_holds_nobody_else_up(page):
    got = page(
        WROTE
        + """
      await p.write({ case: CASE, body: "Second." });
      const first = waiting()[0].client_uuid;
      answer = drafts => ({ results: drafts.map(d =>
        d.client_uuid === first ? { status: "error", error: "forbidden" } : { status: "created" }) });
      await p.signal(true);
      say([waiting().length, waiting()[0].client_uuid === first, p.says(), p.stuck().length]);
    """
    )
    assert got == [1, True, "1 note went in. 1 note didn't go in:", 1]


@needs_node
def test_a_note_this_phone_cannot_read_any_more_holds_nobody_else_up(page):
    got = page(
        WROTE
        + """
      await p.write({ case: CASE, body: "Second." });
      const bad = waiting()[0]; bad.body_ct = new Uint8Array(40).buffer; phone.drafts.set(bad.client_uuid, bad);
      answer = every({ status: "created" });
      await p.signal(true);
      say([posted.map(b => b.drafts.map(d => d.body)), waiting().length, p.stuck()[0].includes("can't read")]);
    """
    )
    assert got == [[["Second."]], 1, True]


# ---- sending -----------------------------------------------------------------------------------------------------


@needs_node
def test_all_of_it_is_sent_the_person_who_came_along_too(page, world):
    [batch], case, anne = page(
        WROTE
        + """
      answer = every({ status: "created" });
      await p.signal(true);
      say([posted, CASE, ANNE]);
    """
    )
    [note] = batch["drafts"]
    assert (note["case_id"], note["co_visitor"], note["body"]) == (case, anne, "Brought groceries.")
    assert (note["kind"], note["aid_value_cents"], note["finalize"]) == ("aid", 1250, True)
    assert note["author"] == str(world.coord_u.pk) and batch["token"] == "abc"
    assert not {"body_ct", "body_iv", "why", "case_code", "sync_url"} & set(note), "the phone's own notes stay on it"


@needs_node
def test_what_was_written_is_never_on_the_phone_in_the_clear(page):
    stored = page(WROTE + "say(waiting().map(d => [Object.keys(d), d.body || null]));")
    [[names, body]] = stored
    assert body is None and "body_ct" in names


@needs_node
def test_each_note_goes_to_its_own_community(page):
    """Two parishes on one phone: a note for the first, sent from the second's page, is for a case nobody there has."""
    got = page(
        WROTE
        + """
      const like = sync_url => ({ ...waiting()[0], client_uuid: webcrypto.randomUUID(), sync_url });
      const other = like("/c/other/cases/sync/"), far = like("https://elsewhere.test/c/x/cases/sync/");
      const old = like(null); delete old.sync_url;
      for (const d of [other, old, far]) phone.drafts.set(d.client_uuid, d);
      answer = every({ status: "created" });
      await p.signal(true);
      say([posted.map(b => [b.url, b.drafts.length]).sort(), p.form.dataset.syncUrl, waiting().length]);
    """
    )
    batches, here, left = got
    assert left == 0
    assert {url: n for url, n in batches} == {here: 2, "/c/other/cases/sync/": 1, "/c/x/cases/sync/": 1}


@needs_node
def test_a_long_queue_goes_fifty_at_a_time_fresh_ones_first(page):
    """The server reads fifty. Fifty that can't go in used to be all it ever saw."""
    got = page(
        WROTE
        + """
      const one = waiting()[0]; phone.drafts.clear();
      for (let i = 0; i < 70; i++) {
        const d = { ...one, client_uuid: webcrypto.randomUUID(), ...(i < 60 ? { why: "case_closed" } : {}) };
        phone.drafts.set(d.client_uuid, d);
      }
      const old = new Set(waiting().filter(d => d.why).map(d => d.client_uuid));
      answer = drafts => ({ results: drafts.slice(0, 50).map(() => ({ status: "created" })) });
      await p.signal(true);
      const first = posted[0].drafts.slice(0, 11).map(d => old.has(d.client_uuid));
      say([posted.map(b => b.drafts.length), first, waiting().length]);
    """
    )
    batches, first, left = got
    assert batches == [50, 20] and left == 0
    assert first == [False] * 10 + [True], "the ten new ones, then the ones that didn't go in last time"


@needs_node
@pytest.mark.parametrize(
    "reply, words, link",
    [
        ('() => { throw new TypeError("Failed to fetch"); }', "didn't go through just now", None),
        ("() => ({ whole: true, status: 502 })", "didn't go through just now", None),
        ("() => ({ whole: true, status: 429 })", "didn't go through just now", None),
        ("() => ({ whole: true, status: 403 })", "didn't go through just now", None),
        ("() => ({ whole: true, status: 200, redirected: true })", "is waiting on this phone", "Sign in to send it"),
        (
            "() => ({ whole: true, status: 403, json: async () => ({ reauth: true }) })",
            "is waiting on this phone",
            "Confirm your password to send it",
        ),
    ],
)
def test_when_they_did_not_go_through_it_says_that(page, reply, words, link):
    says, there, left = page(
        WROTE + f"answer = {reply}; await p.signal(true); say([p.says(), p.link(), waiting().length]);"
    )
    assert left == 1 and words in says and there == link
    assert "Sending" not in says and "yncing" not in says


@needs_node
def test_somebody_elses_notes_are_neither_shown_nor_sent(page):
    got = page(
        'const WHY = "case_closed";'
        + REFUSED
        + """
      posted.length = 0;
      const next = await visit({ user: "somebody-else" });
      say([next.says(), next.stuck().length, posted.length, waiting().length]);
    """
    )
    assert got[1:] == [0, 0, 1]
    assert got[0].startswith("1 note was saved here by somebody else")


# ---- writing with no signal --------------------------------------------------------------------------------------


@needs_node
def test_with_no_signal_the_page_says_what_will_happen(page):
    before, after = page("""
      const p = await visit({ online: false }), before = p.says();
      await p.write({ case: p.box("case").options[1].value, body: "One." });
      say([before, p.says()]);
    """)
    assert before.startswith("No signal right now. Save as usual: the note stays on this phone")
    assert after == "No signal right now. 1 note is saved on this phone and goes in when you're back online."


@needs_node
def test_a_phone_that_cannot_make_ids_the_new_way_makes_them_anyway(page):
    """iPhones before iOS 15.4. Each note took the place of the one before it, and none of them could be sent."""
    ids, sent = page("""
      const p = await visit({ online: false, uuid: false }), CASE = p.box("case").options[1].value;
      await p.write({ case: CASE, body: "One." }); await p.write({ case: CASE, body: "Two." });
      const ids = waiting().map(d => d.client_uuid);
      const lost = { ...waiting()[0], client_uuid: "" }; phone.drafts.set("", lost);
      answer = every({ status: "created" });
      await p.signal(true);
      say([ids, posted.flatMap(b => b.drafts.map(d => d.client_uuid))]);
    """)
    assert len(set(ids)) == 2 and len(set(sent)) == 3
    assert all(str(uuid.UUID(i)) == i and uuid.UUID(i).version == 4 for i in [*ids, *sent])


@needs_node
def test_when_the_phone_cannot_keep_it_the_words_stay_in_the_box(page):
    says, box = page("""
      const p = await visit({ online: false });
      phone.broken = true;
      await p.write({ case: p.box("case").options[1].value, body: "Only copy." });
      say([p.says(), p.box("body").value]);
    """)
    assert box == "Only copy."
    assert "couldn't keep" in says


@needs_node
def test_a_page_kept_since_another_day_has_the_right_date_in_it(page):
    """The box was filled in by the server on the day the phone kept the page. It moves on by as long as the page was
    kept, over a change of the clocks too, and again for the second note."""
    got = page(
        """
      const days = n => n * 86400000, made = clock, fast = 600000;  // this phone's own clock runs ten minutes ahead
      clock = made + fast + days(3) + 3600000;
      const q = await visit({ online: false, made, kept: made + fast }), later = q.box("occurred_at").value;
      await q.write({ case: q.box("case").options[1].value, body: "One." });
      const second = q.box("occurred_at").value;
      const spring = Date.UTC(2026, 2, 7, 23, 0); clock = spring + days(1);
      const r = await visit({ online: false, made: spring, kept: spring });
      say({ later, second, over: r.box("occurred_at").value });
    """,
        when="2025-12-27T19:00",
    )
    assert got["later"] == got["second"] == "2025-12-30T20:00"
    assert got["over"] == "2026-03-08T19:00", "6 in the evening, a day later, with the clocks an hour on"


@needs_node
def test_a_kept_page_says_how_old_it_is_after_everything_else(page):
    """In a line of its own under the notes, so it never stands between "went in" and "didn't go in"."""
    off, on, aloud, words = page("""
      const p = await visit({ online: false, kept: clock }), off = p.age();
      answer = every({ status: "created" });
      await p.write({ case: p.box("case").options[1].value, body: "One." });
      await p.signal(true);
      say([off, p.age(), p.aloud(), p.says()]);
    """)
    assert off == "This page is from Dec 27, 7:00 PM, so cases opened after that aren't in the list."
    assert on == "This page is from Dec 27, 7:00 PM. Load it again to see newer cases."
    assert words == "1 note went in."
    assert aloud == f"{words} {on}"


@needs_node
def test_a_kept_page_with_nothing_waiting_still_says_how_old_it_is(page):
    says, age, fresh = page("""
      const p = await visit({ kept: clock }), q = await visit();
      say([p.says(), p.age(), q.age()]);
    """)
    assert says == "" and age.startswith("This page is from Dec 27, 7:00 PM.")
    assert fresh == ""


@needs_node
def test_a_fresh_page_keeps_the_servers_own_time(page):
    got = page(
        """
      const p = await visit();
      say([p.box("occurred_at").value, p.says()]);
    """,
        when="2025-12-27T08:15",
    )
    assert got == ["2025-12-27T08:15", ""]


# ---- the server's half -------------------------------------------------------------------------------------------


def _send(auth, u, who, case, **over):
    note = {
        "client_uuid": str(uuid.uuid4()),
        "case_id": str(case.pk),
        "kind": "visit",
        "occurred_at": "2026-06-12T15:04",
        "body": "With company.",
        "finalize": True,
        **over,
    }
    [result] = auth(who).post(u("sync"), {"drafts": [note]}, content_type="application/json").json()["results"]
    return result, CaseNote.objects.filter(client_uuid=note["client_uuid"]).first()


def test_the_person_who_came_along_is_saved_with_it(world, auth, u):
    result, note = _send(auth, u, world.coord_u, world.case, co_visitor=str(world.plain.pk))
    assert result["status"] == "created" and note.co_visitor == world.plain


@pytest.mark.parametrize("who", ["a stranger", "gone", "nonsense", 7, None, ""])
def test_a_name_that_cannot_go_with_it_never_costs_the_note(world, auth, u, who):
    """The same people the form offers, and nobody else. The note goes in either way."""
    if who == "a stranger":
        who = str(MemberFactory(community=CommunityFactory()).pk)
    elif who == "gone":
        world.plain.is_active = False
        world.plain.save()
        who = str(world.plain.pk)
    result, note = _send(auth, u, world.coord_u, world.case, co_visitor=who)
    assert result["status"] == "created" and note.co_visitor is None


def test_the_page_has_no_words_of_the_machines(world, auth, u):
    html = auth(world.coord_u).get(u("visit")).content.decode()
    words = strip_tags(re.sub(r"<script.*?</script>", "", html[html.index("<h1") : html.index("</main>")], flags=re.S))
    for ugly in ("Re-authenticate", "sync", "queue", "—"):
        assert ugly not in words, ugly

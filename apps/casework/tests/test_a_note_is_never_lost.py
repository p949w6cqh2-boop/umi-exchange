"""Writing on a case page: the password never takes the words away, and Save says that it saved (786, 2026-12-28)."""

import json
import re
import time
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.casework.middleware import SESSION_KEY
from apps.casework.tasks import discard_stale_drafts

PASSWORD = "pw-Str0ng!pass"

pytestmark = pytest.mark.django_db

NOTE = {"kind": "visit", "occurred_at": "2026-12-20T10:00", "location_kind": "home", "body": "Visit."}


def typed_it(client, hours_ago):
    """Their password, this long ago."""
    session = client.session
    session[SESSION_KEY] = time.time() - hours_ago * 3600
    session.save()
    return client


def said(answer):
    """What the page tells them, also aloud."""
    return json.loads(answer.get("HX-Trigger", "{}")).get("showToast", {}).get("message", "")


def fill(html):
    """The note form as the page draws it."""
    form = re.search(r'<form[^>]*id="note-form".*?</form>', html, re.S)[0]
    return form, re.search(r'name="client_uuid" value="([^"]+)"', form)[1]


def token(html):
    return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html)[1]


# ── The password is asked on the way in ────────────────────────


@pytest.mark.parametrize("page", ["detail", "create", "visit", "list"])
def test_a_page_opens_with_an_hour_left_to_write(world, auth, u, page):
    where = u(page, pk=world.case.pk) if page == "detail" else u(page)
    assert typed_it(auth(world.coord_u), 2.9).get(where).status_code == 200
    late = typed_it(auth(world.coord_u), 3.1).get(where)
    assert late.status_code == 302 and "reauth" in late["Location"]


def test_what_was_opened_in_time_is_saved_in_time(world, auth, u):
    answer = typed_it(auth(world.coord_u), 3.9).post(u("note-create", pk=world.case.pk), NOTE, HTTP_HX_REQUEST="true")
    assert answer.status_code == 200 and world.case.notes.count() == 1


@pytest.mark.parametrize("hours", [1, 4.1])
def test_leaving_the_box_never_leaves_the_page(world, auth, u, hours):
    """The page checks a box by itself when they step out of it."""
    answer = typed_it(auth(world.coord_u), hours).post(
        u("validate"), {"form": "note", "field": "body", "body": "Visit."}, HTTP_HX_REQUEST="true"
    )
    assert answer.status_code == 200 and not answer.has_header("HX-Redirect")


@pytest.mark.parametrize("button", ["note-create", "followup-create"])
def test_too_late_to_save_keeps_the_words_on_the_page(world, auth, u, button):
    answer = typed_it(auth(world.coord_u), 4.1).post(u(button, pk=world.case.pk), NOTE, HTTP_HX_REQUEST="true")
    assert answer.status_code == 403 and not answer.has_header("HX-Redirect")
    assert answer["Content-Type"].startswith("text/plain"), "the page shows these words (base.html)"
    words = answer.content.decode()
    assert "Not saved yet" in words and "still here" in words and "password" in words
    assert world.case.notes.count() == world.case.followups.count() == 0


def test_the_password_in_a_new_tab_lets_the_old_page_save(world, auth, u):
    """What the page tells them to do works: the words, their reference and the page's own token still count."""
    client = auth(world.coord_u)
    client.handler.enforce_csrf_checks = True
    case = u("detail", pk=world.case.pk)
    form, ref = fill(client.get(case).content.decode())
    sent = {**NOTE, "client_uuid": ref, "finalize": "1", "csrfmiddlewaretoken": token(form)}

    def save():
        return client.post(u("note-create", pk=world.case.pk), sent, HTTP_HX_REQUEST="true")

    assert typed_it(client, 4.1) and "Not saved yet" in save().content.decode()
    door = client.get(case)["Location"]
    page = client.get(door)
    typed = {"password": PASSWORD, "next": page.context["next"], "csrfmiddlewaretoken": token(page.content.decode())}
    assert client.post(door, typed, REMOTE_ADDR="198.51.100.86")["Location"] == case
    assert said(save()) == "Saved to the case." and world.case.notes.count() == 1


def test_a_list_that_is_too_late_still_goes_for_the_password(world, auth, u):
    answer = typed_it(auth(world.coord_u), 4.1).get(u("list"), HTTP_HX_REQUEST="true")
    assert answer.status_code == 204 and "reauth" in answer["HX-Redirect"]


# ── Save says that it saved ────────────────────────────────────


@pytest.mark.parametrize("finalize, words", [("1", "Saved to the case."), ("", "Saved as a draft.")])
def test_save_says_so_and_hands_back_an_empty_form(world, auth, u, finalize, words):
    client = auth(world.coord_u)
    form, ref = fill(client.get(u("detail", pk=world.case.pk)).content.decode())
    assert "hx-swap-oob" not in form
    sent = {**NOTE, "body": "Rosa needs a ride.", "client_uuid": ref, **({"finalize": finalize} if finalize else {})}
    answer = client.post(u("note-create", pk=world.case.pk), sent, HTTP_HX_REQUEST="true")
    html = answer.content.decode()
    assert words in said(answer)
    fresh, new_ref = fill(html)
    assert 'hx-swap-oob="true"' in fresh and new_ref != ref
    assert "Rosa" not in fresh and "Rosa" in html.replace(fresh, "")


def test_pressing_save_twice_makes_one_note(world, auth, u):
    client = auth(world.coord_u)
    _, ref = fill(client.get(u("detail", pk=world.case.pk)).content.decode())
    for _ in range(2):
        answer = client.post(
            u("note-create", pk=world.case.pk),
            {**NOTE, "client_uuid": ref, "finalize": "1"},
            HTTP_HX_REQUEST="true",
        )
        assert "Saved to the case." in said(answer)
    assert world.case.notes.count() == 1


def test_words_added_after_a_lost_answer_are_not_thrown_away(world, auth, u):
    """The first press got here and its answer never got back. They wrote on, and pressed again."""
    client = auth(world.coord_u)
    _, ref = fill(client.get(u("detail", pk=world.case.pk)).content.decode())
    where, first = u("note-create", pk=world.case.pk), {**NOTE, "client_uuid": ref}
    client.post(where, first, HTTP_HX_REQUEST="true")
    more = client.post(where, {**first, "body": "Visit. He fell."}, HTTP_HX_REQUEST="true")
    assert more.status_code == 409 and "still here" in more.content.decode()
    # The same words with the other button finish the draft they made.
    done = client.post(where, {**first, "finalize": "1"}, HTTP_HX_REQUEST="true")
    assert said(done) == "Saved to the case."
    assert [note.status for note in world.case.notes.all()] == ["final"]


def test_a_draft_says_how_long_it_stays(world, auth, u, make_note):
    """And it does: the sweep takes it after that, not before."""
    answer = auth(world.coord_u).post(u("note-create", pk=world.case.pk), NOTE, HTTP_HX_REQUEST="true")
    days = int(re.search(r"goes in (\d+) days if you don't finish it", said(answer))[1])
    note = world.case.notes.get()
    for age, status in ((days - 0.1, "draft"), (days + 0.1, "discarded")):
        world.case.notes.update(updated_at=timezone.now() - timedelta(days=age))
        discard_stale_drafts()
        note.refresh_from_db()
        assert note.status == status


def test_a_note_that_was_refused_keeps_the_form(world, auth, u):
    answer = auth(world.coord_u).post(u("note-create", pk=world.case.pk), {**NOTE, "body": ""}, HTTP_HX_REQUEST="true")
    assert answer.status_code == 400 and "note-form" not in answer.content.decode()


def test_every_button_on_a_note_says_what_it_did(world, auth, u, make_note):
    client = auth(world.coord_u)
    draft, thrown, final = make_note(), make_note(), make_note(status="final")
    where = {"pk": world.case.pk}

    def press(button, note, **sent):
        return said(client.post(u(button, note_id=note.pk, **where), sent, HTTP_HX_REQUEST="true"))

    assert press("note-finalize", draft) == "Saved to the case."
    assert press("note-discard", thrown) == "Draft discarded."
    assert press("note-amend", final, body="He moved.", finalize="1") == "Added to the case."


def test_a_follow_up_says_so_too(world, auth, u):
    client = auth(world.coord_u)
    sent = {"title": "Check in", "due_date": "2027-01-04", "assigned_to": str(world.coordinator.pk)}
    answer = client.post(u("followup-create", pk=world.case.pk), sent, HTTP_HX_REQUEST="true")
    html = answer.content.decode()
    assert said(answer) == "Follow-up added."
    fresh = re.search(r'<form[^>]*id="followup-form".*?</form>', html, re.S)[0]
    assert 'hx-swap-oob="true"' in fresh and "Check in" not in fresh
    row = world.case.followups.get()
    done = client.post(u("followup-status", pk=row.pk), {"status": "done"}, HTTP_HX_REQUEST="true")
    assert said(done) == "Follow-up done."


def test_nothing_yet_is_said_only_while_there_is_nothing(world, auth, u):
    """The line stays on the page and shows itself only while it is alone in its list."""
    html = auth(world.coord_u).get(u("detail", pk=world.case.pk)).content.decode()
    for line in ("No notes yet.", "None open."):
        assert re.search(rf'class="[^"]*hidden only:block[^"]*">{line}<', html), line

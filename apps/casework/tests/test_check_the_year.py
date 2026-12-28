"""A year that can't be right never gets into a case, and one note never holds up the ones behind it.

Type 26 for the year and a visit was kept as the year 26, in a note nobody can edit once it is final.
A year at the very edge of the calendar was kept too, and couldn't be read back, so the case didn't open.
A phone that had been offline had it worse: one date nobody can read ended the whole sync in an error,
and the phone keeps everything and tries again, so nothing queued on it ever came in (2026-12-27).
"""

import uuid

import pytest

from apps.casework.models import CaseAccessGrant, CaseFile, CaseNote, FollowUp

pytestmark = pytest.mark.django_db

CHECK = "Check the year."
WRONG_YEARS = ["0026-12-27", "0001-01-01", "9999-12-31"]
NOT_A_DATE = ["2026-02-30T10:00", "2026-01-01T25:00"]
EDGES = ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"]


# ── From a phone that was offline ─────────────────────


def queued(world, **over):
    return {
        "client_uuid": str(uuid.uuid4()),
        "case_id": str(world.case.pk),
        "kind": "visit",
        "occurred_at": "2026-06-12T15:04:00Z",
        "location_kind": "home",
        "actions": [],
        "body": "We talked about the heating bill.",
        "finalize": True,
        **over,
    }


def sync(client, u, *notes):
    answer = client.post(u("sync"), {"drafts": list(notes)}, content_type="application/json")
    assert answer.status_code == 200, answer.content[:200]
    return answer.json()["results"]


@pytest.mark.parametrize("when", [*NOT_A_DATE, *EDGES, *(f"{day}T10:00" for day in WRONG_YEARS)])
def test_a_queued_note_with_a_date_like_that_waits_and_the_next_one_goes_in(world, auth, u, when):
    client = auth(world.coord_u)
    odd, fine = sync(client, u, queued(world, occurred_at=when), queued(world))
    assert (odd["status"], odd["error"]) == ("error", "invalid occurred_at")
    assert fine["status"] == "created"
    assert CaseNote.objects.count() == 1
    assert client.get(u("detail", pk=world.case.pk)).status_code == 200


@pytest.mark.parametrize("box", ["duration_minutes", "aid_value_cents"])
def test_a_number_with_no_end_waits_too(world, auth, u, box):
    odd, fine = sync(auth(world.coord_u), u, queued(world, **{box: float("inf")}), queued(world))
    assert (odd["status"], odd["error"], fine["status"]) == ("error", f"invalid {box}", "created")


def test_half_an_emoji_becomes_a_question_mark(world, auth, u):
    (answer,) = sync(auth(world.coord_u), u, queued(world, body="See you Friday \ud83d"))
    assert answer["status"] == "created"
    assert CaseNote.objects.get().body == "See you Friday ?"


def test_a_note_that_breaks_on_the_way_leaves_nothing_behind_and_the_next_one_goes_in(world, auth, u, monkeypatch):
    finish = CaseNote.transition_to

    def breaks_for_one(note, *args, **kwargs):
        if note.body == "This one breaks.":
            raise RuntimeError("anything at all")
        return finish(note, *args, **kwargs)

    monkeypatch.setattr(CaseNote, "transition_to", breaks_for_one)
    broken = queued(world, body="This one breaks.")
    odd, fine = sync(auth(world.coord_u), u, broken, queued(world))
    assert odd == {"client_uuid": broken["client_uuid"], "status": "error", "error": "not saved"}
    assert fine["status"] == "created"
    assert [note.body for note in CaseNote.objects.all()] == ["We talked about the heating bill."]


# ── The four boxes that take a date ───────────────────


def visit(world, day):
    return {
        "case": str(world.case.pk),
        "kind": "visit",
        "occurred_at": f"{day}T10:00",
        "location_kind": "home",
        "body": "We talked about the heating bill.",
    }


@pytest.mark.parametrize("day", WRONG_YEARS)
def test_the_visit_page_says_so(world, auth, u, day):
    answer = auth(world.coord_u).post(u("visit"), visit(world, day))
    assert (answer.status_code, CaseNote.objects.count()) == (200, 0)
    assert CHECK in answer.content.decode()


@pytest.mark.parametrize("day", WRONG_YEARS)
def test_so_does_the_page_for_a_new_case(world, auth, u, day):
    new = {
        "new_person_name": "Ana Reyes",
        "sensitivity": "restricted",
        "intake_date": day,
        "consent_mode": "record",
        "record_method": "verbal",
    }
    client = auth(world.coord_u)
    answer = client.post(u("create"), new)
    assert (answer.status_code, CaseFile.objects.count()) == (200, 1)
    assert CHECK in answer.content.decode()
    assert client.post(u("create"), {**new, "intake_date": "1987-05-01"}).status_code == 302
    assert CaseFile.objects.count() == 2


@pytest.mark.parametrize("day", WRONG_YEARS)
def test_so_do_a_note_a_follow_up_and_a_grant(world, auth, u, day):
    client = auth(world.admin_u)
    for name, fields in {
        "note-create": visit(world, day),
        "followup-create": {"title": "Call back", "due_date": day, "assigned_to": world.admin.pk},
        "grant-create": {
            "member": world.plain.pk,
            "role": "viewer",
            "reason": "Covering visits",
            "expires_at": f"{day}T10:00",
        },
    }.items():
        answer = client.post(u(name, pk=world.case.pk), fields)
        assert answer.status_code == 400, name
        assert CHECK in answer.content.decode(), name
    assert (CaseNote.objects.count(), FollowUp.objects.count(), CaseAccessGrant.objects.count()) == (0, 0, 0)


def test_a_visit_from_long_ago_still_goes_in(world, auth, u):
    answer = auth(world.coord_u).post(u("visit"), visit(world, "1987-05-01"))
    assert answer.status_code == 302
    assert CaseNote.objects.get().occurred_at.year == 1987


def test_the_browser_says_so_before_anything_is_sent(world, auth, u):
    client = auth(world.admin_u)
    case, new = client.get(u("detail", pk=world.case.pk)).content.decode(), client.get(u("create")).content.decode()
    moment, day = 'min="1900-01-01T00:00" max="2100-12-31T23:59"', 'min="1900-01-01" max="2100-12-31"'
    assert (case.count(moment), case.count(day)) == (2, 1)
    assert client.get(u("visit")).content.decode().count(moment) == 1
    assert new.count(day) == 1

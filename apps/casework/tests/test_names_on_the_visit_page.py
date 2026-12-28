"""The visit page lists people to name as a co-visitor: to someone with a case to write about, and to nobody else.

The page itself stays open to any member, because it is also where notes saved on a phone with no signal
wait to be sent, and a person whose access to a case has ended may still have some.
"""

import re
import uuid

import pytest

from apps.casework.models import CaseAccessGrant, CaseFile
from apps.moderation.models import Block

pytestmark = pytest.mark.django_db
EVERYONE = ["Anne", "Father Tom", "Luis", "Maria", "Sam"]


def _grant(world, role="contributor", **extra):
    return CaseAccessGrant.objects.create(
        case=world.case, member=world.plain, granted_by=world.admin, role=role, reason="covering visits", **extra
    )


def _named(page):
    """The names in the co-visitor box, and in the page around it."""
    html = page.content.decode()
    listed = sorted(str(m.display_name) for m in page.context["form"].fields["co_visitor"].queryset)
    assert all(name in html for name in listed), "setup: the page shows what the box holds"
    return listed, [name for name in EVERYONE if name in html]


@pytest.mark.parametrize("role", [None, "viewer"], ids=["no case", "may read one case"])
def test_a_member_with_no_case_to_write_about_is_shown_no_names(world, auth, u, role):
    if role:
        _grant(world, role)
    page = auth(world.plain_u).get(u("visit"))
    listed, in_the_page = _named(page)
    assert page.status_code == 200 and 'id="visit-form"' in page.content.decode()
    assert listed == [] and set(in_the_page) <= {"Sam"}  # their own name


def test_sending_the_form_back_shows_no_names_either(world, auth, u):
    page = auth(world.plain_u).post(u("visit"), {"body": "", "co_visitor": str(world.subject_member.pk)})
    assert page.status_code == 200 and page.context["form"].errors
    assert _named(page)[0] == []


def test_someone_helping_with_a_case_can_name_who_came_along(world, auth, u):
    _grant(world)
    assert _named(auth(world.plain_u).get(u("visit")))[0] == EVERYONE


@pytest.mark.parametrize("made_by_the_helper", [True, False])
@pytest.mark.parametrize("where", ["visit", "detail"])
def test_a_block_keeps_each_out_of_the_other_ones_lists(world, auth, u, where, made_by_the_helper):
    _grant(world)
    pair = (world.plain, world.subject_member) if made_by_the_helper else (world.subject_member, world.plain)
    Block.objects.create(community=world.community, blocker=pair[0], blocked=pair[1])
    page = auth(world.plain_u).get(u(where) if where == "visit" else u(where, pk=world.case.pk))
    assert page.status_code == 200
    forms = [page.context["form"]] if where == "visit" else [page.context["note_form"], page.context["followup_form"]]
    for form in forms:
        box = form.fields.get("co_visitor") or form.fields["assigned_to"]
        assert sorted(m.display_name for m in box.queryset) == [name for name in EVERYONE if name != "Maria"]


def test_a_coordinator_still_sees_everyone_through_a_block(world, auth, u):
    """As on the board: a coordinator keeps the whole picture."""
    Block.objects.create(community=world.community, blocker=world.subject_member, blocked=world.coordinator)
    assert _named(auth(world.coord_u).get(u("visit")))[0] == EVERYONE


def test_a_coordinator_with_nothing_to_write_about_is_shown_no_names(world, auth, u):
    CaseFile.objects.update(status="closed")
    assert _named(auth(world.coord_u).get(u("visit")))[0] == []


def test_a_visit_can_still_be_saved_with_a_co_visitor(world, auth, u):
    _grant(world)
    sent = auth(world.plain_u).post(
        u("visit"),
        {
            "case": str(world.case.pk),
            "kind": "visit",
            "occurred_at": "2026-12-20T10:00",
            "location_kind": "home",
            "body": "We talked about the heating.",
            "co_visitor": str(world.coordinator2.pk),
        },
    )
    assert sent.status_code == 302, "it was saved"
    assert world.case.notes.get().co_visitor == world.coordinator2


PICKS = [
    ("note", "co_visitor"),
    ("followup", "assigned_to"),
    ("followup", "source_note"),
    ("case", "person"),
    ("case", "assigned_to"),
    ("case", "existing_consent"),
    ("case", "__all__"),
]


@pytest.mark.parametrize("form,box", PICKS, ids=[f"{form} {box}" for form, box in PICKS])
def test_the_quick_check_gives_no_answer_about_a_pick(world, auth, u, form, box):
    """It is there to say whether the words typed in a box will do. Who or what is on a list is for the
    page that shows the list to say, so here every pick gets the same nothing."""
    somebody = auth(world.plain_u)
    for picked in (world.subject_member.pk, world.person.pk, world.consent.pk, uuid.uuid4(), ""):
        answer = somebody.post(u("validate"), {"form": form, "field": box, box: str(picked)})
        assert (answer.status_code, answer.content) == (400, b"")


@pytest.mark.parametrize("form,box", [("note", "body"), ("followup", "title")])
def test_the_quick_check_still_reads_the_words_in_a_box(world, auth, u, form, box):
    somebody = auth(world.coord_u)
    empty = somebody.post(u("validate"), {"form": form, "field": box, box: ""})
    typed = somebody.post(u("validate"), {"form": form, "field": box, box: "We talked about the heating."})
    assert empty.status_code == typed.status_code == 200
    assert "This field is required." in empty.content.decode() and typed.content.decode().strip() == ""


def test_the_case_page_asks_the_quick_check_about_nothing_else(world, auth, u):
    html = auth(world.coord_u).get(u("detail", pk=world.case.pk)).content.decode()
    asked = re.findall(r'hx-vals=\'\{"form": "(\w+)", "field": "(\w+)"\}', html)
    assert sorted(asked) == [("followup", "title"), ("note", "body")]
    assert html.count(u("validate")) == len(asked)


def test_a_list_of_people_is_their_names_and_nothing_else(world, auth, u):
    """They are all in this community: its name after each of them told nobody anything (2026-12-27)."""
    client = auth(world.admin_u)
    for page in ("visit", "create", "detail"):
        html = client.get(u(page, **({"pk": world.case.pk} if page == "detail" else {}))).content.decode()
        assert re.search(rf'<option value="{world.coordinator.pk}"[^>]*>Anne</option>', html), page
        assert f"@ {world.community.name}" not in html, page

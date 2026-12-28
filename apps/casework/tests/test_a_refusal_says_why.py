"""On a case page, a refusal says why (771, 2026-12-27).

The page answered every one of them with "That didn't go through. Try again in a moment.", and trying again
never helps when the case is closed or the year is wrong. The reason was in the answer all along.
"""

import re
from pathlib import Path

import pytest
from django.conf import settings

from apps.casework.models import CaseFile

pytestmark = pytest.mark.django_db
FOLLOW_UP = {"title": "Call back", "due_date": "2026-12-30"}


def send(client, url, fields):
    answer = client.post(url, fields, HTTP_HX_REQUEST="true")
    assert answer["Content-Type"].startswith("text/plain"), answer["Content-Type"]
    return answer.status_code, answer.content.decode()


def test_a_box_that_is_wrong_is_named(world, auth, u):
    client, url = auth(world.admin_u), u("followup-create", pk=world.case.pk)
    wrong_year = {**FOLLOW_UP, "assigned_to": world.admin.pk, "due_date": "0026-12-30"}
    assert send(client, url, wrong_year) == (400, "Due: Check the year.")
    assert send(client, url, {**wrong_year, "title": ""}) == (
        400,
        "Title: This field is required. Due: Check the year.",
    )
    status, words = send(client, u("grant-create", pk=world.case.pk), {"member": world.plain.pk, "role": "viewer"})
    assert (status, words) == (400, "Reason: This field is required.")


def test_someone_who_cannot_open_the_case_is_not_handed_work_in_it(world, auth, u):
    CaseFile.objects.filter(pk=world.case.pk).update(sensitivity=CaseFile.SENS_RESTRICTED)
    url = u("followup-create", pk=world.case.pk)
    status, words = send(auth(world.admin_u), url, {**FOLLOW_UP, "assigned_to": world.plain.pk})
    assert (status, words) == (400, "They can't open this case yet. Give them access first.")


def test_a_closed_case_says_so(world, auth, u):
    CaseFile.objects.filter(pk=world.case.pk).update(status="closed")
    url = u("followup-create", pk=world.case.pk)
    status, words = send(auth(world.admin_u), url, {**FOLLOW_UP, "assigned_to": world.admin.pk})
    assert (status, words) == (409, "This case is closed. Reopen it first.")


def test_so_does_a_door_that_is_not_yours(world, auth, u):
    url = u("note-create", pk=world.case.pk)
    status, words = send(auth(world.plain_u), url, {"body": "x"})
    assert status == 403
    assert words == "You can't add notes to this case."


def test_the_page_shows_those_words():
    page = (Path(settings.BASE_DIR) / "templates" / "base.html").read_text()
    handler = re.search(r'addEventListener\("htmx:responseError".*?\n      \}\);', page, re.S)[0]
    assert handler.index("text/plain") < handler.index("Try again in a moment.")
    assert 'umiToast(words, "error")' in handler

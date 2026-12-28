"""Opening a case for somebody who has been here before: the list says who each of them is, as far as the case list
does, and with which case. It said "Person 3E10F0C1", which nobody but the database knows. And of the consents
people gave, it offers the ones given to this community, for its case records."""

import datetime as dt
import re
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.casework.models import CaseFile
from apps.communities.models import Community, Member
from apps.consent.models import Consent
from apps.people.models import Person

pytestmark = pytest.mark.django_db


def _list(page, name):
    """What a list on this page offers, each by its value."""
    html = page.content.decode()
    inside = re.search(rf'<select name="{name}"[^>]*>(.*?)</select>', html, re.S).group(1)
    said = re.findall(r'<option value="([^"]*)"[^>]*>(.*?)</option>', inside, re.S)
    return {value: unescape(words).strip() for value, words in said if value}


@pytest.fixture
def somebody(world):
    """A person written down by a coordinator, with a case unless told otherwise."""

    def _make(name, cases=1, **what):
        person = Person(created_in_community=world.community, created_by=world.coordinator)
        person.display_name = name
        person.save()
        for _ in range(cases):
            CaseFile.objects.create(
                community=world.community,
                subject_person=person,
                opened_by=world.coordinator,
                assigned_to=world.coordinator,
                consent=world.consent,
                **{"sensitivity": CaseFile.SENS_STANDARD, **what},
            )
        return person

    return _make


def test_the_list_says_who_and_which_case(world, auth, u, somebody):
    joan = somebody("Joan Dunne")
    codes = [c.short_code for c in joan.case_files.all()]
    offered = _list(auth(world.coord_u).get(u("create")), "person")
    assert offered[str(joan.pk)] == f"J.D. · case {codes[0]}", (
        "written down by a coordinator: short, as in the case list"
    )
    assert offered[str(world.person.pk)] == f"Maria Garcia · case {world.case.short_code}", "she speaks for herself"


def test_somebody_with_more_than_one_case_and_somebody_with_none(world, auth, u, somebody):
    joan, ben = somebody("Joan Dunne", cases=2), somebody("Ben Okoro", cases=0)
    CaseFile.objects.filter(subject_person=joan).update(intake_date="2026-03-03")
    newest = joan.case_files.last()
    CaseFile.objects.filter(pk=newest.pk).update(intake_date="2026-11-20")
    Person.objects.filter(pk=ben.pk).update(created_at=timezone.make_aware(dt.datetime(2026, 11, 20, 23, 30)))
    offered = _list(auth(world.coord_u).get(u("create")), "person")
    older = joan.case_files.exclude(pk=newest.pk).get()
    assert offered[str(joan.pk)] == f"J.D. · cases {newest.short_code}, {older.short_code}", "the newest one first"
    assert offered[str(ben.pk)] == "B.O. · no case yet, added Nov 20, 2026"


def test_the_list_goes_by_name(world, auth, u, somebody):
    for name in ("Zed Young", "alma Reyes", "Ben Okoro"):
        somebody(name)
    world.person.display_name = "maria garcia"
    world.person.save()
    offered = _list(auth(world.coord_u).get(u("create")), "person").values()
    assert [words.split(" ·")[0] for words in offered] == ["A.R.", "B.O.", "maria garcia", "Z.Y."]


def test_somebody_in_a_case_this_coordinator_cannot_open_is_still_not_there(world, auth, u, somebody):
    hidden = somebody("Joan Dunne", sensitivity=CaseFile.SENS_RESTRICTED)
    page = auth(world.coord2_u).get(u("create"))
    assert str(hidden.pk) not in _list(page, "person") and "J.D." not in page.content.decode()
    assert str(hidden.pk) in _list(auth(world.admin_u).get(u("create")), "person")


def test_more_people_is_not_more_questions(world, auth, u, somebody):
    client = auth(world.coord_u)

    def asked():
        with CaptureQueriesContext(connection) as questions:
            client.get(u("create"))
        return len(questions)

    somebody("Joan Dunne")
    first = asked()
    for n in range(6):
        somebody(f"Ben Okoro {n}", cases=2)
    assert asked() == first


# ---- the consents ------------------------------------------------------------------------------------------------


@pytest.fixture
def agreed(world):
    """What Maria agreed to, by itself."""

    def _make(**what):
        ours = {"grantee_type": "community", "grantee_id": world.community.pk, "granted_to": world.community.name}
        given = {**ours, "scope": ["case_records"], "purpose": "Case records", "method": "digital", **what}
        return Consent.objects.create(**{"participant": world.subject_u, **given})

    Consent.objects.filter(pk=world.consent.pk).update(status="revoked", revoked_at=timezone.now())
    return _make


def test_a_consent_is_offered_by_the_name_on_the_board(world, auth, u, agreed):
    yes = agreed()
    Consent.objects.filter(pk=yes.pk).update(granted_at=timezone.make_aware(dt.datetime(2026, 11, 20, 23, 30)))
    offered = _list(auth(world.coord_u).get(u("create")), "existing_consent")
    assert offered == {str(yes.pk): "Maria, agreed Nov 20, 2026"}
    Member.objects.filter(pk=world.plain.pk).update(display_name="maria", joined_at=timezone.now())
    said = _list(auth(world.coord_u).get(u("create")), "existing_consent")[str(yes.pk)]
    assert re.fullmatch(r"Maria \(joined [^)]+\), agreed Nov 20, 2026", said), "and which one, when there are two"


@pytest.mark.parametrize("why", ["another community", "another one, in words", "something else", "over", "taken back"])
def test_a_consent_for_something_else_is_not_offered(world, auth, u, agreed, why):
    other = Community.objects.create(name="Another Table", slug="another-table", created_by=world.admin_u)
    no = agreed(
        **{
            "another community": {"grantee_id": other.pk, "granted_to": other.name},
            "another one, in words": {"grantee_id": None, "granted_to": other.name},
            "something else": {"scope": ["federated_share"]},
            "over": {"expires_at": timezone.now() - dt.timedelta(days=1)},
            "taken back": {"status": "revoked", "revoked_at": timezone.now()},
        }[why]
    )
    client = auth(world.coord_u)
    assert _list(client.get(u("create")), "existing_consent") == {}
    before = CaseFile.objects.count()
    sends = {
        "person": str(world.person.pk),
        "consent_mode": "existing",
        "existing_consent": str(no.pk),
        "sensitivity": "standard",
        "intake_date": "2026-12-01",
    }
    client.post(u("create"), sends)
    assert CaseFile.objects.count() == before, "nor taken when it's sent by hand"
    CaseFile.objects.filter(pk=world.case.pk).update(consent=None, emergency_opened=True)
    client.post(u("consent", pk=world.case.pk), {"consent_mode": "existing", "existing_consent": str(no.pk)})
    world.case.refresh_from_db()
    assert world.case.consent_id is None, "nor for a case opened in an emergency"


def test_the_consents_name_nobody_the_list_of_people_leaves_out(world, auth, u, agreed):
    """Only somebody in that list can be the one who agreed, so the second list says no more than the first."""
    yes = agreed()
    nobody_wrote_them_down = agreed(participant=world.plain_u)
    client = auth(world.coord2_u)
    assert list(_list(client.get(u("create")), "existing_consent")) == [str(yes.pk)]
    CaseFile.objects.filter(pk=world.case.pk).update(sensitivity=CaseFile.SENS_RESTRICTED)
    assert _list(client.get(u("create")), "existing_consent") == {}, "a case this coordinator can't open"
    offered = _list(auth(world.admin_u).get(u("create")), "existing_consent")
    assert str(yes.pk) in offered and str(nobody_wrote_them_down.pk) not in offered


def test_an_old_consent_that_names_us_only_in_words_still_counts(world, auth, u, agreed):
    yes = agreed(grantee_id=None)
    assert list(_list(auth(world.coord_u).get(u("create")), "existing_consent")) == [str(yes.pk)]

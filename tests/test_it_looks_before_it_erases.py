"""The board erases old details by itself, every day, so nothing it finds should have been due for long. When something
has, the server's clock or a setting may be wrong, and what is erased never comes back. Then it stops before it erases
anything, and tells whoever runs the server."""

import datetime as dt
from io import StringIO

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.casework.models import CaseFile
from apps.casework.tasks import CASE_RETENTION_DAYS, shred_aged_cases, shred_case_content
from apps.casework.tests.conftest import _encryption_key, make_user, world  # noqa: F401
from apps.holds.models import LegalHold
from apps.needs.models import Need
from apps.needs.tasks import NEED_PII_RETENTION_DAYS, shred_aged_need_pii
from apps.people.models import Person
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def steward():
    """Runs the server, and gave an address we may write to. Three more people nobody writes to about this."""
    for name, what in {
        "steward": {"is_superuser": True, "is_staff": True},
        "no-address": {"is_superuser": True, "email_confirmed_at": None},
        "gone": {"is_superuser": True, "is_active": False},
        "helps": {"is_staff": True},
    }.items():
        user = UserFactory(username=name)
        User.objects.filter(pk=user.pk).update(
            **{"email": f"{name}@example.com", "email_confirmed_at": timezone.now(), **what}
        )
    return User.objects.get(username="steward")


@pytest.fixture
def clock(monkeypatch):
    """Puts the server's clock forward."""
    real = timezone.now

    def _forward(**by):
        monkeypatch.setattr(timezone, "now", lambda: real() + dt.timedelta(**by))

    return _forward


def an_ask(late):
    """Somebody asked for Maria. Her name was due to go this many days ago."""
    community = CommunityFactory()
    need = NeedFactory(
        community=community,
        requester=MemberFactory(community=community),
        category=CategoryFactory(community=community),
        status="fulfilled",
    )
    need.on_behalf_of_name = "Maria Garcia"
    need.save()
    over = timezone.now() - dt.timedelta(days=NEED_PII_RETENTION_DAYS + late)
    Need.objects.filter(pk=need.pk).update(updated_at=over)
    return need


def a_case(world, late):  # noqa: F811
    """What Maria's case says was due to go this many days ago, and her name with it."""
    world.case.summary = "Sensitive family situation"
    world.case.save()
    over = timezone.now() - dt.timedelta(days=CASE_RETENTION_DAYS + late)
    CaseFile.objects.filter(pk=world.case.pk).update(status=CaseFile.STATUS_CLOSED, closed_at=over)
    return CaseFile.objects.get(pk=world.case.pk)


def a_hold(scope, placed, ended, **about):
    """A legal hold that was placed and that ended this many days ago."""
    now = timezone.now()
    hold = LegalHold.objects.create(scope=scope, reference="M-1", released_at=now - dt.timedelta(days=ended), **about)
    LegalHold.objects.filter(pk=hold.pk).update(placed_at=now - dt.timedelta(days=placed))


def says(row):
    """What is left of it."""
    what = {Need: "on_behalf_of_name", CaseFile: "summary", Person: "display_name"}[type(row)]
    return getattr(type(row).objects.get(pk=row.pk), what)


def look(*args):
    out = StringIO()
    call_command("retention", *args, stdout=out)
    return out.getvalue()


def test_what_is_due_this_week_goes_and_nobody_is_told(world):  # noqa: F811
    asks, case = [an_ask(1), an_ask(6)], a_case(world, 6)
    shred_aged_need_pii()
    shred_aged_cases()
    assert [says(ask) for ask in asks] == [None, None]
    assert not says(case) and not says(world.person)
    assert mail.outbox == []


def test_something_late_stops_it_before_anything_goes(steward):
    late, on_time = an_ask(8), an_ask(1)
    due = timezone.localtime(Need.objects.get(pk=late.pk).updated_at + dt.timedelta(days=NEED_PII_RETENTION_DAYS))
    said = shred_aged_need_pii()
    assert said.startswith("Nothing was erased"), said
    assert says(late) == says(on_time) == "Maria Garcia"
    [letter] = mail.outbox
    assert letter.to == ["steward@example.com"], "whoever runs the server, where we may write to them"
    assert f"1 ask that names somebody, due since {due:%b} {due.day}, {due.year}" in letter.body
    assert "manage.py retention" in letter.body and "Maria" not in letter.body
    row = AuditLog.objects.get(action="retention.paused")
    assert row.resource_id == late.pk and row.details == {"late": 1, "since": due.date().isoformat()}


def test_they_hear_of_it_once_a_week(clock):
    an_ask(8)
    told = []
    for days in (0, 1, 6, 7, 8):
        clock(days=days)
        shred_aged_need_pii()
        told.append(len(mail.outbox))
    assert told == [1, 1, 1, 2, 2]


def test_a_case_and_whoever_it_is_about_wait_too(world):  # noqa: F811
    case, ask = a_case(world, 8), an_ask(8)
    shred_aged_need_pii()
    assert shred_aged_cases().startswith("Nothing was erased")
    assert says(case) == "Sensitive family situation" and says(world.person) == "Maria Garcia"
    assert says(ask) == "Maria Garcia"
    assert "1 closed case, due since" in mail.outbox[1].body and "1 person" in mail.outbox[1].body, (
        "one letter for each"
    )
    assert len(mail.outbox) == 2


def test_a_name_that_was_left_behind_is_late_too(world):  # noqa: F811
    case = a_case(world, 8)
    shred_case_content(case)
    assert shred_aged_cases().startswith("Nothing was erased")
    assert says(world.person) == "Maria Garcia"


def test_somebody_is_due_when_their_last_case_is(world):  # noqa: F811
    """An empty one of hers closed a year before it."""
    case = a_case(world, 2)
    first = CaseFile.objects.create(
        community=world.community, subject_person=world.person, opened_by=world.coordinator, consent=world.consent
    )
    long_ago = timezone.now() - dt.timedelta(days=CASE_RETENTION_DAYS + 365)
    CaseFile.objects.filter(pk=first.pk).update(status=CaseFile.STATUS_CLOSED, closed_at=long_ago)
    shred_aged_cases()
    assert not says(case) and not says(world.person)
    assert mail.outbox == []


def test_a_clock_that_jumped_ahead_erases_nothing(world, clock):  # noqa: F811
    case, ask = a_case(world, 30 - CASE_RETENTION_DAYS), an_ask(30 - NEED_PII_RETENTION_DAYS)
    clock(days=8 * 365)
    shred_aged_need_pii()
    shred_aged_cases()
    assert says(case) == "Sensitive family situation" and says(world.person) == "Maria Garcia"
    assert says(ask) == "Maria Garcia"


def test_the_steward_looks_first_and_then_says_go(world):  # noqa: F811
    case, ask, on_time = a_case(world, 30), an_ask(40), an_ask(1)
    said = look()
    for words in (
        "2 asks that name somebody",
        "1 closed case",
        "1 person",
        "due since",
        "Nothing was erased",
        "--apply",
    ):
        assert words in said, (words, said)
    assert "Maria" not in said
    assert says(case) and says(world.person) and says(ask) and says(on_time)
    assert "2 aged needs" in look("--apply")
    assert not (says(case) or says(world.person) or says(ask) or says(on_time))
    assert "0 aged needs" in shred_aged_need_pii() and mail.outbox == []
    assert "Nothing is due" in look()


def test_a_hold_on_everything_holds_here_too(steward):
    ask = an_ask(30)
    call_command("legal_hold", "place", "--scope", "all", "--reference", "M-1", "--by", "steward", stdout=StringIO())
    assert "egal hold in force on everything" in look("--apply")
    assert says(ask) == "Maria Garcia"


def test_what_a_hold_keeps_is_not_late(steward):
    held, on_time = an_ask(30), an_ask(1)
    where = ("--scope", "need", "--id", str(held.pk))
    call_command("legal_hold", "place", *where, "--reference", "M-1", "--by", "steward", stdout=StringIO())
    shred_aged_need_pii()
    assert says(held) == "Maria Garcia" and says(on_time) is None
    assert mail.outbox == []


@pytest.mark.parametrize("scope", ["need", "community", "all"])
def test_a_hold_that_just_ended_stops_nobody_elses_erasing(scope):
    """What it kept is late because of the hold. Everybody else's day never moved."""
    kept = an_ask(35)
    about = {"need": {"need": kept}, "community": {"community": kept.community}, "all": {}}[scope]
    a_hold(scope, 60, 2, **about)
    on_time = an_ask(1)
    shred_aged_need_pii()
    assert says(on_time) is None and says(kept) is None
    assert mail.outbox == []


@pytest.mark.parametrize("scope", ["case", "person"])
def test_the_same_goes_for_a_case(world, scope):  # noqa: F811
    case = a_case(world, 35)
    a_hold(scope, 60, 2, **{scope: case if scope == "case" else world.person})
    shred_aged_cases()
    assert not says(case) and not says(world.person)
    assert mail.outbox == []


def test_a_hold_that_ended_long_ago_explains_nothing(steward):
    kept = an_ask(35)
    a_hold("need", 60, 8, need=kept)
    shred_aged_need_pii()
    assert says(kept) == "Maria Garcia" and len(mail.outbox) == 1


@pytest.mark.parametrize("scope", ["need", "community", "all"])
def test_a_hold_on_what_was_late_already_explains_nothing(steward, scope):
    """The letter comes, they hold it to be safe, look, and let go. Nobody has said yet that it may be erased."""
    late = an_ask(35)
    a_hold(scope, 2, 1, **{"need": {"need": late}, "community": {"community": late.community}, "all": {}}[scope])
    shred_aged_need_pii()
    assert says(late) == "Maria Garcia" and len(mail.outbox) == 1


@pytest.mark.parametrize("scope", ["case", "person", "all"])
def test_nor_for_a_case_that_was_late_already(world, scope):  # noqa: F811
    case = a_case(world, 35)
    a_hold(scope, 2, 1, **{"case": {"case": case}, "person": {"person": world.person}, "all": {}}[scope])
    shred_aged_cases()
    assert says(case) == "Sensitive family situation" and says(world.person) == "Maria Garcia"


@pytest.mark.parametrize("scope", ["need", "all"])
@pytest.mark.parametrize("days_over, left", [(6, None), (8, "Maria Garcia")])
def test_the_week_is_counted_to_the_day_it_was_placed(steward, scope, days_over, left):
    """Placed within the week, the hold made it late. Placed after it, it was late by itself."""
    ask = an_ask(35)
    a_hold(scope, 35 - days_over, 1, **({"need": ask} if scope == "need" else {}))
    shred_aged_need_pii()
    assert says(ask) == left


def test_the_letter_says_what_to_look_at_and_what_each_answer_means(steward):
    an_ask(35)
    shred_aged_need_pii()
    letter = mail.outbox[0]
    assert letter.subject == "The board stopped before erasing, and needs you to look"
    for words in (
        "Nothing was erased",
        "Is that right?",
        "No: then its clock is wrong",
        "There is no undo",
        "this week",
    ):
        assert words in letter.body, words

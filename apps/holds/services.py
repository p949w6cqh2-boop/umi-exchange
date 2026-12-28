"""The questions every deletion path asks before it destroys anything (docs/specs/legal-hold.md).

Each returns a filter the caller EXCLUDES, so a sweep stays one query and a held record is simply
never selected. With no active hold, all of these are empty and nothing changes. A caller may hand over
other `holds` than the active ones, to ask what those keep or kept.
"""

from django.db.models import Q

from .models import LegalHold


def active():
    return LegalHold.objects.filter(released_at__isnull=True)


def everything_held():
    """A hold of scope ALL is in force: every automated deletion must stop."""
    return active().filter(scope=LegalHold.SCOPE_ALL).exists()


def held_cases_q(holds=None):
    """Q matching CaseFile rows covered by an active hold (by case, person or community)."""
    holds = active() if holds is None else holds
    return (
        Q(pk__in=holds.filter(scope=LegalHold.SCOPE_CASE).values("case"))
        | Q(subject_person__in=holds.filter(scope=LegalHold.SCOPE_PERSON).values("person"))
        | Q(community__in=holds.filter(scope=LegalHold.SCOPE_COMMUNITY).values("community"))
    )


def held_persons_q(holds=None):
    """Q matching Person rows covered by an active hold: the person themself, the community their
    record was made in, or any held case about them (a case's evidence includes who it is about)."""
    from apps.casework.models import CaseFile

    holds = active() if holds is None else holds
    return (
        Q(pk__in=holds.filter(scope=LegalHold.SCOPE_PERSON).values("person"))
        | Q(created_in_community__in=holds.filter(scope=LegalHold.SCOPE_COMMUNITY).values("community"))
        | Q(pk__in=CaseFile.objects.filter(held_cases_q(holds)).values("subject_person"))
    )


def person_is_held(person):
    from apps.people.models import Person

    return everything_held() or Person.objects.filter(held_persons_q(), pk=person.pk).exists()


def held_needs_q(holds=None):
    """Q matching Need rows covered by an active hold (by need or community)."""
    holds = active() if holds is None else holds
    return Q(pk__in=holds.filter(scope=LegalHold.SCOPE_NEED).values("need")) | Q(
        community__in=holds.filter(scope=LegalHold.SCOPE_COMMUNITY).values("community")
    )


def need_is_held(need):
    from apps.needs.models import Need

    return everything_held() or Need.objects.filter(held_needs_q(), pk=need.pk).exists()


def held_reports_q():
    """Q matching reports in a community covered by an active hold: what a deleted post said is evidence too."""
    return Q(community__in=active().filter(scope=LegalHold.SCOPE_COMMUNITY).values("community"))


def report_is_held(report):
    from apps.moderation.models import Flag

    return everything_held() or Flag.objects.filter(held_reports_q(), pk=report.pk).exists()

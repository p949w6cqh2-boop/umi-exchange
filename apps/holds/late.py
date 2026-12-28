"""The board erases old details by itself, every day, so nothing it finds should have been due for long.

When something has, the server's clock or a setting may be wrong, or the job stood still, and what is erased never
comes back. So a sweep asks here first. With anything more than a week late it erases nothing, and whoever runs the
server hears of it once a week, until they have looked (`manage.py retention`).

What a legal hold kept is late because of the hold. So for the week after one ended, that is no reason to stop: it
would keep everybody else's details past their day. What was late already when the hold was placed still is one.
"""

from collections.abc import Callable
from datetime import timedelta
from typing import NamedTuple

from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.formats import date_format

from apps.accounts.superusers import tell_superusers
from apps.audit.models import AuditLog
from apps.audit.services import emit

from .models import LegalHold

LATE = timedelta(days=7)
PAUSED = "retention.paused"


class Due(NamedTuple):
    """What a sweep hands over: what to call one of them and several, the rows, each with the moment it was `due` to
    go, and the question which of them some holds keep (apps/holds/services.py)."""

    one: str
    many: str
    rows: QuerySet
    held: Callable


def _day(moment):
    return date_format(timezone.localtime(moment), "M j, Y")


def waiting(*kinds, longer_than=timedelta(0)):
    """What is due, for longer than this: of each kind the first row, how many, and both in words."""
    for one, many, rows, _ in kinds:
        rows = rows.filter(due__lt=timezone.now() - longer_than).order_by("due")
        first, count = rows.first(), rows.count()
        if first:
            yield first, count, f"{count} {one if count == 1 else many}, due since {_day(first.due)}"


def _without_what_it_kept(kind, hold):
    """The same rows, but for those that got late because of this hold: it kept them, and they weren't late before."""
    its_doing = Q(due__gte=hold.placed_at - LATE)
    if hold.scope != LegalHold.SCOPE_ALL:
        its_doing &= kind.held(LegalHold.objects.filter(pk=hold.pk))
    return kind._replace(rows=kind.rows.exclude(its_doing))


def stop(*kinds):
    """What a sweep answers instead of erasing, or nothing when it may go on."""
    for hold in LegalHold.objects.filter(released_at__gt=timezone.now() - LATE):
        kinds = [_without_what_it_kept(kind, hold) for kind in kinds]
    late = list(waiting(*kinds, longer_than=LATE))
    if not late:
        return ""
    _tell(late)
    return "Nothing was erased. More than a week late: " + "; ".join(words for _, _, words in late)


def _tell(late):
    # A little less than a week, because no two days' sweeps start in the same second.
    lately = AuditLog.objects.filter(action=PAUSED, timestamp__gt=timezone.now() - timedelta(days=6, hours=12))
    if lately.filter(resource_type__in=[type(first).__name__.lower() for first, _, _ in late]).exists():
        return
    for first, count, _ in late:
        emit(PAUSED, first, details={"late": count, "since": timezone.localtime(first.due).date().isoformat()})
    found = "\n".join(f"  {words}" for _, _, words in late)
    tell_superusers(
        "The board stopped before erasing, and needs you to look",
        "Nothing was erased, and nothing will be until you've looked. This can wait until after breakfast.\n\n"
        "The board erases old details by itself: a name in an ask a year after it's over, and what a case says seven "
        "years after it closes. It looks every day, so nothing should wait long. Today it found something that was due "
        f"more than a week ago:\n\n{found}\n\n"
        f"The server thinks today is {_day(timezone.now())}. Is that right?\n\n"
        "No: then its clock is wrong. Don't erase anything until that is fixed.\n"
        "Yes: then the board probably stood still for a while, or somebody changed how long things are kept.\n\n"
        "To see what is waiting: python manage.py retention\n"
        "To erase it, once you've looked: python manage.py retention --apply\n"
        "There is no undo. But these people were promised an end date, so please look this week.\n\n"
        "Reciprocal Aid Network",
    )

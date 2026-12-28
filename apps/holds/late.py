"""The board erases old details by itself, every day, so nothing it finds should have been due for long.

When something has, the server's clock or a setting may be wrong, or the job stood still, and what is erased never
comes back. So a sweep asks here first. With anything more than a week late it erases nothing, and whoever runs the
server hears of it once a week, until they have looked (`manage.py retention`).

A sweep hands over (one, many, rows): what to call one of them and several, and the rows, each with the moment it was
`due` to go.
"""

from datetime import timedelta

from django.utils import timezone
from django.utils.formats import date_format

from apps.accounts.superusers import tell_superusers
from apps.audit.models import AuditLog
from apps.audit.services import emit

LATE = timedelta(days=7)
PAUSED = "retention.paused"


def _day(moment):
    return date_format(timezone.localtime(moment), "M j, Y")


def waiting(*kinds, longer_than=timedelta(0)):
    """What is due, for longer than this: of each kind the first row, how many, and both in words."""
    for one, many, rows in kinds:
        rows = rows.filter(due__lt=timezone.now() - longer_than).order_by("due")
        first, count = rows.first(), rows.count()
        if first:
            yield first, count, f"{count} {one if count == 1 else many}, due since {_day(first.due)}"


def stop(*kinds):
    """What a sweep answers instead of erasing, or nothing when it may go on."""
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
        "Erasing is paused on the Reciprocal Aid Network",
        "The board erases old details by itself: a name in an ask a year after it's over, and what a case says seven "
        "years after it closes. It looks every day, so nothing should wait long.\n\n"
        f"Today it found something that was due more than a week ago, so it stopped and erased nothing:\n\n{found}\n\n"
        f"The server's clock may be wrong (it says {_day(timezone.now())}), or the board stood still for a while, or a "
        "legal hold just ended.\n\n"
        "To see what is waiting: python manage.py retention\n"
        "To erase it, once you've looked: python manage.py retention --apply\n\nReciprocal Aid Network",
    )

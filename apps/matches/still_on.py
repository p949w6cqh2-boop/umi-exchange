"""A month after two neighbors both said yes, they are asked whether it is done (key 699, the founder's call).

Nothing ends a match like that by itself, so one that everybody forgot stayed on for good, and so did how to reach
each other. Only the two of them can answer. It is never closed for them: a lift every Tuesday is still going on.

Their pages work the question out each time they open. The daily job (tasks.py) only sends the notice, one for each
time of asking, so if the job ever stops, the question is still there.
"""

import logging
from datetime import timedelta

from django.db.models import Q
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from apps.notifications.adapter import NotificationAdapter

from .models import Match
from .waiting import with_helper

logger = logging.getLogger(__name__)

ASK_AFTER = timedelta(days=30)  # the pages say "a month"


def is_it_done(matches):
    """Of these, the ones to ask about: a month has gone by since both said yes, or since one of them last said
    "not yet"."""
    return matches.annotate(since=Coalesce("not_yet_at", "accepted_at")).filter(
        status="accepted", since__lte=timezone.now() - ASK_AFTER
    )


def is_it_done_for(member):
    """The ones in their community that this member can answer for, the longest first."""
    return (
        is_it_done(with_helper(Match.objects.filter(need__community_id=member.community_id)))
        .filter(Q(need__requester=member) | Q(helper_id=member.pk))
        .select_related("need")
        .order_by("since", "pk")
    )


def not_yet(match) -> bool:
    """One of the two says it isn't done yet, and that answers for both. False when nobody was being asked: the
    other one may have answered a moment ago. One statement decides it."""
    return bool(is_it_done(Match.objects.filter(pk=match.pk)).update(not_yet_at=timezone.now(), asked_if_done_at=None))


def ask_the_two() -> int:
    """The notice, to both of them. Returns how many matches it asked about.

    It never depends on a block, because one of them would learn of it, and it names nobody.
    """
    asked = 0
    waiting = Match.objects.filter(asked_if_done_at__isnull=True)
    due = is_it_done(waiting.filter(need__community__is_active=True)).select_related(
        "need__requester__user", "need__community", "offer__offerer__user", "proposed_by__user"
    )
    for match in due:
        # Written down before it goes, and by one statement that asks the rule again: two runs at once send one
        # notice, and one that was cut short never sends a second.
        if not is_it_done(waiting.filter(pk=match.pk)).update(asked_if_done_at=timezone.now()):
            continue
        asked += 1
        for person in (match.need.requester, match.helper_member):
            if not (person.is_active and person.user.is_active):
                continue
            try:
                NotificationAdapter.send(
                    person.user,
                    "match_accepted",
                    f"Is '{match.need.title}' done?",
                    f"You both said yes on {match.said_yes_on}. If it's done, say so on the match page. If not, "
                    "there's no rush. And if it isn't going to happen, you can cancel it there.",
                    link=reverse("match-detail", args=[match.need.community.slug, match.pk]),
                    letter="is_it_done",
                )
            except Exception:  # one notice that can't go out must not stop the others
                logger.exception("asking whether a match is done failed")
    return asked

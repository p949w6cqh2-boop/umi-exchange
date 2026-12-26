"""
§10.6 — expire stale match proposals (django-q2, daily).

Opt-in per community: an admin sets
    community.settings["match_expiry_days"] = 14
and proposals older than that window flip to "expired" with an audit row
and a notification to both neighbors, and to a coordinator who paired them.
Communities without the key are never touched. Register once:

    python manage.py shell -c "from apps.matches.tasks import register_schedule; register_schedule()"

The same run asks two neighbors who both said yes a month ago whether it is done (still_on.py, key 699), in every
community. It is here because the schedule on a live site names this function: a second job would send nothing until
somebody registered it.

Field names follow the Lake 1 model (need, proposed_by, proposed_at,
status) — if yours drifted, the tests in
apps/casework/tests/test_s10_improvements.py will fail first and loudest.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.audit.services import emit
from apps.matches.endings import tell_it_closed_early
from apps.matches.models import Match
from apps.matches.still_on import ask_the_two

logger = logging.getLogger(__name__)

SETTING_KEY = "match_expiry_days"


def expire_stale_proposals() -> int:
    """Returns the number of proposals expired in this run. Idempotent:
    a second run finds nothing still in 'proposed'. Then asks about the agreed ones."""
    from apps.communities.models import Community

    expired = 0
    for community in Community.objects.filter(is_active=True).iterator():
        days = (community.settings or {}).get(SETTING_KEY)
        try:
            days = int(days)
        except (TypeError, ValueError):
            continue  # opt-in only; absent/invalid setting = untouched
        if days <= 0:
            continue

        cutoff = timezone.now() - timedelta(days=days)
        stale_ids = list(
            Match.objects.filter(status="proposed", proposed_at__lt=cutoff, need__community=community).values_list(
                "pk", flat=True
            )
        )

        for pk in stale_ids:
            with transaction.atomic():
                match = (
                    Match.objects.select_for_update(of=("self",))
                    .select_related("need__requester__user", "offer__offerer__user", "proposed_by__user")
                    .filter(pk=pk)
                    .first()
                )
                if match is None or match.status != "proposed":
                    continue  # accepted/cancelled while we were sweeping
                match.status = "expired"
                match.save(update_fields=["status"])

                # Federation (Stage C2): the peer event commits with the
                # expiry (a lost event would strand the mirror) — no-op for
                # local matches or when the flag is off.
                from apps.federation.outbox import queue_match_event

                queue_match_event(match, "expired")

            emit("match.expired", match, details={"after_days": days})

            # Both of them were waiting on it, and so was a coordinator who paired them. Only the one who
            # proposed it used to hear, and never by email (key 608).
            two = {match.need.requester, match.helper_member}
            waited = f"It went {days} day{'' if days == 1 else 's'} without a yes from both of"
            for person in two | {match.proposed_by}:
                try:
                    tell_it_closed_early(
                        match,
                        person,
                        f"The match on '{match.need.title}' has run out",
                        f"{waited} {'you' if person in two else 'them'}.",
                        kind="match_expired",
                        ask_again=True,
                    )
                except Exception:  # notifications must never break the sweep
                    logger.exception("match expiry notification failed")
            expired += 1

    ask_the_two()
    return expired


def register_schedule():
    from django_q.models import Schedule

    Schedule.objects.update_or_create(
        name="matches-expiry-sweep",
        defaults={"func": "apps.matches.tasks.expire_stale_proposals", "schedule_type": Schedule.DAILY, "repeats": -1},
    )

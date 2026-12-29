"""
Need expiration task — runs hourly via Django-Q2.
UMI Protocol Section 4.1: Needs past expiration with no accepted match are expired.
CRITICAL: Needs with at least one accepted match MUST NOT expire.

Register once (mirrors apps/casework, apps/matches, apps/federation):
    python manage.py shell -c "from apps.needs.tasks import register_schedule; register_schedule()"
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import emit
from apps.notifications.adapter import NotificationAdapter

from .models import Need
from .ran_out import QUESTION, what_happened, where_to_look


def expire_stale_needs():
    """Expire open needs past their expiration date (without accepted matches). The asker is told, and so is
    each neighbor whose offer of help was still waiting for an answer."""
    from apps.matches.endings import tell_it_closed_early

    now = timezone.now()
    # Candidates are listed as ids, then each row is locked and re-checked below.
    # The sweep sends a notification per need, so minutes can pass between this
    # query and a late row — blind-writing 'expired' on the stale candidate set
    # overwrote needs accepted or reposted in that window, orphaning an accepted
    # match and telling the requester their need expired while a neighbor was on
    # the way. Same lock-and-recheck shape as apps/matches/tasks.py.
    candidate_ids = list(
        Need.objects.filter(
            status="open",
            expires_at__lt=now,
        )
        .exclude(
            matches__status="accepted"  # Protocol Section 4.1: MUST NOT expire with accepted match
        )
        .values_list("pk", flat=True)
    )

    count = 0
    for pk in candidate_ids:
        with transaction.atomic():
            # .first(), not .get(): a need deleted while the sweep runs (it takes minutes) is skipped;
            # DoesNotExist stopped every expiry after it until the next hour (2026-10 bug hunt, L38).
            need = Need.objects.select_for_update().filter(pk=pk).first()
            if (
                need is None
                or need.status != "open"
                or need.expires_at is None
                or need.expires_at >= now
                or need.matches.filter(status="accepted").exists()
            ):
                continue  # accepted, reposted or already closed while we swept

            need.status = "expired"
            need.save(update_fields=["status", "updated_at"])

            # Expire proposed matches individually so each leaves an audit entry
            # (§8.3) — was a silent bulk .update() that bypassed the audit trail.
            # Through the state machine, in pk order, under the need lock (Need, then Match, the
            # order MatchUpdateView now takes too). transition_to re-reads each row under its own
            # lock, so a match cancelled or accepted a moment ago is left as it is instead of
            # being overwritten to 'expired' (2026-10 bug hunt).
            closed = []
            for m in need.matches.filter(status="proposed").order_by("pk"):
                try:
                    m.transition_to("expired")
                except ValidationError:  # TransitionConflict subclasses it: the match moved meanwhile
                    continue
                emit("match.expired", m, details={"reason": "need_expired"})
                closed.append(m)

            AuditLog.log(None, "update", "need", need.id, details={"status": ["open", "expired"]})

        # Notify the requester outside the row lock: the send is synchronous, and
        # holding a lock across it is what made the stale-candidate window wide.
        # Not someone who left: the link would 404 for them (bug hunt #8).
        if need.requester.is_active:
            NotificationAdapter.send(
                need.requester.user,
                "need_expired",
                f"Your ask '{need.title}' has run out",
                f"{what_happened(need)} {QUESTION} You can post it again.".strip(),
                link=where_to_look(need),
                letter="ask_ran_out",
            )
        for m in closed:
            tell_it_closed_early(
                m,
                m.helper_member,
                f"The ask '{need.title}' has run out",
                "It ran out before you both said yes.",
                kind="match_expired",
            )
        count += 1

    return f"Expired {count} needs"


def register_schedule():
    """Register the hourly need-expiry sweep (H-3). expire_stale_needs existed
    and was tested but nothing scheduled it, unlike every sibling task module —
    so no deployment ran it and past-due needs stayed 'open' forever. HOURLY
    matches the module docstring's stated cadence."""
    from django_q.models import Schedule

    Schedule.objects.update_or_create(
        name="needs-shred-aged-pii",
        defaults={
            "func": "apps.needs.tasks.shred_aged_need_pii",
            "schedule_type": Schedule.DAILY,
            "repeats": -1,
        },
    )
    Schedule.objects.update_or_create(
        name="needs-expire-stale",
        defaults={
            "func": "apps.needs.tasks.expire_stale_needs",
            "schedule_type": Schedule.HOURLY,
            "repeats": -1,
        },
    )
    # Offers expire on the same cadence (spec §10.6; 2026-10 bug hunt, L28). Registered here so the
    # step every deployment already runs picks it up.
    Schedule.objects.update_or_create(
        name="offers-expire-stale",
        defaults={
            "func": "apps.offers.tasks.expire_stale_offers",
            "schedule_type": Schedule.HOURLY,
            "repeats": -1,
        },
    )


# Retention policy (Jasiah Williams's yes, 2026-07-11): terminal needs keep their
# encrypted on-behalf-of name for one year, then it is crypto-shredded.
NEED_PII_RETENTION_DAYS = 365


def names_due():
    """The asks whose name for somebody else is due to go, for apps/holds/late.py."""
    from datetime import timedelta

    from django.db.models import DateTimeField, ExpressionWrapper, F, Q

    from apps.holds.late import Due
    from apps.holds.services import held_needs_q

    kept_for = timedelta(days=NEED_PII_RETENTION_DAYS)
    rows = (
        Need.objects.filter(status__in=("fulfilled", "closed", "expired"), updated_at__lt=timezone.now() - kept_for)
        .filter(Q(on_behalf_of__isnull=False) | Q(on_behalf_of_dek__isnull=False))
        .exclude(held_needs_q())
        .annotate(due=ExpressionWrapper(F("updated_at") + kept_for, output_field=DateTimeField()))
    )
    return [Due("ask that names somebody", "asks that name somebody", rows, held_needs_q)]


def shred_aged_need_pii(looked=False):
    """Null BOTH envelope columns on aged terminal needs.

    Nulling ciphertext and DEK together (not DEK alone) keeps reads returning
    None instead of the fail-loud ciphertext-without-DEK state, and keeps
    `migrate_on_behalf_envelope --verify`'s unreadable count at zero.
    Idempotent: a shredded row matches neither column. Each row is
    audited (§8.3) with PII-free details.

    Either column marks a name to shred: a legacy direct-KEK row has ciphertext
    and no DEK, and a filter on the DEK alone never reached it (2026-10 bug
    hunt, L15).

    With something more than a week late it erases nothing, unless somebody has `looked` (apps/holds/late.py).
    """
    from apps.holds.late import stop
    from apps.holds.services import everything_held
    from apps.moderation.services import forget_closed_copies

    if everything_held():  # legal hold on everything (docs/specs/legal-hold.md)
        return "Legal hold in force on everything: no need was shredded"
    forget_closed_copies()  # a deleted post's copy that a hold kept past its report, once the hold ends
    due = names_due()
    if not looked and (why_not := stop(*due)):
        return why_not
    count = 0
    for need in due[0].rows:
        Need.objects.filter(pk=need.pk).update(on_behalf_of=None, on_behalf_of_dek=None)
        emit("need.pii_shredded", need, details={"policy": f"retention_{NEED_PII_RETENTION_DAYS}d"})
        count += 1
    return f"Shredded on-behalf-of PII for {count} aged needs"

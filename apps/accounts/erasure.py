"""Erase one account (the privacy page: "If you ask us to erase you"; his key 467, 2026-12-23).

The page promised this and only a casework Person could be erased: a sign-up's name, email, phone,
ZIP and posts had no way out. This closes the account and empties every field the person filled in.
Rows stay, so other people's history still adds up: a match says a ride was given, not by whom.

The account leaves each community first (apps/moderation/services.py), which cancels open matches
and tells the other neighbor. Then the words go. It refuses, changing nothing, under a legal hold,
for a staff account, for a community's only admin, or while a case about the person is open.

What it does not reach, on purpose or not yet: what someone ELSE wrote about them (a report, a
closed case's audit row), words another neighbor typed that happen to name them, a case note they
wrote as a coordinator, a page they wrote for the community, and copies another UMI server holds.
Backups still hold it all until they age out.
"""

import re

from django.contrib.admin.models import LogEntry
from django.db import transaction
from django.db.models import Q

from apps.audit.services import emit

ERASED_NAME = "Former neighbor"
ERASED_TITLE = "Erased post"


class AccountErasureRefusedError(Exception):
    """Nothing was erased; the message says why."""


def _check(user, members, needs):
    from apps.holds.models import LegalHold
    from apps.holds.services import active, everything_held, held_needs_q

    if user.is_staff or user.is_superuser:
        raise AccountErasureRefusedError("This is a staff account. Take its staff access away first.")
    held = active().filter(scope=LegalHold.SCOPE_COMMUNITY, community__in=[m.community_id for m in members])
    if everything_held() or held.exists() or needs.filter(held_needs_q()).exists():
        raise AccountErasureRefusedError("This account is under a legal hold; nothing was erased.")
    for member in members:
        if member.is_last_active_admin:
            raise AccountErasureRefusedError(
                f"They are the only admin of {member.community.name}. Make someone else an admin first."
            )


def _scrub_notices(members, names, titles):
    """Notices already sent to OTHER people in the same communities quote names and post titles."""
    from apps.notifications.models import Notification

    swaps = [(t, ERASED_TITLE) for t in titles] + [(n, ERASED_NAME) for n in names]
    swaps = sorted({s for s in swaps if s[0] and s[0] != s[1]}, key=lambda s: -len(s[0]))
    if not swaps:
        return
    pattern = re.compile("|".join(rf"(?<!\w){re.escape(old)}(?!\w)" for old, _ in swaps))
    new = dict(swaps)
    for slug in {m.community.slug for m in members}:
        for note in Notification.objects.filter(link__startswith=f"/c/{slug}/").iterator():
            title, body = (pattern.sub(lambda m: new[m.group(0)], text) for text in (note.title, note.body))
            if (title, body) != (note.title, note.body):
                Notification.objects.filter(pk=note.pk).update(title=title[:200], body=body)


def plan(user):
    """What an erasure would touch, as counts. Reads only; raises if it would be refused."""
    from apps.communities.models import Member
    from apps.needs.models import Need
    from apps.offers.models import Offer

    members = list(Member.objects.filter(user=user).select_related("community"))
    needs = Need.objects.filter(requester__in=members)
    _check(user, members, needs)
    return {
        "memberships": len(members),
        "needs": needs.count(),
        "offers": Offer.objects.filter(offerer__in=members).count(),
        "notices": user.notifications.count(),
    }


def erase_account(user, *, by=None):
    """Erase the account. Returns the audited counts. Raises AccountErasureRefusedError."""
    from apps.accounts.models import RecoveryCredential, User
    from apps.communities.models import Member
    from apps.consent.models import Consent
    from apps.households.models import Household
    from apps.matches.models import Match
    from apps.moderation.models import Block, Flag
    from apps.moderation.services import leave_community
    from apps.needs.models import Need
    from apps.offers.models import Offer
    from apps.people.erasure import ErasureRefusedError, shred_person
    from apps.people.models import Person
    from apps.tags.models import MemberTag

    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        counts = plan(user)
        members = list(Member.objects.filter(user=user).select_related("community"))
        needs, offers = Need.objects.filter(requester__in=members), Offer.objects.filter(offerer__in=members)
        need_ids, offer_ids = list(needs.values_list("pk", flat=True)), list(offers.values_list("pk", flat=True))
        person = Person.objects.filter(linked_user=user).first()
        if person is not None:
            try:
                shred_person(person)
            except ErasureRefusedError as exc:
                raise AccountErasureRefusedError(str(exc)) from exc
        for member in members:
            leave_community(member)

        # After leaving: that sends notices which quote a post's title.
        names = [m.display_name for m in members] + [user.username]
        titles = [*needs.values_list("title", flat=True), *offers.values_list("title", flat=True)]
        _scrub_notices(members, names, titles)

        blank = {"title": ERASED_TITLE, "description": "", "neighborhood": "", "custom": {}, "moderation_hidden": True}
        needs.update(on_behalf_of=None, on_behalf_of_dek=None, **blank)
        offers.update(availability={}, **blank)
        # A note on a match is between the two of them, so it goes whoever typed it.
        Match.objects.filter(Q(need__in=need_ids) | Q(offer__in=offer_ids) | Q(proposed_by__in=members)).update(
            notes="", custom={}
        )
        Flag.objects.filter(reporter__in=members).update(detail="")
        Block.objects.filter(blocker__in=members).update(reason="")
        MemberTag.objects.filter(member__in=members).update(evidence_note="", rejection_reason="")
        Consent.objects.filter(participant=user).update(custom={})
        user.notifications.all().delete()
        user.recovery_credentials.all().delete()
        RecoveryCredential.objects.filter(issued_by__in=members).update(issued_by_label="")
        # A household named by them, with nobody else in it, is theirs alone.
        Household.objects.filter(created_by=user).exclude(
            pk__in=Member.objects.exclude(user=user).filter(household__isnull=False).values("household")
        ).update(name="")
        Member.objects.filter(user=user).update(
            display_name=ERASED_NAME, notification_prefs={}, household=None, is_active=False
        )
        # Django's admin log keeps a printed copy of each object it touched.
        ids = [str(pk) for pk in (user.pk, *(m.pk for m in members), *need_ids, *offer_ids)]
        LogEntry.objects.filter(object_id__in=ids).update(object_repr="Erased", change_message="")

        user.username = f"erased-{user.pk.hex}"
        user.email, user.phone, user.postal_code = None, "", None
        user.first_name = user.last_name = ""
        user.email_notifications = user.is_active = False
        user.email_confirmed_at = user.phone_confirmed_at = None
        user.set_unusable_password()  # and with it, every signed-in session
        user.save()
        emit("account.erased", user, user=by, details=counts)
    return counts

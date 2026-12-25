"""Member moderation logic, kept thin so views stay small.

Coordinator removal must be *durable* (a removed member can't rejoin on the
same code), *reversible* (reinstate, never a delete — keyring: archive > delete),
and *complete* (their content leaves the board and their in-flight matches are
cancelled). Every action is audited (§8.3) with PII-free details.
"""

from typing import NamedTuple

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import get_text_list

from apps.audit.services import emit


def coordinators_who_read(community, *, about=None):
    """Who is told of a report and can open it: every coordinator who can sign in, but never the one
    it is about (founder's key 598)."""
    from apps.communities.models import Member

    serving = Member.objects.filter(
        community=community, is_active=True, user__is_active=True, role__in=("coordinator", "admin")
    )
    return serving.exclude(pk=about.pk if about else None).select_related("user").order_by("display_name", "pk")


def person_behind(target_type, target):
    """Who a report on this is about: the person, or whoever posted it. Nobody for a page, which several
    coordinators write, edit and publish, and nobody for a match."""
    owner = {"member": lambda: target, "need": lambda: target.requester, "offer": lambda: target.offerer}
    return owner[target_type]() if target_type in owner else None


class ReportRoute(NamedTuple):
    """Where a report would go, in the words the form shows before anyone writes one."""

    readers: list
    note: str = ""
    outside: str = ""


def report_route(community, target_type, *, about=None, reporter=None):
    """Who would read a report about `about`. No readers means no report: the form is not shown, and one
    sent from an old page is refused with these same words.

    A report on somebody who doesn't coordinate needs no explaining, so it gets none.
    """
    readers = list(coordinators_who_read(community, about=about))
    contact = community.concerns_contact
    if not readers:
        if about and about.is_active and about.is_coordinator:
            note = (
                f"{about.display_name} is the only coordinator here, "
                "so nobody else on this site would read a report about them."
            )
        else:
            note = "Nobody is coordinating here right now, so nobody would read a report."
        return ReportRoute([], note, f"You can go to: {contact}" if contact else "Please talk to someone you trust.")
    if target_type == "page":
        note = "The coordinators here write these pages, and they are the ones who will read this."
    elif about and about.is_active and about.is_coordinator:
        others = [r.display_name for r in readers if r != reporter]
        if not others:
            who = "Nobody else here"
        elif len(others) > 3:
            who = f"The other {len(others)} coordinators"
        else:
            who = get_text_list(others, "and")
        note = (
            f"{about.display_name} coordinates here. They won't be told about your report, "
            f"and the reports page won't show it to them. {who} will read it. "
            "Whoever runs this site's server could still look it up."
        )
    else:
        return ReportRoute(readers)
    return ReportRoute(readers, note, f"You can also go to: {contact}" if contact else "")


def keep_copies(target_type, post):
    """`post` is about to be deleted: what it said stays with each open report a neighbor made about it.

    Only there, and only until that report is closed (founder's key 599). Nothing is kept of a post
    nobody reported. Call it inside the delete's transaction, with the post's row locked."""
    from .models import Flag

    # Never on_behalf_of_name: the person an ask was for did not write it.
    Flag.objects.filter(target_type=target_type, target_id=post.pk, status="open", reporter__isnull=False).update(
        kept={
            "title": post.title,
            "description": post.description,
            "category": post.category.name,
            "area": post.neighborhood,
            "posted": date_format(timezone.localtime(post.created_at), "M j, Y"),
        }
    )


def forget_closed_copies():
    """A copy a legal hold kept when its report was closed goes once no hold covers it. Daily, with the
    needs' own sweep (apps/needs/tasks.py). Returns how many went."""
    from apps.holds.services import held_reports_q

    from .models import Flag

    return Flag.objects.exclude(status="open").filter(kept__isnull=False).exclude(held_reports_q()).update(kept=None)


def review_note(subject):
    """What the poster is told when a listed word flagged their text: the UI narrates its own
    restraint and names who will see it (voice rule 4)."""
    return f"{subject} uses a word on this community's review list, so a coordinator will take a look."


def flag_listed_words(target, target_type, *texts, author, request=None):
    """Put a saved post that uses a review-list word in front of the coordinators.

    The word list never refuses (founder's decision, 2026-10-12): help requests need those
    words. The post stays up, and an automatic flag (no reporter) joins the review queue; one
    open automatic flag per target, so a second note on the same match does not pile on.
    Every coordinator but the author is told, as for a member's report. Returns the listed
    word the text used (whether or not a new flag was needed), or None.
    """
    from apps.communities.validators import find_listed_word
    from apps.notifications.adapter import NotificationAdapter

    from .models import Flag

    word = find_listed_word(*texts)
    if word is None:
        return None
    community = author.community
    try:
        # Inner atomic block: a duplicate's rollback stays contained instead of poisoning
        # the caller's transaction.
        with transaction.atomic():
            flag = Flag.objects.create(
                community=community,
                reporter=None,
                target_type=target_type,
                target_id=target.pk,
                reason="word_list",
                detail=word,
            )
    except IntegrityError:
        return word  # already waiting in the queue
    emit("flag.created", flag, request=request, details={"target_type": target_type, "automatic": True})
    for coordinator in coordinators_who_read(community, about=author):
        NotificationAdapter.send(
            coordinator.user,
            "flag_received",
            "A post needs a look",
            "Something on the board uses a word on the review list.",
            link=f"/c/{community.slug}/moderation/",
        )
    return word


def is_blocked_between(member_a, member_b):
    """True if either neighbor has blocked the other. Enforcement is symmetric:
    a single directed Block stops interaction both ways."""
    from .models import Block

    return Block.objects.filter(Q(blocker=member_a, blocked=member_b) | Q(blocker=member_b, blocked=member_a)).exists()


def has_blocked(member, other):
    """Whether `member` made a block on `other`. Only ever said to `member`: the other person is not told."""
    return member.blocks_made.filter(blocked=other).exists()


def blocked_member_ids(member):
    """The set of Member ids `member` is blocked-with, in either direction.
    Used to filter feeds and lists in one query rather than per-row checks."""
    from .models import Block

    made = Block.objects.filter(blocker=member).values_list("blocked_id", flat=True)
    got = Block.objects.filter(blocked=member).values_list("blocker_id", flat=True)
    return set(made) | set(got)


def left_out_for(member):
    """Whose posts the home page and the lists of who could help whom leave out for `member`: everyone they
    share a block with. A coordinator keeps the whole board (the founder's call, 2026-10-13, L1), so for them it
    is only whoever they blocked themselves: what those lists say has to agree with the board they see."""
    if member.is_coordinator:
        return set(member.blocks_made.values_list("blocked_id", flat=True))
    return blocked_member_ids(member)


def _cancel(matches, statuses):
    """Cancel each of these that is still in one of `statuses`, and return the ones it cancelled.

    Cancelling from accepted re-opens the counterpart's need or offer (Match.transition_to).
    Each match is locked Need first, the order MatchUpdateView and the hourly sweep take, and
    re-read under its lock: the ids were listed before the loop, so a match fulfilled or
    cancelled in between is left alone, not rewritten. (of=("self",): select_related pulls
    the nullable offer in as an outer join, and Postgres refuses FOR UPDATE on its nullable
    side.) Call it inside a transaction.
    """
    from apps.federation import outbox
    from apps.matches.models import Match
    from apps.needs.models import Need

    in_flight = list(matches.filter(status__in=statuses).order_by("pk").values_list("pk", "need_id"))
    cancelled = []
    for pk, need_id in in_flight:
        Need.objects.select_for_update().get(pk=need_id)
        match = Match.objects.select_for_update(of=("self",)).select_related("need", "offer").get(pk=pk)
        if match.status not in statuses:
            continue
        match.transition_to("cancelled")
        # A federated match tells its peer and arms the contact-retention shred; a no-op for a
        # local match or with federation off (2026-10 bug hunt #17).
        outbox.queue_match_event(match, "cancelled")
        cancelled.append(match)
    return cancelled


def _cancel_in_flight_matches(member):
    """Cancel every proposed or accepted match `member` is a party to, and return them. Inside a transaction."""
    from apps.federation import mirror, outbox
    from apps.federation.models import FederatedMatch
    from apps.matches.models import Match

    theirs = Q(need__requester=member) | Q(offer__offerer=member) | Q(proposed_by=member)
    cancelled = _cancel(Match.objects.filter(theirs), ("proposed", "accepted"))
    # Where they are the helper on another instance's ask, ask that authority to cancel.
    for fmatch in FederatedMatch.objects.filter(role="mirror", offer__offerer=member).exclude(
        mirror_status__in=mirror.MIRROR_TERMINAL
    ):
        outbox.queue_cancel_request(fmatch)
    return cancelled


def block_neighbor(member, other, *, reason="", request=None):
    """`member` blocks `other`, and says no to whatever was still waiting between the two (key 600).

    A waiting offer used to stand: a yes to it was refused, so nobody was coming, and every page still counted
    the ask as answered. Leaving it out wherever asks are counted would tell on the block. So it ends, and the
    other person gets the notice a Decline sends, word for word; the log gets a Decline's row. What both had
    said yes to is left for either of them to cancel. Returns the matches it ended.
    """
    from apps.audit.models import AuditLog
    from apps.matches.endings import tell_it_closed_early
    from apps.matches.models import Match
    from apps.matches.waiting import with_helper

    from .models import Block

    with transaction.atomic():
        Block.objects.get_or_create(
            community=member.community, blocker=member, blocked=other, defaults={"reason": reason}
        )
        between = Q(need__requester=member, helper_id=other.pk) | Q(need__requester=other, helper_id=member.pk)
        ended = _cancel(with_helper(Match.objects.all()).filter(between), ("proposed",))
    # Audited; the blocked person is deliberately not told about the block.
    emit("member.blocked", other, user=member.user, request=request, details={})
    for match in ended:
        AuditLog.log(member.user, "update", "match", match.id, details={"status": "cancelled"}, request=request)
        title = f"Match on '{match.need.title}' was cancelled"
        tell_it_closed_early(match, other, title, "This one won't go ahead.")
    return ended


def _release_case_ties(member, *, reason, user, request):
    """A coordinator who leaves or is removed hands their open cases back, as one whose role is
    changed does (the founder's call, 2026-10-13, bug hunt L13; apps/casework/ties.py)."""
    from apps.casework.ties import release_case_ties, stops_coordinating

    if stops_coordinating(member.role, None):
        release_case_ties(member, reason=reason, user=user, request=request)


def leave_community(member, *, request=None):
    """A member's own choice to leave (founder's decision 2026-10-12, bug hunt #8).

    Leaving used to withdraw nothing: their asks stayed on the board, neighbors proposed on
    them, and they were emailed links that 404. Now it deactivates the membership, cancels the
    matches still in progress (nobody could answer them; each other person is told), and takes
    their open asks and active offers off the board: hidden, never deleted, and stamped
    hidden_on_leave_at, so that coming back reposts nothing until they choose (LeftPostsView).
    Unlike a removal there is no removal stamp: they can rejoin with the code. Returns the
    audited counts. Raises LastAdminError, changing nothing, for the community's last admin.
    """
    from apps.communities.models import LastAdminError, Member, lock_admin_seats
    from apps.matches.endings import tell_it_closed_early
    from apps.needs.models import Need
    from apps.notifications.adapter import NotificationAdapter
    from apps.offers.models import Offer

    now = timezone.now()
    with transaction.atomic():
        # The last-admin check and the leave are one step under the community's lock (2026-10 bug
        # hunt, L2): checked outside it, two admins leaving at once both passed and left none.
        lock_admin_seats(member.community_id)
        member = Member.objects.select_related("community", "user").get(pk=member.pk)
        if not member.is_active:  # a double tap: the first one already left
            return {"matches_cancelled": 0, "needs_hidden": 0, "offers_hidden": 0}
        if member.is_last_active_admin:
            raise LastAdminError
        cancelled = _cancel_in_flight_matches(member)
        needs_hidden = Need.objects.filter(requester=member, status="open", moderation_hidden=False).update(
            moderation_hidden=True, hidden_on_leave_at=now
        )
        # "matched" too: an offer held by a match on another instance comes back to active when
        # that authority's cancel arrives, and must not reappear on the board then.
        offers_hidden = Offer.objects.filter(
            offerer=member, status__in=("active", "matched"), moderation_hidden=False
        ).update(moderation_hidden=True, hidden_on_leave_at=now)
        member.is_active = False
        member.left_at = now
        member.save(update_fields=["is_active", "left_at"])
        _release_case_ties(member, reason="left", user=member.user, request=request)

    counts = {"matches_cancelled": len(cancelled), "needs_hidden": needs_hidden, "offers_hidden": offers_hidden}
    emit("member.left", member, user=member.user, request=request, details={"role": member.role, **counts})
    slug = member.community.slug
    for match in cancelled:
        for other in {match.need.requester, match.helper_member} - {member}:
            title = f"Match on '{match.need.title}' was cancelled"
            if match.accepted_at is None:
                tell_it_closed_early(match, other, title, "This one won't go ahead.")
                continue
            NotificationAdapter.send(
                other.user,
                "match_cancelled",
                title,
                "Open the match to see where things stand.",
                link=f"/c/{slug}/matches/{match.id}/",
            )
    return counts


def remove_member(member, *, by, request=None):
    """Durably remove `member` from their community.

    Deactivates the membership, stamps who/when, takes their still-open needs
    and active offers off the board (reversible hide), and cancels every
    in-flight match they are a party to (which re-opens the counterpart's need
    or offer). Each other person is told the match ended, never why: they may have
    been counting on it. Returns the audited counts.

    Someone who has already left can be removed too: it stops the code letting them back in.
    """
    from apps.communities.models import Member
    from apps.needs.models import Need
    from apps.notifications.adapter import NotificationAdapter
    from apps.offers.models import Offer

    with transaction.atomic():
        # Read under a lock: they may be coming back with the code at this moment.
        now_here = Member.objects.select_for_update().get(pk=member.pk)
        # Those who left before left_at was kept have no date. That they had left is what counts.
        member.left_at = None if now_here.is_active else (now_here.left_at or timezone.now())
        cancelled = _cancel_in_flight_matches(member)

        needs_hidden = Need.objects.filter(requester=member, status="open", moderation_hidden=False).update(
            moderation_hidden=True
        )
        offers_hidden = Offer.objects.filter(
            offerer=member, status__in=("active", "matched"), moderation_hidden=False
        ).update(moderation_hidden=True)

        member.is_active = False
        member.removed_at = timezone.now()
        member.removed_by = by
        member.save(update_fields=["is_active", "left_at", "removed_at", "removed_by"])
        _release_case_ties(member, reason="removed", user=by.user, request=request)

    emit(
        "member.removed",
        member,
        user=by.user,
        request=request,
        details={
            "matches_cancelled": len(cancelled),
            "needs_hidden": needs_hidden,
            "offers_hidden": offers_hidden,
        },
    )
    for match in cancelled:
        asker = match.need.requester
        for other in {asker, match.helper_member} - {member, None}:
            if other != asker:
                body = "This match has ended, so there is nothing more to do. Thank you for being ready to help."
            elif Need.objects.filter(pk=match.need_id, status="open", moderation_hidden=False).exists():
                body = "Your neighbor can't help with this one after all. Your ask is still on the board."
            else:
                body = "Your neighbor can't help with this one after all. Ask a coordinator what comes next."
            NotificationAdapter.send(
                other.user,
                "match_cancelled",
                f"Match on '{match.need.title}' has ended",
                body,
                link=f"/c/{member.community.slug}/matches/{match.id}/",
            )
    return {"matches_cancelled": len(cancelled), "needs_hidden": needs_hidden, "offers_hidden": offers_hidden}


def reinstate_member(member, *, by, request=None):
    """Reverse a removal: re-activate the membership, clear the removal stamp,
    and put their still-open content back on the board.

    Someone who had left before they were removed is not put back: only the stamp goes, so the
    code works for them again if they want it. Switching the membership on would have undone their
    own choice, and with it given their contact details to old match partners again.

    Note: this unhides their open needs / active offers. If a single item had
    also been hidden by a separate content flag, reinstating the member unhides
    it too — the `moderation_hidden` boolean does not distinguish who hid it. A
    coordinator can re-hide that one item from the queue. What their own leaving
    hid (hidden_on_leave_at) stays hidden: that is theirs to put back.
    """
    from apps.needs.models import Need
    from apps.offers.models import Offer

    had_left = member.left_at is not None
    with transaction.atomic():
        if not had_left:
            Need.objects.filter(
                requester=member, status="open", moderation_hidden=True, hidden_on_leave_at__isnull=True
            ).update(moderation_hidden=False)
            Offer.objects.filter(
                offerer=member, status="active", moderation_hidden=True, hidden_on_leave_at__isnull=True
            ).update(moderation_hidden=False)
            member.is_active = True
        member.removed_at = None
        member.removed_by = None
        member.save(update_fields=["is_active", "removed_at", "removed_by"])

    emit("member.reinstated", member, user=by.user, request=request, details={"had_left": True} if had_left else {})

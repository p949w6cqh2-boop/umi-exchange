"""Whose yes is awaited: which waiting offers could still go ahead, and who has yet to answer.

First, the one rule for whether anybody is really on an ask (key 600). Then the list coordinators read, of
people whose yes is awaited when no email of ours can tell them (option 586, the founder's key 2026-12-23).

A notice goes to Alerts, and to a confirmed email. A neighbor with no email, or with email turned off,
hears nothing until they happen to sign in, and coordinators used to hear only once both people had
said yes. So an offer could sit unseen for weeks. This is the one list coordinators read: longest wait
first, each row cleared by the neighbor's own answer, or moved down by "I told them" so that two
coordinators don't both go.

Built when the page opens, never by a job, and it sends nothing. A list that depended on a job nobody
watches would be the same silence again.
"""

from datetime import datetime
from typing import NamedTuple

from django.db.models import Exists, OuterRef, Q
from django.db.models.functions import Coalesce

from apps.communities.models import Member
from apps.moderation.models import Block
from apps.moderation.services import blocked_member_ids
from apps.tags.models import MemberTag

from .models import Match

ASKER, HELPER = "asker", "helper"
# Which column "I told them" writes, for each of the two people. Also the only two names it accepts.
TOLD_COLUMN = {ASKER: "asker_told_at", HELPER: "helper_told_at"}


def with_helper(matches):
    """Each match with `helper_id`: the offer's owner, or whoever volunteered without one (Match.helper_member)."""
    return matches.annotate(helper_id=Coalesce("offer__offerer_id", "proposed_by_id"))


def can_still_go_ahead(matches):
    """Of these, the waiting ones a yes could still close: what the accept button checks (views.py), but for a block.

    A yes to one offer leaves the others "proposed". So does an offer that was taken down, a post that was
    hidden, and a tag that was taken back.
    """
    has_the_tag = MemberTag.objects.filter(
        member_id=OuterRef("helper_id"), tag_id=OuterRef("need__category__required_tag_id"), status="verified"
    )
    return (
        with_helper(matches)
        .filter(status="proposed", need__status="open", need__moderation_hidden=False)
        .filter(Q(offer__isnull=True) | Q(offer__status="active", offer__moderation_hidden=False))
        .filter(Q(need__category__required_tag__isnull=True) | Exists(has_the_tag))
    )


def nobody_on(asks):
    """Of these asks, the ones nobody is really on (key 600): no two people who have both said yes, and no offer
    that could still go ahead.

    Any offer at all used to count. One that had gone nowhere took the ask off the home page and off the
    coordinators' list, and whoever had asked was quietly forgotten. A block is never looked at here: a page that
    said "nobody is on this" because of one would tell on it. Making a block ends what was waiting instead
    (apps/moderation/services.py).
    """
    on_it = Match.objects.filter(need_id=OuterRef("pk"))
    return asks.exclude(Exists(on_it.filter(status="accepted"))).exclude(Exists(can_still_go_ahead(on_it)))


def waiting_for_the_answer_of(member):
    """The matches in their community that wait for this member's own yes or no, longest wait first."""
    return (
        can_still_go_ahead(Match.objects.filter(need__community_id=member.community_id))
        .filter(
            Q(need__requester=member, asker_yes_at__isnull=True)
            | (Q(helper_id=member.pk, helper_yes_at__isnull=True) & ~Q(proposed_by=member))
        )
        .select_related("need", "offer__offerer", "proposed_by")
        .order_by("proposed_at", "pk")
    )


class Waiting(NamedTuple):
    match: Match
    member: Member
    who: str
    told_at: datetime | None

    @property
    def helper_came_forward(self) -> bool:
        """The helper proposed this themselves. Otherwise a coordinator arranged it, and the helper may
        not have said yes either, so it is not theirs to call an offer."""
        return self.match.proposed_by_id == self.match.helper_member.pk


class WaitingList(NamedTuple):
    to_tell: list
    told: list

    @property
    def neighbors_to_tell(self) -> int:
        """People, not matches: two offers to one neighbor are still one person to find."""
        return len({row.member.pk for row in self.to_tell})


def out_of_reach(user) -> bool:
    """No email of ours reaches them: none they have confirmed, or they turned email off."""
    return not (user.deliverable_email and user.email_notifications)


def matches_to_carry(coordinator):
    """The matches on their board this coordinator may carry word about, whatever state they are in.

    Not one they are part of, and not one with anybody they share a block with, in either direction: a
    block must not end with that person standing in front of the one who blocked them.
    """
    leave_out = blocked_member_ids(coordinator) | {coordinator.pk}
    return (
        with_helper(Match.objects.filter(need__community_id=coordinator.community_id))
        .exclude(need__requester_id__in=leave_out)
        .exclude(helper_id__in=leave_out)
    )


def still_answerable(matches):
    """Of those, the ones that could still go ahead, without any where the two share a block.

    Carrying one of the others would send someone to sign in and be turned away, or bring word from a
    person they blocked.
    """
    a_block = Block.objects.filter(
        Q(blocker_id=OuterRef("need__requester_id"), blocked_id=OuterRef("helper_id"))
        | Q(blocker_id=OuterRef("helper_id"), blocked_id=OuterRef("need__requester_id"))
    )
    return can_still_go_ahead(matches).exclude(Exists(a_block))


def waiting_on_a_yes(coordinator) -> WaitingList:
    waiting = WaitingList([], [])
    matches = (
        still_answerable(matches_to_carry(coordinator))
        .select_related("need__category", "need__requester__user", "offer__offerer__user", "proposed_by__user")
        .order_by("proposed_at", "pk")
    )
    for match in matches:
        people = (
            (ASKER, match.need.requester, match.asker_said_yes, match.asker_told_at),
            (HELPER, match.helper_member, match.helper_said_yes, match.helper_told_at),
        )
        rows = [
            Waiting(match, member, who, told_at)
            for who, member, said_yes, told_at in people
            if not said_yes and out_of_reach(member.user)
        ]
        for row in rows:
            (waiting.told if row.told_at else waiting.to_tell).append(row)
    return waiting

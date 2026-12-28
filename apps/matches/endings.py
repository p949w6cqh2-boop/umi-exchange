"""What each person is told when a match closes.

Before both of them had said yes (key 608): the notice used to say "Open the match to see where things stand".
An ask nobody was connected through can be deleted, and its matches go with it, so that link opened nothing. The
notice says it all instead, and its link goes somewhere that will still be there: the asker's own ask, or the
board.

Once both have said yes the match is kept, and so is its page (NeedDeleteView), so those notices link to it. They
say what it means for whoever reads them (key 635): the asker may be counting on it today.
"""

from django.urls import reverse

from apps.needs.models import Need
from apps.notifications.adapter import NotificationAdapter

THANKS = "Thank you for being ready to help."
WONT_GO_AHEAD = "This one won't go ahead."
# Never which coordinator. Someone who shares a block with that one would read a name, or see one missing.
ENDED_BY_A_COORDINATOR = "A coordinator ended it before you both said yes, and you can ask them why."


def tell_it_ended(match, person, why=WONT_GO_AHEAD):
    """Tell the other person their match was cancelled, and what that leaves them with.

    It reads the same whether someone cancelled it, left the community, made a block or was removed by a
    coordinator, so that a block or a removal is never told. `why` is for a match not both had said yes to.
    """
    title = f"Match on '{match.need.title}' was cancelled"
    if match.accepted_at is None:
        tell_it_closed_early(match, person, title, why)
        return
    if not (person.is_active and person.user.is_active):
        return
    letter = "cant_help_after_all" if person.pk == match.need.requester_id else "match_ended"
    if person.pk != match.need.requester_id:
        body = f"This match has ended, so there is nothing more to do. {THANKS}"
    else:
        body = "Your neighbor can't help with this one after all."
        if Need.objects.filter(pk=match.need_id, status="open", moderation_hidden=False).exists():
            body += " Your ask is back on the board."
        elif match.coordinators_besides_the_two().exists():
            body += " Ask a coordinator what comes next."
    link = reverse("match-detail", args=[match.need.community.slug, match.pk])
    NotificationAdapter.send(person.user, "match_cancelled", title, body, link=link, letter=letter)


def tell_it_closed_early(match, person, title, why, *, kind="match_cancelled", ask_again=False):
    """Tell one person their match has closed: `why`, then what it means for them, with a link that opens.

    `person` is the asker, the helper, or a coordinator who set the match up. `ask_again` is for a match nobody
    answered in time: the ask may still be waiting, so the helper is told how to offer again instead of thanked.
    Nobody who has left is told: every link here would turn them away.

    A coordinator often ends a match so that they can take the ask down next. So that notice doesn't say the ask
    is still up: it says something that stays true when the ask goes a minute later (key 625).
    """
    if not (person.is_active and person.user.is_active):
        return
    # Read again: the match in hand may have been loaded before the ask was hidden, answered or deleted.
    need = Need.objects.select_related("community", "requester").filter(pk=match.need_id).first()
    opens = need is not None and need.readable_by(person)
    on_the_board = opens and need.status == "open" and not need.moderation_hidden
    is_asker = person.pk == match.need.requester_id
    is_helper = person.pk == match.helper_member.pk

    still_up = "Your ask is still on the board."
    if why == ENDED_BY_A_COORDINATOR:
        still_up = "While your ask is on the board, others can still offer."

    what_now, to_the_ask = "", False
    if is_asker:
        what_now, to_the_ask = still_up if on_the_board else "", opens
    elif is_helper and ask_again and on_the_board:
        what_now, to_the_ask = "If you can still help, offer again.", True
    elif is_helper:
        what_now = THANKS
    link = need.get_absolute_url() if to_the_ask else reverse("community-feed", args=[person.community.slug])
    letter = "match_ran_out" if kind == "match_expired" else "match_ended"
    NotificationAdapter.send(person.user, kind, title, f"{why} {what_now}".strip(), link=link, letter=letter)

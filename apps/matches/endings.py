"""What each person is told when a match closes before both of them had said yes (key 608).

The notice used to say "Open the match to see where things stand". An ask nobody was connected through can be
deleted, and its matches go with it, so that link opened nothing. The notice says it all instead, and its link
goes somewhere that will still be there: the asker's own ask, or the board.

Once both have said yes the match is kept, and so is its page (NeedDeleteView), so those notices link to it.
"""

from django.urls import reverse

from apps.needs.models import Need
from apps.notifications.adapter import NotificationAdapter

THANKS = "Thank you for being ready to help."


def tell_it_closed_early(match, person, title, why, *, kind="match_cancelled", ask_again=False):
    """Tell one person their match has closed: `why`, then what it means for them, with a link that opens.

    `person` is the asker, the helper, or a coordinator who set the match up. `ask_again` is for a match nobody
    answered in time: the ask may still be waiting, so the helper is told how to offer again instead of thanked.
    Nobody who has left is told: every link here would turn them away.
    """
    if not (person.is_active and person.user.is_active):
        return
    # Read again: the match in hand may have been loaded before the ask was hidden, answered or deleted.
    need = Need.objects.select_related("community", "requester").filter(pk=match.need_id).first()
    opens = need is not None and need.readable_by(person)
    on_the_board = opens and need.status == "open" and not need.moderation_hidden
    is_asker = person.pk == match.need.requester_id
    is_helper = person.pk == match.helper_member.pk

    what_now, to_the_ask = "", False
    if is_asker:
        what_now, to_the_ask = "Your ask is still on the board." if on_the_board else "", opens
    elif is_helper and ask_again and on_the_board:
        what_now, to_the_ask = "If you can still help, offer again.", True
    elif is_helper:
        what_now = THANKS
    link = need.get_absolute_url() if to_the_ask else reverse("community-feed", args=[person.community.slug])
    NotificationAdapter.send(person.user, kind, title, f"{why} {what_now}".strip(), link=link)

"""Saying no, with a way on from there.

One page for every step on a match that can't go ahead, and for a post that can't be taken down yet: what is in
the way, and a button to whatever settles it.
"""

import json

from django.http import HttpResponse
from django.shortcuts import render

from apps.communities.models import Member


def refused(request, slug, message, status, *, links=()):
    """Refuse and say why: an HTMX toast when applicable, otherwise a page with a way on, carrying the status
    code either way (400/403/404/409). The message is plain text: the page escapes it, and so does a toast.
    `links` are (address, words) pairs, the one to press first. The page always offers the board as well."""
    if getattr(request, "htmx", False):
        return HttpResponse(
            status=status,
            headers={"HX-Trigger": json.dumps({"showToast": {"message": message, "type": "error"}})},
        )
    return render(request, "matches/refused.html", {"slug": slug, "message": message, "links": links}, status=status)


def refuse_while_matched(request, post):
    """The answer to "Delete" while a match on this ask or offer is still open; None when nothing is in the way.

    Deleting would take the match with it, or leave it without its offer, and the other neighbor waiting on
    nothing. So it says who that is and opens the match, where the button is. The answer used to be one bare line
    of text on an empty page, naming a button a waiting match doesn't have (key 608).

    A coordinator who isn't one of the two can end a match they are still deciding on (key 625), and is led to
    that button. Once both have said yes, ending it is theirs, so the coordinator is told that instead.
    """
    live = list(
        post.matches.filter(status__in=("proposed", "accepted"))
        .select_related("need__requester", "offer__offerer", "proposed_by")
        .order_by("proposed_at")
    )
    if not live:
        return None
    member = Member.objects.filter(user=request.user, community=post.community, is_active=True).first()
    is_ask = post._meta.model_name == "need"
    agreed = [match for match in live if match.status == "accepted"]
    in_the_way = agreed or live  # one thing at a time: what is still waiting can be answered after that

    def other(match):
        theirs = match.counterpart_member_for(member)
        return theirs or (match.helper_member if is_ask else match.need.requester)

    name = other(in_the_way[0]).display_name
    if any(match.counterpart_member_for(member) is None for match in in_the_way):
        if agreed:
            message = "Two neighbors have a match on this. It can't be deleted until they finish it or end it."
        elif len(in_the_way) == 1:
            message = (
                "Two neighbors have a match on this and haven't both said yes. Open the match and end it first. "
                "Then you can take this down."
            )
        else:
            message = (
                f"{len(in_the_way)} matches are waiting on this. Open each one and end it first. "
                "Then you can take this down."
            )
    elif agreed:
        message = (
            f"You and {name} are matched on this. Open the match to cancel it, or to mark it fulfilled if the help "
            "happened. Then you can take this down."
        )
    elif len(in_the_way) == 1:
        message = (
            f"There's a match waiting on this, with {name}. Open it and tap Decline first. Then you can take this down."
        )
    else:
        message = (
            f"{len(in_the_way)} matches are waiting on this. Open each one and tap Decline first. "
            "Then you can take this down."
        )
    slug = post.community.slug
    links = [(f"/c/{slug}/matches/{m.pk}/", f"Open the match with {other(m).display_name}") for m in in_the_way]
    links.append((post.get_absolute_url(), "Back to the ask" if is_ask else "Back to the offer"))
    return refused(request, slug, message, 409, links=links)

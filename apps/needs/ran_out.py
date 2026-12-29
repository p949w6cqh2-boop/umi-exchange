"""An ask that ran out with nobody on it (801, 2026-12-28).

Running out used to be the end of it. Whoever had asked read "expired" and had to start again from nothing, and
the same day their ask left the coordinators' list of asks that wait.

Nothing here puts an ask back by itself. A month later they may have found help somewhere else, and a neighbor
would stand at a door where nobody needs them. So it is a question, and their words are kept for a yes.
"""

import uuid
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from apps.audit.services import emit

from .models import Need

QUESTION = "Do you still need a hand with it?"
# How long one stays on the coordinators' page. A list that only grows is a list nobody reads.
SHOWN_FOR = timedelta(days=30)


def what_happened(ask):
    """One sentence for whoever asked, and none where the plain one wouldn't be true: a helper who tried and
    couldn't had offered, and nobody could see an ask that a coordinator had hidden."""
    endings = set(ask.matches.values_list("status", flat=True))
    if "expired" in endings:
        return "You had a match waiting, and it ran out before you both said yes."
    if endings or ask.moderation_hidden:
        return ""
    return "Nobody offered while it was up."


def where_to_look(ask):
    """The ask's own page, with the way back on it. The page of one that a coordinator has hidden is closed to its
    owner too, so that one leads to the empty form."""
    if ask.moderation_hidden:
        return reverse("need-create", args=[ask.community.slug])
    return ask.get_absolute_url()


def to_ask_again(member, which):
    """Their own ask that ran out, by the id in the address, or None. Whatever else stands there gets the empty form,
    and the page doesn't say why: that would tell somebody which asks there are."""
    try:
        which = uuid.UUID(str(which))
    except ValueError:
        return None
    return member.needs.filter(pk=which, status="expired", moderation_hidden=False).first()


def their_words(ask):
    """What the form opens with. How to reach them is not in it: a number somebody shared last month may not be one
    they would share today, so NeedForm starts that one over."""
    return {
        "category": ask.category_id,
        "title": ask.title,
        "description": ask.description,
        "urgency": ask.urgency,
        "neighborhood": ask.neighborhood,
    }


def asked_again(old, new, request):
    """The new one is the one to look at from now on, so the old one is closed and kept.

    `updated_at` stays as it is. How long we keep the name of somebody they asked for counts from the day the ask
    ended (apps/needs/tasks.py), and asking again doesn't start that over."""
    if Need.objects.filter(pk=old.pk, status="expired").update(status="closed"):
        details = {"status": "expired", "kept": True, "asked_again": str(new.pk)}
        emit("need.closed", old, user=request.user, request=request, details=details)


def lately(community):
    """The asks that ran out with nobody on them, newest first, for the coordinators' page.

    Not the ones a coordinator has hidden, and not those of somebody who has gone. A block is never looked at, the
    same as for the asks that still wait: coordinators keep the whole board in view."""
    return (
        Need.objects.filter(
            community=community,
            status="expired",
            moderation_hidden=False,
            requester__is_active=True,
            expires_at__gte=timezone.now() - SHOWN_FOR,
        )
        .select_related("category")
        .order_by("-expires_at")
    )

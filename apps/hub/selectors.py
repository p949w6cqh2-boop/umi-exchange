"""Read-only, bounded query helpers for the hub — the only place hub touches the ORM."""

from django.db.models import Exists, OuterRef, Q

from apps.communities.models import Member
from apps.matches.models import Match
from apps.matches.still_on import is_it_done_for
from apps.matches.waiting import nobody_on, waiting_for_the_answer_of, with_helper
from apps.tags.models import MemberTag

OPEN_MATCH_STATUSES = ("proposed", "accepted")
OPEN_MATCHES_CAP = 50
RECENT_NOTIFICATIONS_CAP = 8
YOUR_ANSWER_CAP = 5


def member_communities(user):
    """The user's active memberships in active communities, newest first.

    Filters `community__is_active` to match HubResolverView, so the switcher
    never lists a deactivated community that would 404 on click.
    """
    return list(
        Member.objects.filter(user=user, is_active=True, community__is_active=True)
        .select_related("community")
        .order_by("-joined_at")
    )


def home_community(request):
    """The community to open for whoever is signed in: the one they were last in, else the one they joined
    most recently, or None. `/hub/` and the front page both ask here, so they lead to the same place."""
    if not request.user.is_authenticated:
        return None
    mine = [membership.community for membership in member_communities(request.user)]
    last = request.session.get("hub:last_slug")
    return next((community for community in mine if community.slug == last), mine[0] if mine else None)


def open_matches_for(member):
    """Non-terminal matches in the member's focused community where they're a
    participant (requester, offerer, or proposer). Bounded, newest first."""
    return list(
        Match.objects.filter(
            Q(need__requester=member) | Q(offer__offerer=member) | Q(proposed_by=member),
            need__community=member.community,
            status__in=OPEN_MATCH_STATUSES,
        )
        .select_related("need", "need__community", "offer")
        .order_by("-proposed_at")
        .distinct()[:OPEN_MATCHES_CAP]
    )


def recent_notifications(user):
    """The user's most recent notifications. User-global (no community FK).

    Uses the ``notifications`` related_name on ``Notification.recipient``;
    ordering stays explicit so the panel doesn't silently follow a future
    change to the model's default ordering. Cleared ones stay hidden here too
    (key 157), matching the list and the header dropdown.
    """
    return list(user.notifications.filter(cleared_at__isnull=True).order_by("-created_at")[:RECENT_NOTIFICATIONS_CAP])


def own_tags(member):
    """The member's own live tags — terminal removed/revoked stay hidden,
    matching the my-tags page queryset (apps/tags/views.py)."""
    return list(
        MemberTag.objects.filter(member=member)
        .exclude(status__in=("removed", "revoked"))
        .select_related("tag")
        .order_by("tag__sort_order", "tag__label")
    )


def first_steps(member):
    """First-run guidance state, derived from data — no schema, no tracking.

    None once every step is done (the card retires itself); otherwise which
    of the three moves this member has already made. The aha moment is the
    CONNECT; these are the shortest honest path to it.
    """
    from apps.needs.models import Need
    from apps.offers.models import Offer

    posted = Need.objects.filter(requester=member).exists() or Offer.objects.filter(offerer=member).exists()
    offered = Match.objects.filter(Q(proposed_by=member) | Q(offer__offerer=member)).exists()
    connected = Match.objects.filter(
        Q(need__requester=member) | Q(offer__offerer=member) | Q(proposed_by=member),
        status__in=("accepted", "fulfilled"),
    ).exists()
    if posted and offered and connected:
        return None
    return {"posted": posted, "offered": offered, "connected": connected}


# ── Hub v2 · "The Pulse" ─────────────────────────────

PULSE_CAP = 30
PULSE_WINDOW_DAYS = 30
SEASON_DAYS = 90

URGENCY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def pulse_events(community, cap=PULSE_CAP, viewer=None):
    """The community's recent life, merged newest-first: asks and offers
    landing, asks being answered, needs fulfilled, neighbors joining.
    Helpers are never named here — public celebration stays §8.2-shaped.

    `viewer` is the member reading the Pulse. Pass it: this is the first screen
    after login (LOGIN_REDIRECT_URL=/hub/), and without it a blocked neighbor's
    name, ask and arrival all show up there — breaking the block's plain promise
    that the two of them stop seeing each other on the board.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.moderation.services import left_out_for
    from apps.needs.models import Need
    from apps.offers.models import Offer

    since = timezone.now() - timedelta(days=PULSE_WINDOW_DAYS)
    blocked = left_out_for(viewer) if viewer is not None else set()
    events = []
    # A post its owner took down is off this page too, in all four lists. When two neighbors were matched
    # on it the row is kept ("closed" for an ask, "withdrawn" for an offer), for the two of them only.
    needs = (
        Need.objects.filter(community=community, created_at__gte=since, moderation_hidden=False)
        .exclude(status="closed")
        .exclude(requester_id__in=blocked)
        .select_related("requester", "category")
        .order_by("-created_at")[:cap]
    )
    for need in needs:
        events.append(
            {
                "kind": "need_posted",
                "when": need.created_at,
                "title": need.title,
                "actor": need.requester.display_name,
                "urgency": need.urgency,
                "url": f"/c/{community.slug}/needs/{need.pk}/",
                # "Help" is an invitation: only on an ask still open, and never on your own.
                "can_help": need.status == "open" and (viewer is None or need.requester_id != viewer.pk),
            }
        )
    offers = (
        Offer.objects.filter(community=community, created_at__gte=since, moderation_hidden=False)
        .exclude(status="withdrawn")
        .exclude(offerer_id__in=blocked)
        .select_related("offerer", "category")
        .order_by("-created_at")[:cap]
    )
    for offer in offers:
        events.append(
            {
                "kind": "offer_posted",
                "when": offer.created_at,
                "title": offer.title,
                "actor": offer.offerer.display_name,
                "url": f"/c/{community.slug}/offers/{offer.pk}/",
            }
        )
    # need__moderation_hidden=False on both match branches, as on the need and offer branches
    # above: a hidden ask's title must not come back as "answered" or "fulfilled" (2026-10).
    answered = (
        Match.objects.filter(
            need__community=community, accepted_at__isnull=False, accepted_at__gte=since, need__moderation_hidden=False
        )
        .exclude(need__status="closed")
        .exclude(need__requester_id__in=blocked)
        .select_related("need")
        .order_by("-accepted_at")[:cap]
    )
    for match in answered:
        events.append(
            {
                "kind": "ask_answered",
                "when": match.accepted_at,
                "title": match.need.title,
                "actor": None,  # "a neighbor" — never the helper's name
                "url": f"/c/{community.slug}/needs/{match.need_id}/",
            }
        )
    fulfilled = (
        Match.objects.filter(
            need__community=community,
            fulfilled_at__isnull=False,
            fulfilled_at__gte=since,
            need__moderation_hidden=False,
        )
        .exclude(need__status="closed")
        .exclude(need__requester_id__in=blocked)
        .select_related("need")
        .order_by("-fulfilled_at")[:cap]
    )
    for match in fulfilled:
        events.append(
            {
                "kind": "need_fulfilled",
                "when": match.fulfilled_at,
                "title": match.need.title,
                "actor": None,
                "url": f"/c/{community.slug}/needs/{match.need_id}/",
            }
        )
    joined = (
        Member.objects.filter(community=community, is_active=True, joined_at__gte=since)
        .exclude(id__in=blocked)
        .order_by("-joined_at")[:cap]
    )
    for member in joined:
        events.append(
            {
                "kind": "member_joined",
                "when": member.joined_at,
                "title": member.display_name,
                "actor": member.display_name,
                "url": "",
            }
        )
    events.sort(key=lambda e: e["when"], reverse=True)
    return events[:cap]


def spotlight_need(member, cycle=0):
    """One ask, right now (the Tinder-focus mechanic without the swipe-shame):
    the most urgent, longest-waiting ask that isn't the member's own, that
    nobody is really on, and that they haven't already offered on. `cycle`
    walks the same queue and wraps — 'show me another' never dead-ends."""
    from django.db.models import Case, IntegerField, Value, When

    from apps.moderation.services import left_out_for
    from apps.needs.models import Need

    already_offered = with_helper(Match.objects.filter(need_id=OuterRef("pk"), status__in=OPEN_MATCH_STATUSES)).filter(
        helper_id=member.pk
    )
    qs = (
        nobody_on(Need.objects.filter(community=member.community, status="open", moderation_hidden=False))
        .exclude(requester=member)
        # The Spotlight hands the ask an "I can help" button. Offering a blocked
        # neighbor's ask breaks the block twice over: it names them on the first
        # screen after login, and the button 404s when pressed.
        .exclude(requester_id__in=left_out_for(member))
        # Their own offer may have gone elsewhere since. The button would only tell them they had offered.
        .exclude(Exists(already_offered))
        .select_related("requester", "category")
        .annotate(
            urgency_rank=Case(
                *[When(urgency=u, then=Value(r)) for u, r in URGENCY_RANK.items()],
                default=Value(9),
                output_field=IntegerField(),
            )
        )
        .order_by("urgency_rank", "created_at")
    )
    count = qs.count()
    if not count:
        return None
    return qs[cycle % count]


def own_asks_waiting(member) -> int:
    """How many of the member's own asks are open with nobody really on them. The Spotlight leaves these
    out, so when it comes up empty the page must not say that every ask has an answer."""
    from apps.needs.models import Need

    return nobody_on(Need.objects.filter(requester=member, status="open", moderation_hidden=False)).count()


def first_card(member, cycle=0) -> dict:
    """What the first card says, for the page and for "show me another", so the two can't disagree (key 600).

    An offer waiting for the member's own answer comes before everything: it may be what they came back for. Then,
    in the same card, a match from a month ago that nobody has said is done (key 699).
    With no ask to show, the card says only what is true for whoever reads it. "Nobody has asked" is counted
    over every ask there ever was, so one that a block or a coordinator hides never changes the words.
    """
    from apps.needs.models import Need

    spotlight = spotlight_need(member, cycle=cycle)
    your_answer = list(waiting_for_the_answer_of(member)[:YOUR_ANSWER_CAP])
    is_it_done = list(is_it_done_for(member)[: YOUR_ANSWER_CAP - len(your_answer)])
    quiet = not spotlight and not your_answer and not is_it_done
    waiting = own_asks_waiting(member) if quiet else 0
    return {
        "cycle": cycle,
        "spotlight": spotlight,
        "your_answer": your_answer,
        "is_it_done": is_it_done,
        "own_asks_waiting": waiting,
        "nobody_has_asked": quiet and not waiting and not Need.objects.filter(community=member.community).exists(),
    }


def season_impact(member) -> int:
    """Fulfilled matches this season where the member was the HELPER (offer
    owner or direct-volunteer proposer). A private, personal line — never a
    leaderboard, never shown for anyone else."""
    from datetime import timedelta

    from django.utils import timezone

    since = timezone.now() - timedelta(days=SEASON_DAYS)
    return (
        Match.objects.filter(status="fulfilled", fulfilled_at__gte=since, need__community=member.community)
        .filter(Q(offer__offerer=member) | Q(proposed_by=member))
        .exclude(need__requester=member)
        .distinct()
        .count()
    )


def week_stats(community) -> dict:
    """Collective pride, not scores: what the whole community did this week."""
    from datetime import timedelta

    from django.utils import timezone

    week = timezone.now() - timedelta(days=7)
    matches = Match.objects.filter(need__community=community)
    return {
        "hands_raised": matches.filter(proposed_at__gte=week).count(),
        "asks_answered": matches.filter(accepted_at__isnull=False, accepted_at__gte=week).count(),
        "fulfilled": matches.filter(fulfilled_at__isnull=False, fulfilled_at__gte=week).count(),
    }

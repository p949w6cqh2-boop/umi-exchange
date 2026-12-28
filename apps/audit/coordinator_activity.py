"""Which coordinator did what, scoped to one community (docs/specs/coordinator-activity.md, C13).

AuditLog has no community column, and it is append-only (the model refuses UPDATE and Postgres
revokes it), so a new column could never be backfilled: history would start the day it shipped.
Instead each action on this page is scoped through the resource it already names, in the database,
with one query:

  * the community itself          community.updated / theme_set / identity_set / concerns_set
  * a member of the community     member.role_changed / removed / reinstated
  * a resource, flag, need,       resource.*, flag.resolved / dismissed, content.*,
    offer, page or member tag     page.*, tag.verified / rejected / revoked
  * a match                       match.told, through the ask it is about
  * a vouch, a match they ended   user.vouched and match.ended record the community slug in details
                                  (an ended match goes with its ask, and what was done must not)

The action list is an ALLOW-LIST on purpose. A member's private acts (member.blocked — "they
aren't told") and a reporter's identity (flag.created) must never reach a coordinator's screen, and
a new action type stays off this page until someone decides it belongs here.

A closed report about the coordinator who is reading is left out too: the person who made it was told
that coordinator would not see it (founder's key 598).
"""

from django.contrib.auth import get_user_model
from django.db.models import Q

from apps.audit.models import AuditLog

# action -> how its resource_id ties to a community
COMMUNITY = ("community.updated", "community.theme_set", "community.identity_set", "community.concerns_set")
MEMBER = ("member.role_changed", "member.removed", "member.reinstated")
RESOURCE = ("resource.added", "resource.archived")
FLAG = ("flag.resolved", "flag.dismissed")
CONTENT = ("content.hidden", "content.unhidden")
PAGE = ("page.created", "page.updated", "page.published", "page.unpublished", "page.archived", "page.restored")
TAG = ("tag.verified", "tag.rejected", "tag.revoked")
# "I told them" (option 586): so two coordinators don't both go. Never whom, on this page.
MATCH = ("match.told",)
# A coordinator ended a match between two neighbors (key 625). Never whose, on this page.
ENDED = ("match.ended",)
VOUCH = ("user.vouched",)
# A2's coordinator-issued reset records {community, issuer_member, target_member}. The most
# sensitive coordinator power, so the one this page most needs to show.
RESET = ("account.reset.coordinator",)

ACTIONS = COMMUNITY + MEMBER + RESOURCE + FLAG + CONTENT + PAGE + TAG + MATCH + ENDED + VOUCH + RESET

LABELS = {
    "community.updated": "changed the community settings",
    "community.theme_set": "changed the community's look",
    "community.identity_set": "changed the community's name or description",
    "community.concerns_set": "changed who neighbors can go to about a coordinator",
    "member.role_changed": "changed a role",
    "member.removed": "removed a member",
    "member.reinstated": "reinstated a member",
    "resource.added": "added a resource",
    "resource.archived": "archived a resource",
    "flag.resolved": "acted on a flag",
    "flag.dismissed": "dismissed a flag",
    "content.hidden": "hid a post",
    "content.unhidden": "unhid a page",
    "page.created": "created a page",
    "page.updated": "edited a page",
    "page.published": "published a page",
    "page.unpublished": "unpublished a page",
    "page.archived": "archived a page",
    "page.restored": "restored a page",
    "tag.verified": "verified a tag",
    "tag.rejected": "declined a tag",
    "tag.revoked": "revoked a tag",
    "match.told": "told a neighbor that an offer is waiting",
    "match.ended": "ended a match between two neighbors",
    "user.vouched": "vouched for a neighbor",
    "account.reset.coordinator": "made a password reset code",
}


def scope(community, reader) -> Q:
    """Rows of the allow-listed actions that belong to `community`, as one Q for one query. `reader` is
    the coordinator looking at them."""
    from apps.communities.models import Member, Resource
    from apps.matches.models import Match
    from apps.moderation.models import Flag
    from apps.needs.models import Need
    from apps.offers.models import Offer
    from apps.pages.models import CommunityPage
    from apps.tags.models import MemberTag

    def ids(qs):
        return qs.values("pk")

    return (
        Q(action__in=COMMUNITY, resource_id=community.pk)
        | Q(action__in=MEMBER, resource_id__in=ids(Member.objects.filter(community=community)))
        | Q(action__in=RESOURCE, resource_id__in=ids(Resource.objects.filter(community=community)))
        | Q(action__in=FLAG, resource_id__in=ids(Flag.objects.readable_by(reader)))
        | Q(action__in=CONTENT, resource_id__in=ids(Need.objects.filter(community=community)))
        | Q(action__in=CONTENT, resource_id__in=ids(Offer.objects.filter(community=community)))
        | Q(action__in=CONTENT + PAGE, resource_id__in=ids(CommunityPage.objects.filter(community=community)))
        | Q(action__in=TAG, resource_id__in=ids(MemberTag.objects.filter(member__community=community)))
        | Q(action__in=MATCH, resource_id__in=ids(Match.objects.filter(need__community=community)))
        | Q(action__in=ENDED + VOUCH + RESET, details__community=community.slug)
    )


def events(community, reader):
    return AuditLog.objects.filter(scope(community, reader)).order_by("-timestamp", "-id")


def describe(rows, community):
    """Plain rows for the template. Only fields chosen here reach the page: never the raw
    details blob, the IP hash, or an email. People are named the way this community names them."""
    from apps.communities.models import Member
    from apps.communities.names import tell_apart

    def known(**which):
        here = Member.objects.filter(community=community)
        return tell_apart(here.filter(**which), among=here.filter(is_active=True))

    rows = list(rows)
    members = {m.user_id: m.known_as for m in known(user_id__in={r.user_id for r in rows if r.user_id})}
    target_ids = {r.resource_id for r in rows if r.action in MEMBER}
    target_ids |= {(r.details or {}).get("target_member") for r in rows if r.action in RESET} - {None}
    targets = {str(m.pk): m.known_as for m in known(pk__in=target_ids)}
    # Looked up, never read from the record: a name written there would outlive the account it names.
    vouched_ids = {r.resource_id for r in rows if r.action in VOUCH}
    accounts = get_user_model().objects.filter(pk__in=vouched_ids, is_active=True)
    vouched = dict(accounts.values_list("pk", "username"))
    out = []
    for r in rows:
        details = r.details or {}
        subject = ""
        if r.action in MEMBER:
            subject = targets.get(str(r.resource_id), "a former member")
            if r.action == "member.role_changed" and {"from", "to"} <= details.keys():
                subject += f" ({details['from']} → {details['to']})"
        elif r.action in RESET:
            subject = f"for {targets.get(details.get('target_member'), 'a former member')}"
        elif r.action in VOUCH:
            subject = vouched.get(r.resource_id, "a former neighbor")
        elif r.action in TAG:
            subject = details.get("tag_slug", "")
        elif r.action in RESOURCE:
            subject = details.get("category", "")
        out.append(
            {
                "when": r.timestamp,
                "who": members.get(r.user_id, "a former member") if r.user_id else "the system",
                "what": LABELS.get(r.action, r.action),
                "subject": subject,
            }
        )
    return out

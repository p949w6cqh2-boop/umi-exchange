"""On the match page, one of the two shares a phone number or an email with the other (key 641).

An ask or an offer says how its owner can be reached before they know who will answer, and neither can be edited.
Two neighbors who had each picked "Through a coordinator" could both say yes and have only each other's name.

The rule that shows contact also decides what can be shared (Match.shown_of): a button is there only when pressing
it would put something new in front of the other person. So a kind of help a coordinator arranges, a helper nobody
here has vouched for, an email nobody has confirmed, and what the post shares already each settle themselves.
Three more cases are here: the match isn't open, the other person isn't in the community any more, and you blocked
them.

Someone who was blocked is not told. They see the same button and get the same answers, and what they share is
saved and goes nowhere, because the reveal looks at blocks last (Match.get_contact_info_for). The words are true
for them too, so they never say that the other person has seen it.
"""

from typing import NamedTuple

from apps.communities.contact_choices import shares_only_a_name
from apps.moderation.services import has_blocked

# What can be shared, and what the page calls it. These two and STOP are all the button's form may send.
WAYS = {"phone": "phone number", "email": "email"}
STOP = "stop"


class Sharing(NamedTuple):
    """What the match page tells one of the two about being reached, and what it lets them press."""

    ways: list  # (kind, what the page calls it, the number or address): what they could still add
    added: str  # what they added here before, in words
    reachable: bool  # the other person is shown a way to reach them already
    waiting: str = ""  # "shown", or the ways to share, that wait until this community has vouched for the helper
    nothing_on_file: bool = False  # no phone number and no confirmed email on the account


def _column(match, member):
    """Where what `member` adds is kept."""
    return "asker_shares" if member.pk == match.need.requester_id else "helper_shares"


def _in_words(shares):
    return " and ".join(words for way, words in WAYS.items() if shares in (way, "any"))


def sharing_for(match, member):
    """What `member` can do here about being reached. None unless they are one of the two and the page still
    shows contact."""
    other = match.counterpart_member_for(member)
    if other is None or match.status not in ("accepted", "fulfilled"):
        return None
    now = match.shown_of(member)
    added, reachable = _in_words(getattr(match, _column(match, member))), any(way in now for way in WAYS)
    here = other.is_active and other.user.is_active
    if match.status != "accepted" or not here or has_blocked(member, other):
        return Sharing([], added, reachable)

    could = match.shown_of(member, also="any")
    waiting = ""
    if now.get("vouch_pending"):
        waiting = "shown"
    elif could.get("vouch_pending"):
        waiting = " or ".join(words for way, words in WAYS.items() if way in member.contact_dict("any"))
    kept_back = member.pk == match.need.requester_id and match.keeps_the_asker_from(other)
    return Sharing(
        [(way, words, could[way]) for way, words in WAYS.items() if way in could and way not in now],
        added,
        reachable,
        waiting,
        nothing_on_file=shares_only_a_name(member) and not kept_back,
    )


def can_share(match, member, way):
    """Whether the page has a button for this, asked again when one is pressed: a page may have been open a while."""
    sharing = sharing_for(match, member)
    return sharing is not None and way in [kind for kind, _words, _value in sharing.ways]


def already_shares(match, member, way):
    """The same button twice. The answer is the same too, and nothing is saved or sent again."""
    return match.status in ("accepted", "fulfilled") and getattr(match, _column(match, member)) in (way, "any")


def share(match, member, way):
    """Save that `member` shares `way` here. Whoever calls this holds the match's row and has asked can_share.

    Returns whether this is the first thing they ever shared here, which is when the other person is told."""
    column = _column(match, member)
    before = getattr(match, column)
    setattr(match, column, "any" if before not in (None, "", way) else way)
    match.save(update_fields=[column])
    return before is None


def stop_sharing(match, member):
    """Take back what `member` shared here, and nothing else. Returns whether there was anything to take back."""
    column = _column(match, member)
    if not getattr(match, column):
        return False
    setattr(match, column, "")
    match.save(update_fields=[column])
    return True

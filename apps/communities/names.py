"""What a list calls each of the people in it.

A first name is enough on the board, so a parish has more than one Maria. Where a page asks somebody to decide
something about one of them, she is also called by the day she joined. She finds the same day in her own account
settings, so the two of them can check. Never by her username: it's what she signs in with, and it can be her email
address or her phone number.
"""

import re
import unicodedata
from collections import defaultdict

from django.utils import timezone
from django.utils.formats import date_format

# Greek and Cyrillic letters with the shape of ours, and the i without its dot: Maria can be typed with one in it.
_SAME_SHAPE = str.maketrans(
    "\u03b1\u03b2\u03b5\u03b6\u03b7\u03b9\u03ba\u03bc\u03bd\u03bf\u03c1\u03c4\u03c5\u03c7"
    "\u0430\u0432\u0435\u043a\u043c\u043d\u043e\u0440\u0441\u0442\u0443\u0445\u0455\u0456\u0458\u04bb\u04cf\u0501\u051b\u051d\u0131",
    "abezhikmnoptyx" + "abekmhopctyxsijhldqwi",
)
# Letters and marks that show nothing. (So does whatever Unicode calls a format sign, Cf.)
_UNSEEN = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
_JOINED = re.compile("j[o0][i1l]ned")


def plain(name):
    """What there is to see of it, without capitals and accents. Hindi's vowel signs are no accents, and stay."""
    small = unicodedata.normalize("NFKD", unicodedata.normalize("NFKD", name).casefold())
    seen = (c for c in _UNSEEN.sub("", small) if unicodedata.category(c) != "Cf")
    return "".join(c for c in seen if not unicodedata.combining(c)).strip()


def _letters(text):
    """And without its spaces, dots and dashes: what is left of it for somebody who reads quickly."""
    letters = "".join(c for c in text if unicodedata.category(c)[0] in "LMN")
    return letters.translate(_SAME_SHAPE) or text


def _readings(name):
    """What it can be taken for: itself first. With a number or a bracket in it, also each start of it before that.

    Beside a Maria, "Maria 2" and "Maria (mom)" are Marias too, and so is one with a day behind her name: only the
    board says who joined when. Beside each other they differ, and are left alone.
    """
    text = plain(name)
    last = max((i for i, c in enumerate(text) if c.isdigit() or unicodedata.category(c) == "Ps"), default=-1)
    ends = [i for i, c in enumerate(text[: last + 1]) if i and unicodedata.category(c)[0] not in "LMN"]
    return [_letters(text), *(_letters(text[:i]) for i in ends)]


def says_when_they_joined(name):
    """Whether somebody typed that into their own name. The two boxes for a board name ask for just the name."""
    return bool(_JOINED.search(_letters(plain(name))))


def tell_apart(people, among=()):
    """These members, each with what to call them in `known_as`: compared with each other, and with `among`.

    Whoever sees the page has to be allowed to see everybody in `among`: the day beside a name says there is another.
    """
    people = list(people)
    if not people:
        return people
    named, taken_for, readings = defaultdict(dict), defaultdict(dict), {}
    for member in [*among, *people]:
        readings[member.pk] = itself, *starts = _readings(member.display_name)
        named[itself][member.pk] = timezone.localtime(member.joined_at)
        for start in starts:
            taken_for[start][member.pk] = named[itself][member.pk]
    for member in people:
        itself, *starts = readings[member.pk]
        joined = named[itself] | taken_for[itself]
        for start in starts:
            joined |= named[start]
        when = joined[member.pk]
        same_day = sum(other.date() == when.date() for other in joined.values()) > 1
        day = date_format(when, r"M j, Y \a\t g:i A" if same_day else "M j, Y")
        member._known_as = f"{member.display_name} (joined {day})" if len(joined) > 1 else member.display_name
    return people


def by_name(people, among=()):
    """The same, sorted the way a list of names is read. Of two with one name, whoever joined first comes first."""
    return sorted(tell_apart(people, among), key=lambda member: (plain(member.display_name), member.joined_at))

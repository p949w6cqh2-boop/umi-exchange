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
_JOINED = re.compile("j[o0][i1l]ned")


def _plain(name):
    """Without its capitals and accents. The vowel signs of Hindi and its neighbors are no accents, and stay."""
    return "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))


def _letters(text):
    """And without its spaces, dots and dashes: what is left of it for somebody who reads quickly."""
    return "".join(c for c in text if unicodedata.category(c)[0] in "LMN").translate(_SAME_SHAPE)


def _looks(name):
    """What to compare. A day that stands behind a name is no part of it: only the board says who joined when."""
    plain = _plain(name)
    end = next(
        (i for i, c in enumerate(plain) if unicodedata.category(c) == "Ps" and re.search(r"\d", plain[i:])), None
    )
    before = _JOINED.split(_letters(plain[:end]))[0]
    return before or _letters(plain) or plain


def says_when_they_joined(name):
    """Whether somebody typed that into their own name. The two boxes for a board name ask for just the name."""
    return bool(_JOINED.search(_letters(_plain(name))))


def tell_apart(people, among=()):
    """These members, each with what to call them in `known_as`: compared with each other, and with `among`.

    Whoever sees the page has to be allowed to see everybody in `among`: the day beside a name says there is another.
    """
    people = list(people)
    if not people:
        return people
    alike = defaultdict(dict)
    for member in [*among, *people]:
        alike[_looks(member.display_name)][member.pk] = timezone.localtime(member.joined_at)
    for member in people:
        joined = alike[_looks(member.display_name)]
        when = joined[member.pk]
        same_day = sum(other.date() == when.date() for other in joined.values()) > 1
        day = date_format(when, r"M j, Y \a\t g:i A" if same_day else "M j, Y")
        member._known_as = f"{member.display_name} (joined {day})" if len(joined) > 1 else member.display_name
    return people


def by_name(people, among=()):
    """The same, sorted the way a list of names is read. Of two with one name, whoever joined first comes first."""
    return sorted(tell_apart(people, among), key=lambda member: (_plain(member.display_name), member.joined_at))

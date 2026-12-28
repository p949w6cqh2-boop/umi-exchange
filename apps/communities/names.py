"""What a list calls each of the people in it.

A first name is enough on the board, so a parish has more than one Maria. Where a page asks somebody to decide
something about one of them, she is also called by the day she joined. She finds the same day in her own account
settings, so the two of them can check. Never by her username: it's what she signs in with, and it can be her email
address or her phone number.
"""

import unicodedata
from collections import defaultdict

from django.utils import timezone
from django.utils.formats import date_format


def _plain(name):
    """Without its capitals and accents. The vowel signs of Hindi and its neighbors are no accents, and stay."""
    return "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))


def _looks(name):
    """And without its spaces, dots and dashes: what is left of it for somebody who reads quickly."""
    plain = _plain(name)
    return "".join(c for c in plain if unicodedata.category(c)[0] in "LMN") or plain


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

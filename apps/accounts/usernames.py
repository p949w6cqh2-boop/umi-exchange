"""Finding an account by the name a person typed.

A phone capitalizes the first letter of a box unless the page asks it not to, so one person can be
stored as "Martha" and type "martha" the next week. Signing in and both ways back in used to want the
exact capitals, and the paper code was refused with nothing on the page to say why (2026-12-23).
"""

import re
import unicodedata

from django.contrib.auth import get_user_model

NOT_IN_A_USERNAME = re.compile(r"[^\w.@+-]+")


def same_but_for_capitals(one, other):
    """The same name, or the same email address, letter for letter. Whatever iexact finds goes past this.

    Postgres compares in capitals, which also folds look-alikes: a dotless i is an I to it, a long s
    an S. AuthRateLimitMiddleware counts tries by what was typed, in small letters, so every spelling
    that reaches an account must have the same ones.
    """
    return one.lower() == other.lower()


def accounts_named(typed, accounts=None):
    """The accounts a typed username could mean: the exact one alone, else those that differ only by
    capitals (at most two, which is enough to know it is not one person).

    Sign-up has refused a name that differs only by capitals since the 2026-10 bug hunt (L31).
    Accounts made before that can still sit side by side, and each keeps its own exact name.
    """
    accounts = get_user_model().objects.all() if accounts is None else accounts
    typed = (typed or "").strip()
    exact = accounts.filter(username=typed).first()
    if exact is not None:
        return [exact]
    alike = accounts.filter(username__iexact=typed)
    return [account for account in alike if same_but_for_capitals(account.get_username(), typed)][:2]


def fit(typed):
    """A typed name the way an account can hold it: "Maria Garcia" is MariaGarcia, "O'Shea" is OShea.

    Django's own check allows letters and numbers of any language and . @ + - _, and refuses the rest,
    a space too. Sign-up leaves the rest out instead of turning the person away (2026-12-27). An accent
    can arrive as a letter and a mark, so the two are joined first. Look-alike letters are not: a long
    s is no s here, as above.
    """
    return NOT_IN_A_USERNAME.sub("", unicodedata.normalize("NFC", typed or ""))


def counted_as(typed):
    """The one name under which tries at this username are counted (AuthRateLimitMiddleware).

    Every spelling account_named takes for an account has to come out the same here, or each would
    get a count of its own. Small letters can bring back a mark (a capital I with a dot does), so the
    fitting is done again after them.
    """
    return fit(fit(typed).lower())


def account_named(typed):
    """The one account a typed username means, or None: nobody has it, or it could be two people.

    A space or a mark doesn't count here, so the name typed at sign-up signs in as it was typed. Only
    for boxes where a password, a paper code or a phone code is asked as well, and where tries are
    counted by counted_as. A vouch asks for nothing else, so it goes by accounts_named, to the letter.
    """
    found = accounts_named(typed)
    bare = fit(typed)
    if not found and bare:
        found = accounts_named(bare)
    return found[0] if len(found) == 1 else None


def looks_like_contact(name):
    """An email address or a phone number, where a name for the board belongs."""
    name = (name or "").strip()
    if re.search(r"\S@\S", name):
        return True
    return bool(re.fullmatch(r"[\d\s().+-]+", name)) and len(re.sub(r"\D", "", name)) >= 7

"""Finding an account by the name a person typed.

A phone capitalizes the first letter of a box unless the page asks it not to, so one person can be
stored as "Martha" and type "martha" the next week. Signing in and both ways back in used to want the
exact capitals, and the paper code was refused with nothing on the page to say why (2026-12-23).
"""

from django.contrib.auth import get_user_model


def accounts_named(typed, accounts=None):
    """The accounts a typed username could mean: the exact one alone, else those that differ only by
    capitals (at most two, which is enough to know it is not one person).

    Sign-up has refused a name that differs only by capitals since the 2026-10 bug hunt (L31).
    Accounts made before that can still sit side by side, and each keeps its own exact name.
    """
    accounts = get_user_model().objects.all() if accounts is None else accounts
    typed = (typed or "").strip()
    exact = accounts.filter(username=typed).first()
    return [exact] if exact is not None else list(accounts.filter(username__iexact=typed)[:2])


def account_named(typed):
    """The one account a typed username means, or None: nobody has it, or it could be two people."""
    found = accounts_named(typed)
    return found[0] if len(found) == 1 else None

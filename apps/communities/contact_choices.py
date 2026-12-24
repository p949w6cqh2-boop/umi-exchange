"""The ways to be reached that a post form shows.

The ask and offer forms listed "Email", "Phone" and "Any" to everyone. With no phone on the account and
no confirmed email, each of those shared nothing: the helper got a bare name, and the person who had
chosen "Phone" was never told (2026-12-23). "Offer to help" already showed only what would work.
"""

from apps.matches.models import Match


def contact_choices(form, member):
    """(value, label, chosen) for each way that would really reach `member`, in the form's order.

    A choice already sent stays on the page even if it reaches nobody, so a form that comes back for
    a missing title comes back as it was. A new form opens on the value the form starts with ("In-app"
    for an ask, NeedForm) when that would reach them, else on the fullest way that does. The words are
    the ones "Offer to help" uses.
    """
    ways = member.contact_ways()
    chosen = form["contact_pref"].value()
    if not form.is_bound and chosen not in ways:
        chosen = ways[0]
    words = dict(Match.HELPER_CONTACT_CHOICES)
    return [
        (value, words.get(value, label), value == chosen)
        for value, label in form.fields["contact_pref"].choices
        if value in ways or value == chosen
    ]


def shares_only_a_name(member):
    """No phone and no confirmed email on the account: nothing a post could share."""
    return member.contact_ways() == ["in_app"]

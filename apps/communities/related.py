"""Related categories, for suggestions only (#210; the founder's key "86a", 2026-11-29).

An ask used to list offers in its own category only, so a Meals ask never saw a Groceries offer.
Categories are per-community rows with free names and no grouping (no parent, no admin screen), so
the groups live here, by name: no migration. A category whose name is in no group keeps the old
behaviour exactly, same category only.

The groups are deliberately few. They cover the default categories (DEFAULT_CATEGORIES) and the demo
parish's, and they only widen what a page SUGGESTS: matching, contact rules and the board are
untouched. "Communion at home" is in no group on purpose.
"""

from apps.communities.models import Category

RELATED_GROUPS = (
    ("Food", "Meals", "Groceries"),
    ("Home Repair", "Yard Work"),
    ("Tutoring", "Tech Help"),
)


def normalize_name(name):
    """A name as compared: inner spaces collapsed, edges trimmed, case folded. Shared with areas.py."""
    return " ".join((name or "").split()).casefold()


_GROUP_OF = {normalize_name(n): frozenset(normalize_name(m) for m in group) for group in RELATED_GROUPS for n in group}


def related_category_ids(category):
    """Ids of the other categories in the same community whose names share a group with this one."""
    group = _GROUP_OF.get(normalize_name(category.name))
    if not group:
        return []
    return [
        c.id
        for c in Category.objects.filter(community_id=category.community_id).exclude(pk=category.pk)
        if normalize_name(c.name) in group
    ]

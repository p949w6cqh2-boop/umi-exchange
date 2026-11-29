"""A community's own areas (#210; the founder's keys "90a", "90b" and "88", 2026-11-29).

An ask's area used to be free text only, so "Westside" and "west side" never matched, and offers had
no area at all. A coordinator can now list the community's areas once, in its settings, and mark
which of them border each other. With a list, asks and offers pick their area from it; without one,
the area stays free text, as before. The community's area setting is enforced on both forms now:
"required" requires one, "hidden" leaves the field out (before, only the template's label read it).

Everything lives in Community.settings, so there is no migration for the list:

    settings["neighborhood_mode"]  "optional" | "required" | "hidden"
    settings["areas"]              ["Westside", "Downtown", ...]    order kept, unique by name
    settings["area_borders"]       [["Westside", "Downtown"], ...]  each pair names two listed areas

The area is shown publicly, as an ask's always was (docs/threat-model.md), and it never crosses to a
federated peer (apps/federation/discovery.py sends the community's own locality instead).
"""

from django import forms

from apps.communities.related import normalize_name

AREA_MODES = ("optional", "required", "hidden")
MAX_AREAS = 40
MAX_AREA_LENGTH = 100  # Need.neighborhood and Offer.neighborhood are max_length=100


def parse_areas(text):
    """The coordinator's list, one area per line. Returns (names, errors)."""
    names, seen, errors = [], set(), []
    for line in (text or "").splitlines():
        name = " ".join(line.split())
        if not name:
            continue
        if len(name) > MAX_AREA_LENGTH:
            errors.append(f"An area name can be at most {MAX_AREA_LENGTH} characters.")
            continue
        key = normalize_name(name)
        if key not in seen:
            seen.add(key)
            names.append(name)
    if len(names) > MAX_AREAS:
        errors.append(f"A community can list at most {MAX_AREAS} areas.")
    return names, errors


def parse_borders(text, areas):
    """Which listed areas border each other, one pair per line ("Westside, Downtown").

    Returns (pairs, errors). Each pair is spelled as the list spells it; a pair given twice, in either
    order, is kept once."""
    by_key = {normalize_name(a): a for a in areas}
    pairs, seen, errors = [], set(), []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        parts = [normalize_name(p) for p in line.split(",")]
        if len(parts) != 2 or not all(parts):
            errors.append(f'"{line.strip()}": name two areas, with a comma between them.')
            continue
        if parts[0] == parts[1]:
            errors.append(f'"{line.strip()}": an area cannot border itself.')
            continue
        missing = [p for p in parts if p not in by_key]
        if missing:
            errors.append(f'"{line.strip()}": both areas must be in the list above.')
            continue
        pair = frozenset(parts)
        if pair not in seen:
            seen.add(pair)
            pairs.append([by_key[parts[0]], by_key[parts[1]]])
    return pairs, errors


def bordering_map(community):
    """{area name, compared: set of the names that border it}, both directions."""
    borders = {}
    for pair in (community.settings or {}).get("area_borders") or []:
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            a, b = (normalize_name(p) for p in pair)
            if a and b and a != b:
                borders.setdefault(a, set()).add(b)
                borders.setdefault(b, set()).add(a)
    return borders


def area_rank(mine, theirs, borders):
    """0 the same area, 1 a bordering one, 2 anything else (or no area on either side)."""
    a, b = normalize_name(mine), normalize_name(theirs)
    if not a or not b:
        return 2
    if a == b:
        return 0
    return 1 if b in borders.get(a, ()) else 2


def fit_area_field(form, community, attrs):
    """Shape a post form's area field to the community's setting (88) and list (90a)."""
    if community is None or "neighborhood" not in form.fields:
        return
    mode = community.neighborhood_mode
    if mode == "hidden":
        del form.fields["neighborhood"]
        return
    required = mode == "required"
    areas = community.area_list
    if areas:
        form.fields["neighborhood"] = forms.ChoiceField(
            choices=[("", "Choose an area")] + [(a, a) for a in areas],
            required=required,
            widget=forms.Select(attrs={**attrs, "class": f"{attrs.get('class', '')} min-h-[44px]".strip()}),
        )
    else:
        form.fields["neighborhood"].required = required

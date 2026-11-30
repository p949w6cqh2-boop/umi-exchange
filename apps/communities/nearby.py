"""Nearby help first, by ZIP code (#210; the founder's key "91", 2026-11-29).

A person may give their ZIP code once, in account settings (User.postal_code). It is never shown to
anyone and never leaves this server: it is used only to put the nearest help first in the two
suggestion panels, and to honour an offer's "how far can you go" (Offer.radius, in km; null means
any distance). Suggestions are never matching: nothing here changes who can propose to whom.

Distances run between the centres of two ZIP code areas, from the U.S. Census Bureau's 2024 ZCTA
Gazetteer (2024_Gaz_zcta_national.zip, public domain under 17 U.S.C. 105), kept here rounded to
0.01 degree, about a kilometre (data/us_zip_points_2024.csv.gz, 33,791 areas). US ZIPs only. A ZIP
the file does not know (a PO-box-only ZIP, a retired one) has no distance: it ranks after the known
ones and is never dropped by a radius.

Named limit (docs/threat-model.md): suggestions are ordered by distance and a radius drops what lies
beyond it, so a member who keeps changing their own ZIP and radius could narrow down which ZIP area
another member gave. That is about as coarse as the public area already is.
"""

import csv
import gzip
import math
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "us_zip_points_2024.csv.gz"
KM_PER_MILE = 1.609344
EARTH_RADIUS_KM = 6371.0088
_ZIP = re.compile(r"(\d{5})(?:-\d{4})?")


def normalize_zip(value):
    """ "" for blank, the five digits for a ZIP or ZIP+4, None for anything else."""
    value = (value or "").strip()
    if not value:
        return ""
    m = _ZIP.fullmatch(value)
    return m.group(1) if m else None


@lru_cache(maxsize=1)
def _points():
    with gzip.open(DATA, "rt", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        next(reader)  # zip,lat,lon
        return {code: (float(lat), float(lon)) for code, lat, lon in reader}


def zip_point(code):
    return _points().get(code) if code else None


def distance_km(a, b):
    """Great-circle km between two ZIP centres, or None when either is unknown."""
    pa, pb = zip_point(a), zip_point(b)
    if pa is None or pb is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*pa, *pb))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def beyond_radius(radius_km, a, b):
    """True only when there is a radius and both places are known and farther apart than it."""
    if not radius_km:
        return False
    d = distance_km(a, b)
    return d is not None and d > radius_km


def distance_rank(a, b):
    """A sort key: the distance, or infinity when it cannot be known."""
    d = distance_km(a, b)
    return math.inf if d is None else d


def miles_to_km(miles):
    return round(miles * KM_PER_MILE)


def km_to_miles(km):
    return round(km / KM_PER_MILE)

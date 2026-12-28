"""Dates people type."""

from django.core.exceptions import ValidationError

FIRST_YEAR, LAST_YEAR = 1900, 2100


def check_the_year(when):
    """Refuses a year that can't be right: 26 typed for 2026, or one so early or late it can't be read back."""
    if not FIRST_YEAR <= when.year <= LAST_YEAR:
        raise ValidationError("Check the year.")

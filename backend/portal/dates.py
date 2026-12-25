"""The dates that the portal accepts.

Year 9999 is a valid date, but it no longer is one in a timezone ahead of it, or a day later. One such
date stops every list and job that has to calculate with it.
"""

from django.core.exceptions import ValidationError

FIRST, LAST = 2000, 2099


def sensible(value):
    """This date or time, when its year is one that a college can mean."""
    if value is not None and not FIRST <= value.year <= LAST:
        raise ValidationError(f"Choose a year from {FIRST} to {LAST}.")
    return value

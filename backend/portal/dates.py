"""The dates that the portal accepts.

Year 9999 is a valid date, but it no longer is one in a timezone ahead of it, or a day later. One such
date stops every list and job that has to calculate with it.
"""

from django.core.exceptions import ValidationError

FIRST, LAST = 2000, 2099
BORN = 1900  # an answer to a form can be somebody's date of birth


def sensible(value, first=FIRST):
    """This date or time, when its year is one that a college can mean."""
    if value is not None and not first <= value.year <= LAST:
        raise ValidationError(f"Choose a year from {first} to {LAST}.")
    return value

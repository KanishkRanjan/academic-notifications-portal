"""Class timetables for staff: one batch's week, or one day across the whole college.

Classes come from published timetables, the newest one for each batch and date (see documents.py). A
batch without a timetable on a day has nothing to show, so the day view names those batches rather
than calling rooms free.
"""

import datetime
import re

from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils import timezone


from . import documents, roster
from .models import AcademicPeriod, Batch, with_labs


def _date(value, default):
    if not value:
        return default
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Choose a date.") from None


def _batches():
    """This academic year's batches, without removed ones."""
    period = roster.current_period(timezone.now())
    found = Batch.objects.open().filter(period=period) if period else Batch.objects.none()
    return period, found.select_related("year").order_by("year__number", "name")


def directory(user):
    """This academic year's batches, and which of them this person may add a timetable for.

    Next year's come along once it has batches, so that its timetables can be ready on the first day.
    """
    period, batches = _batches()
    rights = documents.TimetableRights(user)

    def listed(found):
        return [
            {
                "id": batch.pk,
                "name": batch.name,
                "year": batch.year.number,
                "can_write": rights.may("write", batch.pk),
            }
            for batch in found
        ]

    coming = AcademicPeriod.objects.filter(starts__gt=documents.today()).order_by("starts").first()
    upcoming = coming and listed(
        Batch.objects.open().filter(period=coming).select_related("year").order_by("year__number", "name")
    )
    return {
        "period": period and period_dates(period),
        "batches": listed(batches),
        "next": {"period": period_dates(coming), "batches": upcoming} if upcoming else None,
    }


def period_dates(period):
    return {"name": period.name, "starts": period.starts.isoformat(), "ends": period.ends.isoformat()}


def _only(session, batch, labs):
    """The lab groups a class is for, or none when it is for the whole batch, however it was listed."""
    if any(b.pk == batch.pk for b in session.for_batches):
        return []
    found = {g.pk for g in session.for_labs} & set(labs)
    return [] if found == set(labs) else sorted(labs[pk] for pk in found)


def week(user, batch_id, value=None):
    """One batch's classes for a week. A class for only some of its lab groups names them."""
    _, batches = _batches()
    batch = batches.filter(pk=batch_id).prefetch_related(with_labs()).first()
    if batch is None:
        raise Http404
    start = _date(value, documents.monday(documents.today()))
    if start.weekday() != 0:
        raise ValidationError("Choose a Monday.")
    labs = {lab.pk: lab.name for lab in batch.lab_groups.all()}
    shown = documents.Shown(start, start + datetime.timedelta(days=6), [batch.pk])
    current = next(iter(shown.all(batch.pk)), None)
    rights = documents.TimetableRights(user)
    return {
        "batch": {"id": batch.pk, "label": documents.batch_name(batch)},
        "week_start": start.isoformat(),
        "sessions": [
            {**documents.class_row(session), "labs": _only(session, batch, labs)}
            for session in documents.classes(start, 7, [batch.pk], labs, shown)
        ],
        **documents.week_state(shown, batch.pk),
        "timetable": current
        and {
            "id": str(current.document_id),
            "title": current.document.title,
            "starts_on": current.starts.isoformat(),
            "ends_on": current.ends.isoformat(),
        },
        "can_write": rights.may("write", batch.pk),
    }


def _room_order(label):
    return [
        (0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.findall(r"\d+|\D+", label)
    ]


def day(value=None):
    """Every batch's classes on one day, the rooms they use, and what the list leaves out."""
    chosen = _date(value, documents.today())
    _, batches = _batches()
    batches = list(batches.prefetch_related(with_labs()))
    labs = {batch.pk: {lab.pk: lab.name for lab in batch.lab_groups.all()} for batch in batches}
    start = documents.monday(chosen)
    shown = documents.Shown(start, start + datetime.timedelta(days=6))
    week = documents.classes(start, 7, labs, [pk for found in labs.values() for pk in found], shown)
    sessions = [s for s in week if s.starts.astimezone(documents.zone()).date() == chosen]

    # Every room this week's timetables use, spelled one way.
    rooms, used = {}, {}
    for session in week:
        for room in session.rooms:
            key = documents.normal(room)
            rooms[key] = min(rooms.get(key, room), room)
    for session in sessions:
        for key in {documents.normal(room) for room in session.rooms}:
            used.setdefault(key, []).append(session)

    def audience(session):
        reached = {b.pk for b in session.for_batches} | {g.batch_id for g in session.for_labs}
        found = []
        for batch in batches:
            if batch.pk in reached:
                only = _only(session, batch, labs[batch.pk])
                found.append(documents.batch_name(batch) + (f" ({', '.join(only)})" if only else ""))
        return found

    missing = {}
    for batch in batches:
        if not shown.on(batch.pk, chosen):
            missing.setdefault(batch.year.number, []).append(batch.name)

    def same(one, other):
        """One class that two batches' timetables each list is shared, not a clash."""
        return (
            one.starts,
            one.ends,
            one.kind,
            *map(documents.normal, [one.subject_label, *sorted(one.rooms)]),
        ) == (
            other.starts,
            other.ends,
            other.kind,
            *map(documents.normal, [other.subject_label, *sorted(other.rooms)]),
        )

    def overlaps(session):
        return [
            {"room": rooms[key], "session": other.pk}
            for key in sorted({documents.normal(room) for room in session.rooms})
            for other in used[key]
            if other.pk != session.pk
            and other.starts < session.ends
            and session.starts < other.ends
            and not same(session, other)
        ]

    return {
        "date": chosen.isoformat(),
        "holiday": documents.holidays(chosen, chosen).get(chosen),
        "sessions": [
            {
                **documents.class_row(session),
                "rooms": sorted({rooms[documents.normal(room)] for room in session.rooms}, key=_room_order),
                "audience": audience(session),
                "overlaps": overlaps(session),
            }
            for session in sessions
        ],
        "rooms": sorted(rooms.values(), key=_room_order),
        "missing": [{"year": year, "batches": names} for year, names in missing.items()],
    }

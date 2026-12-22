"""Class timetables for staff: one batch's week, or one day across the whole college.

Classes come from published timetable imports, which cover one week each. A batch without an import
for a week has nothing to show, so the day view names those batches rather than calling rooms free.
"""

import datetime
import re

from django.core.exceptions import ValidationError
from django.db.models import Prefetch, Q
from django.http import Http404
from django.utils import timezone


from . import documents, roster
from .models import Batch, ClassSession, LabGroup, with_labs


def _date(value, default):
    if not value:
        return default
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Choose a date.") from None


def _today():
    return timezone.localdate(timezone=documents.zone())


def _monday(day):
    return day - datetime.timedelta(days=day.weekday())


def _batches():
    """This academic year's batches, without removed ones."""
    period = roster.current_period(timezone.now())
    found = Batch.objects.open().filter(period=period) if period else Batch.objects.none()
    return period, found.select_related("year").order_by("year__number", "name")


def _batch_label(batch):
    return f"Year {batch.year.number} · Batch {batch.name}"


def directory():
    period, batches = _batches()
    return {
        "period": period.name if period else None,
        "batches": [{"id": batch.pk, "name": batch.name, "year": batch.year.number} for batch in batches],
    }


def _only(session, batch, labs):
    """The lab groups a class is for, or none when it is for the whole batch, however it was listed."""
    if any(b.pk == batch.pk for b in session.batches.all()):
        return []
    found = {g.pk for g in session.lab_groups.all()} & set(labs)
    return [] if found == set(labs) else sorted(labs[pk] for pk in found)


def week(batch_id, value=None):
    """One batch's classes for a week. A class for only some of its lab groups names them."""
    _, batches = _batches()
    batch = batches.filter(pk=batch_id).prefetch_related(with_labs()).first()
    if batch is None:
        raise Http404
    start = _date(value, _monday(_today()))
    if start.weekday() != 0:
        raise ValidationError("Choose a Monday.")
    labs = {lab.pk: lab.name for lab in batch.lab_groups.all()}
    sessions = documents.classes(Q(batches=batch) | Q(lab_groups__in=labs), start, 7).prefetch_related(
        "batches", "lab_groups"
    )
    return {
        "batch": {"id": batch.pk, "label": _batch_label(batch)},
        "week_start": start.isoformat(),
        "sessions": [
            {**documents.class_row(session), "labs": _only(session, batch, labs)} for session in sessions
        ],
    }


def _room_order(label):
    return [
        (0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.findall(r"\d+|\D+", label)
    ]


def day(value=None):
    """Every batch's classes on one day, the rooms they use, and what the list leaves out."""
    chosen = _date(value, _today())
    _, batches = _batches()
    batches = list(batches.prefetch_related(with_labs()))
    ids = [batch.pk for batch in batches]
    reach = Q(batches__in=ids) | Q(lab_groups__in=LabGroup.objects.open().filter(batch__in=ids))
    sessions = list(
        documents.classes(reach, chosen, 1).prefetch_related(
            Prefetch("batches", queryset=Batch.objects.filter(pk__in=ids)),
            Prefetch(
                "lab_groups",
                queryset=LabGroup.objects.open().filter(batch__in=ids),
            ),
        )
    )
    included = set()
    for batch_id, lab_batch_id in (
        documents.classes(reach, _monday(chosen), 7).order_by().values_list("batches", "lab_groups__batch")
    ):
        included |= {batch_id, lab_batch_id}

    rooms, used = {}, {}
    for named in (
        ClassSession.objects.filter(reach, document__in=documents.live_documents("timetable"))
        .order_by()
        .values_list("rooms", flat=True)
        .distinct()
    ):
        for room in named:
            key = documents.normal(room)
            rooms[key] = min(rooms.get(key, room), room)
    for session in sessions:
        for key in {documents.normal(room) for room in session.rooms}:
            used.setdefault(key, []).append(session)

    labs = {batch.pk: {lab.pk: lab.name for lab in batch.lab_groups.all()} for batch in batches}

    def audience(session):
        reached = {b.pk for b in session.batches.all()} | {g.batch_id for g in session.lab_groups.all()}
        found = []
        for batch in batches:
            if batch.pk in reached:
                only = _only(session, batch, labs[batch.pk])
                found.append(_batch_label(batch) + (f" ({', '.join(only)})" if only else ""))
        return found

    missing = {}
    for batch in batches:
        if batch.pk not in included:
            missing.setdefault(batch.year.number, []).append(batch.name)

    def overlaps(session):
        return [
            {"room": rooms[key], "session": other.pk}
            for key in sorted({documents.normal(room) for room in session.rooms})
            for other in used[key]
            if other.pk != session.pk and other.starts < session.ends and session.starts < other.ends
        ]

    return {
        "date": chosen.isoformat(),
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

import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .access import audit, clean_reason, lock_portal, require, resolve
from .models import (
    AcademicPeriod,
    Batch,
    LabGroup,
    Membership,
    RosterOperation,
    Scope,
    Student,
    StudyYear,
    with_labs,
    Enrolment,
    Offering,
)

UNDO_DAYS = 14
STUDYING = {"active", "repeat"}
AWAY = {"leave", "defer"}
LEFT = {"withdraw", "graduate"}
# What a planned change that is not a move is called.
PLANNED = {"graduate": "graduation", "withdraw": "withdrawal", "leave": "leave", "defer": "deferral"}


def current_membership(student, at):
    return (
        Membership.objects.filter(student=student, starts__lte=at, cancelled_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .first()
    )


def studying(at):
    """The accounts of everybody who is a student of a batch at this moment, not away and not gone."""
    return (
        Membership.objects.filter(starts__lte=at, cancelled_at=None, status__in=STUDYING)
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .values("student__user")
    )


def _histories(students):
    """These students' placements by student, first to last."""
    found = {}
    for m in (
        Membership.objects.filter(student__in=students, cancelled_at=None)
        .select_related("batch__year", "batch__period", "lab_group")
        .order_by("starts")
    ):
        found.setdefault(m.student_id, []).append(m)
    return found


def _placed_at(known, at):
    return next((m for m in known if m.starts <= at and (m.ends is None or m.ends > at)), None)


def _following(known, at):
    return next((m for m in known if m.starts > at), None)


def prepare(actor, operation_id, moves, at, *, reason=""):
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    if at < timezone.now() - timezone.timedelta(minutes=5):
        raise ValidationError("Roster changes cannot rewrite historical membership.")
    ids = {m["student_id"] for m in moves}
    if not moves or len(moves) > 2000 or len(ids) != len(moves):
        raise ValidationError("Select distinct students, up to 2000 per operation.")
    if Student.objects.filter(pk__in=ids).count() != len(ids):
        raise ValidationError("One or more of these students are unavailable. Refresh the list.")
    from .academic import validate_membership_date

    known = _histories(ids)
    batches = Batch.objects.select_related("year", "period").in_bulk({m["batch_id"] for m in moves})
    labs = LabGroup.objects.in_bulk({m["lab_group_id"] for m in moves if m.get("lab_group_id")})
    payload = {"at": at.isoformat(), "moves": []}
    for move in moves:
        old = _placed_at(known.get(move["student_id"], []), at)
        batch, lab = batches[move["batch_id"]], move.get("lab_group_id")
        if lab and (lab not in labs or labs[lab].batch_id != batch.pk):
            raise ValidationError("Choose a lab group in the destination batch.")
        if move["status"] not in STUDYING | AWAY | LEFT:
            raise ValidationError("Invalid roster exception.")
        if move["status"] not in LEFT:
            validate_membership_date(batch, at)
        elif not old or batch.pk != old.batch_id:
            raise ValidationError("Graduation or withdrawal must retain the prior batch for history.")
        if old and at <= old.starts:
            raise ValidationError("Transfer must follow the prior membership start.")
        payload["moves"].append(
            {
                **move,
                "previous_id": old.pk if old else None,
                "previous_end": old.ends.isoformat() if old and old.ends else None,
                "batch_name": str(batch),
            }
        )
    existing = RosterOperation.objects.filter(pk=operation_id).first()
    if existing:
        if existing.payload != payload or existing.actor_id != actor.pk:
            raise ValidationError("Operation ID was already used with another plan.")
        return existing
    return RosterOperation.objects.create(
        id=operation_id or uuid.uuid4(), actor=actor, payload=payload, reason=reason
    )


@transaction.atomic
def confirm(actor, operation):
    lock_portal()
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    operation = RosterOperation.objects.select_for_update().get(pk=operation.pk)
    if operation.actor_id != actor.pk:
        raise ValidationError("Only the preview author may confirm.")
    if operation.confirmed:
        return operation
    at = timezone.datetime.fromisoformat(operation.payload["at"])
    if at < timezone.now() - timezone.timedelta(minutes=5):
        raise ValidationError("This preview has expired. Prepare a new change.")
    moves = operation.payload["moves"]
    ids = [move["student_id"] for move in moves]
    known, ended, created = _histories(ids), [], []
    for move in moves:
        rows = known.get(move["student_id"], [])
        old = _placed_at(rows, at)
        if (old.pk if old else None) != move["previous_id"] or (
            old.ends.isoformat() if old and old.ends else None
        ) != move["previous_end"]:
            raise ValidationError("Roster changed after preview; create a new operation.")
        later = next((m for m in rows if m.starts >= at), None)
        if later and (not move.get("keep_later") or later.starts <= at):
            raise ValidationError("A later membership already exists.")
        if old:
            old.ends = at
            ended.append(old)
        created.append(
            Membership(
                student_id=move["student_id"],
                batch_id=move["batch_id"],
                lab_group_id=move.get("lab_group_id"),
                starts=at,
                ends=later.starts if later else None,
                status=move["status"],
                roster_operation=operation,
            )
        )
    Membership.objects.bulk_update(ended, ["ends"], batch_size=500)
    Membership.objects.bulk_create(created, batch_size=500)
    rebuild_enrolments(ids, at)
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    audit(actor, "roster.confirm", operation.pk, operation.reason)
    return operation


def rebuild_enrolments(student_ids, at):
    """Make subject enrolments from `at` onwards match these students' placements, in a fixed number of queries.

    What was already attended before `at` is kept, and a subject that simply goes on stays one enrolment.
    """
    placements = list(
        Membership.objects.filter(student__in=student_ids, cancelled_at=None, status__in=STUDYING)
        .filter(Q(ends=None) | Q(ends__gt=at))
        .select_related("batch")
    )
    taught = {}
    for offering in Offering.objects.filter(
        period__in={m.batch.period_id for m in placements}
    ).prefetch_related("years", "batches", "labs"):
        for kind, group in (
            ("year", offering.years.all()),
            ("batch", offering.batches.all()),
            ("lab", offering.labs.all()),
        ):
            for item in group:
                taught.setdefault((offering.period_id, kind, item.pk), set()).add(offering.pk)
    wanted = {}
    for m in placements:
        offerings = set()
        for kind, pk in (("year", m.batch.year_id), ("batch", m.batch_id), ("lab", m.lab_group_id)):
            offerings |= taught.get((m.batch.period_id, kind, pk), set())
        for pk in sorted(offerings):
            wanted[m.student_id, pk, max(at, m.starts)] = m.ends
    running = Enrolment.objects.filter(student__in=student_ids, cancelled_at=None).filter(
        Q(ends=None) | Q(ends__gt=at)
    )
    running.filter(starts__gte=at).update(cancelled_at=timezone.now())
    going_on = list(running.filter(starts__lt=at))
    for enrolment in going_on:
        enrolment.ends = wanted.pop((enrolment.student_id, enrolment.offering_id, at), at)
    Enrolment.objects.bulk_update(going_on, ["ends"], batch_size=500)
    Enrolment.objects.bulk_create(
        [
            Enrolment(student_id=student, offering_id=offering, starts=starts, ends=ends)
            for (student, offering, starts), ends in wanted.items()
        ],
        batch_size=1000,
    )


# Moving and undoing from the Batches page ---------------------------------------------------------


def placement_label(batch, lab=None):
    return f"Year {batch.year.number} · Batch {batch.name}" + (f" · {lab.name}" if lab else "")


def _planned_row(m):
    return {
        "label": placement_label(m.batch, m.lab_group),
        "starts": m.starts.isoformat(),
        "status": m.status,
    }


def person(student):
    return student.user.get_full_name() or student.user.username


class _Open:
    """The open lab groups and the subjects of the batches a move leads to, each asked for once."""

    def __init__(self):
        self.groups, self.subjects = {}, {}

    def labs(self, batch):
        if batch.pk not in self.groups:
            self.groups[batch.pk] = list(batch.lab_groups.open())
        return self.groups[batch.pk]

    def lab(self, batch, name):
        return next((lab for lab in self.labs(batch) if lab.name.casefold() == name.casefold()), None)

    def codes(self, batch, lab):
        key = (batch.pk, lab.pk if lab else None)
        if key not in self.subjects:
            offerings = Offering.for_membership(Membership(batch=batch, lab_group=lab))
            self.subjects[key] = set(offerings.values_list("subject__code", flat=True))
        return self.subjects[key]


def _destination(student, old, status, batch, lab, plan, found):
    """The batch and lab a move leads to, keeping what the student has unless it is changed.

    `plan` is the planned placement being changed, if any; otherwise `old` is what is changing.
    """
    keep = plan or old
    if status not in STUDYING:
        if old is None:
            raise ValidationError(f"{person(student)} is not in a batch yet.")
        # Leaving is recorded against the batch they were in.
        return (old if status in LEFT else keep).batch, (old if status in LEFT else keep).lab_group
    if batch is None:
        raise ValidationError("Choose a batch.")
    if lab is not None:
        if lab.batch_id != batch.pk:
            raise ValidationError("Choose a lab group in the destination batch.")
        return batch, lab
    if keep and keep.lab_group:
        lab = found.lab(batch, keep.lab_group.name)
    if lab is None and (not keep or keep.batch.year_id == batch.year_id) and found.labs(batch):
        raise ValidationError(f"Choose a lab group in Batch {batch.name}.")
    return batch, lab


def _warnings(old, batch, status, plan=None):
    """What makes a move serious enough to ask twice. Empty for a move within the same study year."""
    found = []
    before, after = (old.batch.year.number if old else None), batch.year.number
    if plan and plan.batch.year_id == batch.year_id and plan.status not in LEFT:
        pass  # Only the batch or lab of the plan changes.
    elif plan and before == after and status == "active":
        found.append(f"Stays in Year {after} next year.")
    elif before and before != after:
        found.append(f"Moves {'up' if after > before else 'back'} from Year {before} to Year {after}.")
        skipped = [str(n) for n in range(before + 1, after)]
        if skipped:
            found.append(f"Skips Year {' and Year '.join(skipped)}.")
    elif old and old.status in STUDYING and old.batch.period_id != batch.period_id and status == "active":
        found.append(f"Stays in Year {after} for another academic year.")
    if status == "repeat" and (not (plan or old) or (plan or old).status != "repeat"):
        found.append(f"Will be recorded as repeating Year {after}.")
    if status in AWAY:
        found.append(
            f"Will be {'on leave' if status == 'leave' else 'deferred'}: no new batch or subject notices "
            "until they return."
        )
    if status in LEFT:
        found.append(
            f"Will be recorded as {'graduated' if status == 'graduate' else 'withdrawn'}: no new batch or "
            "subject notices. Their account stays open until it is deactivated."
        )
    if status == "active" and old and old.status not in STUDYING:
        found.append("Returns to study and starts receiving batch and subject notices again.")
    return found


def _open_now(data):
    """The chosen batch and lab as they are under the lock."""
    from .academic import still_open

    return [
        next(iter(still_open([row] if row else [])), None) for row in (data.get("batch"), data.get("lab"))
    ]


def _next_year_plan(known, now):
    """What is planned for the student in an academic year that has not started, or instead of joining it."""
    zone = ZoneInfo(settings.ACADEMIC_TIME_ZONE)
    day = timezone.localdate(now, zone)
    return next(
        (
            m
            for m in known
            if m.starts > now
            and (
                m.batch.period.starts > day
                # Whoever graduates or withdraws when the year ends keeps their last batch.
                or (m.status in LEFT and timezone.localdate(m.starts, zone) > m.batch.period.ends)
            )
        ),
        None,
    )


def _check_day(student, status, batch, at):
    from .academic import validate_membership_date

    day = timezone.localdate(at, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    if status in AWAY and batch.period.ends < day:
        raise ValidationError(f"{person(student)} has no batch in this academic year. Choose a batch first.")
    if status not in LEFT:
        validate_membership_date(batch, at)


def check_move(actor, data):
    """Everything a move would change, without saving. `move` applies the same rules."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now, status = timezone.now(), data["status"]
    at = data.get("starts") or now
    if at < now - timezone.timedelta(minutes=5):
        raise ValidationError("Choose a start that is not in the past, or leave it empty for now.")
    chosen, chosen_lab = _open_now(data)
    # Deactivated students too: otherwise their batch could never be emptied and removed.
    students = list(Student.objects.filter(pk__in=data["students"]).select_related("user").order_by("pk"))
    if len(students) != len(set(data["students"])):
        raise ValidationError("One or more of these students are unavailable. Refresh the list.")
    known, found, rows = _histories(data["students"]), _Open(), []
    for student in students:
        history, plan = known.get(student.pk, []), None
        if data.get("planned"):
            plan = _next_year_plan(history, now)
            if plan is None:
                raise ValidationError(f"{person(student)} has no planned move to change.")
            if rows and plan.starts != at:
                raise ValidationError("Choose students whose plans start at the same time.")
            at = plan.starts
            old = next((m for m in history if m.ends == at), None)
        else:
            old = _placed_at(history, at)
            if old and at <= old.starts:
                raise ValidationError(
                    f"{person(student)} already has a move at this moment. "
                    + (
                        "Change it under Next year, or choose another time."
                        if old == _next_year_plan(history, now)
                        else "Undo it in Recent moves first, or choose another time."
                    )
                )
        rows.append((student, old, plan, _following(history, at)))
    current = {}
    for student_id, code in (
        Enrolment.objects.filter(student__in=data["students"], starts__lte=at, cancelled_at=None)
        .filter(Q(ends=None) | Q(ends__gt=at))
        .values_list("student_id", "offering__subject__code")
    ):
        current.setdefault(student_id, set()).add(code)
    changes = []
    for student, old, plan, later in rows:
        now_at, outcome = plan or old, status
        batch, lab = _destination(student, old, status, chosen, chosen_lab, plan, found)
        if (
            status == "active"
            and now_at
            and now_at.status == "repeat"
            and (now_at.batch.year_id, now_at.batch.period_id) == (batch.year_id, batch.period_id)
        ):
            outcome = "repeat"  # Another batch or lab group in the same year does not end a repeated year.
        if status == "repeat" and old and batch.year.number > old.batch.year.number:
            raise ValidationError(
                f"{person(student)} is in Year {old.batch.year.number} and cannot repeat Year {batch.year.number}."
            )
        if now_at and (now_at.batch_id, now_at.lab_group_id, now_at.status) == (
            batch.pk,
            lab.pk if lab else None,
            outcome,
        ):
            raise ValidationError(f"{person(student)} is already there.")
        _check_day(student, status, batch, at)
        warnings = _warnings(old, batch, outcome, plan)
        if later and status in LEFT:
            what = PLANNED.get(later.status) or f"move to {placement_label(later.batch, later.lab_group)}"
            warnings.append(f"The planned {what} is cancelled too.")
            later = None
        before = current.get(student.pk, set())
        coming = found.codes(batch, lab) if status in STUDYING else set()
        changes.append(
            {
                "student_id": student.pk,
                "name": person(student),
                "active": student.user.is_active,
                "before": placement_label(now_at.batch, now_at.lab_group) if now_at else None,
                "after": placement_label(batch, lab),
                "batch_id": batch.pk,
                "lab_group_id": lab.pk if lab else None,
                "status": outcome,
                "warnings": warnings,
                "subjects_end": sorted(before - coming),
                "subjects_start": sorted(coming - before),
                "planned": _planned_row(later) if later else None,
            }
        )
    serious = any(change["warnings"] for change in changes)
    if serious and len(changes) > 1:
        raise ValidationError("Change one student at a time when their year or status changes.")
    return {
        "at": at.isoformat(),
        "changes": changes,
        "needs_confirmation": serious,
        "notes": _size_notes(changes, status),
    }


def _size_notes(changes, status):
    """Say when a move takes a batch over its size. Staff may still go ahead."""
    batch = Batch.objects.filter(pk__in={c["batch_id"] for c in changes}).select_related("period").first()
    if status not in STUDYING or batch is None or not batch.capacity:
        return []
    now = timezone.now()
    placements = (
        Membership.objects.filter(starts__gt=now, cancelled_at=None, student__user__is_active=True)
        if batch.period.starts > timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
        else _current_placements(now)
    )
    there = set(placements.filter(batch=batch, status__in=STUDYING).values_list("student_id", flat=True))
    coming = {c["student_id"] for c in changes if c["active"]} - there
    total = len(there) + len(coming)
    if not coming or total <= batch.capacity:
        return []
    return [f"Batch {batch.name} will have {total} of {batch.capacity} students."]


@transaction.atomic
def move(actor, operation_id, data):
    """Move students now or from a later date. The same operation ID never moves anyone twice."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    lock_portal()
    reason = clean_reason(data["reason"])
    request = {
        "students": sorted(set(data["students"])),
        "status": data["status"],
        "batch": data["batch"].pk if data.get("batch") else None,
        "lab": data["lab"].pk if data.get("lab") else None,
        "starts": data["starts"].isoformat() if data.get("starts") else None,
        "planned": bool(data.get("planned")),
        "reason": reason,
    }
    existing = RosterOperation.objects.filter(pk=operation_id).first()
    if existing:
        if existing.actor_id != actor.pk or existing.payload.get("request") != request:
            raise ValidationError("This request was already used for another change.")
        return existing
    checked = check_move(actor, data)
    if checked["needs_confirmation"]:
        warnings, shown = checked["changes"][0]["warnings"], data.get("warnings")
        if not data.get("acknowledged"):
            raise ValidationError(" ".join(warnings) + " Confirm that this is intended.")
        if shown is not None and shown != warnings:
            raise ValidationError("This student changed since you looked. Check the change again.")
    moves = [
        {
            **{key: change[key] for key in ("student_id", "batch_id", "lab_group_id", "status")},
            "keep_later": bool(change["planned"]),
            "before": change["before"],
            "after": change["after"],
        }
        for change in checked["changes"]
    ]
    at = datetime.fromisoformat(checked["at"])
    plans = _cancel_plans(
        data["students"],
        lambda m: (m.starts > at and data["status"] in LEFT) or (m.starts == at and data.get("planned")),
    )
    operation = prepare(actor, operation_id, moves, at, reason=reason)
    # Undoing this move brings these plans back.
    Membership.objects.filter(pk__in=plans).update(cancelled_by=operation)
    operation.payload["request"] = request
    operation.save(update_fields=["payload"])
    return confirm(actor, operation)


def _cancel_plans(students, chosen):
    """Cancel the chosen placements, which have not started, and let the earlier ones go on. `confirm` then
    puts the subjects right."""
    now, changed, cancelled = timezone.now(), [], []
    for known in _histories(students).values():
        previous = None
        for m in known:
            if not chosen(m):
                previous = m
                continue
            if previous and previous.ends == m.starts:
                previous.ends = m.ends
                changed.append(previous)
            m.cancelled_at = now
            changed.append(m)
            cancelled.append(m.pk)
    Membership.objects.bulk_update(
        {m.pk: m for m in changed}.values(), ["ends", "cancelled_at"], batch_size=500
    )
    return cancelled


def undo_deadline(operation):
    return datetime.fromisoformat(operation.payload["at"]) + timezone.timedelta(days=UNDO_DAYS)


def replaced_since(placed, known, now):
    """Whether a placement is over: it ended, or a later change took its place.

    `known` holds the student's placements. One planned earlier, or a move that ends before this one
    starts, does not count.
    """
    return bool(placed.ends and placed.ends <= now) or any(
        m.pk > placed.pk and m.starts > placed.starts for m in known
    )


def _return_to(previous, now, still):
    """Where an undone student goes: the earlier batch, or its match once the college has left that year.

    `still` is the ended academic year that most students are in, or go back to with this undo.
    """
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    lab = previous.lab_group if previous.lab_group and not previous.lab_group.archived_at else None
    if previous.batch.archived_at:
        return None, None, None
    period = previous.batch.period
    if period.starts <= day <= period.ends or period == still:
        return previous.batch, lab, previous.status
    batch = (
        Batch.objects.open()
        .filter(
            period__starts__lte=day,
            period__ends__gte=day,
            year_id=previous.batch.year_id,
            name__iexact=previous.batch.name,
        )
        .select_related("year")
        .first()
    )
    lab = (
        batch.lab_groups.open().filter(name__iexact=previous.lab_group.name).first()
        if batch and previous.lab_group
        else None
    )
    # They are in the same study year for another academic year.
    return batch, lab, "repeat" if previous.status == "active" else previous.status


def lab_is_gone(placed, back):
    """Whether undoing would only take the student out of their lab group, because the earlier one was removed."""
    return bool(
        back.lab_group
        and back.lab_group.archived_at
        and (back.batch_id, back.status) == (placed.batch_id, placed.status)
    )


def _cannot_return(plan):
    """Why a cancelled plan cannot come back, if it cannot."""
    if plan.batch.archived_at:
        return f"{placement_label(plan.batch)} was removed"
    day = timezone.localdate(plan.starts, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    if plan.status not in LEFT and not plan.batch.period.starts <= day <= plan.batch.period.ends:
        return f"the dates of {plan.batch.period.name} changed"
    return None


@transaction.atomic
def undo(actor, undo_id, operation_id, reason):
    """Put everyone in a confirmed move back where they were, without rewriting what has happened."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    lock_portal()
    reason = clean_reason(reason)
    existing = RosterOperation.objects.filter(pk=undo_id).first()
    if existing:
        if (
            existing.actor_id != actor.pk
            or existing.reason != reason
            or str(existing.undoes_id) != str(operation_id)
        ):
            raise ValidationError("This request was already used for another change.")
        return existing
    operation = RosterOperation.objects.select_for_update().get(pk=operation_id)
    if not operation.confirmed or operation.kind == "undo":
        raise ValidationError("Only a completed move can be undone.")
    now = timezone.now()
    if now > undo_deadline(operation):
        raise ValidationError(
            f"A move can be undone for {UNDO_DAYS} days after it takes effect. Move the student again instead."
        )
    restored, skipped, created, changed = [], [], [], {}
    result = RosterOperation.objects.create(
        id=undo_id, actor=actor, kind="undo", reason=reason, undoes=operation, confirmed=True, payload={}
    )
    detail = ("batch__year", "batch__period", "lab_group")
    placements = list(
        Membership.objects.select_for_update(of=("self",))
        .filter(roster_operation=operation)
        .select_related("student__user", *detail)
        .order_by("pk")
    )
    history = _histories({p.student_id for p in placements})
    # Plans that this move had cancelled come back when it is undone.
    replaced = {}
    for m in operation.cancelled.select_related(*detail).order_by("starts"):
        replaced.setdefault(m.student_id, []).append(m)
    from . import year_change

    still = (
        operation.yearchange.source
        if operation.kind == "year"
        else year_change.studied_in(timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE)))
    )
    returns = {}
    rebuild = {}
    for placed in placements:
        student, known = placed.student, history.get(placed.student_id, [])
        if placed.cancelled_at:
            if any(m.pk > placed.pk and m.starts >= placed.starts for m in known):
                skipped.append({"name": person(student), "why": "the planned move was changed since"})
            # It is undone too, so undoing what cancelled it must not bring it back.
            placed.cancelled_by = result
            changed[placed.pk] = placed
            continue
        if replaced_since(placed, known, now):
            skipped.append({"name": person(student), "why": "changed again since"})
            continue
        previous = next((m for m in known if m.ends == placed.starts), None)
        plans = replaced.get(placed.student_id, [])
        begun = [m for m in plans if m.starts <= now]
        coming = plans[len(begun) :]
        if placed.starts > now:
            back = coming[0] if coming and coming[0].starts == placed.starts else previous
        else:
            back = begun[-1] if begun else previous
        why = next(filter(None, map(_cannot_return, coming)), None)
        if not why and back and lab_is_gone(placed, back):
            why = f"{back.lab_group.name} was removed"
        batch = lab = status = None
        if not why and back and placed.starts <= now:
            key = (back.batch_id, back.lab_group_id, back.status)
            if key not in returns:
                returns[key] = _return_to(back, now, still)
            batch, lab, status = returns[key]
            if batch is None:
                where = placement_label(back.batch)
                why = f"{where} was removed" if back.batch.archived_at else f"no {where} this year"
        if why:
            skipped.append({"name": person(student), "why": why})
            continue
        for plan, following in zip(coming, [*coming[1:], None]):
            plan.cancelled_at = plan.cancelled_by = None
            plan.ends = following.starts if following else placed.ends
            if plan.lab_group and plan.lab_group.archived_at:
                plan.lab_group = None
            changed[plan.pk] = plan
        until = coming[0].starts if coming else placed.ends
        if placed.starts > now:
            placed.cancelled_at, placed.cancelled_by = now, result
            if previous:
                previous.ends = until
                changed[previous.pk] = previous
            after = back and placement_label(back.batch, back.lab_group)
            rebuild.setdefault(placed.starts, []).append(student.pk)
        else:
            if batch:
                created.append(
                    Membership(
                        student=student,
                        batch=batch,
                        lab_group=lab,
                        status=status,
                        starts=now,
                        ends=until,
                        roster_operation=result,
                    )
                )
            placed.ends = now
            after = placement_label(batch, lab) if batch else None
            rebuild.setdefault(now, []).append(student.pk)
        changed[placed.pk] = placed
        restored.append(
            {
                "student_id": student.pk,
                "name": person(student),
                "before": placement_label(placed.batch, placed.lab_group),
                "after": after,
            }
        )
    Membership.objects.bulk_update(
        changed.values(), ["ends", "cancelled_at", "cancelled_by", "lab_group"], batch_size=500
    )
    Membership.objects.bulk_create(created, batch_size=500)
    for at, students in rebuild.items():
        rebuild_enrolments(students, at)
    if not restored:
        raise ValidationError(
            "Nothing is left to undo. "
            + (
                "; ".join(f"{s['name']}: {s['why']}" for s in skipped[:10]) + "."
                if skipped
                else "This move was already undone."
            )
        )
    result.payload = {"at": now.isoformat(), "moves": restored, "skipped": skipped}
    result.save(update_fields=["payload"])
    audit(actor, "roster.undo", operation.pk, reason, {"restored": len(restored), "skipped": len(skipped)})
    return result


# Reading for the Batches page ---------------------------------------------------------------------


def _current_placements(now, everyone=False):
    """Where students are now, without deactivated ones unless `everyone` is asked for."""
    found = Membership.objects.filter(starts__lte=now, cancelled_at=None)
    if not everyone:
        found = found.filter(student__user__is_active=True)
    return found.filter(Q(ends=None) | Q(ends__gt=now)).select_related(
        "student__user", "batch__year", "batch__period", "lab_group"
    )


def current_period(now):
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    return AcademicPeriod.objects.filter(starts__lte=day, ends__gte=day).first()


def _upcoming(day):
    return AcademicPeriod.objects.filter(starts__gt=day).order_by("starts").first()


def _unplaced(now, period):
    """Active accounts with no batch this academic year, except those who graduated or withdrew."""
    placed = _current_placements(now).filter(Q(batch__period=period) | Q(status__in=LEFT))
    return Student.objects.filter(user__is_active=True).exclude(pk__in=placed.values("student"))


def _next_year_groups(upcoming, now):
    """Who is in no batch of next year's plan: those planned to leave before it, and, once the year change is
    confirmed, those it did not move, such as a student added since."""
    from . import year_change

    plans = Membership.objects.filter(starts__gt=now, cancelled_at=None)
    first = datetime.combine(upcoming.starts, time.min, tzinfo=ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    gone = plans.filter(status__in=LEFT, starts__gte=first).exclude(batch__period=upcoming)
    missing = Student.objects.none()
    if year_change.moved_into(upcoming):
        away = _current_placements(now).exclude(status__in=STUDYING)
        missing = (
            Student.objects.filter(user__is_active=True)
            .exclude(pk__in=plans.filter(Q(batch__period=upcoming) | Q(status__in=LEFT)).values("student"))
            .exclude(pk__in=away.values("student"))
        )
    return {
        "leaving": Student.objects.filter(user__is_active=True, pk__in=gone.values("student")),
        "missing": missing,
    }


def _batches(period, placements):
    """A period's batches, with how many of these placements each batch and lab group has."""
    studying, away = {}, {}
    for batch_id, lab_id, status in placements.filter(batch__period=period).values_list(
        "batch_id", "lab_group_id", "status"
    ):
        if status in STUDYING:
            studying[batch_id, None] = studying.get((batch_id, None), 0) + 1
            if lab_id:
                studying[batch_id, lab_id] = studying.get((batch_id, lab_id), 0) + 1
        elif status in AWAY:
            away[batch_id] = away.get(batch_id, 0) + 1
    return [
        {
            "id": batch.pk,
            "name": batch.name,
            "year": batch.year.number,
            "capacity": batch.capacity,
            "students": studying.get((batch.pk, None), 0),
            "away": away.get(batch.pk, 0),
            "labs": [
                {"id": lab.pk, "name": lab.name, "students": studying.get((batch.pk, lab.pk), 0)}
                for lab in sorted(batch.lab_groups.all(), key=lambda lab: lab.name)
            ],
        }
        for batch in Batch.objects.open()
        .filter(period=period)
        .select_related("year")
        .prefetch_related(with_labs())
        .order_by("year__number", "name")
    ]


def _period_row(period):
    return {
        "id": period.pk,
        "name": period.name,
        "starts": period.starts.isoformat(),
        "ends": period.ends.isoformat(),
    }


def batch_directory(actor):
    """This year's batches, next year's once they exist, and the state of the year change."""
    allowed = set(resolve(actor, scope=Scope.objects.get(pk=1))["permissions"])
    if not allowed & {"roster.manage", "academic.manage"}:
        raise PermissionDenied("Managing batches requires a college-wide permission.")
    from . import year_change

    now = timezone.now()
    period = current_period(now)
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    upcoming = _upcoming(day)
    planned = Membership.objects.filter(starts__gt=now, cancelled_at=None, student__user__is_active=True)
    return {
        "can_move": "roster.manage" in allowed,
        "can_edit": "academic.manage" in allowed,
        "years": list(StudyYear.objects.order_by("number").values_list("number", flat=True)),
        "period": _period_row(period) if period else None,
        "batches": _batches(period, _current_placements(now)) if period else [],
        "unplaced": _unplaced(now, period).count(),
        "upcoming": {
            **_period_row(upcoming),
            "batches": _batches(upcoming, planned),
            **{name: found.count() for name, found in _next_year_groups(upcoming, now).items()},
        }
        if upcoming
        else None,
        "year_change": year_change.status(now),
    }


SEARCH_LIMIT = 50


def student_rows(actor, *, batch_id=None, term="", unplaced=False, next_year=""):
    """One batch's students, a search across the college, or everyone without a batch this year.

    A batch of the next academic year lists the students planned into it, and `next_year` those who are
    "leaving" before it or "missing" from its plan. A batch and a search also list
    deactivated students, last, because they hold their batch until they are moved or recorded as withdrawn.
    """
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now = timezone.now()
    students = Student.objects.select_related("user")
    placements = _current_placements(now, everyone=True)
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    if batch_id is not None:
        if Batch.objects.filter(pk=batch_id, period__starts__gt=day).exists():
            placements = Membership.objects.filter(
                starts__gt=now, cancelled_at=None, batch=batch_id
            ).select_related("batch__year", "batch__period", "lab_group")
        students = students.filter(
            pk__in=placements.filter(batch=batch_id, status__in=STUDYING | AWAY).values("student")
        )
    elif unplaced:
        students = _unplaced(now, current_period(now)).select_related("user")
    elif next_year:
        upcoming = _upcoming(day)
        groups = _next_year_groups(upcoming, now) if upcoming else {}
        students = groups.get(next_year, Student.objects.none()).select_related("user")
        if next_year == "leaving":
            placements = Membership.objects.filter(
                starts__gt=now, cancelled_at=None, status__in=LEFT
            ).select_related("batch__year", "batch__period", "lab_group")
    else:
        for word in term.split():
            students = students.filter(
                Q(user__first_name__icontains=word)
                | Q(user__last_name__icontains=word)
                | Q(registration__icontains=word)
            )
        students = students if term.strip() else students.none()
    total = students.count()
    ordered = students.order_by("-user__is_active", "user__first_name", "user__last_name", "registration")
    found = list(
        ordered if batch_id is not None else ordered[: 500 if unplaced or next_year else SEARCH_LIMIT]
    )
    current = {m.student_id: m for m in placements.filter(student__in=found)}
    planned = {}
    for later in (
        Membership.objects.filter(student__in=found, starts__gt=now, cancelled_at=None)
        .select_related("batch__year", "lab_group")
        .order_by("-starts")
    ):
        planned[later.student_id] = later
    period = current_period(now)
    return {
        "total": total,
        "students": [
            _student_row(student, current.get(student.pk), planned.get(student.pk), period)
            for student in found
        ],
    }


def _student_row(student, placed, later, period):
    row = {
        "id": student.pk,
        "name": person(student),
        "registration": student.registration,
        "active": student.user.is_active,
        **dict.fromkeys(["batch_id", "year", "placement", "lab_id", "lab", "status", "planned"]),
    }
    if placed:
        lab, year = placed.lab_group, placed.batch.period
        row |= {
            "batch_id": placed.batch_id,
            "year": placed.batch.year.number,
            "placement": placement_label(placed.batch) + ("" if year == period else f" · {year.name}"),
            "lab_id": placed.lab_group_id,
            "lab": lab.name if lab else None,
            "status": placed.status,
        }
    if later and (not placed or later.pk != placed.pk):
        row["planned"] = _planned_row(later)
    return row


def recent_moves(actor):
    """Every completed move that can still be undone and the latest others, newest first."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now = timezone.now()
    confirmed = RosterOperation.objects.filter(confirmed=True).order_by("-created", "pk")
    open_to_undo = Membership.objects.filter(
        cancelled_at=None, starts__gte=now - timezone.timedelta(days=UNDO_DAYS)
    ).filter(Q(ends=None) | Q(ends__gt=now))
    operations = list(
        confirmed.filter(
            Q(pk__in=list(confirmed.values_list("pk", flat=True)[:20]))
            | Q(pk__in=open_to_undo.values("roster_operation"), kind__in=["move", "year"])
        )
        .select_related("actor")
        .prefetch_related("cancelled")
    )
    placed = {}
    for m in Membership.objects.filter(roster_operation__in=operations, cancelled_at=None):
        placed.setdefault(m.roster_operation_id, []).append(m)
    students = {
        s.pk: s
        for s in Student.objects.filter(
            pk__in={move["student_id"] for o in operations for move in o.payload.get("moves", [])[:3]}
        ).select_related("user")
    }
    history = {}
    for m in Membership.objects.filter(
        student__in={m.student_id for rows in placed.values() for m in rows}, cancelled_at=None
    ).select_related("lab_group"):
        history.setdefault(m.student_id, []).append(m)
    into = {o.pk: {m.get("batch_id") for m in o.payload.get("moves", [])} - {None} for o in operations}
    batches = Batch.objects.select_related("year").in_bulk({next(iter(ids)) for ids in into.values() if ids})

    def undoable(operation, m):
        known = history.get(m.student_id, [])
        if replaced_since(m, known, now):
            return False
        back = next((p for p in known if p.ends == m.starts), None)
        return bool(operation.cancelled.all()) or not (back and lab_is_gone(m, back))

    rows = []
    for operation in operations:
        moves = operation.payload.get("moves", [])
        places = {m.get("after") for m in moves} - {None}
        to = places.pop() if len(places) == 1 else None
        if to is None and into[operation.pk]:
            ids = into[operation.pk]
            to = placement_label(batches[next(iter(ids))]) if len(ids) == 1 else f"{len(ids)} batches"
        rows.append(
            {
                "id": str(operation.pk),
                "kind": operation.kind,
                "count": len(moves),
                "names": [
                    person(students[m["student_id"]]) for m in moves[:3] if m["student_id"] in students
                ],
                "to": to,
                "status": moves[0].get("status") if moves else None,
                "starts": operation.payload["at"],
                "at": operation.created.isoformat(),
                "by": operation.actor.get_full_name() or operation.actor.username,
                "reason": operation.reason,
                "undo_until": undo_deadline(operation).isoformat(),
                "can_undo": operation.kind != "undo"
                and now <= undo_deadline(operation)
                and any(undoable(operation, m) for m in placed.get(operation.pk, [])),
            }
        )
    return rows

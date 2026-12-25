import uuid
from datetime import datetime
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


def prepare(actor, operation_id, moves, at, *, reason=""):
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    if at < timezone.now() - timezone.timedelta(minutes=5):
        raise ValidationError("Roster changes cannot rewrite historical membership.")
    if not moves or len(moves) > 2000 or len({m["student_id"] for m in moves}) != len(moves):
        raise ValidationError("Select distinct students, up to 2000 per operation.")
    payload = {"at": at.isoformat(), "moves": []}
    for move in moves:
        student = Student.objects.get(pk=move["student_id"])
        old = current_membership(student, at)
        batch = Batch.objects.get(pk=move["batch_id"])
        if (
            move.get("lab_group_id")
            and not LabGroup.objects.filter(pk=move["lab_group_id"], batch=batch).exists()
        ):
            raise ValidationError("Choose a lab group in the destination batch.")
        from .academic import validate_membership_date

        terminal = move["status"] in {"graduate", "withdraw"}
        if (
            "lab_group_id" not in move
            and old
            and old.lab_group_id
            and old.batch.name.casefold() == batch.name.casefold()
            and move["status"] in {"active", "repeat"}
        ):
            matching = LabGroup.objects.open().filter(batch=batch, name__iexact=old.lab_group.name).first()
            if matching:
                move = {**move, "lab_group_id": matching.pk}
        if terminal:
            if not old or batch.pk != old.batch_id:
                raise ValidationError("Graduation or withdrawal must retain the prior batch for history.")
        else:
            validate_membership_date(batch, at)
        if move["status"] not in {"active", "repeat", "defer", "leave", "withdraw", "graduate"}:
            raise ValidationError("Invalid roster exception.")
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
    for move in operation.payload["moves"]:
        student = Student.objects.get(pk=move["student_id"])
        old = current_membership(student, at)
        if (old.pk if old else None) != move["previous_id"] or (
            old.ends.isoformat() if old and old.ends else None
        ) != move["previous_end"]:
            raise ValidationError("Roster changed after preview; create a new operation.")
        later = (
            Membership.objects.filter(student=student, starts__gte=at, cancelled_at=None)
            .order_by("starts")
            .first()
        )
        if later and (not move.get("keep_later") or later.starts <= at):
            raise ValidationError("A later membership already exists.")
        if old:
            old.ends = at
            old.save(update_fields=["ends"])
        membership = Membership.objects.create(
            student=student,
            batch_id=move["batch_id"],
            lab_group_id=move.get("lab_group_id"),
            starts=at,
            ends=later.starts if later else None,
            status=move["status"],
            roster_operation=operation,
        )
        from .academic import sync_enrolments

        if later:
            rebuild_enrolments([student.pk], at)
        else:
            sync_enrolments(membership)
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    audit(actor, "roster.confirm", operation.pk, operation.reason)
    return operation


def rebuild_enrolments(student_ids, at):
    """Make subject enrolments from `at` onwards match these students' placements, in a fixed number of queries.

    What was already attended before `at` is kept.
    """
    running = Enrolment.objects.filter(student__in=student_ids, cancelled_at=None).filter(
        Q(ends=None) | Q(ends__gt=at)
    )
    running.filter(starts__gte=at).update(cancelled_at=timezone.now())
    running.filter(starts__lt=at).update(ends=at)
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
    rows = []
    for m in placements:
        offerings = set()
        for kind, pk in (("year", m.batch.year_id), ("batch", m.batch_id), ("lab", m.lab_group_id)):
            offerings |= taught.get((m.batch.period_id, kind, pk), set())
        rows += [
            Enrolment(student_id=m.student_id, offering_id=pk, starts=max(at, m.starts), ends=m.ends)
            for pk in sorted(offerings)
        ]
    Enrolment.objects.bulk_create(rows, batch_size=1000)


def predecessor(membership):
    """The placement this one took over from, if the student had one."""
    return (
        Membership.objects.filter(student_id=membership.student_id, cancelled_at=None, ends=membership.starts)
        .select_related("batch__year", "batch__period", "lab_group")
        .first()
    )


def cancel_pending(membership, now):
    """Cancel a placement that has not started and let the earlier one continue."""
    previous = predecessor(membership)
    if previous:
        previous.ends = membership.ends
        previous.save(update_fields=["ends"])
    membership.cancelled_at = now
    membership.save(update_fields=["cancelled_at"])
    rebuild_enrolments([membership.student_id], membership.starts)


# Moving and undoing from the Batches page ---------------------------------------------------------


def placement_label(batch, lab=None):
    return f"Year {batch.year.number} · Batch {batch.name}" + (f" · {lab.name}" if lab else "")


def person(student):
    return student.user.get_full_name() or student.user.username


def _destination(student, old, status, batch, lab, plan=None):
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
        lab = batch.lab_groups.open().filter(name__iexact=keep.lab_group.name).first()
    if lab is None and (not keep or keep.batch.year_id == batch.year_id) and batch.lab_groups.open().exists():
        raise ValidationError(f"Choose a lab group in Batch {batch.name}.")
    return batch, lab


def _warnings(old, batch, status, plan=None):
    """What makes a move serious enough to ask twice. Empty for a move within the same study year."""
    found = []
    before, after = (old.batch.year.number if old else None), batch.year.number
    if plan and plan.batch.year_id == batch.year_id:
        pass  # Only the batch or lab of the plan changes.
    elif plan and before == after and status == "active":
        found.append(f"Stays in Year {after} next year.")
    elif before and before != after:
        found.append(f"Moves {'up' if after > before else 'back'} from Year {before} to Year {after}.")
        skipped = [str(n) for n in range(before + 1, after)]
        if skipped:
            found.append(f"Skips Year {' and Year '.join(skipped)}.")
    if status == "repeat" and (not old or old.status != "repeat"):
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


def check_move(actor, data):
    """Everything a move would change, without saving. `move` applies the same rules."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    at, status = data.get("starts") or timezone.now(), data["status"]
    students = list(
        Student.objects.filter(pk__in=data["students"], user__is_active=True)
        .select_related("user")
        .order_by("pk")
    )
    if len(students) != len(set(data["students"])):
        raise ValidationError("One or more of these students are unavailable. Refresh the list.")
    changes = []
    for student in students:
        plan = None
        if data.get("planned"):
            plan = (
                Membership.objects.filter(student=student, starts__gt=timezone.now(), cancelled_at=None)
                .select_related("batch__year", "lab_group")
                .order_by("starts")
                .first()
            )
            if plan is None or changes and plan.starts != at:
                raise ValidationError(f"{person(student)} has no planned move to change.")
            at = plan.starts
        old = predecessor(plan) if plan else current_membership(student, at)
        batch, lab = _destination(student, old, status, data.get("batch"), data.get("lab"), plan)
        if status == "repeat" and old and batch.year.number > old.batch.year.number:
            raise ValidationError(
                f"{person(student)} is in Year {old.batch.year.number} and cannot repeat Year {batch.year.number}."
            )
        now_at = plan or old
        if now_at and (now_at.batch_id, now_at.lab_group_id, now_at.status) == (
            batch.pk,
            lab.pk if lab else None,
            status,
        ):
            raise ValidationError(f"{person(student)} is already there.")
        later = (
            Membership.objects.filter(student=student, starts__gt=at, cancelled_at=None)
            .select_related("batch__year", "lab_group")
            .order_by("starts")
            .first()
        )
        if later and status in LEFT:
            raise ValidationError(
                f"{person(student)} has a planned move to {placement_label(later.batch, later.lab_group)}. "
                "Undo that first."
            )
        current = set(
            Enrolment.objects.filter(student=student, starts__lte=at, cancelled_at=None)
            .filter(Q(ends=None) | Q(ends__gt=at))
            .values_list("offering__subject__code", flat=True)
        )
        coming = (
            set(
                Offering.for_membership(Membership(batch=batch, lab_group=lab)).values_list(
                    "subject__code", flat=True
                )
            )
            if status in STUDYING
            else set()
        )
        changes.append(
            {
                "student_id": student.pk,
                "name": person(student),
                "before": placement_label(now_at.batch, now_at.lab_group) if now_at else None,
                "after": placement_label(batch, lab),
                "batch_id": batch.pk,
                "lab_group_id": lab.pk if lab else None,
                "warnings": _warnings(old, batch, status, plan),
                "subjects_end": sorted(current - coming),
                "subjects_start": sorted(coming - current),
                "planned": {
                    "label": placement_label(later.batch, later.lab_group),
                    "starts": later.starts.isoformat(),
                }
                if later
                else None,
            }
        )
    serious = any(change["warnings"] for change in changes)
    if serious and len(changes) > 1:
        raise ValidationError("Change one student at a time when their year or status changes.")
    return {
        "at": at.isoformat(),
        "changes": changes,
        "needs_confirmation": serious,
        "notes": _size_notes(changes, status, bool(data.get("planned"))),
    }


def _size_notes(changes, status, planned):
    """Say when a move takes a batch over its size. Staff may still go ahead."""
    batch = Batch.objects.filter(pk__in={c["batch_id"] for c in changes}).first()
    if status not in STUDYING or batch is None or not batch.capacity:
        return []
    now = timezone.now()
    placements = (
        Membership.objects.filter(starts__gt=now, cancelled_at=None, student__user__is_active=True)
        if planned
        else _current_placements(now)
    )
    there = set(placements.filter(batch=batch, status__in=STUDYING).values_list("student_id", flat=True))
    coming = {c["student_id"] for c in changes} - there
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
    if checked["needs_confirmation"] and not data.get("acknowledged"):
        raise ValidationError(" ".join(checked["changes"][0]["warnings"]) + " Confirm that this is intended.")
    moves = [
        {
            "student_id": change["student_id"],
            "batch_id": change["batch_id"],
            "lab_group_id": change["lab_group_id"],
            "status": data["status"],
            "keep_later": bool(change["planned"]),
            "before": change["before"],
            "after": change["after"],
        }
        for change in checked["changes"]
    ]
    at, plans = datetime.fromisoformat(checked["at"]), []
    if data.get("planned"):
        plans = list(Membership.objects.filter(student__in=data["students"], starts=at, cancelled_at=None))
        for plan in plans:
            cancel_pending(plan, timezone.now())
    operation = prepare(actor, operation_id, moves, at, reason=reason)
    Membership.objects.filter(pk__in=[plan.pk for plan in plans]).update(cancelled_by=operation)
    operation.payload["request"] = request
    operation.save(update_fields=["payload"])
    return confirm(actor, operation)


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


def _return_to(previous, now):
    """Where an undone student goes: the earlier batch, or its match once that academic year has ended."""
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    lab = previous.lab_group if previous.lab_group and not previous.lab_group.archived_at else None
    if previous.batch.archived_at:
        return None, None, None
    if previous.batch.period.starts <= day <= previous.batch.period.ends:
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
    history = {}
    for m in Membership.objects.filter(
        student__in={p.student_id for p in placements}, cancelled_at=None
    ).select_related(*detail):
        history.setdefault(m.student_id, []).append(m)
    # Plans that this move had replaced come back when it is undone.
    replaced = {m.student_id: m for m in operation.cancelled.select_related(*detail)}
    returns = {}
    rebuild = {}
    for placed in placements:
        student, known = placed.student, history.get(placed.student_id, [])
        if placed.cancelled_at:
            if any(m.pk > placed.pk and m.starts >= placed.starts for m in known):
                skipped.append({"name": person(student), "why": "the planned move was changed since"})
            continue
        if replaced_since(placed, known, now):
            skipped.append({"name": person(student), "why": "changed again since"})
            continue
        previous = next((m for m in known if m.ends == placed.starts), None)
        plan = replaced.get(placed.student_id)
        if placed.starts > now:
            if plan and plan.batch.archived_at:
                skipped.append({"name": person(student), "why": f"{placement_label(plan.batch)} was removed"})
                continue
            placed.cancelled_at, placed.cancelled_by = now, result
            changed[placed.pk] = placed
            if plan:
                plan.cancelled_at = plan.cancelled_by = None
                changed[plan.pk] = plan
            elif previous:
                previous.ends = placed.ends
                changed[previous.pk] = previous
            back = plan or previous
            after = back and placement_label(back.batch, back.lab_group)
            rebuild.setdefault(placed.starts, []).append(student.pk)
        else:
            back = plan or previous
            batch = lab = status = None
            if back:
                key = (back.batch_id, back.lab_group_id, back.status)
                if key not in returns:
                    returns[key] = _return_to(back, now)
                batch, lab, status = returns[key]
                if batch is None:
                    where = placement_label(back.batch)
                    why = f"{where} was removed" if back.batch.archived_at else f"no {where} this year"
                    skipped.append({"name": person(student), "why": why})
                    continue
                created.append(
                    Membership(
                        student=student,
                        batch=batch,
                        lab_group=lab,
                        status=status,
                        starts=now,
                        ends=placed.ends,
                        roster_operation=result,
                    )
                )
            placed.ends = now
            changed[placed.pk] = placed
            after = placement_label(batch, lab) if batch else None
            rebuild.setdefault(now, []).append(student.pk)
        restored.append(
            {
                "student_id": student.pk,
                "name": person(student),
                "before": placement_label(placed.batch, placed.lab_group),
                "after": after,
            }
        )
    Membership.objects.bulk_update(changed.values(), ["ends", "cancelled_at", "cancelled_by"], batch_size=500)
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


def _current_placements(now):
    return (
        Membership.objects.filter(starts__lte=now, cancelled_at=None, student__user__is_active=True)
        .filter(Q(ends=None) | Q(ends__gt=now))
        .select_related("student__user", "batch__year", "batch__period", "lab_group")
    )


def current_period(now):
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    return AcademicPeriod.objects.filter(starts__lte=day, ends__gte=day).first()


def _unplaced(now, period):
    """Active accounts with no batch this academic year, except those who graduated or withdrew."""
    placed = _current_placements(now).filter(Q(batch__period=period) | Q(status__in=LEFT))
    return Student.objects.filter(user__is_active=True).exclude(pk__in=placed.values("student"))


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
    upcoming = AcademicPeriod.objects.filter(starts__gt=day).order_by("starts").first()
    planned = Membership.objects.filter(starts__gt=now, cancelled_at=None, student__user__is_active=True)
    return {
        "can_move": "roster.manage" in allowed,
        "can_edit": "academic.manage" in allowed,
        "years": list(StudyYear.objects.order_by("number").values_list("number", flat=True)),
        "period": _period_row(period) if period else None,
        "batches": _batches(period, _current_placements(now)) if period else [],
        "unplaced": _unplaced(now, period).count(),
        "upcoming": {**_period_row(upcoming), "batches": _batches(upcoming, planned)} if upcoming else None,
        "year_change": year_change.status(now),
    }


SEARCH_LIMIT = 50


def student_rows(actor, *, batch_id=None, term="", unplaced=False):
    """One batch's students, a search across the college, or everyone without a batch this year.

    A batch of the next academic year lists the students planned into it.
    """
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now = timezone.now()
    students = Student.objects.filter(user__is_active=True).select_related("user")
    placements = _current_placements(now)
    if batch_id is not None:
        day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
        if Batch.objects.filter(pk=batch_id, period__starts__gt=day).exists():
            placements = Membership.objects.filter(
                starts__gt=now, cancelled_at=None, batch=batch_id
            ).select_related("batch__year", "batch__period", "lab_group")
        students = students.filter(
            pk__in=placements.filter(batch=batch_id, status__in=STUDYING | AWAY).values("student")
        )
    elif unplaced:
        students = _unplaced(now, current_period(now)).select_related("user")
    else:
        for word in term.split():
            students = students.filter(
                Q(user__first_name__icontains=word)
                | Q(user__last_name__icontains=word)
                | Q(registration__icontains=word)
            )
        students = students if term.strip() else students.none()
    total = students.count()
    ordered = students.order_by("user__first_name", "user__last_name", "registration")
    found = list(ordered if batch_id is not None else ordered[: SEARCH_LIMIT if not unplaced else 500])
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
        row["planned"] = {
            "label": placement_label(later.batch, later.lab_group),
            "starts": later.starts.isoformat(),
        }
    return row


def recent_moves(actor):
    """The latest completed moves, newest first, with whether each can still be undone."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now = timezone.now()
    operations = list(
        RosterOperation.objects.filter(confirmed=True).select_related("actor").order_by("-created", "pk")[:20]
    )
    placed = {}
    for m in Membership.objects.filter(roster_operation__in=operations, cancelled_at=None).only(
        "pk", "student_id", "roster_operation_id", "starts", "ends"
    ):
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
    ).only("pk", "student_id", "starts"):
        history.setdefault(m.student_id, []).append(m)
    batches = {
        b.pk: b
        for b in Batch.objects.filter(
            pk__in={move.get("batch_id") for o in operations for move in o.payload.get("moves", [])[:1]}
        ).select_related("year")
    }
    rows = []
    for operation in operations:
        moves = operation.payload.get("moves", [])
        batch = batches.get(moves[0].get("batch_id")) if moves else None
        places = {m.get("after") for m in moves} - {None}
        rows.append(
            {
                "id": str(operation.pk),
                "kind": operation.kind,
                "count": len(moves),
                "names": [
                    person(students[m["student_id"]]) for m in moves[:3] if m["student_id"] in students
                ],
                "to": places.pop() if len(places) == 1 else placement_label(batch) if batch else None,
                "status": moves[0].get("status") if moves else None,
                "starts": operation.payload["at"],
                "at": operation.created.isoformat(),
                "by": operation.actor.get_full_name() or operation.actor.username,
                "reason": operation.reason,
                "undo_until": undo_deadline(operation).isoformat(),
                "can_undo": operation.kind != "undo"
                and now <= undo_deadline(operation)
                and not all(
                    replaced_since(m, history.get(m.student_id, []), now)
                    for m in placed.get(operation.pk, [])
                ),
            }
        )
    return rows

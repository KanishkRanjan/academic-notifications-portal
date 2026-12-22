import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .access import audit, clean_reason, lock_portal, require
from .models import (
    AcademicPeriod,
    Batch,
    LabGroup,
    Membership,
    RosterOperation,
    Scope,
    Student,
    Enrolment,
    Offering,
    RosterCorrection,
)


def current_membership(student, at):
    return (
        Membership.objects.filter(student=student, starts__lte=at, cancelled_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .first()
    )


def prepare(actor, operation_id, moves, at, *, kind="move", reason=""):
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
            matching = LabGroup.objects.filter(batch=batch, name__iexact=old.lab_group.name).first()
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
        if kind == "year" and not terminal and old and old.batch.period_id == batch.period_id:
            raise ValidationError("The annual rollover moves students into another academic year.")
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
        id=operation_id or uuid.uuid4(), actor=actor, payload=payload, kind=kind, reason=reason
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
            rebuild_future_enrolments(student, at)
        else:
            sync_enrolments(membership)
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    audit(actor, "roster.confirm", operation.pk, operation.reason)
    return operation


def rollover_plan(actor, source_id, target_id, cohort_id=None, starts=None, source_batches=()):
    """Suggest a cohort rollover; unmatched batches require an explicit choice."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    source = AcademicPeriod.objects.get(pk=source_id)
    target = AcademicPeriod.objects.get(pk=target_id)
    day = starts or target.starts
    at = datetime.combine(day, time.min, tzinfo=ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    if target.starts <= source.ends or at <= timezone.now():
        raise ValidationError("Choose a future academic period that starts after the current period ends.")
    if not target.starts <= day <= target.ends:
        raise ValidationError("The promotion date must fall within the next academic period.")
    if source_batches and Batch.objects.filter(period=source, pk__in=source_batches).count() != len(
        set(source_batches)
    ):
        raise ValidationError("Choose batches belonging to the current academic period.")
    rows = []
    skipped = 0
    students = Student.objects.select_related("user").filter(user__is_active=True)
    if cohort_id is not None:
        students = students.filter(admission_cohort_id=cohort_id)
    for student in students:
        old = current_membership(student, at - timezone.timedelta(microseconds=1))
        if (
            not old
            or old.batch.period_id != source.pk
            or (source_batches and old.batch_id not in source_batches)
        ):
            continue
        if old.status not in {"active", "repeat"}:
            skipped += 1
            continue
        year = old.batch.year.number
        candidates = list(Batch.objects.filter(period=target, year__number=year + 1, name=old.batch.name))
        rows.append(
            {
                "student_id": student.pk,
                "name": student.user.get_full_name() or student.user.username,
                "registration": student.registration,
                "source_batch_id": old.batch_id,
                "source_batch": str(old.batch),
                "source_year": year,
                "batch_id": old.batch_id if year == 4 else candidates[0].pk if len(candidates) == 1 else 0,
                "status": "graduate" if year == 4 else "active",
                "scheduled": Membership.objects.filter(
                    student=student, starts__gte=at, cancelled_at=None
                ).exists(),
            }
        )
    return {"at": at.isoformat(), "rows": rows, "skipped": skipped}


def scheduled(actor):
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    rows = []
    for membership in (
        Membership.objects.filter(
            cancelled_at=None, starts__gt=timezone.now(), roster_operation__isnull=False
        )
        .select_related("student__user", "batch__year", "batch__period", "roster_operation")
        .order_by("starts", "student__registration")
    ):
        move = next(
            m
            for m in membership.roster_operation.payload["moves"]
            if m["student_id"] == membership.student_id
        )
        previous = Membership.objects.filter(pk=move["previous_id"]).first()
        rows.append(
            {
                "id": membership.pk,
                "student_id": membership.student_id,
                "name": membership.student.user.get_full_name() or membership.student.user.username,
                "registration": membership.student.registration,
                "batch_id": membership.batch_id,
                "batch": str(membership.batch),
                "status": membership.status,
                "starts": membership.starts.isoformat(),
                "previous_batch_id": previous.batch_id if previous else None,
                "previous_batch": str(previous.batch) if previous else None,
                "has_later_change": Membership.objects.filter(
                    student=membership.student, cancelled_at=None, starts__gt=membership.starts
                ).exists(),
            }
        )
    return rows


def rebuild_future_enrolments(student, at):
    """Retain elapsed intervals and replace only their unstarted remainder."""
    existing = Enrolment.objects.filter(student=student, cancelled_at=None).filter(
        Q(ends=None) | Q(ends__gt=at)
    )
    for enrolment in existing:
        if enrolment.starts >= at:
            enrolment.cancelled_at = at
            enrolment.save(update_fields=["cancelled_at"])
        else:
            enrolment.ends = at
            enrolment.save(update_fields=["ends"])
    memberships = Membership.objects.filter(
        student=student, cancelled_at=None, status__in=["active", "repeat"]
    ).filter(Q(ends=None) | Q(ends__gt=at))
    for membership in memberships:
        for offering in Offering.for_membership(membership):
            Enrolment.objects.create(
                student=student, offering=offering, starts=max(at, membership.starts), ends=membership.ends
            )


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
    rebuild_future_enrolments(membership.student, now)


@transaction.atomic
def correct_schedule(actor, correction_id, data):
    lock_portal()
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    previous_correction = RosterCorrection.objects.filter(pk=correction_id).first()
    if previous_correction:
        if previous_correction.actor_id != actor.pk or previous_correction.request != data:
            raise ValidationError("This correction ID was already used for another request.")
        return previous_correction
    membership = Membership.objects.select_for_update().get(pk=data["membership_id"])
    now = timezone.now()
    if membership.cancelled_at or membership.starts <= now or not membership.roster_operation_id:
        raise ValidationError("Only a pending roster change can be corrected. Refresh the scheduled changes.")
    if (
        membership.ends
        or Membership.objects.filter(
            student=membership.student, cancelled_at=None, starts__gt=membership.starts
        ).exists()
    ):
        raise ValidationError("Correct the later scheduled change first; it depends on this placement.")
    operation = membership.roster_operation
    move = next((m for m in operation.payload["moves"] if m["student_id"] == membership.student_id), None)
    if (
        not operation.confirmed
        or not move
        or move["batch_id"] != membership.batch_id
        or move["status"] != membership.status
        or timezone.datetime.fromisoformat(operation.payload["at"]) != membership.starts
    ):
        raise ValidationError("The recorded schedule no longer matches this placement.")
    cancel_pending(membership, now)
    replacement = None
    if data["action"] == "replace":
        move = {"student_id": membership.student_id, "batch_id": data["batch_id"], "status": data["status"]}
        if (
            membership.lab_group_id
            and membership.batch_id == data["batch_id"]
            and data["status"] in {"active", "repeat"}
        ):
            move["lab_group_id"] = membership.lab_group_id
        replacement = prepare(actor, correction_id, [move], membership.starts)
        confirm(actor, replacement)
    correction = RosterCorrection.objects.create(
        id=correction_id, actor=actor, membership=membership, request=data, replacement_operation=replacement
    )
    audit(actor, "roster.schedule." + data["action"], membership.pk, data["reason"])
    return correction


# Moving and undoing from the Batches page ---------------------------------------------------------

UNDO_DAYS = 14
STUDYING = {"active", "repeat"}
AWAY = {"leave", "defer"}
LEFT = {"withdraw", "graduate"}


def placement_label(batch, lab=None):
    return f"Year {batch.year.number} · Batch {batch.name}" + (f" · {lab.name}" if lab else "")


def person(student):
    return student.user.get_full_name() or student.user.username


def _destination(student, old, status, batch, lab):
    """The batch and lab a move leads to, keeping what the student has unless it is changed."""
    if status not in STUDYING:
        if old is None:
            raise ValidationError(f"{person(student)} is not in a batch yet.")
        return old.batch, old.lab_group
    if batch is None:
        raise ValidationError("Choose a batch.")
    if lab is not None:
        if lab.batch_id != batch.pk:
            raise ValidationError("Choose a lab group in the destination batch.")
        return batch, lab
    if old and old.lab_group:
        lab = batch.lab_groups.filter(name__iexact=old.lab_group.name).first()
    if lab is None and (not old or old.batch.year_id == batch.year_id) and batch.lab_groups.exists():
        raise ValidationError(f"Choose a lab group in Batch {batch.name}.")
    return batch, lab


def _warnings(old, batch, status):
    """What makes a move serious enough to ask twice. Empty for a move within the same study year."""
    found = []
    before, after = (old.batch.year.number if old else None), batch.year.number
    if before and before != after:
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
        old = current_membership(student, at)
        batch, lab = _destination(student, old, status, data.get("batch"), data.get("lab"))
        if old and (old.batch_id, old.lab_group_id, old.status) == (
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
                "before": placement_label(old.batch, old.lab_group) if old else None,
                "after": placement_label(batch, lab),
                "batch_id": batch.pk,
                "lab_group_id": lab.pk if lab else None,
                "warnings": _warnings(old, batch, status),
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
    return {"at": at.isoformat(), "changes": changes, "needs_confirmation": serious}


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
    operation = prepare(
        actor, operation_id, moves, datetime.fromisoformat(checked["at"]), kind="move", reason=reason
    )
    operation.payload["request"] = request
    operation.save(update_fields=["payload"])
    return confirm(actor, operation)


def undo_deadline(operation):
    return datetime.fromisoformat(operation.payload["at"]) + timezone.timedelta(days=UNDO_DAYS)


def _changed_since(membership, now):
    """Whether this placement is over. One planned earlier, or a move that ends before it, does not count."""
    return (
        bool(membership.ends and membership.ends <= now)
        or Membership.objects.filter(
            student_id=membership.student_id,
            cancelled_at=None,
            pk__gt=membership.pk,
            starts__gt=membership.starts,
        ).exists()
    )


def _return_to(previous, now):
    """Where an undone student goes: the earlier batch, or its match once that academic year has ended."""
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    if previous.batch.period.starts <= day <= previous.batch.period.ends:
        return previous.batch, previous.lab_group, previous.status
    batch = (
        Batch.objects.filter(
            period__starts__lte=day,
            period__ends__gte=day,
            year_id=previous.batch.year_id,
            name__iexact=previous.batch.name,
        )
        .select_related("year")
        .first()
    )
    lab = (
        batch.lab_groups.filter(name__iexact=previous.lab_group.name).first()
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
    restored, skipped = [], []
    result = RosterOperation.objects.create(
        id=undo_id, actor=actor, kind="undo", reason=reason, undoes=operation, confirmed=True, payload={}
    )
    for placed in (
        Membership.objects.select_for_update(of=("self",))
        .filter(roster_operation=operation, cancelled_at=None)
        .select_related("student__user", "batch__year", "lab_group")
        .order_by("pk")
    ):
        student = placed.student
        if _changed_since(placed, now):
            skipped.append({"name": person(student), "why": "changed again since"})
            continue
        previous = predecessor(placed)
        if placed.starts > now:
            cancel_pending(placed, now)
            after = previous and placement_label(previous.batch, previous.lab_group)
        else:
            batch, lab, status = _return_to(previous, now) if previous else (None, None, None)
            if previous and batch is None:
                skipped.append(
                    {"name": person(student), "why": f"no {placement_label(previous.batch)} this year"}
                )
                continue
            until = placed.ends
            placed.ends = now
            placed.save(update_fields=["ends"])
            if batch:
                Membership.objects.create(
                    student=student,
                    batch=batch,
                    lab_group=lab,
                    status=status,
                    starts=now,
                    ends=until,
                    roster_operation=result,
                )
            rebuild_future_enrolments(student, now)
            after = placement_label(batch, lab) if batch else None
        restored.append(
            {
                "student_id": student.pk,
                "name": person(student),
                "before": placement_label(placed.batch, placed.lab_group),
                "after": after,
            }
        )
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


def _current_period(now):
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    return AcademicPeriod.objects.filter(starts__lte=day, ends__gte=day).first()


def _unplaced(now, period):
    """Active accounts with no batch this academic year, except those who graduated or withdrew."""
    placed = _current_placements(now).filter(Q(batch__period=period) | Q(status__in=LEFT))
    return Student.objects.filter(user__is_active=True).exclude(pk__in=placed.values("student"))


def batch_directory(actor):
    """This year's batches with how many students each batch and lab group has."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now = timezone.now()
    period = _current_period(now)
    if period is None:
        return {"period": None, "batches": [], "unplaced": 0}
    studying, away = {}, {}
    for batch_id, lab_id, status in (
        _current_placements(now)
        .filter(batch__period=period)
        .values_list("batch_id", "lab_group_id", "status")
    ):
        if status in STUDYING:
            studying[batch_id, None] = studying.get((batch_id, None), 0) + 1
            if lab_id:
                studying[batch_id, lab_id] = studying.get((batch_id, lab_id), 0) + 1
        elif status in AWAY:
            away[batch_id] = away.get(batch_id, 0) + 1
    return {
        "period": {"id": period.pk, "name": period.name, "ends": period.ends.isoformat()},
        "batches": [
            {
                "id": batch.pk,
                "name": batch.name,
                "year": batch.year.number,
                "students": studying.get((batch.pk, None), 0),
                "away": away.get(batch.pk, 0),
                "labs": [
                    {"id": lab.pk, "name": lab.name, "students": studying.get((batch.pk, lab.pk), 0)}
                    for lab in sorted(batch.lab_groups.all(), key=lambda lab: lab.name)
                ],
            }
            for batch in Batch.objects.filter(period=period)
            .select_related("year")
            .prefetch_related("lab_groups")
            .order_by("year__number", "name")
        ],
        "unplaced": _unplaced(now, period).count(),
    }


SEARCH_LIMIT = 50


def student_rows(actor, *, batch_id=None, term="", unplaced=False):
    """One batch's students, a search across the college, or everyone without a batch this year."""
    require(actor, "roster.manage", scope=Scope.objects.get(pk=1))
    now = timezone.now()
    students = Student.objects.filter(user__is_active=True).select_related("user")
    if batch_id is not None:
        students = students.filter(
            pk__in=_current_placements(now)
            .filter(batch=batch_id, status__in=STUDYING | AWAY)
            .values("student")
        )
    elif unplaced:
        students = _unplaced(now, _current_period(now)).select_related("user")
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
    current = {m.student_id: m for m in _current_placements(now).filter(student__in=found)}
    planned = {}
    for later in (
        Membership.objects.filter(student__in=found, starts__gt=now, cancelled_at=None)
        .select_related("batch__year", "lab_group")
        .order_by("-starts")
    ):
        planned[later.student_id] = later
    period = _current_period(now)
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
    if later:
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
    for m in Membership.objects.filter(roster_operation__in=operations, cancelled_at=None).values(
        "pk", "student_id", "roster_operation_id", "starts", "ends"
    ):
        placed.setdefault(m["roster_operation_id"], []).append(m)
    students = {
        s.pk: s
        for s in Student.objects.filter(
            pk__in={move["student_id"] for o in operations for move in o.payload.get("moves", [])[:3]}
        ).select_related("user")
    }
    history = {}
    for pk, student_id, starts in Membership.objects.filter(
        student__in={m["student_id"] for rows in placed.values() for m in rows}, cancelled_at=None
    ).values_list("pk", "student_id", "starts"):
        history.setdefault(student_id, []).append((pk, starts))

    def replaced(m):
        # The same rule as `_changed_since`, for many placements at once.
        return bool(m["ends"] and m["ends"] <= now) or any(
            pk > m["pk"] and starts > m["starts"] for pk, starts in history[m["student_id"]]
        )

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
                and not all(replaced(m) for m in placed.get(operation.pk, [])),
            }
        )
    return rows

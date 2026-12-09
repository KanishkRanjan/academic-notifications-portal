import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .access import audit, lock_portal, require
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


def prepare(actor, operation_id, moves, at):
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
    return RosterOperation.objects.create(id=operation_id or uuid.uuid4(), actor=actor, payload=payload)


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
        if Membership.objects.filter(student=student, starts__gte=at, cancelled_at=None).exists():
            raise ValidationError("A later membership already exists.")
        if old:
            old.ends = at
            old.save(update_fields=["ends"])
        membership = Membership.objects.create(
            student=student,
            batch_id=move["batch_id"],
            lab_group_id=move.get("lab_group_id"),
            starts=at,
            status=move["status"],
            roster_operation=operation,
        )
        from .academic import sync_enrolments

        sync_enrolments(membership)
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    audit(actor, "roster.confirm", operation.pk)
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
    if move["previous_id"]:
        previous = Membership.objects.select_for_update().get(pk=move["previous_id"])
        if (
            previous.student_id != membership.student_id
            or previous.cancelled_at
            or previous.ends != membership.starts
        ):
            raise ValidationError("Previous membership changed. Review the student's history first.")
        previous.ends = (
            timezone.datetime.fromisoformat(move["previous_end"]) if move["previous_end"] else None
        )
        previous.save(update_fields=["ends"])
    membership.cancelled_at = now
    membership.save(update_fields=["cancelled_at"])
    rebuild_future_enrolments(membership.student, now)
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

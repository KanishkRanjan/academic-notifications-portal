import uuid
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .access import audit, lock_portal, require
from .models import Batch, Membership, RosterOperation, Scope, Student


def current_membership(student, at):
    return (
        Membership.objects.filter(student=student, starts__lte=at)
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
    for move in operation.payload["moves"]:
        student = Student.objects.get(pk=move["student_id"])
        old = current_membership(student, at)
        if (old.pk if old else None) != move["previous_id"] or (
            old.ends.isoformat() if old and old.ends else None
        ) != move["previous_end"]:
            raise ValidationError("Roster changed after preview; create a new operation.")
        if Membership.objects.filter(student=student, starts__gte=at).exists():
            raise ValidationError("A later membership already exists.")
        if old:
            old.ends = at
            old.save(update_fields=["ends"])
        Membership.objects.create(
            student=student, batch_id=move["batch_id"], starts=at, status=move["status"]
        )
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    audit(actor, "roster.confirm", operation.pk)
    return operation

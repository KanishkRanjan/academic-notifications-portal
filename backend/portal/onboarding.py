"""Atomic account onboarding, invitation queues and previewed CSV imports."""

import csv
import io
from datetime import timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from . import access, academic
from .academic_api import StrictInput
from .models import (
    AccountMail,
    AccountSecurity,
    AdmissionCohort,
    Batch,
    Membership,
    Scope,
    Student,
    StudentImport,
)


class IdentityInput(StrictInput):
    username = serializers.RegexField(r"^[\w.@+-]+$", max_length=150)
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, allow_blank=True, default="")


class ImportRowInput(IdentityInput):
    registration = serializers.CharField(max_length=40)


class StaffInput(IdentityInput):
    operation_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500)


class ImportInput(StrictInput):
    csv = serializers.CharField(max_length=250_000, trim_whitespace=False)
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.all())
    cohort = serializers.PrimaryKeyRelatedField(queryset=AdmissionCohort.objects.all())
    starts = serializers.DateTimeField(default=timezone.now)


class ConfirmImportInput(StrictInput):
    operation_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500)


class InviteInput(StrictInput):
    operation_id = serializers.UUIDField()
    user_id = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=500)


class StaffStatusInput(StrictInput):
    user_id = serializers.IntegerField(min_value=1)
    active = serializers.BooleanField()
    reason = serializers.CharField(max_length=500)


def require(actor):
    access.require(actor, "accounts.provision", scope=Scope.objects.get(pk=1))


def stamp(user):
    return salted_hmac(
        "portal.account.credentials",
        f"{user.pk}|{user.password}|{user.email}|{user.last_login}",
        algorithm="sha256",
    ).hexdigest()


def queue_invitation(actor, user, operation_id=None):
    return AccountMail.objects.create(
        **({"id": operation_id} if operation_id else {}),
        user=user,
        requested_by=actor,
        purpose="invite",
        credential_stamp=stamp(user),
    )


def identity_error(row):
    if User.objects.filter(username__iexact=row["username"]).exists():
        return "username", "Username already exists."
    if User.objects.filter(email__iexact=row["email"]).exists():
        return "email", "Email address already exists."
    if row.get("registration") and Student.objects.filter(registration__iexact=row["registration"]).exists():
        return "registration", "Registration already exists."
    return None


def make_user(row):
    conflict = identity_error(row)
    if conflict:
        raise ValidationError(f"{conflict[0]}: {conflict[1]}")
    user = User(
        username=row["username"], email=row["email"], first_name=row["first_name"], last_name=row["last_name"]
    )
    user.set_unusable_password()
    user.full_clean()
    user.save()
    AccountSecurity.objects.create(user=user, must_change_password=True)
    return user


def parse_csv(value):
    required = {"username", "email", "first_name", "last_name", "registration"}
    try:
        reader = csv.DictReader(io.StringIO(value.lstrip("\ufeff")), strict=True)
        if (
            not reader.fieldnames
            or len(reader.fieldnames) != len(required)
            or set(reader.fieldnames) != required
        ):
            raise ValidationError(
                "Use exactly these CSV headers: username,email,first_name,last_name,registration."
            )
        rows, errors, seen = [], [], {key: set() for key in ["username", "email", "registration"]}
        for number, raw in enumerate(reader, 2):
            if number > 501:
                raise ValidationError("Import at most 500 students per file.")
            parsed = ImportRowInput(data=raw)
            if not parsed.is_valid():
                for field, messages in parsed.errors.items():
                    for message in messages:
                        errors.append({"row": number, "field": field, "message": str(message)})
                continue
            row = dict(parsed.validated_data)
            for field in seen:
                key = row[field].casefold()
                if key in seen[field]:
                    errors.append(
                        {"row": number, "field": field, "message": "Duplicate value within this CSV."}
                    )
                seen[field].add(key)
            conflict = identity_error(row)
            if conflict:
                errors.append({"row": number, "field": conflict[0], "message": conflict[1]})
            rows.append({**row, "row": number})
    except (csv.Error, TypeError) as exc:
        raise ValidationError("The CSV could not be read. Check quotes, headers and field counts.") from exc
    if not rows and not errors:
        raise ValidationError("The CSV contains no students.")
    return rows, errors


@transaction.atomic
def preview_import(actor, data):
    require(actor)
    access.lock_portal()
    academic.validate_membership_date(data["batch"], data["starts"])
    rows, errors = parse_csv(data["csv"])
    operation = None
    if not errors:
        operation = StudentImport.objects.create(
            actor=actor, batch=data["batch"], cohort=data["cohort"], starts=data["starts"], rows=rows
        )
    return {
        "id": str(operation.pk) if operation else None,
        "rows": rows,
        "errors": errors,
        "confirmed": False,
    }


@transaction.atomic
def confirm_import(actor, operation_id, reason):
    require(actor)
    access.lock_portal()
    operation = StudentImport.objects.select_for_update().get(pk=operation_id)
    if operation.actor_id != actor.pk:
        raise PermissionDenied("Only the preview author may confirm this import.")
    if operation.confirmed:
        return {"count": operation.users.count(), "confirmed": True}
    if operation.created < timezone.now() - timedelta(minutes=30):
        raise ValidationError("This import preview expired. Preview the CSV again.")
    academic.validate_membership_date(operation.batch, operation.starts)
    for row in operation.rows:
        user = make_user(row)
        student = Student.objects.create(
            user=user, registration=row["registration"], admission_cohort=operation.cohort
        )
        Membership.objects.create(student=student, batch=operation.batch, starts=operation.starts)
        academic.sync_enrolments(student, operation.batch, operation.starts)
        queue_invitation(actor, user)
        operation.users.add(user)
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    access.audit(actor, "accounts.import", operation.pk, reason)
    return {"count": operation.users.count(), "confirmed": True}


@transaction.atomic
def create_staff(actor, data):
    require(actor)
    access.lock_portal()
    existing = AccountMail.objects.filter(pk=data["operation_id"]).select_related("user").first()
    if existing:
        if (
            existing.purpose != "invite"
            or Student.objects.filter(user=existing.user).exists()
            or existing.requested_by_id != actor.pk
            or any(
                getattr(existing.user, key) != data[key]
                for key in ["username", "email", "first_name", "last_name"]
            )
        ):
            raise ValidationError("This operation ID was already used for another request.")
        return existing.user
    user = make_user(data)
    queue_invitation(actor, user, data["operation_id"])
    access.audit(actor, "accounts.staff.create", user.pk, data["reason"])
    return user


@transaction.atomic
def invite(actor, data):
    require(actor)
    access.lock_portal()
    user = User.objects.get(pk=data["user_id"])
    old = AccountMail.objects.filter(pk=data["operation_id"]).first()
    if old:
        if old.user_id != user.pk or old.requested_by_id != actor.pk or old.purpose != "invite":
            raise ValidationError("This operation ID was already used for another request.")
        return old
    if (
        not user.is_active
        or not AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
    ):
        raise ValidationError("Only active accounts awaiting activation can receive an invitation.")
    if (
        AccountMail.objects.filter(
            user=user, purpose="invite", created__gt=timezone.now() - timedelta(hours=1)
        ).count()
        >= 3
    ):
        raise ValidationError("This account has reached its invitation limit. Try again later.")
    AccountMail.objects.filter(user=user, purpose="invite", status__in=["queued", "retry"]).update(
        status="skipped", error="Superseded by a newer invitation."
    )
    row = queue_invitation(actor, user, data["operation_id"])
    access.audit(actor, "accounts.invite", user.pk, data["reason"])
    return row


@transaction.atomic
def staff_status(actor, data):
    require(actor)
    access.lock_portal()
    user = User.objects.get(pk=data["user_id"])
    if Student.objects.filter(user=user).exists():
        raise ValidationError("Manage students in Students & accounts.")
    if user.pk == actor.pk or access.is_owner(user):
        raise PermissionDenied("The owner and your own account are protected.")
    if (
        not access.resolve(actor, scope=Scope.objects.get(pk=1))["bypass"]
        and access.active_assignments(user).exists()
    ):
        raise PermissionDenied("A college-wide administrator must manage an account with responsibilities.")
    user.is_active = data["active"]
    user.save(update_fields=["is_active"])
    access.audit(actor, "accounts.staff.status", user.pk, data["reason"])


def overview(actor):
    require(actor)
    return {
        "staff": [
            {
                "id": u.pk,
                "name": u.get_full_name() or u.username,
                "username": u.username,
                "email": u.email,
                "active": u.is_active,
                "protected": u.pk == actor.pk or access.is_owner(u),
            }
            for u in User.objects.filter(student=None).order_by("username")
        ],
        "invitations": [
            {
                "id": str(m.pk),
                "user_id": m.user_id,
                "username": m.user.username,
                "email": m.user.email,
                "created": m.created.isoformat(),
                "status": m.status,
                "attempts": m.attempts,
                "error": m.error,
                "pending": m.user.is_active
                and AccountSecurity.objects.filter(user=m.user, must_change_password=True).exists(),
            }
            for m in AccountMail.objects.filter(purpose="invite").select_related("user").order_by("-created")
        ],
        "imports": [
            {
                "id": str(i.pk),
                "count": i.users.count(),
                "confirmed": i.confirmed,
                "created": i.created.isoformat(),
            }
            for i in StudentImport.objects.filter(actor=actor).order_by("-created")[:20]
        ],
    }

"""Atomic account onboarding, invitation queues and previewed CSV imports."""

import hashlib
from datetime import timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from . import access, account_domains
from .academic_api import StrictInput
from .models import (
    AccountMail,
    AccountSecurity,
    PortalState,
    Scope,
    Student,
)


class IdentityInput(StrictInput):
    username = serializers.RegexField(r"^[\w.@+-]+$", max_length=150)
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, allow_blank=True, default="")


class StaffInput(IdentityInput):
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


def student_username(registration):
    return "student-" + hashlib.sha256(registration.casefold().encode()).hexdigest()[:32]


def make_user(row, category, state=None):
    if not account_domains.allowed_email(row["email"], category, state):
        raise ValidationError("Use an allowed email domain for this account category.")
    conflict = identity_error(row)
    if conflict:
        raise ValidationError(f"{conflict[0]}: {conflict[1]}")
    user = User(
        username=row["username"], email=row["email"], first_name=row["first_name"], last_name=row["last_name"]
    )
    user.set_unusable_password()
    user.full_clean()
    user.save()
    AccountSecurity.objects.create(user=user, must_change_password=category == "management")
    return user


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
    user = make_user(data, "management")
    queue_invitation(actor, user, data["operation_id"])
    access.audit(actor, "accounts.staff.create", user.pk, data["reason"], {"person": user.username})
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
        or access.is_student(user)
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
    access.audit(actor, "accounts.invite", user.pk, data["reason"], {"person": user.username})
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
        and access.held_assignments(user).exists()
    ):
        raise PermissionDenied("A college-wide administrator must manage an account with responsibilities.")
    if not access.is_owner(actor) and access.is_administrator(access.held_assignments(user)):
        raise PermissionDenied("Only the portal owner can change the account of an Administrator.")
    user.is_active = data["active"]
    user.save(update_fields=["is_active"])
    if not data["active"]:
        access.sign_out_everywhere(user)
    access.audit(
        actor,
        "accounts.staff.status",
        user.pk,
        data["reason"],
        {"person": user.username, "active": user.is_active},
    )


def overview(actor):
    require(actor)
    protected = {actor.pk, *PortalState.objects.values_list("owner_id", flat=True)}
    if not access.resolve(actor, scope=Scope.objects.get(pk=1))["bypass"]:
        protected |= access.held_by_person().keys()
    elif not access.is_owner(actor):
        protected |= access.administrators()
    unfinished = set(
        AccountSecurity.objects.filter(must_change_password=True).values_list("user_id", flat=True)
    )
    return {
        "staff": [
            {
                "id": u.pk,
                "name": u.get_full_name() or u.username,
                "username": u.username,
                "email": u.email,
                "active": u.is_active,
                "protected": u.pk in protected,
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
                "pending": m.user.is_active and m.user_id in unfinished,
            }
            for m in AccountMail.objects.filter(purpose="invite").select_related("user").order_by("-created")
        ],
    }

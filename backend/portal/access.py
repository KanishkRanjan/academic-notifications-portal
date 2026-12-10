from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import Area, Assignment, Audit, Membership, Overwrite, PortalState, Role, Scope, GoogleIdentity

CAPABILITIES = frozenset(
    "content.write content.review content.approve content.publish content.reports content.export notification.mandatory notification.rules.manage notification.retry form.manage form.responses form.export poll.manage poll.participation poll.answers poll.export files.scan files.scan.skip meeting.create meeting.manage meeting.attendance.import meeting.attendance.read roles.manage roles.assign overwrites.manage roster.manage".split()
)
CAPABILITIES = (
    CAPABILITIES
    | {"academic.manage", "accounts.provision", "accounts.recover", "announcement.topics.manage"}
    | {
        f"content.{kind}.{action}"
        for kind in ("general", "subject", "exam", "policy", "timetable")
        for action in ("write", "review", "approve", "publish", "reports", "export")
    }
)

GLOBAL_ONLY = frozenset(
    {
        "academic.manage",
        "announcement.topics.manage",
        "accounts.provision",
        "accounts.recover",
        "roles.manage",
        "roles.assign",
        "roster.manage",
        "notification.rules.manage",
    }
)


def is_student(user):
    return user.is_authenticated and hasattr(user, "student")


def is_owner(user):
    return user.is_authenticated and PortalState.objects.filter(owner=user).exists()


def global_scope(scope):
    return not any((scope.period_id, scope.year_id, scope.batch_id, scope.offering_id))


def contains(outer, inner):
    if global_scope(outer):
        return True
    if outer.offering_id:
        return outer.offering_id == inner.offering_id
    if inner.offering_id:
        offering = inner.offering
        if outer.period_id and outer.period_id != offering.period_id:
            return False
        years = list(offering.years.values_list("pk", flat=True))
        if years and (outer.batch_id or (outer.year_id and set(years) != {outer.year_id})):
            return False
        placements = [
            *offering.batches.values_list("pk", "year_id"),
            *offering.labs.values_list("batch_id", "batch__year_id"),
        ]
        return bool(years or placements) and all(
            (not outer.year_id or outer.year_id == year_id)
            and (not outer.batch_id or outer.batch_id == batch_id)
            for batch_id, year_id in placements
        )
    ip = inner.batch.period_id if inner.batch_id else inner.period_id
    iy = inner.batch.year_id if inner.batch_id else inner.year_id
    return all(
        (
            not outer.period_id or outer.period_id == ip,
            not outer.year_id or outer.year_id == iy,
            not outer.batch_id or outer.batch_id == inner.batch_id,
        )
    )


def active_assignments(user, now=None):
    now = now or timezone.now()
    return (
        Assignment.objects.filter(user=user, starts__lte=now, revoked_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=now))
        .select_related("role", "scope__batch")
    )


def management_google_required(user):
    return (
        not is_student(user)
        and not is_owner(user)
        and active_assignments(user).filter(role__google_required=True).exists()
    )


def require_google_ready(user):
    if not is_owner(user):
        from .student_signin import configured

        if not configured() or not GoogleIdentity.objects.filter(user=user).exists():
            raise ValidationError(
                "Management users must sign in with Google once before making it mandatory."
            )


def resolve(user, area=None, scope=None):
    scope = area.scope if area else scope
    if not user.is_authenticated or not user.is_active or is_student(user):
        return {"permissions": [], "stages": [], "bypass": False}
    assignments = list(active_assignments(user))
    if is_owner(user):
        return {
            "permissions": sorted(CAPABILITIES),
            "stages": [{"stage": "administrator", "allows": sorted(CAPABILITIES)}],
            "bypass": True,
        }
    assignments = [a for a in assignments if scope is not None and contains(a.scope, scope)]
    permissions = set()
    for assignment in assignments:
        allowed = set(assignment.role.capabilities)
        permissions.update(allowed if global_scope(assignment.scope) else allowed - GLOBAL_ONLY)
    stages = [{"stage": "base", "permissions": sorted(permissions)}]
    if area:
        now = timezone.now()
        query = (
            Overwrite.objects.filter(category=area.category, area=None)
            if area.synced
            else Overwrite.objects.filter(area=area, category=None)
        )
        overwrites = [
            o
            for o in query.select_related("scope__batch")
            if (o.expires is None or o.expires > now) and contains(o.scope, area.scope)
        ]
        role_ids = {a.role_id for a in assignments}
        groups = [
            ("baseline", [o for o in overwrites if o.role_id is None and o.member_id is None]),
            ("roles", [o for o in overwrites if o.role_id in role_ids]),
            ("member", [o for o in overwrites if o.member_id == user.pk]),
        ]
        for label, group in groups:
            denies = set().union(*(set(o.denies) for o in group)) - GLOBAL_ONLY
            allows = set().union(*(set(o.allows) for o in group)) - GLOBAL_ONLY
            permissions = (permissions - denies) | allows
            stages.append(
                {
                    "stage": label,
                    "denies": sorted(denies),
                    "allows": sorted(allows),
                    "permissions": sorted(permissions),
                }
            )
    return {"permissions": sorted(permissions), "stages": stages, "bypass": False}


def require(user, capability, area=None, scope=None):
    if capability not in resolve(user, area, scope)["permissions"]:
        raise PermissionDenied(f"Missing permission: {capability}.")


def content_allowed(user, action, area, kind):
    permissions = resolve(user, area)["permissions"]
    return f"content.{action}" in permissions or f"content.{kind}.{action}" in permissions


def class_card_batch_id(user):
    if not user.is_authenticated or not user.is_active:
        return None
    now = timezone.now()
    return (
        Membership.objects.filter(
            student__user=user, starts__lte=now, cancelled_at=None, status__in=["active", "repeat"]
        )
        .filter(Q(ends__isnull=True) | Q(ends__gt=now))
        .order_by("-starts", "-pk")
        .values_list("batch_id", flat=True)
        .first()
    )


def can_read_class_card(user, area):
    batch_id = class_card_batch_id(user)
    return (batch_id is not None and area.scope.batch_id == batch_id) or any(
        content_allowed(user, action, area, "timetable")
        for action in ("write", "review", "approve", "publish")
    )


def require_content(user, action, area, kind):
    if not content_allowed(user, action, area, kind):
        raise PermissionDenied(f"Missing permission for {kind}: {action}.")


def audit(actor, action, target, reason=""):
    Audit.objects.create(actor=actor, action=action, target=str(target), reason=reason)


def lock_portal():
    return PortalState.objects.select_for_update().get(pk=1)


def validate_capabilities(values):
    if not isinstance(values, list) or any(not isinstance(v, str) or v not in CAPABILITIES for v in values):
        raise ValidationError("Unknown capability.")
    return sorted(set(values))


def delegation_guard(actor, role, scope, permissions=None):
    if is_owner(actor):
        return
    own = list(active_assignments(actor))
    if any(a.role_id == role.pk for a in own):
        raise PermissionDenied("Cannot change your own authority.")
    applicable = [a for a in own if contains(a.scope, scope)]
    if not applicable or role.rank >= max(a.role.rank for a in applicable):
        raise PermissionDenied("Only lower roles within delegated scope may be managed.")
    requested = set(role.capabilities if permissions is None else permissions)
    areas = list(Area.objects.select_related("scope__batch").all())
    covered = [a for a in areas if contains(scope, a.scope)]
    if any(not requested.issubset(resolve(actor, area)["permissions"]) for area in covered):
        raise PermissionDenied("Cannot delegate capabilities absent in a target area.")
    if not requested.issubset(resolve(actor, scope=scope)["permissions"]):
        raise PermissionDenied("Cannot delegate broader capabilities.")


@transaction.atomic
def save_role(actor, data, role_id=None):
    lock_portal()
    scope = Scope.objects.get(pk=data["scope_id"])
    require(actor, "roles.manage", scope=scope)
    role = Role.objects.get(pk=role_id) if role_id else Role()
    capabilities = validate_capabilities(data["capabilities"])
    google_required = data.get("google_required", role.google_required)
    if type(google_required) is not bool:
        raise ValidationError("Choose whether this role requires Google sign-in.")
    if role_id:
        delegation_guard(actor, role, scope)
        for assignment in role.assignment_set.select_related("scope__batch", "user").filter(revoked_at=None):
            delegation_guard(actor, role, assignment.scope, capabilities)
            if (
                google_required
                and not role.google_required
                and (assignment.ends is None or assignment.ends > timezone.now())
            ):
                require_google_ready(assignment.user)
    proposed = Role(pk=role.pk, name=data["name"], rank=data["rank"], capabilities=capabilities)
    delegation_guard(actor, proposed, scope, capabilities)
    role.name, role.rank, role.capabilities = proposed.name, proposed.rank, capabilities
    role.google_required = google_required
    role.full_clean()
    role.save()
    audit(actor, "role.save", role.pk, data["reason"])
    return role


def require_management_target(actor, target, scope):
    if is_student(target):
        raise ValidationError("Management permissions cannot be assigned to a student.")
    if is_owner(actor):
        return
    own_rank = max((a.role.rank for a in active_assignments(actor) if contains(a.scope, scope)), default=0)
    if is_owner(target) or any(a.role.rank >= own_rank for a in active_assignments(target)):
        raise PermissionDenied("Cannot manage an account with higher or equal authority.")


@transaction.atomic
def assign_role(actor, data):
    lock_portal()
    scope, role = Scope.objects.get(pk=data["scope_id"]), Role.objects.get(pk=data["role_id"])
    require(actor, "roles.assign", scope=scope)
    if data["user_id"] == actor.pk and not is_owner(actor):
        raise PermissionDenied("Cannot change your own assignments.")
    delegation_guard(actor, role, scope)
    from django.contrib.auth.models import User

    target = User.objects.get(pk=data["user_id"])
    require_management_target(actor, target, scope)
    if role.google_required:
        require_google_ready(target)
    obj = Assignment(
        user=target,
        role=role,
        scope=scope,
        starts=data["starts"],
        ends=data.get("ends"),
        assigned_by=actor,
        reason=data["reason"],
    )
    if obj.ends and obj.ends <= obj.starts:
        raise ValidationError("Assignment end must follow start.")
    obj.full_clean()
    obj.save()
    audit(actor, "role.assign", obj.pk, data["reason"])
    return obj


@transaction.atomic
def set_overwrite(actor, area, data):
    lock_portal()
    require(actor, "overwrites.manage", area)
    allows, denies = validate_capabilities(data["allows"]), validate_capabilities(data["denies"])
    if set(allows) & set(denies) or (set(allows) | set(denies)) & GLOBAL_ONLY:
        raise ValidationError("Overwrites cannot conflict or grant platform capabilities.")
    role = Role.objects.get(pk=data["role_id"]) if data.get("role_id") else None
    member_id = data.get("member_id")
    if role and member_id:
        raise ValidationError("Choose a role or member, not both.")
    if member_id:
        from django.contrib.auth.models import User

        require_management_target(actor, User.objects.get(pk=member_id), area.scope)
    if not is_owner(actor):
        if member_id == actor.pk or (not role and not member_id):
            raise PermissionDenied("Cannot change your own or baseline authority.")
        if role:
            delegation_guard(actor, role, area.scope, allows)
        if not set(allows).issubset(resolve(actor, area)["permissions"]):
            raise PermissionDenied("Cannot grant unavailable permissions.")
    if area.synced:
        for sibling in Area.objects.filter(category=area.category, synced=True).select_related(
            "scope__batch"
        ):
            require(actor, "overwrites.manage", sibling)
            if not set(allows).issubset(resolve(actor, sibling)["permissions"]):
                raise PermissionDenied("Category change exceeds delegated permissions.")
    obj, _ = Overwrite.objects.update_or_create(
        category=area.category if area.synced else None,
        area=None if area.synced else area,
        role=role,
        member_id=member_id,
        scope=area.scope,
        defaults={"allows": allows, "denies": denies, "expires": data.get("expires")},
    )
    audit(actor, "overwrite.save", obj.pk, data["reason"])
    return obj


@transaction.atomic
def revoke_assignment(actor, assignment, reason):
    lock_portal()
    require(actor, "roles.assign", scope=assignment.scope)
    if assignment.user_id == actor.pk and not is_owner(actor):
        raise PermissionDenied("Cannot change your own assignments.")
    delegation_guard(actor, assignment.role, assignment.scope)
    if not is_student(assignment.user):
        require_management_target(actor, assignment.user, assignment.scope)
    if not assignment.revoked_at:
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        audit(actor, "role.revoke", assignment.pk, reason)
    return assignment

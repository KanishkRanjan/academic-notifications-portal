"""Permission-filtered management read models and transactional controls."""

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from . import access, activity, audiences, publishing, reports
from .models import Area, Category, Role, Scope, Overwrite, Outbox


def sections_by_scope(areas):
    """Section (category) names of these areas, by scope."""
    found = {}
    for area in areas:
        names = found.setdefault(area.scope_id, [])
        if area.category.name not in names:
            names.append(area.category.name)
    return found


def checkable(area):
    """Class cards go to one batch, so nobody posts a timetable to a wider scope."""
    return area.category.name != "Timetable" or area.scope.batch_id is not None


def overview(actor):
    global_permissions = access.resolve(actor, scope=Scope.objects.get(pk=1))["permissions"]
    all_areas = list(
        Area.objects.select_related("scope__batch", "scope__offering", "category").order_by(
            "category_id", "pk"
        )
    )
    area_permissions = {pk: set(r["permissions"]) for pk, r in access.resolve_areas(actor, all_areas).items()}
    areas = [a for a in all_areas if "overwrites.manage" in area_permissions[a.pk]]
    rules = "notification.rules.manage" in global_permissions
    if not (
        rules
        or any(
            permissions & {"overwrites.manage", "notification.retry"}
            for permissions in area_permissions.values()
        )
    ):
        raise PermissionDenied("Management control permission is required.")
    return {
        "rules": [
            {
                "id": c.pk,
                "name": c.name,
                "rule": c.notification_rule,
                "effective": publishing.notification_rule(c),
            }
            for c in Category.objects.order_by("pk")
        ]
        if rules
        else [],
        "scope_tree": audiences.scope_tree(sections_by_scope(areas)),
    }


DELIVERIES = 100  # on one page of the list
DELIVERY_STATES = {"failed", "retry", "queued", "sent", "skipped"}


def deliveries(actor, status="", before=""):
    """Emails and device notifications this person may send again, newest first, one page at a time."""
    viewer = reports.Viewer(actor)
    if not any(viewer.resolver.allows("notification.retry", area) for area in viewer.areas()):
        raise PermissionDenied("Missing permission: notification.retry.")
    found = reports.with_replaced(reports.visible_deliveries(viewer))
    if status:
        if status not in DELIVERY_STATES:
            raise ValidationError("Choose a delivery status from the list.")
        found = found.filter(status=status)
    if before:
        if not before.isdecimal():
            raise ValidationError("Use a numeric record ID.")
        found = found.filter(pk__lt=int(before))
    rows = list(
        found.select_related("recipient__user", "recipient__revision__item")
        .defer("recipient__revision__body")
        .order_by("-pk")[: DELIVERIES + 1]
    )
    return {
        "rows": [
            {
                "id": row.pk,
                "recipient": row.recipient.user.get_full_name() or row.recipient.user.username,
                "username": row.recipient.user.username,
                "title": row.recipient.revision.title,
                "version": row.recipient.revision.number,
                "channel": row.channel,
                "status": row.status,
                "attempts": row.attempts,
                "error": row.error,
                "next_attempt": row.next_attempt.isoformat(),
                "reason": row.reason,
                "blocked": reports.not_sendable(row) if row.status == "failed" else "",
            }
            for row in rows[:DELIVERIES]
        ],
        "more": len(rows) > DELIVERIES,
        "failed": reports.failed_deliveries(viewer).count(),
    }


def area_controls(actor, area):
    access.require(actor, "overwrites.manage", area)
    query = (
        Overwrite.objects.filter(category=area.category, area=None)
        if area.synced
        else Overwrite.objects.filter(area=area, category=None)
    )
    delegation = access.Delegation(actor)
    reach = access.Reach(delegation)
    users = User.objects.filter(is_active=True, student__isnull=True)  # students cannot have overrides
    return {
        "id": area.pk,
        "synced": area.synced,
        "category": area.category.name,
        "scope_id": area.scope_id,
        "scope": audiences.scope_label(area.scope),
        "can_sync": "overwrites.sync" in access.resolve(actor, scope=Scope())["permissions"],
        "can_baseline": "overwrites.baseline" in access.resolve(actor, scope=Scope())["permissions"],
        "capabilities": sorted(access.CAPABILITIES - access.GLOBAL_ONLY),
        "catalogue": [entry for entry in access.CATALOGUE if not entry["global_only"]],
        # Only those this person may change here.
        "roles": [
            {"id": role.pk, "name": role.name}
            for role in Role.objects.filter(archived_at=None).order_by("-rank", "name")
            if delegation.problem(role, area.scope, ()) is None
        ],
        "users": [
            {"id": u.pk, "name": u.get_full_name() or u.username, "username": u.username}
            for u in users
            if reach.includes(u.pk, area.scope)
        ],
        "overwrites": [
            {
                "id": o.pk,
                "scope_id": o.scope_id,
                "scope": audiences.scope_label(o.scope),
                "role_id": o.role_id,
                "member_id": o.member_id,
                "allows": o.allows,
                "denies": o.denies,
                "name": o.role.name
                if o.role
                else (o.member.get_full_name() or o.member.username)
                if o.member
                else "Everyone",
                "expires": o.expires.isoformat() if o.expires else None,
            }
            for o in query.select_related(
                "role", "member", *(f"scope__{field}" for field in audiences.SCOPE_FIELDS)
            )
            if access.contains(o.scope, area.scope)
        ],
    }


@transaction.atomic
def change_rule(actor, category, rule, reason):
    access.lock_portal()
    access.require(actor, "notification.rules.manage", scope=Scope.objects.get(pk=1))
    if rule not in {"inherit", "forced", "choice", "optional"}:
        raise ValidationError("Unknown category notification rule.")
    category.notification_rule = rule
    category.save(update_fields=["notification_rule"])
    access.audit(actor, "notification.rule", category.pk, reason)


@transaction.atomic
def exempt(actor, recipient, reason, enabled=True):
    access.lock_portal()
    reports.Viewer(actor).require(recipient)
    if type(enabled) is not bool:
        raise ValidationError("Choose whether this recipient is exempt.")
    recipient.exempt_reason = reason if enabled else ""
    recipient.save(update_fields=["exempt_reason"])
    access.audit(actor, "recipient.exempt" if enabled else "recipient.restore", recipient.pk, reason)


@transaction.atomic
def retry(actor, reason, row=None):
    """Send one failed message again, or without a `row` all of them that this person can."""
    access.lock_portal()
    viewer = reports.Viewer(actor)
    if not any(viewer.resolver.allows("notification.retry", area) for area in viewer.areas()):
        raise PermissionDenied("Missing permission: notification.retry.")
    if row:
        found = (
            reports.with_replaced(reports.visible_deliveries(viewer))
            .select_for_update(of=("self",))
            .select_related("recipient__user", "recipient__revision__item")
            .filter(pk=row.pk)
            .first()
        )
        if found is None:
            raise PermissionDenied("This message is outside your permissions.")
        if found.status != "failed":
            raise ValidationError("Only a message that failed can be sent again.")
        if problem := reports.not_sendable(found):
            raise ValidationError(problem)
        chosen = [found.pk]
    else:
        failed = reports.failed_deliveries(viewer).select_for_update(of=("self",))
        chosen = list(failed.values_list("pk", flat=True))
        if not chosen:
            raise ValidationError("No failed message can be sent again.")
    Outbox.objects.filter(pk__in=chosen).update(status="retry", next_attempt=timezone.now())
    access.audit(
        actor, "notification.retry", row.pk if row else "all", reason, None if row else {"count": len(chosen)}
    )
    return len(chosen)


def role_overview(actor):
    """Everything the Permissions screen needs, filtered to what this actor may do."""
    can_manage = access.has_global(actor, "roles.manage")
    can_assign = access.has_global(actor, "roles.assign")
    can_audit = access.has_global(actor, "audit.read")
    if not (can_manage or can_assign or can_audit):
        raise PermissionDenied("Managing or assigning roles requires a college-wide permission.")
    if not (can_manage or can_assign):
        # The activity log is all this person came for, so nothing about roles and people goes along.
        return {
            "is_owner": False,
            "can_manage": False,
            "can_assign": False,
            "can_audit": True,
            "time_zone": settings.ACADEMIC_TIME_ZONE,
            "catalogue": list(access.CATALOGUE),
            **{key: [] for key in ("delegatable", "roles", "scope_tree", "users", "assignments")},
        }
    from .models import Assignment

    delegation = access.Delegation(actor)
    reach = access.Reach(delegation)
    college = access.college_scope()
    now = timezone.now()
    roles = list(Role.objects.filter(archived_at=None).order_by("-rank", "name", "pk"))
    current = Assignment.objects.filter(revoked_at=None).filter(Q(ends__isnull=True) | Q(ends__gt=now))
    # Somebody may hold a role in several places, and is still one person.
    members = dict(current.values_list("role_id").annotate(Count("user", distinct=True)).order_by())
    role_rows = []
    for role in roles:
        problem = delegation.problem(role, college)
        role_rows.append(
            {
                "id": role.pk,
                "name": role.name,
                "description": role.description,
                "rank": role.rank,
                "capabilities": sorted(role.capabilities),
                "google_required": role.google_required,
                "version": access.role_version(role),
                "members": members.get(role.pk, 0),
                "can_edit": can_manage and problem is None,
                "can_assign": can_assign and problem is None,
                "locked_reason": problem or "",
            }
        )
    management = User.objects.filter(student__isnull=True)
    assignments = (
        Assignment.objects.filter(user__in=management)
        .select_related(
            "user", "role", "assigned_by", *(f"scope__{field}" for field in audiences.SCOPE_FIELDS)
        )
        .order_by("-starts", "-pk")
    )
    areas = Area.objects.select_related("scope", "category").order_by("category_id", "pk")
    return {
        "is_owner": access.is_owner(actor),
        "can_manage": can_manage,
        "can_assign": can_assign,
        "can_audit": can_audit,
        "time_zone": settings.ACADEMIC_TIME_ZONE,
        "catalogue": list(access.CATALOGUE),
        "delegatable": delegation.delegatable(),
        "roles": role_rows,
        "scope_tree": audiences.scope_tree(
            {
                **{pk: [] for pk in Scope.objects.values_list("pk", flat=True)},
                **sections_by_scope(a for a in areas if checkable(a)),
            }
        ),
        "users": [
            {
                "id": u.pk,
                "name": u.get_full_name() or u.username,
                "username": u.username,
                "can_assign": can_assign and reach.includes(u.pk),
            }
            for u in management.filter(is_active=True).order_by("first_name", "last_name", "username")
        ],
        "assignments": [
            {
                "id": a.pk,
                "user_id": a.user_id,
                "person": a.user.get_full_name() or a.user.username,
                "username": a.user.username,
                "active": a.user.is_active,
                "role_id": a.role_id,
                "role": a.role.name,
                "scope_id": a.scope_id,
                "scope": audiences.scope_label(a.scope),
                "starts": a.starts.isoformat(),
                "ends": a.ends.isoformat() if a.ends else None,
                "status": access.assignment_status(a, now),
                "assigned_by": a.assigned_by.get_full_name() or a.assigned_by.username,
                "reason": a.reason,
                "revoked_at": a.revoked_at.isoformat() if a.revoked_at else None,
                "can_remove": can_assign and reach.includes(a.user_id, a.scope),
            }
            for a in assignments
        ],
    }


def role_impact(actor, role, capabilities):
    result = access.role_impact(actor, role, capabilities)
    holders = access.current_assignments(role).select_related(
        *(f"scope__{field}" for field in audiences.SCOPE_FIELDS)
    )
    return {**result, "scopes": sorted({audiences.scope_label(a.scope) for a in holders})}


def explain(actor, target, area):
    """Stage-by-stage permission decision for one person in one section of a scope."""
    if not checkable(area):
        raise ValidationError("Class cards go to one batch. Choose a batch to check the Timetable section.")
    if target.pk != actor.pk and not (
        access.has_global(actor, "roles.manage") or access.has_global(actor, "roles.assign")
    ):
        raise PermissionDenied("Inspecting someone else's permissions requires a role permission.")
    if target.pk != actor.pk and access.is_student(target):
        raise ValidationError("Students have no roles. Choose somebody from staff.")
    from .models import Assignment

    result = access.resolve(target, area)
    now = timezone.now()
    waiting = [
        {
            "role": a.role.name,
            "scope": audiences.scope_label(a.scope),
            "status": access.assignment_status(a, now),
            "starts": a.starts.isoformat(),
            "ends": a.ends.isoformat() if a.ends else None,
        }
        for a in Assignment.objects.filter(user=target, revoked_at=None)
        .filter(Q(starts__gt=now) | Q(ends__lte=now))
        .select_related("role", *(f"scope__{field}" for field in audiences.SCOPE_FIELDS))
        .order_by("starts", "pk")
        if access.contains(a.scope, area.scope)
    ]
    return {
        **result,
        "not_counted": waiting,
        "person": target.get_full_name() or target.username,
        "section": area.category.name,
        "scope": audiences.scope_label(area.scope),
        "synced": area.synced,
        "owner": access.is_owner(target),
    }


AUDIT_PAGE = 200


def audit_log(actor, before=None):
    """One page of the activity log, newest first: the entries before this one, and whether older ones follow."""
    access.require_global(actor, "audit.read")
    from .models import Audit

    found = Audit.objects.select_related("actor__student").order_by("-pk")
    if before is not None:
        found = found.filter(pk__lt=before)
    found = list(found[: AUDIT_PAGE + 1])
    names = activity.Names(actor, found[:AUDIT_PAGE])
    rows = [
        {
            "id": entry.pk,
            "actor": names.actor(entry),
            "action": entry.action,
            "about": names.about(entry),
            "reason": names.reason(entry),
            "details": names.details(entry),
            "at": entry.at.isoformat(),
        }
        for entry in found[:AUDIT_PAGE]
    ]
    return {"rows": rows, "more": len(found) > AUDIT_PAGE}

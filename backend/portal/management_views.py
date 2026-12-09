"""Permission-filtered management read models and transactional controls."""

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from . import access, publishing
from .models import Area, Category, Role, Scope, Overwrite, Recipient, Outbox, Poll


def overview(actor):
    global_permissions = access.resolve(actor, scope=Scope.objects.get(pk=1))["permissions"]
    all_areas = list(
        Area.objects.select_related(
            "scope__batch__year", "scope__batch__period", "scope__year", "scope__period", "category"
        )
    )
    area_permissions = {a.pk: set(access.resolve(actor, a)["permissions"]) for a in all_areas}
    areas = [a for a in all_areas if "overwrites.manage" in area_permissions[a.pk]]
    deliveries = []
    for row in Outbox.objects.select_related("recipient__user", "recipient__revision__item__area").order_by(
        "-pk"
    ):
        if "notification.retry" not in area_permissions[row.recipient.revision.item.area_id]:
            continue
        deliveries.append(
            {
                "id": row.pk,
                "recipient": row.recipient.user.get_full_name() or row.recipient.user.username,
                "username": row.recipient.user.username,
                "title": row.recipient.revision.title,
                "version": row.recipient.revision.number,
                "status": row.status,
                "attempts": row.attempts,
                "error": row.error,
                "next_attempt": row.next_attempt.isoformat(),
                "reason": row.reason,
            }
        )
    poll_rows = []
    for poll in Poll.objects.select_related("area"):
        permissions = area_permissions[poll.area_id]
        if "poll.participation" in permissions:
            poll_rows.append(
                {
                    "id": poll.pk,
                    "title": poll.title,
                    "mode": poll.mode,
                    "options": poll.options,
                    "can_export": "poll.export" in permissions,
                }
            )
    rules = "notification.rules.manage" in global_permissions
    if not (
        rules
        or any(
            any(
                p == "content.reports"
                or p.startswith("content.")
                and p.endswith(".reports")
                or p in {"overwrites.manage", "notification.retry", "poll.participation"}
                for p in permissions
            )
            for permissions in area_permissions.values()
        )
    ):
        raise PermissionDenied("Management reporting or control permission is required.")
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
        "areas": [
            {"id": a.pk, "name": str(a), "scope": str(a.scope), "scope_path": a.scope.picker_path()}
            for a in areas
        ],
        "deliveries": deliveries,
        "polls": poll_rows,
    }


def area_controls(actor, area):
    access.require(actor, "overwrites.manage", area)
    permissions = access.resolve(actor, area)
    query = (
        Overwrite.objects.filter(category=area.category, area=None)
        if area.synced
        else Overwrite.objects.filter(area=area, category=None)
    )
    candidates = set(publishing.audience(area.scope))
    if access.is_owner(actor):
        users = User.objects.filter(is_active=True)
    else:
        users = User.objects.filter(is_active=True, pk__in=candidates | {actor.pk})
    return {
        "id": area.pk,
        "synced": area.synced,
        "category": area.category.name,
        "scope_id": area.scope_id,
        "can_sync": permissions["bypass"],
        "can_baseline": access.is_owner(actor),
        "capabilities": sorted(access.CAPABILITIES - access.GLOBAL_ONLY),
        "roles": list(Role.objects.values("id", "name")),
        "users": [
            {"id": u.pk, "name": u.get_full_name() or u.username, "username": u.username} for u in users
        ],
        "overwrites": [
            {
                "id": o.pk,
                "scope_id": o.scope_id,
                "scope": str(o.scope),
                "role_id": o.role_id,
                "member_id": o.member_id,
                "allows": o.allows,
                "denies": o.denies,
                "expires": o.expires.isoformat() if o.expires else None,
            }
            for o in query.select_related("scope__batch")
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
    access.require_content(actor, "reports", recipient.revision.item.area, recipient.revision.item.kind)
    if type(enabled) is not bool:
        raise ValidationError("Choose whether this recipient is exempt.")
    recipient.exempt_reason = reason if enabled else ""
    recipient.save(update_fields=["exempt_reason"])
    access.audit(actor, "recipient.exempt" if enabled else "recipient.restore", recipient.pk, reason)


@transaction.atomic
def retry(actor, row, reason):
    access.lock_portal()
    row = Outbox.objects.select_for_update().select_related("recipient__revision__item__area").get(pk=row.pk)
    access.require(actor, "notification.retry", row.recipient.revision.item.area)
    if row.status != "failed":
        raise ValidationError("Only failed deliveries may be retried.")
    row.status = "retry"
    row.next_attempt = timezone.now()
    row.save(update_fields=["status", "next_attempt"])
    access.audit(actor, "notification.retry", row.pk, reason)


def person_report(actor, user_id):
    records = []
    for r in Recipient.objects.filter(user_id=user_id).select_related("revision__item__area"):
        rev = r.revision
        if access.content_allowed(actor, "reports", rev.item.area, rev.item.kind):
            records.append(
                {
                    "id": r.pk,
                    "title": rev.title,
                    "number": rev.number,
                    "opened_at": r.opened_at,
                    "acknowledged_at": r.acknowledged_at,
                    "exempt_reason": r.exempt_reason,
                }
            )
    if not records:
        raise PermissionDenied("No authorized recipient records for this account.")
    return records

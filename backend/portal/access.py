import hashlib
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .dates import sensible
from .models import (
    Area,
    Assignment,
    Audit,
    Membership,
    Offering,
    Overwrite,
    Phone,
    PortalState,
    Role,
    Scope,
    GoogleIdentity,
)

ADMINISTRATOR = "administrator"
CONTENT_KINDS = {
    "general": "Announcements",
    "subject": "Subject updates",
    "exam": "Examinations",
    "policy": "Policies",
    "timetable": "Timetable",
}
CONTENT_ACTIONS = {
    "write": ("Write drafts", "Create and edit unpublished drafts."),
    "review": ("Review", "Record a review of a draft."),
    "approve": ("Approve", "Approve an exact revision. Authors can never approve their own."),
    "publish": ("Publish", "Publish, schedule, correct or withdraw."),
    "reports": ("View reports", "See who opened, confirmed or missed posts, by name."),
    "export": ("Export reports", "Download reports as CSV."),
}


def _entry(key, group, label, description, *, global_only=False, owner_only=False, danger=False):
    return {
        "key": key,
        "group": group,
        "label": label,
        "description": description,
        "global_only": global_only or owner_only,
        "owner_only": owner_only,
        "danger": danger or owner_only,
    }


# The permission catalogue. Roles are Discord-style bundles of these keys; nothing checks a role's name.
CATALOGUE = (
    *(
        _entry(f"content.{action}", "Content", f"Any type: {label.lower()}", description)
        for action, (label, description) in CONTENT_ACTIONS.items()
    ),
    *(
        _entry(f"content.{kind}.{action}", "Content", f"{name}: {label.lower()}", description)
        for kind, name in CONTENT_KINDS.items()
        for action, (label, description) in CONTENT_ACTIONS.items()
    ),
    _entry(
        "categories.manage",
        "Content",
        "Manage categories",
        "Add categories and choose whether they apply to announcements, policies or both.",
        global_only=True,
    ),
    _entry(
        "documents.import",
        "Content",
        "Import seating plans",
        "Upload exam seating plans, check what was read and correct it. "
        "Publishing still needs the publish permission for each audience.",
        global_only=True,
    ),
    _entry(
        "calendar.manage",
        "Content",
        "Manage calendar sync",
        "See Google Calendar sync status and retry failed calendar updates.",
        global_only=True,
    ),
    _entry(
        "notification.mandatory",
        "Notifications",
        "Mark notices mandatory",
        "Make a notice mandatory where the category lets the poster choose.",
    ),
    _entry(
        "notification.rules.manage",
        "Notifications",
        "Manage notification rules",
        "Set whether each category is mandatory, optional or the poster's choice.",
        global_only=True,
    ),
    _entry("notification.retry", "Notifications", "Retry failed deliveries", "Resend failed notice emails."),
    _entry("form.manage", "Forms", "Manage forms", "Create, edit and publish form versions."),
    _entry("form.responses", "Forms", "Read responses", "Read submitted responses and their files."),
    _entry(
        "form.export", "Forms", "Export responses", "Download responses as CSV. Needs Read responses too."
    ),
    _entry("poll.manage", "Polls", "Manage polls", "Create, publish and close polls."),
    _entry("poll.participation", "Polls", "See participation", "See who has and has not voted."),
    _entry(
        "poll.answers",
        "Polls",
        "See identified answers",
        "See each person's answer in identified polls. Anonymous answers are never linked to people.",
    ),
    _entry(
        "poll.export",
        "Polls",
        "Export poll reports",
        "Download poll reports as CSV. Needs See participation too.",
    ),
    _entry("files.scan", "Files", "Inspect attachment scans", "See scan status and retry failed scans."),
    _entry(
        "files.scan.skip",
        "Files",
        "Skip malware scan",
        "Publish an announcement attachment before its scan finishes, with a recorded reason.",
        danger=True,
    ),
    _entry(
        "files.scan.alerts",
        "Files",
        "Receive scan override alerts",
        "Get an email when an announcement is published with an attachment that skipped the malware scan.",
        global_only=True,
    ),
    _entry(
        "meeting.create", "Meetings", "Create meetings", "Create meetings, and change or cancel your own."
    ),
    _entry(
        "meeting.join",
        "Meetings",
        "Join meetings",
        "See and join every meeting, without being invited. In Google Meet, let people in and run the call.",
    ),
    _entry(
        "meeting.manage",
        "Meetings",
        "Manage meetings",
        "Change, cancel and join meetings that other staff created.",
    ),
    _entry(
        "meeting.account",
        "Meetings",
        "Connect the Google account for meetings",
        "Choose the Google account that makes the links of all meetings, and how many people one call takes.",
        global_only=True,
        danger=True,
    ),
    _entry(
        "meeting.attendance.import",
        "Meetings",
        "Import attendance",
        "Import participant sessions from Google Meet.",
    ),
    _entry("meeting.attendance.read", "Meetings", "Read attendance", "See attendance and duration reports."),
    _entry(
        "academic.manage",
        "Academic records",
        "Manage academic setup",
        "Edit periods, years, batches, subjects, offerings and group setup.",
        global_only=True,
    ),
    _entry(
        "roster.manage",
        "Academic records",
        "Manage roster",
        "Transfer students, schedule promotions and correct pending changes.",
        global_only=True,
    ),
    _entry(
        "accounts.provision",
        "Accounts",
        "Create accounts",
        "Import students, create staff accounts and allocate minors.",
        global_only=True,
    ),
    _entry(
        "accounts.recover",
        "Accounts",
        "Recover student accounts",
        "Issue one-use links that bind a replacement Google account.",
        global_only=True,
    ),
    _entry(
        "accounts.domains",
        "Accounts",
        "Manage email domains",
        "Choose which email domains count as Student or Management accounts.",
        global_only=True,
        danger=True,
    ),
    _entry(
        "roles.manage",
        "Permissions",
        "Manage roles",
        "Create, edit, reorder and delete roles ranked below your own.",
        global_only=True,
        danger=True,
    ),
    _entry(
        "roles.assign",
        "Permissions",
        "Assign roles",
        "Give or remove roles ranked below your own.",
        global_only=True,
        danger=True,
    ),
    _entry(
        "overwrites.manage",
        "Permissions",
        "Manage area overrides",
        "Allow or deny permissions for a role or person in a category or area.",
    ),
    _entry(
        "overwrites.baseline",
        "Permissions",
        "Manage signed-in baseline",
        "Set overrides that apply to everyone signed in, like Discord's @everyone.",
        global_only=True,
        danger=True,
    ),
    _entry(
        "overwrites.sync",
        "Permissions",
        "Sync areas with categories",
        "Make an area follow its category's overrides or keep its own copy.",
        global_only=True,
    ),
    _entry(
        "audit.read",
        "Permissions",
        "View activity log",
        "See role, assignment and override changes.",
        global_only=True,
    ),
    _entry(
        ADMINISTRATOR,
        "Permissions",
        "Administrator",
        "Every permission everywhere; area overrides do not apply. Only the portal owner can grant it. "
        "Workflow rules such as no self-approval still apply.",
        owner_only=True,
    ),
)
CAPABILITIES = frozenset(entry["key"] for entry in CATALOGUE)
GLOBAL_ONLY = frozenset(entry["key"] for entry in CATALOGUE if entry["global_only"])
OWNER_ONLY = frozenset(entry["key"] for entry in CATALOGUE if entry["owner_only"])
# “Any type” of post, and the permission of each type that it stands for.
ANY_TYPE = {
    f"content.{action}": frozenset(f"content.{kind}.{action}" for kind in CONTENT_KINDS)
    for action in CONTENT_ACTIONS
}


def spread(keys):
    """These permissions, with those of every type for each “Any type”."""
    return set(keys).union(*(types for key, types in ANY_TYPE.items() if key in keys))


def settle(keys):
    """These permissions, with “Any type” exactly where every type is among them."""
    keys = set(keys)
    for key, types in ANY_TYPE.items():
        if types <= keys:
            keys.add(key)
        else:
            keys.discard(key)
    return keys


def effect(allows, denies):
    """What one override allows and denies. A rule for one type goes before its rule for any type."""
    return spread(allows) - set(denies), spread(denies) - set(allows)


def is_student(user):
    return user.is_authenticated and hasattr(user, "student")


def is_owner(user):
    return user.is_authenticated and PortalState.objects.filter(owner=user).exists()


def global_scope(scope):
    return not any((scope.period_id, scope.year_id, scope.batch_id, scope.offering_id))


def offering_placement(offering):
    """The study years, and the (batch, year) pairs, that a subject offering is taught to."""
    return (
        set(offering.years.values_list("pk", flat=True)),
        {
            *offering.batches.values_list("pk", "year_id"),
            *offering.labs.values_list("batch_id", "batch__year_id"),
        },
    )


def offering_placements():
    """`offering_placement` for every offering, in a fixed number of queries."""
    found = {}
    for link, column, fields in (
        (Offering.years.through, 0, ("studyyear_id",)),
        (Offering.batches.through, 1, ("batch_id", "batch__year_id")),
        (Offering.labs.through, 1, ("labgroup__batch_id", "labgroup__batch__year_id")),
    ):
        for offering_id, *value in link.objects.values_list("offering_id", *fields):
            entry = found.setdefault(offering_id, (set(), set()))
            entry[column].add(value[0] if column == 0 else tuple(value))
    return found


def contains(outer, inner, placement=offering_placement):
    if global_scope(outer):
        return True
    if outer.offering_id:
        return outer.offering_id == inner.offering_id
    if inner.offering_id:
        offering = inner.offering
        if outer.period_id and outer.period_id != offering.period_id:
            return False
        years, placements = placement(offering)
        if years and (outer.batch_id or (outer.year_id and years != {outer.year_id})):
            return False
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


def held_assignments(user, now=None):
    """The roles somebody has, with those that start later."""
    return (
        Assignment.objects.filter(user=user, revoked_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=now or timezone.now()))
        .select_related("role", "scope__batch")
    )


def active_assignments(user, now=None):
    now = now or timezone.now()
    return held_assignments(user, now).filter(starts__lte=now)


def management_google_required(user):
    return (
        not is_student(user)
        and not is_owner(user)
        and active_assignments(user).filter(role__google_required=True).exists()
    )


def require_google_ready(user):
    if not is_owner(user):
        from .student_signin import configured

        if not configured():
            raise ValidationError("Google sign-in has not been set up yet.")
        if not GoogleIdentity.objects.filter(user=user).exists():
            name = user.get_full_name() or user.username
            raise ValidationError(f"{name} must sign in with Google once before a role can require it.")


EMPTY = {"permissions": [], "stages": [], "bypass": False}


def is_administrator(assignments):
    return any(ADMINISTRATOR in a.role.capabilities and global_scope(a.scope) for a in assignments)


def held_by_person():
    """`held_assignments` of everybody who has a role, in one query."""
    held = {}
    for assignment in (
        Assignment.objects.filter(revoked_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=timezone.now()))
        .select_related("role", "scope")
    ):
        held.setdefault(assignment.user_id, []).append(assignment)
    return held


def administrators():
    """The accounts that are Administrator, or will be."""
    return {person for person, held in held_by_person().items() if is_administrator(held)}


def _bypass(reason):
    return {
        "permissions": sorted(CAPABILITIES),
        "stages": [{"stage": "administrator", "reason": reason, "allows": sorted(CAPABILITIES)}],
        "bypass": True,
    }


class Resolver:
    """Evaluates one user's permissions for many scopes and areas with a fixed number of queries.

    Order follows the Discord model: union of applicable role permissions, then the area's
    effective overwrite set (category when synced, area when not) as baseline, roles, member.
    """

    def __init__(self, user, now=None):
        self.user, self.now = user, now or timezone.now()
        self.inactive = not user.is_authenticated or not user.is_active or is_student(user)
        self.assignments = [] if self.inactive else list(active_assignments(user, self.now))
        self.owner = not self.inactive and is_owner(user)
        self.admin = not self.inactive and is_administrator(self.assignments)
        self._contains = {}
        self._overwrites = None
        self._placements = None
        self._area_permissions = {}

    def placement(self, offering):
        if self._placements is None:
            self._placements = offering_placements()
        return self._placements.get(offering.pk, (set(), set()))

    def contains(self, outer, inner):
        if outer.pk is None or inner.pk is None:
            return contains(outer, inner, self.placement)
        key = (outer.pk, inner.pk)
        if key not in self._contains:
            self._contains[key] = contains(outer, inner, self.placement)
        return self._contains[key]

    def allows(self, capability, area):
        """Whether a saved area grants a permission, resolving each area once."""
        if area.pk not in self._area_permissions:
            self._area_permissions[area.pk] = frozenset(self.resolve(area)["permissions"])
        return capability in self._area_permissions[area.pk]

    def content_allowed(self, action, area, kind):
        # Meetings write their own notices, so there is no permission for that kind.
        return self.allows(f"content.{kind}.{action}", area)

    def overwrites(self):
        if self._overwrites is None:
            rows = Overwrite.objects.filter(Q(expires__isnull=True) | Q(expires__gt=self.now)).select_related(
                "scope__batch"
            )
            self._overwrites = {"category": {}, "area": {}}
            for o in rows:
                if o.area_id:
                    self._overwrites["area"].setdefault(o.area_id, []).append(o)
                else:
                    self._overwrites["category"].setdefault(o.category_id, []).append(o)
        return self._overwrites

    def area_overwrites(self, area):
        """The overrides that count in an area: its category's when synced, else its own."""
        table = self.overwrites()
        source = (
            table["category"].get(area.category_id, []) if area.synced else table["area"].get(area.pk, [])
        )
        return [o for o in source if self.contains(o.scope, area.scope)]

    def resolve(self, area=None, scope=None):
        scope = area.scope if area else scope
        if self.inactive:
            return EMPTY
        if self.owner:
            return _bypass("owner")
        if self.admin:
            return _bypass("administrator")
        applicable = [a for a in self.assignments if scope is not None and self.contains(a.scope, scope)]
        permissions = set()
        for assignment in applicable:
            allowed = spread(assignment.role.capabilities)
            permissions.update(allowed if global_scope(assignment.scope) else allowed - GLOBAL_ONLY)
        stages = [
            {
                "stage": "base",
                "roles": sorted({a.role.name for a in applicable}),
                "permissions": sorted(settle(permissions)),
            }
        ]
        if area:
            overwrites = self.area_overwrites(area)
            role_ids = {a.role_id for a in applicable}
            groups = [
                ("baseline", [o for o in overwrites if o.role_id is None and o.member_id is None]),
                ("roles", [o for o in overwrites if o.role_id in role_ids]),
                ("member", [o for o in overwrites if o.member_id == self.user.pk]),
            ]
            for label, group in groups:
                effects = [effect(o.allows, o.denies) for o in group]
                allows = set().union(*(allowed for allowed, _ in effects)) - GLOBAL_ONLY
                denies = set().union(*(denied for _, denied in effects)) - GLOBAL_ONLY
                permissions = settle((permissions - denies) | allows)
                stages.append(
                    {
                        "stage": label,
                        "source": "category" if area.synced else "area",
                        "denies": sorted(denies),
                        "allows": sorted(allows),
                        "permissions": sorted(permissions),
                    }
                )
        return {"permissions": sorted(settle(permissions)), "stages": stages, "bypass": False}

    def areas(self, areas):
        return {area.pk: self.resolve(area) for area in areas}


def resolve(user, area=None, scope=None):
    return Resolver(user).resolve(area, scope)


def resolve_areas(user, areas):
    return Resolver(user).areas(areas)


def has_global(user, capability):
    return capability in resolve(user, scope=Scope())["permissions"]


def require(user, capability, area=None, scope=None):
    if capability not in resolve(user, area, scope)["permissions"]:
        raise PermissionDenied(f"Missing permission: {capability}.")


def require_global(user, capability):
    if not has_global(user, capability):
        raise PermissionDenied(f"Missing college-wide permission: {capability}.")


def content_allowed(user, action, area, kind):
    return f"content.{kind}.{action}" in resolve(user, area)["permissions"]


def class_card_batches(user):
    """The batches whose timetable notices a student reads: their own, and the one they are planned
    into for an academic year that has not begun."""
    if not user.is_authenticated or not user.is_active:
        return set()
    now = timezone.now()
    placements = Membership.objects.filter(
        student__user=user, cancelled_at=None, status__in=["active", "repeat"]
    ).filter(Q(ends__isnull=True) | Q(ends__gt=now))
    current = placements.filter(starts__lte=now).order_by("-starts", "-pk").values_list("batch_id", flat=True)
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    planned = placements.filter(starts__gt=now, batch__period__starts__gt=day)
    return {*current[:1], *planned.values_list("batch_id", flat=True)}


def class_card_readers(batch_id):
    """The accounts of the students who read the timetable notices of one batch, by the same rule."""
    now = timezone.now()
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    return (
        Membership.objects.filter(batch=batch_id, cancelled_at=None, status__in=["active", "repeat"])
        .filter(Q(ends__isnull=True) | Q(ends__gt=now))
        .filter(Q(starts__lte=now) | Q(batch__period__starts__gt=day))
        .values("student__user")
    )


def is_staff(user):
    return user.is_authenticated and user.is_active and not is_student(user)


def require_staff(user):
    if not is_staff(user):
        raise PermissionDenied("Only staff can see every batch.")


def can_read_class_card(user, area):
    """Staff read every published class card; a student reads only their own batch's."""
    if is_staff(user):
        return True
    return area.scope.batch_id in class_card_batches(user)


def require_content(user, action, area, kind):
    if not content_allowed(user, action, area, kind):
        raise PermissionDenied(f"Missing permission for {kind}: {action}.")


def audit(actor, action, target, reason="", details=None):
    Audit.objects.create(actor=actor, action=action, target=str(target), reason=reason, details=details or {})


def sign_out_everywhere(*users):
    """End every session of these accounts, and their phone notifications.

    Sessions of an inactive account stay stored, and would work again as soon as the account does.
    """
    keys = {str(user.pk) for user in users}
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.get_decoded().get(SESSION_KEY) in keys:
            session.delete()
    Phone.objects.filter(user__in=users).delete()


def lock_portal():
    return PortalState.objects.select_for_update().get(pk=1)


def validate_capabilities(values):
    if not isinstance(values, list) or any(not isinstance(v, str) or v not in CAPABILITIES for v in values):
        raise ValidationError("Unknown capability.")
    return sorted(set(values))


def clean_reason(value):
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("Enter a reason for this change.")
    if len(value.strip()) > 500:
        raise ValidationError("Keep the reason to 500 characters.")
    return value.strip()


def college_scope():
    return Scope.objects.get(pk=1)


class Delegation:
    """Delegation checks for one actor, sharing one resolver across every scope and area."""

    def __init__(self, actor):
        self.actor = actor
        self.resolver = Resolver(actor)
        # With the roles that start later: editing one of those would extend the actor's own authority.
        self.own_roles = set(held_assignments(actor, self.resolver.now).values_list("role_id", flat=True))
        self.areas = list(Area.objects.select_related("scope__batch"))
        self._area_permissions = None
        self._scope_permissions = {}

    def area_permissions(self):
        if self._area_permissions is None:
            self._area_permissions = {
                area.pk: set(self.resolver.resolve(area)["permissions"]) for area in self.areas
            }
        return self._area_permissions

    def scope_permissions(self, scope):
        if scope.pk not in self._scope_permissions:
            self._scope_permissions[scope.pk] = set(self.resolver.resolve(scope=scope)["permissions"])
        return self._scope_permissions[scope.pk]

    def own_rank(self, scope=None):
        """The actor's highest rank in a scope, or without one in any."""
        return max(
            (
                a.role.rank
                for a in self.resolver.assignments
                if scope is None or self.resolver.contains(a.scope, scope)
            ),
            default=0,
        )

    def problem(self, role, scope, permissions=None):
        """Return why the actor may not manage this role in this scope, or None."""
        if self.resolver.owner:
            return None
        requested = set(role.capabilities if permissions is None else permissions)
        if (requested | set(role.capabilities)) & OWNER_ONLY:
            return "Only the portal owner can grant or change the Administrator permission."
        if role.pk in self.own_roles:
            return "Cannot change your own authority."
        own_rank = self.own_rank(scope)
        if not own_rank or role.rank >= own_rank:
            return "Only roles ranked below your own, within your scope, can be managed."
        covered = [a for a in self.areas if self.resolver.contains(scope, a.scope)]
        area_permissions = self.area_permissions()
        if any(not requested <= area_permissions[a.pk] for a in covered):
            return "Cannot delegate permissions you do not have in every area of that scope."
        if not requested <= self.scope_permissions(scope):
            return "Cannot delegate permissions you do not have."
        return None

    def guard(self, role, scope, permissions=None):
        reason = self.problem(role, scope, permissions)
        if reason:
            raise PermissionDenied(reason)

    def delegatable(self):
        if self.resolver.owner:
            return sorted(CAPABILITIES)
        if not self.resolver.assignments:
            return []
        scope = college_scope()
        allowed = self.scope_permissions(scope) - OWNER_ONLY
        for area in self.areas:
            allowed &= self.area_permissions()[area.pk]
        return sorted(allowed)


def delegation_guard(actor, role, scope, permissions=None, context=None):
    (context or Delegation(actor)).guard(role, scope, permissions)


def role_snapshot(role):
    return {
        "name": role.name,
        "description": role.description,
        "rank": role.rank,
        "capabilities": sorted(role.capabilities),
        "google_required": role.google_required,
    }


def role_version(role):
    """Changes whenever the role does, so that nobody saves over a change they have not seen."""
    return hashlib.sha256(json.dumps(role_snapshot(role), sort_keys=True).encode()).hexdigest()[:16]


def current_assignments(role, now=None):
    now = now or timezone.now()
    return role.assignment_set.filter(revoked_at=None).filter(Q(ends__isnull=True) | Q(ends__gt=now))


@transaction.atomic
def save_role(actor, data, role_id=None):
    lock_portal()
    scope = college_scope()  # a role has one rank everywhere, so the actor's rank everywhere counts
    require(actor, "roles.manage", scope=scope)
    reason = clean_reason(data.get("reason"))
    context = Delegation(actor)
    role = Role.objects.select_for_update().get(pk=role_id, archived_at=None) if role_id else Role()
    before = role_snapshot(role) if role_id else None
    if role_id and data.get("version", role_version(role)) != role_version(role):
        raise ValidationError(
            "Somebody changed this role since you opened it. It now shows their version. "
            "Make your change again."
        )
    name = data["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Enter a name for this role.")
    capabilities = validate_capabilities(data["capabilities"])
    google_required = data.get("google_required", role.google_required)
    if type(google_required) is not bool:
        raise ValidationError("Choose whether this role requires Google sign-in.")
    description = data.get("description", role.description) or ""
    if not isinstance(description, str) or len(description) > 300:
        raise ValidationError("Keep the description to 300 characters.")
    rank = data.get("rank", role.rank)
    if type(rank) is not int or rank < 1:
        raise ValidationError("Rank must be a whole number of at least 1.")
    if role_id:
        context.guard(role, scope)
        for assignment in current_assignments(role).select_related("scope__batch", "user"):
            context.guard(role, assignment.scope, capabilities)
            if google_required and not role.google_required and assignment.user.is_active:
                require_google_ready(assignment.user)
    proposed = Role(pk=role.pk, name=" ".join(name.split()), rank=rank, capabilities=capabilities)
    context.guard(proposed, scope, capabilities)
    role.name, role.rank, role.capabilities = proposed.name, rank, capabilities
    role.description, role.google_required = description.strip(), google_required
    role.full_clean()
    role.save()
    audit(
        actor,
        "role.save",
        role.pk,
        reason,
        {"role": role.name, "before": before, "after": role_snapshot(role)},
    )
    return role


@transaction.atomic
def move_role(actor, role, direction, reason):
    """Swap a role with its neighbour in rank order, as dragging does in Discord.

    Roles may share a rank and then stand in order of their names, so a swap can need more than two new
    ranks. As few others as possible change, and those go down, unless there is no rank left below them.
    """
    lock_portal()
    require(actor, "roles.manage", scope=college_scope())
    reason = clean_reason(reason)
    if direction not in {"up", "down"}:
        raise ValidationError("Move a role up or down.")
    ordered = list(Role.objects.select_for_update().filter(archived_at=None).order_by("-rank", "name", "pk"))
    index = next((i for i, r in enumerate(ordered) if r.pk == role.pk), None)
    if index is None:
        raise ValidationError("Somebody deleted this role a moment ago. Load the page again.")
    other_index = index - 1 if direction == "up" else index + 1
    if not 0 <= other_index < len(ordered):
        raise ValidationError("This role is already at the end of the list.")
    role, other = ordered[index], ordered[other_index]
    before = {r.pk: r.rank for r in ordered}
    ranks = [r.rank for r in ordered]
    ordered[index], ordered[other_index] = other, role

    def apart(above, below):
        return 0 if (above.name, above.pk) < (below.name, below.pk) else 1

    down, up = ranks[:], ranks[:]
    for i in range(1, len(ordered)):
        down[i] = min(down[i], down[i - 1] - apart(ordered[i - 1], ordered[i]))
    for i in reversed(range(len(ordered) - 1)):
        up[i] = max(up[i], up[i + 1] + apart(ordered[i], ordered[i + 1]))
    for item, rank in zip(ordered, down if down[-1] >= 1 else up):
        item.rank = rank
    changed = [r for r in ordered if r.rank != before[r.pk]]
    context = Delegation(actor)
    scope = college_scope()
    for item in {role, other, *changed}:
        context.guard(Role.objects.get(pk=item.pk), scope)
        context.guard(item, scope)
    Role.objects.bulk_update(changed, ["rank"])
    audit(
        actor,
        "role.move",
        role.pk,
        reason,
        {
            "role": role.name,
            "direction": direction,
            "ranks": {item.name: item.rank for item in (role, other, *changed)},
        },
    )
    return role


@transaction.atomic
def delete_role(actor, role, reason):
    """Delete a role nobody holds. Roles with assignment history are archived to keep that history."""
    lock_portal()
    require(actor, "roles.manage", scope=college_scope())
    reason = clean_reason(reason)
    role = Role.objects.select_for_update().get(pk=role.pk, archived_at=None)
    Delegation(actor).guard(role, college_scope())
    holders = current_assignments(role).values("user").distinct().count()
    if holders:
        raise ValidationError(
            f"Remove this role from {holders} {'person' if holders == 1 else 'people'} before deleting it."
        )
    details = {"role": role.name, "before": role_snapshot(role)}
    Overwrite.objects.filter(role=role).delete()
    if role.assignment_set.exists():
        role.archived_at = timezone.now()
        role.save(update_fields=["archived_at"])
        audit(actor, "role.archive", role.pk, reason, details)
    else:
        role_pk = role.pk
        role.delete()
        audit(actor, "role.delete", role_pk, reason, details)


def role_impact(actor, role, capabilities):
    """Preview who a permission change affects, without saving."""
    require(actor, "roles.manage", scope=college_scope())
    proposed = set(validate_capabilities(capabilities))
    current = set(role.capabilities)
    holders = current_assignments(role).select_related("user", "scope")
    return {
        "added": sorted(proposed - current),
        "removed": sorted(current - proposed),
        "people": sorted({a.user.get_full_name() or a.user.username for a in holders}),
        "scopes": sorted({a.scope.name for a in holders}),
        "assignments": holders.count(),
    }


def outranks(held, own_rank):
    """Whether somebody who holds these roles is out of reach for an actor of this rank."""
    return is_administrator(held) or any(a.role.rank >= own_rank for a in held)


class Reach:
    """Whose roles and overrides an actor may change, for the lists that offer them.

    It answers as `require_management_target` does, for any number of staff in the same few queries.
    """

    def __init__(self, delegation):
        self.delegation = delegation
        self.held = held_by_person()
        self.out = {delegation.actor.pk, *PortalState.objects.values_list("owner_id", flat=True)}

    def includes(self, person, scope=None):
        """Without a scope: whether there may be one."""
        return self.delegation.resolver.owner or not (
            person in self.out or outranks(self.held.get(person, []), self.delegation.own_rank(scope))
        )


def require_management_target(actor, target, scope):
    if is_student(target):
        raise ValidationError("Management permissions cannot be assigned to a student.")
    if is_owner(actor):
        return
    if is_owner(target) or outranks(list(held_assignments(target)), Delegation(actor).own_rank(scope)):
        raise PermissionDenied("Cannot manage an account with higher or equal authority.")


@transaction.atomic
def assign_role(actor, data):
    lock_portal()
    scope = Scope.objects.get(pk=data["scope_id"])
    role = Role.objects.get(pk=data["role_id"], archived_at=None)
    require(actor, "roles.assign", scope=scope)
    reason = clean_reason(data.get("reason"))
    from django.contrib.auth.models import User

    target = User.objects.get(pk=data["user_id"])
    if target.pk == actor.pk and not is_owner(actor):
        raise PermissionDenied("Cannot change your own assignments.")
    if not target.is_active:
        raise ValidationError("This account is deactivated. Activate it before you give it a role.")
    delegation_guard(actor, role, scope)
    require_management_target(actor, target, scope)
    if role.google_required:
        require_google_ready(target)
    now = timezone.now()
    obj = Assignment(
        user=target,
        role=role,
        scope=scope,
        starts=college_time(data.get("starts"), "starts", now),
        ends=college_time(data.get("ends"), "ends"),
        assigned_by=actor,
        reason=reason,
    )
    if obj.ends and obj.ends <= now:
        raise ValidationError({"ends": "The end must be in the future."})
    if obj.ends and obj.ends <= obj.starts:
        raise ValidationError({"ends": "The end must be after the start."})
    # A minute that was typed in is over by the time it arrives here.
    if obj.starts < now - timedelta(minutes=5):
        raise ValidationError({"starts": "The start must not be in the past."})
    held = Assignment.objects.filter(user=target, role=role, scope=scope, revoked_at=None).filter(
        Q(ends=None) | Q(ends__gt=obj.starts)
    )
    if obj.ends:
        held = held.filter(starts__lt=obj.ends)
    if held.exists():
        raise ValidationError(
            f"{target.get_full_name() or target.username} already has this role there at that time. "
            "Remove it first to change its dates."
        )
    obj.full_clean()
    obj.save()
    audit(
        actor,
        "role.assign",
        obj.pk,
        reason,
        {
            "person": target.username,
            "role": role.name,
            "scope": scope.name,
            "starts": obj.starts.isoformat(),
            "ends": obj.ends.isoformat() if obj.ends else None,
        },
    )
    return obj


def _lifted(existing, denied, expires, now):
    """What a saved override denies today and its replacement no longer does, or not for as long."""
    if not existing or (existing.expires and existing.expires <= now):
        return set()
    shorter = expires is not None and (existing.expires is None or expires < existing.expires)
    return effect(existing.allows, existing.denies)[1] - (set() if shorter else denied)


def _rules(resolver, area):
    """What the overrides of an area allow and deny, for each role, member and everybody signed in."""
    rules = {}
    for overwrite in resolver.area_overwrites(area):
        allows, denies = rules.setdefault((overwrite.role_id, overwrite.member_id), (set(), set()))
        allowed, denied = effect(overwrite.allows, overwrite.denies)
        allows.update(allowed)
        denies.update(denied)
    return rules


@transaction.atomic
def set_overwrite(actor, area, data):
    """Save what an override allows and denies. One that does neither is removed."""
    lock_portal()
    # Somebody may have made the area independent, or synced it, a moment ago.
    area = Area.objects.select_related("scope__batch", "category").get(pk=area.pk)
    require(actor, "overwrites.manage", area)
    reason = clean_reason(data.get("reason"))
    allows, denies = validate_capabilities(data["allows"]), validate_capabilities(data["denies"])
    if set(allows) & set(denies) or (set(allows) | set(denies)) & GLOBAL_ONLY:
        raise ValidationError("Overwrites cannot conflict or grant platform capabilities.")
    expires = data.get("expires")
    if expires and expires <= timezone.now():
        raise ValidationError({"expires": "The end must be in the future."})
    role = Role.objects.get(pk=data["role_id"], archived_at=None) if data.get("role_id") else None
    member_id = data.get("member_id")
    if role and member_id:
        raise ValidationError("Choose a role or member, not both.")
    if member_id:
        from django.contrib.auth.models import User

        member = User.objects.get(pk=member_id)
        member_id = member.pk
        require_management_target(actor, member, area.scope)
    lookup = {
        "category": area.category if area.synced else None,
        "area": None if area.synced else area,
        "role": role,
        "member_id": member_id,
        "scope": area.scope,
    }
    existing = Overwrite.objects.filter(**lookup).first()
    resolver = Resolver(actor)
    # Taking a Deny away gives that permission back, so it needs the same authority as an Allow.
    allowed, denied = effect(allows, denies)
    given = settle(allowed | _lifted(existing, denied, expires, resolver.now))
    if not resolver.owner:
        if member_id == actor.pk:
            raise PermissionDenied("Cannot change your own authority.")
        if (
            not role
            and not member_id
            and "overwrites.baseline" not in resolver.resolve(scope=Scope())["permissions"]
        ):
            raise PermissionDenied("Changing the signed-in baseline requires the baseline permission.")
        if role:
            delegation_guard(actor, role, area.scope, given)
        if not given.issubset(resolver.resolve(area)["permissions"]):
            raise PermissionDenied("Cannot grant unavailable permissions.")
    if area.synced:
        siblings = Area.objects.filter(category=area.category, synced=True).select_related("scope__batch")
        for sibling in siblings:
            if not resolver.contains(area.scope, sibling.scope):
                continue  # this override does not reach it
            permissions = resolver.resolve(sibling)["permissions"]
            if "overwrites.manage" not in permissions:
                raise PermissionDenied(f"Missing permission: overwrites.manage in {sibling.name}.")
            if not given.issubset(permissions):
                raise PermissionDenied("Category change exceeds delegated permissions.")
    before = {"allows": existing.allows, "denies": existing.denies} if existing else None
    if allows or denies:
        existing, _ = Overwrite.objects.update_or_create(
            **lookup, defaults={"allows": allows, "denies": denies, "expires": expires}
        )
    elif not existing:
        raise ValidationError("Choose at least one permission to allow or deny.")
    saved = existing.pk
    if not (allows or denies):
        existing.delete()
    audit(
        actor,
        "overwrite.save",
        saved,
        reason,
        {
            "area": area.name,
            "applies_to": role.name
            if role
            else (f"member {member_id}" if member_id else "signed-in baseline"),
            "before": before,
            "after": {"allows": allows, "denies": denies},
        },
    )
    return saved


@transaction.atomic
def set_area_sync(actor, area, synced, reason):
    """Make an area follow its category's overwrites, or give it an independent copy."""
    lock_portal()
    area = Area.objects.select_for_update().get(pk=area.pk)
    require(actor, "overwrites.manage", area)
    require_global(actor, "overwrites.sync")
    if type(synced) is not bool:
        raise ValidationError("Choose synchronized or independent permissions.")
    reason = clean_reason(reason)
    resolver = Resolver(actor)
    before, old = set(resolver.resolve(area)["permissions"]), _rules(resolver, area)
    if area.synced and not synced:
        Overwrite.objects.filter(area=area).delete()
        for overwrite in Overwrite.objects.filter(category=area.category, area=None):
            overwrite.pk = None
            overwrite.area = area
            overwrite.category = None
            overwrite.save()
    area.synced = synced
    area.save(update_fields=["synced"])
    resolver = Resolver(actor)
    gained, new = set(resolver.resolve(area)["permissions"]) - before, _rules(resolver, area)
    if gained:
        # Switching sets can drop a restriction on the manager; never let them widen their own authority.
        raise PermissionDenied(
            "This change would give you permissions you do not have now: " + ", ".join(sorted(gained))
        )
    given, nothing = set(), (set(), set())
    for who in old.keys() | new.keys():
        (had, denied), (has, denies) = old.get(who, nothing), new.get(who, nothing)
        given |= (has - had) | (denied - denies)
    given = settle(given)
    if given - before:
        raise PermissionDenied(
            "This change would give others permissions you do not have: " + ", ".join(sorted(given - before))
        )
    audit(actor, "area.sync", area.pk, reason, {"area": area.name, "synced": synced})
    return area


@transaction.atomic
def revoke_assignment(actor, assignment, reason):
    lock_portal()
    assignment = Assignment.objects.select_related("role", "scope__batch", "user").get(pk=assignment.pk)
    require(actor, "roles.assign", scope=assignment.scope)
    reason = clean_reason(reason)
    if assignment.user_id == actor.pk and not is_owner(actor):
        raise PermissionDenied("Cannot change your own assignments.")
    delegation_guard(actor, assignment.role, assignment.scope)
    if not is_student(assignment.user):
        require_management_target(actor, assignment.user, assignment.scope)
    if not assignment.revoked_at:
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        audit(
            actor,
            "role.revoke",
            assignment.pk,
            reason,
            {
                "person": assignment.user.username,
                "role": assignment.role.name,
                "scope": assignment.scope.name,
            },
        )
    return assignment


def college_time(value, field, default=None):
    """Read a date and time; one without an offset is wall-clock time in the college timezone."""
    if value is None or value == "":
        return default
    if isinstance(value, datetime):
        return value
    try:
        result = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        result = None
    if result is None:
        raise ValidationError({field: "Enter a valid date and time."})
    if timezone.is_naive(result):
        result = timezone.make_aware(result, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    return sensible(result)


def assignment_status(assignment, now=None):
    now = now or timezone.now()
    if assignment.revoked_at:
        return "removed"
    if assignment.starts > now:
        return "scheduled"
    if assignment.ends and assignment.ends <= now:
        return "ended"
    return "active"

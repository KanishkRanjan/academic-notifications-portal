"""Who receives a post, form, poll or meeting.

An audience is a list of keys chosen from a tree that Django builds for each kind:

    college                       every current student
    year:<id>                     a study year
    batch:<id>                    a batch
    lab:<id>                      a lab group
    offering:<id>                 students enrolled in a subject offering
    offering:<id>/batch:<id>      ... narrowed to one of its batches
    offering:<id>/lab:<id>        ... narrowed to one of its lab groups

The category is never chosen: it follows the kind. Permission is checked on the existing area
(scope and category) behind every key, so the role and overwrite model is unchanged, and the item
is filed in the area of the narrowest scope that covers the whole selection.
"""

from __future__ import annotations

from dataclasses import dataclass
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone

from . import access
from .models import Area, Batch, Category, Enrolment, LabGroup, Membership, Offering, Scope, StudyYear

CATEGORY = {
    "general": "General",
    "exam": "Examinations",
    "policy": "Policies",
    "subject": "Academics",
    "timetable": "Timetable",
    "form": "General",
    "poll": "General",
    "meeting": "General",
}
CAPABILITY = {"form": "form.manage", "poll": "poll.manage", "meeting": "meeting.create"}
CONTENT_KINDS = {"general", "exam", "policy", "subject", "timetable"}
COLLEGE_FAMILY = {"college", "year", "batch", "lab"}
SUBJECT_FAMILY = {"offering"}
FAMILIES = {
    "general": COLLEGE_FAMILY,
    "exam": COLLEGE_FAMILY,
    "policy": COLLEGE_FAMILY,
    "subject": SUBJECT_FAMILY,
    "timetable": {"batch"},
    "form": COLLEGE_FAMILY | SUBJECT_FAMILY,
    "poll": COLLEGE_FAMILY | SUBJECT_FAMILY,
    "meeting": COLLEGE_FAMILY | SUBJECT_FAMILY,
}
MAX_KEYS = 100


def today():
    return timezone.localdate(timezone=ZoneInfo(settings.ACADEMIC_TIME_ZONE))


@dataclass(frozen=True)
class Target:
    key: str
    family: str  # college, year, batch, lab or offering
    label: str
    summary: str
    scope: Scope  # the scope whose area governs permission
    parent: str | None
    year_id: int | None = None
    batch_id: int | None = None
    lab_id: int | None = None
    offering_id: int | None = None


class Catalogue:
    """Every key that exists right now, loaded once with a fixed number of queries."""

    def __init__(self):
        now = today()
        self.college = Scope.objects.filter(pk=1).first()
        scopes = Scope.objects.filter(period=None).select_related("offering")
        self.year_scopes = {
            s.year_id: s for s in scopes if s.year_id and not s.batch_id and not s.offering_id
        }
        self.batch_scopes = {
            s.batch_id: s for s in scopes if s.batch_id and not s.year_id and not s.offering_id
        }
        self.offering_scopes = {s.offering_id: s for s in scopes if s.offering_id}
        self.batches = list(
            Batch.objects.filter(period__starts__lte=now, period__ends__gte=now)
            .select_related("year", "period")
            .order_by("year__number", "name")
        )
        batch_ids = {b.pk for b in self.batches}
        self.labs = list(LabGroup.objects.filter(batch_id__in=batch_ids).order_by("batch_id", "name"))
        self.years = list(StudyYear.objects.filter(batch__in=batch_ids).distinct().order_by("number"))
        self.offerings = list(
            Offering.objects.filter(period__starts__lte=now, period__ends__gte=now)
            .select_related("subject", "period")
            .prefetch_related("batches", "years", "labs")
            .order_by("subject__code", "pk")
        )
        self.targets: dict[str, Target] = {}
        self.children: dict[str | None, list[str]] = {}
        self._build()

    def _add(self, target):
        self.targets[target.key] = target
        self.children.setdefault(target.parent, []).append(target.key)

    def _build(self):
        if self.college:
            self._add(Target("college", "college", "College-wide", "All students", self.college, None))
        labs_by_batch = {}
        for lab in self.labs:
            labs_by_batch.setdefault(lab.batch_id, []).append(lab)
        for year in self.years:
            scope = self.year_scopes.get(year.pk)
            name = f"Year {year.number}"
            if scope:
                self._add(
                    Target(
                        f"year:{year.pk}", "year", name, f"{name} · All batches", scope, "college", year.pk
                    )
                )
            for batch in (b for b in self.batches if b.year_id == year.pk):
                bscope = self.batch_scopes.get(batch.pk)
                if not bscope:
                    continue
                bkey, bname = f"batch:{batch.pk}", f"{name} · Batch {batch.name}"
                parent = f"year:{year.pk}" if scope else "college"
                self._add(
                    Target(bkey, "batch", f"Batch {batch.name}", bname, bscope, parent, year.pk, batch.pk)
                )
                for lab in labs_by_batch.get(batch.pk, []):
                    self._add(
                        Target(
                            f"lab:{lab.pk}",
                            "lab",
                            lab.name,
                            f"{bname} · {lab.name}",
                            bscope,
                            bkey,
                            year.pk,
                            batch.pk,
                            lab.pk,
                        )
                    )
        batches_by_year = {}
        for batch in self.batches:
            batches_by_year.setdefault((batch.period_id, batch.year_id), []).append(batch)
        for offering in self.offerings:
            scope = self.offering_scopes.get(offering.pk)
            if not scope:
                continue
            okey = f"offering:{offering.pk}"
            name = f"{offering.subject.code} · {offering.subject.name}"
            self._add(Target(okey, "offering", name, name, scope, None, offering_id=offering.pk))
            whole = {b.pk: b for b in offering.batches.all()}
            for year in offering.years.all():
                whole.update({b.pk: b for b in batches_by_year.get((offering.period_id, year.pk), [])})
            partial = {}
            for lab in offering.labs.all():
                if lab.batch_id not in whole:
                    partial.setdefault(lab.batch_id, []).append(lab)
            current = {b.pk: b for b in self.batches}
            for batch_id in sorted(
                set(whole) | set(partial),
                key=lambda b: (current[b].year.number, current[b].name) if b in current else (0, ""),
            ):
                batch = current.get(batch_id)
                if not batch:
                    continue
                bkey = f"{okey}/batch:{batch.pk}"
                bname = f"Year {batch.year.number} · Batch {batch.name}"
                self._add(
                    Target(
                        bkey,
                        "offering",
                        bname,
                        f"{offering.subject.code} · {bname}",
                        scope,
                        okey,
                        batch.year_id,
                        batch.pk,
                        offering_id=offering.pk,
                    )
                )
                labs = labs_by_batch.get(batch.pk, []) if batch.pk in whole else partial[batch.pk]
                for lab in labs:
                    self._add(
                        Target(
                            f"{okey}/lab:{lab.pk}",
                            "offering",
                            lab.name,
                            f"{offering.subject.code} · {bname} · {lab.name}",
                            scope,
                            bkey,
                            batch.year_id,
                            batch.pk,
                            lab.pk,
                            offering.pk,
                        )
                    )

    def ancestors(self, key):
        parent = self.targets[key].parent
        while parent:
            yield parent
            parent = self.targets[parent].parent


def area_for(scope, kind):
    category = Category.objects.get(name=CATEGORY[kind])
    area, _ = Area.objects.get_or_create(scope=scope, category=category, defaults={"name": category.name})
    return area


def _allowed(resolver, kind, area):
    permissions = resolver.resolve(area)["permissions"]
    if kind in CONTENT_KINDS:
        return "content.write" in permissions or f"content.{kind}.write" in permissions
    return CAPABILITY[kind] in permissions


def _areas(targets, kind):
    category = Category.objects.get(name=CATEGORY[kind])
    scopes = {t.scope.pk: t.scope for t in targets}
    found = {a.scope_id: a for a in Area.objects.filter(category=category, scope_id__in=scopes)}
    for scope_id, scope in scopes.items():
        if scope_id not in found:
            found[scope_id] = Area.objects.create(scope=scope, category=category, name=category.name)
    return found


def _counts(catalogue):
    """Current students per key, from one membership query and one enrolment query."""
    at = timezone.now()
    enrolled = {}
    for student_id, offering_id in (
        Enrolment.objects.filter(starts__lte=at, cancelled_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .values_list("student_id", "offering_id")
    ):
        enrolled.setdefault(offering_id, set()).add(student_id)
    offering_rows = {o.pk: _offering_match(o) for o in catalogue.offerings}
    by_key = {key: 0 for key in catalogue.targets}
    for row in _memberships(at).values_list("student_id", "batch_id", "batch__year_id", "lab_group_id"):
        for key, t in catalogue.targets.items():
            if _matches(t, *row, enrolled, offering_rows):
                by_key[key] += 1
    return by_key


def _offering_match(offering):
    return (
        offering.period_id,
        {y.pk for y in offering.years.all()},
        {b.pk for b in offering.batches.all()},
        {lab.pk for lab in offering.labs.all()},
    )


def _matches(t, student_id, batch_id, year_id, lab_id, enrolled, offering_rows):
    if t.family == "college":
        return True
    if t.family == "year":
        return year_id == t.year_id
    if t.family == "batch":
        return batch_id == t.batch_id
    if t.family == "lab":
        return lab_id == t.lab_id
    if student_id not in enrolled.get(t.offering_id, ()):
        return False
    _period, years, batches, labs = offering_rows[t.offering_id]
    if not (year_id in years or batch_id in batches or lab_id in labs):
        return False
    if t.lab_id:
        return lab_id == t.lab_id
    if t.batch_id:
        return batch_id == t.batch_id
    return True


def _memberships(at):
    return (
        Membership.objects.filter(
            cancelled_at=None, starts__lte=at, status__in=["active", "repeat"], student__user__is_active=True
        )
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .filter(batch__period__starts__lte=today(), batch__period__ends__gte=today())
    )


def tree(user, kind):
    """The kind's audience tree, limited to keys this person may publish to."""
    if kind not in FAMILIES:
        raise ValidationError({"kind": "Unknown audience kind."})
    catalogue = Catalogue()
    families = FAMILIES[kind]
    usable = [t for t in catalogue.targets.values() if t.family in families]
    resolver = access.Resolver(user)
    areas = _areas(usable, kind) if usable else {}
    allowed = {t.key for t in usable if _allowed(resolver, kind, areas[t.scope.pk])}
    counts = _counts(catalogue)
    single = kind == "timetable"

    def node(key):
        t = catalogue.targets[key]
        kids = [n for k in catalogue.children.get(key, []) if (n := node(k))]
        if single and t.family == "batch":
            kids = []
        selectable = key in allowed
        if not selectable and not kids:
            return None
        return {
            "key": key if selectable else None,
            "label": t.label,
            "summary": t.summary,
            "count": counts.get(key, 0),
            "children": kids,
        }

    roots = []
    for key in catalogue.children.get(None, []):
        n = node(key)
        if not n:
            continue
        if catalogue.targets[key].family == "offering":
            continue
        roots.append(n)
    subjects = [
        n
        for k in catalogue.children.get(None, [])
        if catalogue.targets[k].family == "offering" and (n := node(k))
    ]
    if subjects:
        if kind == "subject":
            roots.extend(subjects)
        else:
            roots.append(
                {"key": None, "label": "Subjects", "summary": "Subjects", "count": 0, "children": subjects}
            )
    return roots


def parse(catalogue, kind, keys):
    if not isinstance(keys, list) or not keys:
        raise ValidationError({"audience": "Choose who receives this."})
    if len(keys) > MAX_KEYS or any(not isinstance(k, str) for k in keys):
        raise ValidationError({"audience": "Choose audiences from the list."})
    targets = []
    for key in dict.fromkeys(keys):
        target = catalogue.targets.get(key)
        if not target or target.family not in FAMILIES[kind]:
            raise ValidationError({"audience": "Choose audiences from the list."})
        targets.append(target)
    chosen = {t.key for t in targets}
    # A key whose parent (or the whole college) is also chosen adds nobody: keep the parent.
    targets = [
        t
        for t in targets
        if not (set(catalogue.ancestors(t.key)) & chosen) and not (t.key != "college" and "college" in chosen)
    ]
    if kind == "timetable" and len(targets) != 1:
        raise ValidationError({"audience": "Choose one batch for this class card."})
    return targets


def home_scope(catalogue, targets):
    """The narrowest existing scope covering every target."""
    families = {t.family for t in targets}
    if "college" in families or (families & {"offering"} and families - {"offering"}):
        return catalogue.college
    if families == {"offering"}:
        offerings = {t.offering_id for t in targets}
        return targets[0].scope if len(offerings) == 1 else catalogue.college
    batches = {t.batch_id for t in targets}
    if len(batches) == 1 and None not in batches:
        return catalogue.batch_scopes[batches.pop()]
    years = {t.year_id for t in targets}
    if len(years) == 1 and catalogue.year_scopes.get(next(iter(years))):
        return catalogue.year_scopes[years.pop()]
    return catalogue.college


@dataclass
class Plan:
    keys: list[str]
    label: str
    area: Area


def plan(user, kind, keys):
    """Validate an audience for this person and return its keys, label and home area."""
    catalogue = Catalogue()
    targets = parse(catalogue, kind, keys)
    resolver = access.Resolver(user)
    areas = _areas(targets, kind)
    for t in targets:
        if not _allowed(resolver, kind, areas[t.scope.pk]):
            raise PermissionDenied(f"You cannot publish to {t.summary}.")
    home = area_for(home_scope(catalogue, targets), kind)
    if not _allowed(resolver, kind, home):
        raise PermissionDenied(
            "You can combine only audiences within one area you publish to. Choose fewer audiences."
        )
    label = ", ".join(t.summary for t in targets)[:500]
    return Plan([t.key for t in targets], label, home)


def recipients(keys, at=None):
    """Map each current student's user id to their batch, for the union of the keys."""
    at = at or timezone.now()
    catalogue = Catalogue()
    targets = [catalogue.targets[k] for k in keys if k in catalogue.targets]
    if not targets:
        return {}
    enrolled = {}
    offering_ids = {t.offering_id for t in targets if t.offering_id}
    if offering_ids:
        for student_id, offering_id in (
            Enrolment.objects.filter(offering_id__in=offering_ids, starts__lte=at, cancelled_at=None)
            .filter(Q(ends__isnull=True) | Q(ends__gt=at))
            .values_list("student_id", "offering_id")
        ):
            enrolled.setdefault(offering_id, set()).add(student_id)
    offering_rows = {o.pk: _offering_match(o) for o in catalogue.offerings if o.pk in offering_ids}
    result = {}
    for user_id, student_id, batch_id, year_id, lab_id in _memberships(at).values_list(
        "student__user_id", "student_id", "batch_id", "batch__year_id", "lab_group_id"
    ):
        if any(_matches(t, student_id, batch_id, year_id, lab_id, enrolled, offering_rows) for t in targets):
            result[user_id] = batch_id
    return result


def count(user, kind, keys):
    """How many students a selection reaches, for someone allowed to publish to it."""
    return len(recipients(plan(user, kind, keys).keys))


def key_for_scope(scope):
    """The audience key for an area's own scope, for callers that publish to one fixed area."""
    if scope.offering_id:
        return f"offering:{scope.offering_id}"
    if scope.batch_id:
        return f"batch:{scope.batch_id}"
    if scope.year_id:
        return f"year:{scope.year_id}"
    if access.global_scope(scope):
        return "college"
    raise ValidationError("This area has no audience.")


def label_for_scope(scope):
    if scope.offering_id:
        return f"{scope.offering.subject.code} · {scope.offering.subject.name}"
    if scope.batch_id:
        return f"Year {scope.batch.year.number} · Batch {scope.batch.name}"
    if scope.year_id:
        return f"Year {scope.year.number} · All batches"
    return "All students"

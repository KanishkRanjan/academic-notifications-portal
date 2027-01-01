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

from collections import Counter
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
            Batch.objects.open()
            .filter(period__starts__lte=now, period__ends__gte=now)
            .select_related("year", "period")
            .order_by("year__number", "name")
        )
        batch_ids = {b.pk for b in self.batches}
        self.labs = list(LabGroup.objects.open().filter(batch_id__in=batch_ids).order_by("batch_id", "name"))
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
                if lab.batch_id not in whole and not lab.archived_at:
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


def _allowed(resolver, kind, area, action="write"):
    permissions = resolver.resolve(area)["permissions"]
    if kind in CONTENT_KINDS:
        return f"content.{kind}.{action}" in permissions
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
    # Classmates match the same years, batches and labs. Only subjects differ from student to student.
    places, by_offering = Counter(), {}
    for key, t in catalogue.targets.items():
        if t.offering_id:
            by_offering.setdefault(t.offering_id, []).append((key, t))
    subjects = {}
    for offering_id, students in enrolled.items():
        for student_id in students:
            subjects.setdefault(student_id, []).append(offering_id)
    for student_id, *place in _memberships(at).values_list(
        "student_id", "batch_id", "batch__year_id", "lab_group_id"
    ):
        places[tuple(place)] += 1
        for offering_id in subjects.get(student_id, ()):
            for key, t in by_offering.get(offering_id, ()):
                by_key[key] += _matches(t, student_id, *place, enrolled, offering_rows)
    for place, students in places.items():
        for key, t in catalogue.targets.items():
            if not t.offering_id and _matches(t, None, *place, enrolled, offering_rows):
                by_key[key] += students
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

    def node(key):
        t = catalogue.targets[key]
        kids = [n for k in catalogue.children.get(key, []) if (n := node(k))]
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


def subjects(audience_keys):
    """The subjects each audience is about, by the same ids. An audience without a subject has none."""
    offerings = {
        key: {int(k.split("/")[0].split(":")[1]) for k in keys if k.startswith("offering:")}
        for key, keys in audience_keys.items()
    }
    wanted = set().union(*offerings.values())
    found = (
        {o.pk: o.subject for o in Offering.objects.filter(pk__in=wanted).select_related("subject")}
        if wanted
        else {}
    )
    return {
        key: [
            {"code": code, "name": name}
            for name, code in sorted({(found[i].name, found[i].code) for i in ids if i in found})
        ]
        for key, ids in offerings.items()
    }


def reading_tree():
    """Every current audience, for readers who filter published posts. Shows no counts or permissions."""
    catalogue = Catalogue()

    def node(key):
        t = catalogue.targets[key]
        return {
            "key": key,
            "label": t.label,
            "summary": t.summary,
            "children": [node(k) for k in catalogue.children.get(key, [])],
        }

    roots = [node(k) for k in catalogue.children.get(None, [])]
    subjects = [n for n in roots if n["key"].startswith("offering:")]
    roots = [n for n in roots if n not in subjects]
    if subjects:
        roots.append({"key": None, "label": "Subjects", "summary": "Subjects", "children": subjects})
    return roots


SCOPE_FIELDS = (
    "period",
    "year",
    "batch__year",
    "batch__period",
    "offering__subject",
    "offering__period",
)


def period_note(period):
    return "" if period.starts <= today() <= period.ends else f" · {period.name}"


def scope_label(scope):
    """The standard name of a permission scope, matching the audience names."""
    if scope.offering_id:
        return label_for_scope(scope) + period_note(scope.offering.period)
    if scope.batch_id:
        return label_for_scope(scope) + period_note(scope.batch.period)
    if scope.year_id:
        return f"Year {scope.year.number}"
    if scope.period_id:
        return scope.period.name
    return "College-wide"


def scope_tree(sections):
    """Permission scopes as one tree. `sections` maps each scope that can be picked to its sections."""
    scopes = list(Scope.objects.select_related(*SCOPE_FIELDS))
    labs = {}
    for lab in LabGroup.objects.open().order_by("name"):
        labs.setdefault(lab.batch_id, []).append(lab.name)

    def branch(label, children, scope=None):
        usable = scope is not None and scope.pk in sections
        if not usable and not children:
            return []
        return [
            {
                "id": scope.pk if usable else None,
                "label": label,
                "summary": scope_label(scope) if scope else label,
                "sections": sections[scope.pk] if usable else [],
                "children": children,
            }
        ]

    def lab_rows(scope):
        # Roles stop at the batch, so its lab groups are listed but cannot be picked.
        if scope.pk not in sections:
            return []
        return [
            {"id": None, "label": name, "summary": name, "sections": [], "children": []}
            for name in labs.get(scope.batch_id, [])
        ]

    by_year, years, offerings, periods, college = {}, {}, [], [], None
    for scope in scopes:
        if scope.offering_id:
            offerings.append(scope)
        elif scope.batch_id and scope.batch.archived_at:
            continue
        elif scope.batch_id:
            by_year.setdefault(scope.batch.year.number, []).append(scope)
        elif scope.year_id:
            years[scope.year.number] = scope
        elif scope.period_id:
            periods.append(scope)
        elif access.global_scope(scope):
            college = scope
    children = []
    for number in sorted(set(years) | set(by_year)):
        batches = []
        for scope in sorted(by_year.get(number, []), key=lambda s: (s.batch.period.starts, s.batch.name)):
            name = f"Batch {scope.batch.name}{period_note(scope.batch.period)}"
            batches += branch(name, lab_rows(scope), scope)
        children += branch(f"Year {number}", batches, years.get(number))
    offerings.sort(key=lambda s: (s.offering.subject.code, s.offering.period.starts, s.pk))
    children += branch("Subjects", [n for s in offerings for n in branch(scope_label(s), [], s)])
    periods.sort(key=lambda s: s.period.starts)
    children += branch("Academic periods", [n for s in periods for n in branch(scope_label(s), [], s)])
    return branch("College-wide", children, college)


def section_area(scope_id, section):
    """The existing area for one scope and section (category)."""
    if not str(scope_id).isdecimal():
        raise ValidationError("Choose a scope and a section.")
    area = (
        Area.objects.filter(scope_id=int(scope_id), category__name=section)
        .select_related("category", *(f"scope__{field}" for field in SCOPE_FIELDS))
        .order_by("pk")
        .first()
    )
    if area is None:
        raise ValidationError("Choose a section from the list for this scope.")
    return area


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


def plan(user, kind, keys, action="write"):
    """Validate an audience for this person and return its keys, label and home area."""
    return plans(user, kind, [keys], action)[0]


def plans(user, kind, audiences, action="write"):
    """The same for several audiences at once, such as the calls of a divided meeting."""
    catalogue, resolver = Catalogue(), access.Resolver(user)
    return [_plan(catalogue, resolver, kind, keys, action) for keys in audiences]


def _plan(catalogue, resolver, kind, keys, action):
    targets = parse(catalogue, kind, keys)
    areas = _areas(targets, kind)
    for t in targets:
        if not _allowed(resolver, kind, areas[t.scope.pk], action):
            raise PermissionDenied(f"You cannot publish to {t.summary}.")
    home = area_for(home_scope(catalogue, targets), kind)
    if not _allowed(resolver, kind, home, action):
        raise PermissionDenied(
            "You can combine only audiences within one area you publish to. Choose fewer audiences."
        )
    label = ", ".join(t.summary for t in targets)[:500]
    return Plan([t.key for t in targets], label, home)


def check_current(keys, changeable=False):
    """Refuse an audience that is over, such as the batches of last year, because it reaches nobody.

    Where staff can still choose another one, each part of it has to be current.
    """
    known = Catalogue().targets
    current = [key in known for key in keys]
    if changeable and not all(current):
        raise ValidationError(
            "Some of the batches or subjects this is for are not in the current academic year any more. "
            "Choose again who it is for."
        )
    if not any(current):
        raise ValidationError(
            "The batches or subjects this is for are not in the current academic year any more, so nobody "
            "would get it. Start a new one for the right students."
        )


def recipients(keys, at=None):
    """Map each current student's user id to their batch, for the union of the keys."""
    catalogue = Catalogue()
    targets = [catalogue.targets[k] for k in keys if k in catalogue.targets]
    return {user_id: batch_id for user_id, batch_id, _, _ in _students(catalogue, targets, at)}


def _students(catalogue, targets, at=None):
    """Each current student of these targets once: user, batch, lab group, and the first target they are in."""
    if not targets:
        return []
    at = at or timezone.now()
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
        for t in targets:
            if _matches(t, student_id, batch_id, year_id, lab_id, enrolled, offering_rows):
                result[user_id] = (user_id, batch_id, lab_id, t)
                break
    return list(result.values())


@dataclass
class Part:
    """One share of a divided audience."""

    keys: list[str]
    label: str
    users: dict[int, int]  # user id to batch


PART_SIZES = ("fit", "batch", "lab", "all")


def split(keys, by, limit):
    """Divide an audience so that every student is in exactly one part.

    "fit" puts as many whole batches together as the limit allows, "batch" and "lab" make a part for each
    batch or lab group, and "all" does not divide. A batch above the limit is divided into its lab groups.
    """
    catalogue = Catalogue()
    chosen = [catalogue.targets[k] for k in keys if k in catalogue.targets]
    everyone = {user: batch for user, batch, _, _ in _students(catalogue, chosen)}
    if by == "all" or not everyone:
        return [Part(list(keys), _labels(chosen), everyone)]
    order = {key: place for place, key in enumerate(catalogue.targets)}

    def by_batch(target):
        if target.batch_id:
            return [target]
        children = [catalogue.targets[k] for k in catalogue.children.get(target.key, [])]
        return [t for child in children for t in by_batch(child)]

    pieces = sorted({t.key: t for c in chosen for t in by_batch(c)}.values(), key=lambda t: order[t.key])
    batches = {}
    for user, batch, lab, target in _students(catalogue, pieces):
        batches.setdefault(batch, []).append((user, lab, target))
    # In the order of the tree, which is by year and then by name.
    place = {batch.pk: number for number, batch in enumerate(catalogue.batches)}
    whole = []
    for batch in sorted(batches, key=lambda pk: place.get(pk, len(place))):
        rows = batches[batch]
        targets = {t.key: t for _, _, t in rows}
        part = _part(order, targets.values(), {user: batch for user, _, _ in rows})
        whole.append((part, _labs(catalogue, order, batch, rows) if by == "lab" or len(rows) > limit else []))
    parts = [piece for part, labs in whole for piece in (labs or [part])]
    if not parts:
        return [Part(list(keys), _labels(chosen), everyone)]
    # A batch without a place in the tree cannot be chosen alone, but its students belong to the college.
    placed = set().union(*(part.users for part in parts))
    min(parts, key=lambda part: len(part.users)).users.update(
        {user: batch for user, batch in everyone.items() if user not in placed}
    )
    if by != "fit":
        return parts
    packed = []
    for part in parts:
        if packed and len(packed[-1].users) + len(part.users) <= limit:
            last = packed[-1]
            packed[-1] = Part(
                last.keys + part.keys, f"{last.label}, {part.label}"[:500], {**last.users, **part.users}
            )
        else:
            packed.append(part)
    return packed


def _labels(targets):
    return ", ".join(t.summary for t in targets)[:500]


def _part(order, targets, users):
    targets = sorted(targets, key=lambda t: order[t.key])
    return Part([t.key for t in targets], _labels(targets), users)


def _labs(catalogue, order, batch, rows):
    """One batch by lab group. Students without a lab group go into the smallest one."""
    found, without = {}, {}
    for user, lab, target in rows:
        inside = [target, *(catalogue.targets[k] for k in catalogue.children.get(target.key, []))]
        own = next((t for t in inside if t.lab_id and t.lab_id == lab), None)
        if own is None:
            without[user] = batch
            continue
        targets, users = found.setdefault(lab, ({}, {}))
        targets[own.key], users[user] = own, batch
    parts = [_part(order, targets.values(), users) for targets, users in found.values()]
    if not parts:
        return []
    # In this order first, so that two of the same size always give the same answer.
    parts.sort(key=lambda part: order[part.keys[0]])
    min(parts, key=lambda part: len(part.users)).users.update(without)
    return parts


def batches_of(users, at=None):
    """The batch each of these students is in now."""
    return dict(
        _memberships(at or timezone.now())
        .filter(student__user__in=users)
        .values_list("student__user_id", "batch_id")
    )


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


# Renaming -----------------------------------------------------------------------------------------


class Names:
    """Audience names for any keys, including those of past years and removed batches."""

    def __init__(self):
        self.years = {y.pk: y.number for y in StudyYear.objects.all()}
        self.batches = {
            b.pk: f"Year {b.year.number} · Batch {b.name}" for b in Batch.objects.select_related("year")
        }
        self.labs = {lab.pk: f"{self.batches[lab.batch_id]} · {lab.name}" for lab in LabGroup.objects.all()}
        self.offerings = {o.pk: o.subject for o in Offering.objects.select_related("subject")}

    def name(self, key):
        head, _, tail = key.partition("/")
        kind, _, pk = head.partition(":")
        if kind == "college":
            return "All students"
        if kind == "year":
            return f"Year {self.years[int(pk)]} · All batches"
        if kind in {"batch", "lab"}:
            return (self.batches if kind == "batch" else self.labs)[int(pk)]
        subject = self.offerings[int(pk)]
        return f"{subject.code} · {self.name(tail)}" if tail else f"{subject.code} · {subject.name}"

    def label(self, keys):
        try:
            return ", ".join(self.name(key) for key in keys)[:500]
        except (KeyError, ValueError):
            return None


def relabel(batch, rename):
    """Run `rename`, then show the new names on everything addressed to this batch or its labs.

    A label staff or an import wrote themselves does not match its keys, so it is left alone.
    """
    from .models import ContentItem, Form, Meeting, Poll

    old, found = Names(), []
    for model in (ContentItem, Form, Poll, Meeting):
        for row in model.objects.filter(audience_label__contains=old.batches[batch.pk]).only(
            "pk", "audience_keys", "audience_label"
        ):
            if row.audience_label == old.label(row.audience_keys):
                found.append((model, row))
    rename()
    new = Names()
    for model in (ContentItem, Form, Poll, Meeting):
        rows = [row for kind, row in found if kind is model]
        for row in rows:
            row.audience_label = new.label(row.audience_keys)
        model.objects.bulk_update(rows, ["audience_label"], batch_size=500)
    return len(found)

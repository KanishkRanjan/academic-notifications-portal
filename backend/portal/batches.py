"""Managing a batch itself: adding it, its name, size and lab groups, and removing it.

Students are moved by `roster`; here only their lab group changes, through the same operations, so a
split can be undone like any other move.
"""

import hashlib
import json
import re
import uuid
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.utils import timezone

from . import academic, academic_api, access, audiences, documents, google_calendar, roster, year_change
from .models import (
    AcademicPeriod,
    Area,
    Assignment,
    Batch,
    CalendarShare,
    ClassSession,
    ContentItem,
    Form,
    LabGroup,
    Meeting,
    Membership,
    Offering,
    Overwrite,
    Poll,
    Scope,
    StudyYear,
)
from .roster import AWAY, STUDYING, placement_label

ADDRESSED = (ContentItem, Form, Poll, Meeting)


def _open(actor, batch):
    """Lock the portal and return the batch, if this person may still change it."""
    academic.require(actor)
    access.lock_portal()
    [batch] = academic.still_open([batch])
    if batch.period.ends < timezone.localdate(timezone=ZoneInfo(settings.ACADEMIC_TIME_ZONE)):
        raise ValidationError("Batches of a past academic year cannot be changed.")
    return batch


def _lab_names(names):
    names = [name.strip() for name in names]
    if len({name.casefold() for name in names}) != len(names):
        raise ValidationError("Use a different name for each lab group.")
    return names


@transaction.atomic
def add(actor, data):
    academic.require(actor)
    access.lock_portal()
    period = AcademicPeriod.objects.get(pk=data["period"].pk)  # as it is under the lock
    if period.ends < timezone.localdate(timezone=ZoneInfo(settings.ACADEMIC_TIME_ZONE)):
        raise ValidationError("Batches of a past academic year cannot be changed.")
    year = StudyYear.objects.filter(number=data["year"]).first()
    if year is None:
        raise ValidationError(f"Add Year {data['year']} in Years, batches & subjects first.")
    batch = academic.create_batch(
        actor,
        {"name": data["name"], "year": year, "period": period, "capacity": data["capacity"]},
    )
    for name in _lab_names(data["labs"]):
        LabGroup.objects.create(batch=batch, name=name)
    return batch


# Names and size -----------------------------------------------------------------------------------


def _refresh_names(batch):
    """Scope and subject area names are stored too; bring them in line with the batch's names now."""
    Scope.objects.filter(batch=batch).update(name=academic.batch_scope_name(batch))
    academic.refresh_offering_names(Offering.objects.filter(Q(batches=batch) | Q(labs__batch=batch)))


def _draft_entries(batch, name):
    """An open year change's copies of this batch that still carry `name`, with the draft."""
    draft = year_change.current_draft()
    if draft is None:
        return None, []
    current = batch.period_id == draft.source_id
    return draft, [
        entry
        for entry in draft.batches
        if year_change.same(entry["name"], name)
        and (
            entry["from"] == batch.pk
            or (
                entry["from"] is None
                and entry["year"] == batch.year.number
                and (current or draft.target_id == batch.period_id)
            )
        )
    ]


@transaction.atomic
def update(actor, data):
    batch = _open(actor, data["batch"])
    before, name = {"name": batch.name, "size": batch.capacity}, data["name"].strip()
    clash = Batch.objects.open().filter(year=batch.year, period=batch.period, name__iexact=name)
    if clash.exclude(pk=batch.pk).exists():
        raise ValidationError(f"Year {batch.year.number} already has a batch called {name}.")
    if name != batch.name:
        draft, entries = _draft_entries(batch, batch.name)

        def rename():
            batch.name = name
            batch.save(update_fields=["name"])

        named = documents.named_after(batch)
        audiences.relabel(batch, rename)
        documents.rename(named)
        _refresh_names(batch)
        google_calendar.queue_names(batch)
        for entry in entries:
            if not year_change.matching_entry(draft.batches, entry["year"], name):
                entry["name"] = name
        if entries:
            draft.save(update_fields=["batches", "updated"])
    batch.capacity = data["capacity"]
    batch.save(update_fields=["capacity"])
    after = {"name": batch.name, "size": batch.capacity}
    if after != before:
        access.audit(actor, "academic.batch.update", batch.pk, "", {"before": before, "after": after})
    return batch


# Lab groups ---------------------------------------------------------------------------------------


def roll_order(registration):
    """Sorts roll numbers as people count them: 9 before 10."""
    parts = re.split(r"(\d+)", registration.casefold())
    return [int(part) if index % 2 else part for index, part in enumerate(parts)], registration


def _placements(batch):
    """The students in this batch, or planned into it when its academic year has not started.

    Deactivated ones too: they may come back, and then need a lab group that still exists.
    """
    now = timezone.now()
    found = Membership.objects.filter(batch=batch, cancelled_at=None, status__in=STUDYING | AWAY).filter(
        Q(ends=None) | Q(ends__gt=now)
    )
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    found = found.filter(starts__gt=now) if batch.period.starts > day else found.filter(starts__lte=now)
    return sorted(
        found.select_related("student__user", "lab_group"), key=lambda m: roll_order(m.student.registration)
    )


class LabPlan:
    """Which lab each student ends up in, for a set of lab groups and a way to split them."""

    def __init__(self, batch, data):
        self.batch = batch
        self.existing = {lab.pk: lab for lab in batch.lab_groups.open()}
        self.labs = [{"id": lab["id"], "name": lab["name"].strip()} for lab in data["labs"]]
        self.names = _lab_names([lab["name"] for lab in self.labs])
        self.removed = {lab["id"]: lab["to"] for lab in data["removed"]}
        kept = {lab["id"] for lab in self.labs if lab["id"]}
        if kept | set(self.removed) != set(self.existing) or kept & set(self.removed):
            raise ValidationError("The lab groups changed. Open this batch again.")
        for target in self.removed.values():
            if target is not None and not year_change.matching(self.names, target):
                raise ValidationError("Choose a lab group that stays for the students who lose theirs.")
        self.placements = _placements(batch)
        named = {lab["id"]: lab["name"] for lab in self.labs if lab["id"]}
        self.lab = {}
        for m in self.placements:
            if m.lab_group_id in named:
                self.lab[m.pk] = named[m.lab_group_id]
            else:
                target = self.removed.get(m.lab_group_id)
                self.lab[m.pk] = year_change.matching(self.names, target) if target else None
        # Some come later: they are not split, but must not arrive in a lab that is gone.
        here = {m.pk for m in self.placements}
        self.coming = list(
            Membership.objects.filter(
                batch=batch, lab_group__in=self.removed, cancelled_at=None, starts__gt=timezone.now()
            )
            .exclude(pk__in=here)
            .order_by("starts", "pk")
        )
        for m in self.coming:
            target = self.removed[m.lab_group_id]
            self.lab[m.pk] = year_change.matching(self.names, target) if target else None
        self.assigned = {}
        if data["split"] != "none" and self.names:
            self._split(everyone=data["split"] == "everyone")

    def _split(self, everyone):
        studying = [m for m in self.placements if m.status in STUDYING and m.student.user.is_active]
        waiting = [m for m in studying if everyone or self.lab[m.pk] is None]
        sizes = dict.fromkeys(self.names, 0)
        if not everyone:
            for m in studying:
                if self.lab[m.pk]:
                    sizes[self.lab[m.pk]] += 1
        # Give each place to the smallest lab, then fill the labs with consecutive roll numbers.
        places = dict.fromkeys(self.names, 0)
        for _ in waiting:
            smallest = min(self.names, key=lambda name: sizes[name] + places[name])
            places[smallest] += 1
        queue = iter(waiting)
        for name in self.names:
            for _ in range(places[name]):
                m = next(queue)
                self.lab[m.pk] = name
                self.assigned.setdefault(name, []).append(m.student.registration)

    @property
    def moving(self):
        """Placements whose lab group itself changes. A renamed lab moves nobody."""
        named = {lab["id"]: lab["name"] for lab in self.labs if lab["id"]}
        return [
            m
            for m in self.placements
            if m.lab_group_id in self.removed or named.get(m.lab_group_id) != self.lab[m.pk]
        ]

    def reviewed(self):
        rows = [[m.pk, m.lab_group_id, m.status, self.lab[m.pk]] for m in [*self.placements, *self.coming]]
        return hashlib.sha256(json.dumps(sorted(rows, key=lambda r: r[0])).encode()).hexdigest()[:16]

    def preview(self):
        totals = dict.fromkeys(self.names, 0)
        without = 0
        for m in self.placements:
            if m.status not in STUDYING or not m.student.user.is_active:
                continue
            if self.lab[m.pk]:
                totals[self.lab[m.pk]] += 1
            else:
                without += 1
        taught = Offering.objects.filter(labs__in=self.removed).values_list("subject__code", flat=True)
        return {
            "labs": [
                {
                    "name": name,
                    "students": totals[name],
                    "added": len(self.assigned.get(name, [])),
                    "first": self.assigned[name][0] if name in self.assigned else None,
                    "last": self.assigned[name][-1] if name in self.assigned else None,
                }
                for name in self.names
            ],
            "without": without,
            "moving": len({m.student_id for m in [*self.moving, *self.coming]}),
            # Everyone in a lab that goes, also those who are away, deactivated or join later.
            "leaving": [
                {
                    "id": pk,
                    "students": len(
                        {m.student_id for m in [*self.placements, *self.coming] if m.lab_group_id == pk}
                    ),
                }
                for pk in self.removed
            ],
            "subjects": sorted(set(taught)),
            "classes": documents.classes_only_for(self.batch, self.removed),
            "reviewed": self.reviewed(),
        }


def check_labs(actor, data):
    academic.require(actor)
    preview = LabPlan(data["batch"], data).preview()
    if not access.has_global(actor, "roster.manage"):
        for lab in preview["labs"]:  # roll numbers are for staff who may see the students
            lab["first"] = lab["last"] = None
    return preview


@transaction.atomic
def save_labs(actor, data):
    """Rename, add and remove lab groups, and give students their new ones, all or nothing."""
    batch = _open(actor, data["batch"])
    plan = LabPlan(batch, data)
    moving, coming = plan.moving, plan.coming
    if (moving or coming) and data["reviewed"] != plan.reviewed():
        raise ValidationError("This batch's students changed since you checked. Look at the split again.")
    if (moving or coming) and not access.has_global(actor, "roster.manage"):
        raise PermissionDenied(
            "This gives students another lab group. Somebody whose role includes Manage roster has to do it."
        )
    before = sorted(lab.name for lab in plan.existing.values())
    # Another lab may take the name of one being removed, so those go first.
    for pk in plan.removed:
        lab = plan.existing[pk]
        lab.archived_at = timezone.now()
        lab.save(update_fields=["archived_at"])
    renames = {
        plan.existing[lab["id"]]: lab["name"]
        for lab in plan.labs
        if lab["id"] and plan.existing[lab["id"]].name != lab["name"]
    }
    renamed = {lab.name: name for lab, name in renames.items()}
    if renames:
        draft, entries = _draft_entries(batch, batch.name)
        swaps = {old.casefold(): name for old, name in renamed.items()}
        for entry in entries:
            names = [swaps.get(name.casefold(), name) for name in entry["labs"]]
            if len({name.casefold() for name in names}) == len(names):
                entry["labs"] = names
                for choice in draft.exceptions.values():
                    if choice["batch"] == entry["key"] and choice["lab"]:
                        choice["lab"] = swaps.get(choice["lab"].casefold(), choice["lab"])
        if entries:
            draft.save(update_fields=["batches", "exceptions", "updated"])

        def rename():
            # Names may swap places, so clear them out of each other's way first.
            for lab in renames:
                lab.name = f"~{lab.pk}"
                lab.save(update_fields=["name"])
            for lab, name in renames.items():
                lab.name = name
                lab.save(update_fields=["name"])

        audiences.relabel(batch, rename)
    labs = {lab["name"]: plan.existing[lab["id"]] for lab in plan.labs if lab["id"]}
    for lab in plan.labs:
        if not lab["id"]:
            labs[lab["name"]] = LabGroup.objects.create(batch=batch, name=lab["name"])
    moved = _move_labs(actor, batch, plan, moving, labs, data["split"]) if moving else 0
    moved += _correct(plan, coming, labs)
    for pk in plan.removed:
        _delete_unused_lab(plan.existing[pk])
    if renames or plan.removed:
        _refresh_names(batch)
    # Two labs may have swapped names, and a new one may have the name of one that went.
    changed = bool(renames or plan.removed or any(not lab["id"] for lab in plan.labs))
    if changed:
        google_calendar.queue_labs(batch)
    if changed or moved:
        details = {"before": before, "after": sorted(plan.names), "renamed": renamed, "moved": moved}
        access.audit(actor, "academic.batch.labs", batch.pk, "", details)
    return moved


def _correct(plan, placements, labs):
    """Give placements that have not started yet their lab group, in place."""
    starting = {}
    for m in placements:
        m.lab_group = labs.get(plan.lab[m.pk])
        starting.setdefault(m.starts, []).append(m.student_id)
    Membership.objects.bulk_update(placements, ["lab_group"])
    for starts, ids in starting.items():
        roster.rebuild_enrolments(ids, starts)
    return len(placements)


def _move_labs(actor, batch, plan, moving, labs, split):
    now = timezone.now()
    ids = [m.student_id for m in moving]
    if moving[0].starts > now:
        # Next year's plan has not happened yet, so it is corrected in place. Undoing the year change
        # still covers these students.
        return _correct(plan, moving, labs)
    later = set(
        Membership.objects.filter(student__in=ids, starts__gt=now, cancelled_at=None).values_list(
            "student_id", flat=True
        )
    )
    moves = []
    for m in moving:
        lab = labs.get(plan.lab[m.pk])
        moves.append(
            {
                "student_id": m.student_id,
                "batch_id": batch.pk,
                "lab_group_id": lab.pk if lab else None,
                "status": m.status,
                "keep_later": m.student_id in later,
                "before": placement_label(batch, m.lab_group),
                "after": placement_label(batch, lab),
            }
        )
    how = {"everyone": "split by roll number", "unassigned": "students without a lab were split"}
    operation = roster.prepare(
        actor, uuid.uuid4(), moves, now, reason=f"Lab groups changed: {how.get(split, 'a lab was removed')}"
    )
    roster.confirm(actor, operation)
    return len(moving)


def _addressed(keys):
    """Whether anything was ever sent to one of these audience keys, also as part of a subject."""
    match = Q()
    for key in keys:
        match |= Q(audience_keys__icontains=f'{key}"')
    return bool(keys) and any(model.objects.filter(match).exists() for model in ADDRESSED)


def _delete_unused_lab(lab):
    """Drop an archived lab that nothing refers to; otherwise it stays, for history."""
    if (
        lab.membership_set.exists()
        or Offering.objects.filter(labs=lab).exists()
        or ClassSession.objects.filter(lab_groups=lab).exists()
        # Its class calendar at Google still has to be emptied and closed.
        or CalendarShare.objects.filter(lab_group=lab).exists()
        or _addressed([f"lab:{lab.pk}"])
    ):
        return False
    lab.delete()
    return True


# Removing -----------------------------------------------------------------------------------------


def _staying(batch):
    now = timezone.now()
    return Membership.objects.filter(batch=batch, cancelled_at=None, status__in=STUDYING | AWAY).filter(
        Q(ends=None) | Q(ends__gt=now)
    )


def _overlooked(batch):
    """Those who hold up the removal though the batch's own count leaves them out, by name."""
    now = timezone.now()
    day = timezone.localdate(now, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    hidden = Q(student__user__is_active=False)
    if batch.period.starts <= day:
        hidden |= Q(starts__gt=now)
    found = _staying(batch).filter(hidden)
    return [
        {
            "name": roster.person(m.student),
            "registration": m.student.registration,
            "active": m.student.user.is_active,
            "starts": m.starts.isoformat() if m.starts > now else None,
        }
        for m in found.select_related("student__user").order_by("student__registration")[:20]
    ]


def _keys(batch):
    return [f"batch:{batch.pk}", *(f"lab:{pk}" for pk in batch.lab_groups.values_list("pk", flat=True))]


def check_removal(actor, batch):
    """What removing a batch affects, and whether it can be removed now."""
    academic.require(actor)
    match = Q()
    for key in _keys(batch):
        match |= Q(audience_keys__icontains=f'{key}"')
    offerings = Offering.objects.filter(Q(batches=batch) | Q(labs__batch=batch)).distinct()
    return {
        "students": _staying(batch).values("student").distinct().count(),
        # Names are for staff who may see the students.
        "overlooked": _overlooked(batch) if access.has_global(actor, "roster.manage") else [],
        # The notice of a meeting is not a post of its own.
        "posts": sum(model.objects.filter(match).count() for model in ADDRESSED)
        - ContentItem.objects.filter(match, kind="meeting").count(),
        "subjects": sorted(set(offerings.values_list("subject__code", flat=True))),
        "roles": Assignment.objects.filter(scope__batch=batch, revoked_at=None)
        .filter(Q(ends=None) | Q(ends__gt=timezone.now()))
        .count(),
    }


@transaction.atomic
def remove(actor, batch, reason):
    """Delete a batch nothing refers to. One with any history is archived, so that history stays whole."""
    batch = _open(actor, batch)
    reason = access.clean_reason(reason)
    if staying := _staying(batch).values("student").distinct().count():
        students = "1 student is" if staying == 1 else f"{staying} students are"
        raise ValidationError(f"{students} still in this batch or planned into it. Move them first.")
    details = {"batch": placement_label(batch), "period": batch.period.name}
    used = (
        Offering.objects.filter(Q(batches=batch) | Q(labs__batch=batch)).exists()
        or ClassSession.objects.filter(Q(batches=batch) | Q(lab_groups__batch=batch)).exists()
        or Overwrite.objects.filter(Q(scope__batch=batch) | Q(area__scope__batch=batch)).exists()
        or _addressed(_keys(batch))
    )
    pk, deleted = batch.pk, False
    if not used:
        try:
            with transaction.atomic():
                batch.lab_groups.all().delete()
                Area.objects.filter(scope__batch=batch).delete()
                Scope.objects.filter(batch=batch).delete()
                batch.delete()
            deleted = True
        except ProtectedError:
            batch = Batch.objects.get(pk=pk)  # Someone was in it, or a role was given for it.
    if not deleted:
        now = timezone.now()
        batch.archived_at = now
        batch.save(update_fields=["archived_at"])
        batch.lab_groups.open().update(archived_at=now)
        _refresh_names(batch)
    access.audit(actor, f"academic.batch.{'delete' if deleted else 'archive'}", pk, reason, details)
    return deleted


def handle(user, action, data):
    academic.require(user)
    schema = {
        "add": academic_api.BatchAddInput,
        "update": academic_api.BatchEditInput,
        "labs-check": academic_api.LabsInput,
        "labs": academic_api.LabsInput,
        "removal": academic_api.BatchRemoveInput,
        "remove": academic_api.BatchRemoveInput,
    }.get(action)
    if schema is None:
        raise ValidationError("Unknown batch request.")
    parsed = schema(data=data)
    parsed.is_valid(raise_exception=True)
    values = parsed.validated_data
    if action in {"add", "update"}:
        return {"id": (add if action == "add" else update)(user, values).pk}
    if action == "labs-check":
        return check_labs(user, values)
    if action == "labs":
        return {"moved": save_labs(user, values)}
    if action == "removal":
        return check_removal(user, values["batch"])
    return {"deleted": remove(user, values["batch"], values["reason"])}

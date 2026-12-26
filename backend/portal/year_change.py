"""Moving the college into its next academic year from one saved draft.

A draft names next year's batches by a key, because they do not exist until it is confirmed. Students
follow their batch by default, so the draft stores only the exceptions. `Plan` works out everyone's
outcome from the current placements each time, and confirming repeats that under the portal lock.
"""

import hashlib
import json
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from . import academic, academic_api, access, google_calendar, roster
from .models import (
    AcademicPeriod,
    Batch,
    LabGroup,
    Membership,
    Offering,
    RosterOperation,
    StudyYear,
    YearChange,
    with_labs,
)
from .roster import AWAY, LEFT, STUDYING, placement_label

FINAL_YEAR = 4
MAX_STUDENTS = 5000


def zone():
    return ZoneInfo(settings.ACADEMIC_TIME_ZONE)


def require(actor, permission="roster.manage"):
    academic.require(actor, permission)


def same(a, b):
    return a.strip().casefold() == b.strip().casefold()


def matching(items, name):
    return next((item for item in items if same(item, name)), None)


# The draft ----------------------------------------------------------------------------------------


def matching_entry(entries, year, name):
    """The draft's batch for a study year and name, if it has one."""
    return next((e for e in entries if e["year"] == year and same(e["name"], name)), None)


def _default_batches(source, target):
    """Next year's batches: labs and capacity follow the students, and Year 1 repeats this year's."""
    found = []

    def add(year, name, labs, capacity, origin):
        entry = matching_entry(found, year, name)
        if entry is None:
            entry = {
                "key": uuid.uuid4().hex[:12],
                "year": year,
                "name": name,
                "labs": [],
                "capacity": capacity,
                "from": origin,
            }
            found.append(entry)
        entry["labs"] += [lab for lab in labs if not matching(entry["labs"], lab)]

    current = Batch.objects.open().filter(period=source).select_related("year").prefetch_related(with_labs())
    for batch in current.order_by("year__number", "name"):
        labs = sorted(lab.name for lab in batch.lab_groups.all())
        if batch.year.number == 1:
            add(1, batch.name, labs, batch.capacity, None)
        if batch.year.number < FINAL_YEAR:
            add(batch.year.number + 1, batch.name, labs, batch.capacity, batch.pk)
    if target:
        prepared = (
            Batch.objects.open().filter(period=target).select_related("year").prefetch_related(with_labs())
        )
        for batch in prepared:
            labs = sorted(lab.name for lab in batch.lab_groups.all())
            add(batch.year.number, batch.name, labs, batch.capacity, None)
            if batch.capacity:
                matching_entry(found, batch.year.number, batch.name)["capacity"] = batch.capacity
    return sorted(found, key=lambda e: (e["year"], e["name"]))


def _next_dates(source):
    starts = source.ends + timedelta(days=1)
    ends = academic_year_end(starts)
    return f"{starts.year}–{ends.year % 100:02}", starts, ends


def academic_year_end(starts):
    try:
        return starts.replace(year=starts.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        return starts.replace(year=starts.year + 1, day=28)


def current_draft():
    return YearChange.objects.filter(state="draft").select_related("source", "target", "author").first()


def studied_in(day):
    """The academic year students move out of: the one most of them study in now.

    That is usually this year. When staff add the next year by hand and it begins before anyone moved,
    it is still the year before.
    """
    started = AcademicPeriod.objects.filter(starts__lte=day)
    studying = roster._current_placements(timezone.now()).filter(
        status__in=STUDYING, batch__period__in=started
    )
    most = (
        studying.order_by()
        .values("batch__period")
        .annotate(students=Count("student"))
        .order_by("-students", "-batch__period__starts")
        .first()
    )
    if most:
        return started.get(pk=most["batch__period"])
    return started.order_by("-starts").first()


@transaction.atomic
def start(actor):
    """Open the draft being prepared, or prepare a new one from this year's batches and subjects."""
    require(actor)
    access.lock_portal()
    draft = current_draft()
    if draft:
        return draft
    day = timezone.localdate(timezone=zone())
    done = confirmed(timezone.now())
    if done:
        raise ValidationError(
            f"{done.name} is already confirmed. To prepare it again, undo that year change on the Batches page."
        )
    source = studied_in(day)
    if source is None:
        raise ValidationError("Add the current academic period in College calendar first.")
    target = AcademicPeriod.objects.filter(starts__gt=source.ends).order_by("starts").first()
    name, starts, ends = (target.name, target.starts, target.ends) if target else _next_dates(source)
    draft = YearChange(author=actor, source=source, target=target, name=name, starts=starts, ends=ends)
    draft.batches = _default_batches(source, target)
    draft.save()
    access.audit(actor, "roster.year.start", draft.pk)
    return draft


def _open_draft():
    draft = (
        YearChange.objects.select_for_update(of=("self",))
        .select_related("source", "target", "author")
        .filter(state="draft")
        .first()
    )
    if draft is None:
        raise ValidationError("This year change is no longer open. Refresh the page.")
    return draft


def dates_locked(draft):
    """Next year's name and dates can change until a student is placed or planned in it."""
    return bool(draft.target_id) and (
        draft.target.starts <= timezone.localdate(timezone=zone())
        or Membership.objects.filter(batch__period=draft.target_id, cancelled_at=None).exists()
    )


@transaction.atomic
def save_setup(actor, data):
    require(actor)
    access.lock_portal()
    draft = _open_draft()
    before = _setup_mark(draft)
    if not dates_locked(draft):
        draft.name, draft.starts, draft.ends = data["name"], data["starts"], data["ends"]
    if draft.starts <= draft.source.ends or draft.ends <= draft.starts:
        raise ValidationError(f"The new year must start after {draft.source.name} ends, and end after that.")
    known, batches = {entry["key"]: entry for entry in draft.batches}, []
    for item in data["batches"]:
        labs = [lab for lab in item["labs"]]
        if len({lab.strip().casefold() for lab in labs}) != len(labs):
            raise ValidationError(f"Use different lab names in Year {item['year']} · Batch {item['name']}.")
        if any(e["year"] == item["year"] and same(e["name"], item["name"]) for e in batches):
            raise ValidationError(f"Year {item['year']} has two batches called {item['name']}.")
        old = known.get(item["key"])
        if old and old["year"] != item["year"]:
            raise ValidationError("A batch cannot change study year. Add another batch instead.")
        batches.append(
            {
                "key": item["key"],
                "year": item["year"],
                "name": item["name"],
                "labs": labs,
                "capacity": item["capacity"],
                "from": old["from"] if old else None,
            }
        )
    if len({entry["key"] for entry in batches}) != len(batches):
        raise ValidationError("Refresh the page and edit the batches again.")
    draft.batches = sorted(batches, key=lambda e: (e["year"], e["name"]))
    taught = Offering.objects.filter(period=draft.source, pk__in=data["skipped"])
    draft.skipped = sorted(taught.values_list("pk", flat=True))
    # Saving the same set-up again, for example after a lost reply, is fine.
    if before not in (data["reviewed"], _setup_mark(draft)):
        raise ValidationError(
            "The set-up changed since you opened it. Reload the page to see it, then make your changes again."
        )
    draft.save()
    return draft


@transaction.atomic
def save_students(actor, data):
    """Record exceptions for these students, or put them back on their batch's default."""
    require(actor)
    access.lock_portal()
    draft = _open_draft()
    plan = Plan(draft)
    ids = set(data["students"])
    if ids - {row["id"] for row in plan.rows}:
        raise ValidationError("One or more of these students are no longer in this year's batches.")
    batch = next((e for e in draft.batches if e["key"] == data["batch"]), None)
    if data["batch"] and batch is None:
        raise ValidationError("Choose a batch from next year's list.")
    if data["lab"] and not (batch and matching(batch["labs"], data["lab"])):
        raise ValidationError("Choose a lab group in that batch.")
    for pk in ids:
        if data["status"] == "default":
            draft.exceptions.pop(str(pk), None)
        else:
            draft.exceptions[str(pk)] = {k: data[k] for k in ("status", "batch", "lab")}
    draft.save()
    problems = [
        f"{row['name']}: {row['problem']}" for row in Plan(draft).rows if row["id"] in ids and row["problem"]
    ]
    if problems and data["status"] != "default":
        raise ValidationError(" ".join(problems[:3]))
    return draft


@transaction.atomic
def discard(actor):
    require(actor)
    access.lock_portal()
    draft = _open_draft()
    draft.state = "discarded"
    draft.save()
    access.audit(actor, "roster.year.discard", draft.pk)


# Working out the outcome --------------------------------------------------------------------------


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _setup_mark(draft):
    subjects = Offering.objects.filter(period=draft.source).exclude(pk__in=draft.skipped)
    return _digest(
        [
            draft.name,
            draft.starts,
            draft.ends,
            draft.batches,
            sorted(subjects.values_list("pk", flat=True)),
        ]
    )


def _ready(draft):
    """What next year already has that the set-up does not list: it stays. And its subjects."""
    if draft.target is None:
        return [], set()
    kept = []
    prepared = Batch.objects.open().filter(period=draft.target).select_related("year")
    for batch in prepared.prefetch_related(with_labs()).order_by("year__number", "name"):
        entry = matching_entry(draft.batches, batch.year.number, batch.name)
        if entry is None:
            kept.append(placement_label(batch))
            continue
        kept += [
            placement_label(batch, lab)
            for lab in batch.lab_groups.all()
            if not matching(entry["labs"], lab.name)
        ]
    return kept, set(Offering.objects.filter(period=draft.target).values_list("subject_id", flat=True))


def _subject_copies(draft):
    """Each of this year's subjects as (offering, targets, problem) for the same study year next year."""
    entries = {(e["year"], e["name"].strip().casefold()): e for e in draft.batches}
    result = []
    for offering in (
        Offering.objects.filter(period=draft.source)
        .select_related("subject")
        .prefetch_related("years", "batches__year", "labs__batch__year")
        .order_by("subject__code", "pk")
    ):
        missing, batches, labs = [], [], []
        for batch in (b for b in offering.batches.all() if not b.archived_at):
            entry = entries.get((batch.year.number, batch.name.strip().casefold()))
            batches.append(entry["key"]) if entry else missing.append(placement_label(batch))
        for lab in (item for item in offering.labs.all() if not item.archived_at):
            entry = entries.get((lab.batch.year.number, lab.batch.name.strip().casefold()))
            name = entry and matching(entry["labs"], lab.name)
            labs.append((entry["key"], name)) if name else missing.append(placement_label(lab.batch, lab))
        targets = {
            "offering": offering,
            "years": list(offering.years.all()),
            "batches": batches,
            "labs": labs,
        }
        problem = f"Next year has no {', '.join(missing)}. Add this subject by hand." if missing else ""
        if not (problem or batches or labs or targets["years"]):
            problem = "Everyone it was taught to was in a batch or lab group that is gone. Add it by hand."
        result.append((offering.pk, targets, problem))
    return result


class Plan:
    """Everyone in this year's batches and where they go, from a fixed number of queries."""

    def __init__(self, draft):
        self.draft = draft
        self.entries = {entry["key"]: entry for entry in draft.batches}
        self.follows = {entry["from"]: entry for entry in draft.batches if entry["from"]}
        starts = datetime.combine(draft.starts, time.min, tzinfo=zone())
        self.at = max(starts, timezone.now())
        before = self.at - timedelta(microseconds=1)
        placements = list(
            Membership.objects.filter(
                batch__period=draft.source,
                cancelled_at=None,
                starts__lte=before,
                student__user__is_active=True,
            )
            .exclude(status__in=LEFT)
            .filter(Q(ends=None) | Q(ends__gt=before))
            .select_related("student__user", "batch__year", "lab_group")
            .order_by("student__user__first_name", "student__user__last_name", "student__registration")
        )
        planned = set(
            Membership.objects.filter(
                student__in=[m.student_id for m in placements], cancelled_at=None, starts__gte=self.at
            ).values_list("student_id", flat=True)
        )
        self.rows = [self._row(m, m.student_id in planned) for m in placements]

    def _same_year(self, batch):
        return matching_entry(self.draft.batches, batch.year.number, batch.name)

    def next_batch(self, batch):
        """Where a batch goes. One added after this was prepared goes to the batch of the same name."""
        return self.follows.get(batch.pk) or matching_entry(
            self.draft.batches, batch.year.number + 1, batch.name
        )

    def _row(self, m, planned):
        choice = self.draft.exceptions.get(str(m.student_id))
        final = m.batch.year.number == FINAL_YEAR
        away = m.status in AWAY and not choice
        status = choice["status"] if choice else m.status if away else "graduate" if final else "active"
        entry, lab, problem = None, None, ""
        if not away and not planned and status not in LEFT:
            if choice and choice["batch"]:
                entry = self.entries.get(choice["batch"])
            elif status == "repeat" or final:
                entry = self._same_year(m.batch)
            else:
                entry = self.next_batch(m.batch)
            if entry is None:
                problem = "needs a batch for next year."
            elif status == "active" and entry["year"] <= m.batch.year.number:
                problem = f"would not move up from Year {m.batch.year.number}. Choose Repeat a year instead."
            elif status == "active" and entry["year"] > m.batch.year.number + 1:
                problem = f"would skip Year {m.batch.year.number + 1}. Move them on their own after the year starts."
            elif status == "repeat" and entry["year"] > m.batch.year.number:
                problem = "cannot repeat a later year."
            else:
                wanted = choice["lab"] if choice and choice["lab"] else m.lab_group and m.lab_group.name
                lab = matching(entry["labs"], wanted) if wanted else None
        return {
            "id": m.student_id,
            "name": roster.person(m.student),
            "registration": m.student.registration,
            "placement": m,
            "planned": planned,
            "away": away,
            "exception": bool(choice),
            "status": status,
            "batch": entry["key"] if entry else None,
            "lab": lab,
            "no_lab": bool(entry and entry["labs"] and not lab and status in STUDYING),
            "problem": problem,
        }

    @property
    def moving(self):
        return [row for row in self.rows if not row["away"] and not row["planned"]]

    def label(self, row):
        entry = self.entries.get(row["batch"])
        if entry is None:
            return None
        return f"Year {entry['year']} · Batch {entry['name']}" + (f" · {row['lab']}" if row["lab"] else "")

    def fingerprints(self):
        """One mark per batch and one for the set-up, so a stale review can say what changed."""
        groups = {}
        for row in self.rows:
            m = row["placement"]
            groups.setdefault(str(m.batch_id), []).append(
                [m.pk, row["status"], row["batch"], row["lab"], row["planned"], row["problem"]]
            )
        marks = {key: _digest(sorted(value, key=lambda r: r[0])) for key, value in groups.items()}
        marks["setup"] = _setup_mark(self.draft)
        return marks


def _student(plan, row):
    m = row["placement"]
    return {
        "id": row["id"],
        "name": row["name"],
        "registration": row["registration"],
        "lab_now": m.lab_group.name if m.lab_group else None,
        "status": None if row["away"] or row["planned"] else row["status"],
        "now": m.status,
        "batch": row["batch"],
        "lab": row["lab"],
        "to": plan.label(row),
        "exception": row["exception"],
        "planned": row["planned"],
        "problem": row["problem"],
    }


def detail(actor):
    require(actor)
    draft = current_draft()
    if draft is None:
        return None
    plan = Plan(draft)
    groups, into, totals = (
        {},
        {},
        dict.fromkeys(["up", "repeat", "graduate", "away", "withdraw", "problems", "no_lab", "moving"], 0),
    )
    for row in plan.rows:
        batch = row["placement"].batch
        group = groups.setdefault(
            batch.pk,
            {
                "source": batch,
                "batch": batch.pk,
                "year": batch.year.number,
                "label": placement_label(batch),
                "to": None,
                "total": 0,
                "moving": 0,
                "exceptions": 0,
                "problems": 0,
            },
        )
        group["total"] += 1
        group["exceptions"] += row["exception"]
        if row["away"] or row["planned"]:
            continue
        group["moving"] += 1
        group["problems"] += bool(row["problem"])
        if row["status"] in STUDYING:
            into[row["batch"]] = into.get(row["batch"], 0) + 1
        totals["moving"] += 1
        totals["problems"] += bool(row["problem"])
        totals["no_lab"] += row["no_lab"]
        totals[{"active": "up", "leave": "away", "defer": "away"}.get(row["status"], row["status"])] += 1
    for group in groups.values():
        batch = group.pop("source")
        entry = plan.next_batch(batch)
        if group["year"] == FINAL_YEAR:
            group["to"] = "Graduates"
        elif entry:
            group["to"] = f"Year {entry['year']} · Batch {entry['name']}"
    kept, taught = _ready(draft)
    return {
        "id": draft.pk,
        "name": draft.name,
        "starts": draft.starts.isoformat(),
        "ends": draft.ends.isoformat(),
        "locked": dates_locked(draft),
        "can_confirm": access.has_global(actor, "academic.manage"),
        "kept": kept,
        "source": draft.source.name,
        "by": draft.author.get_full_name() or draft.author.username,
        "updated": draft.updated.isoformat(),
        "batches": [
            {k: e[k] for k in ("key", "year", "name", "labs", "capacity")}
            | {"students": into.get(e["key"], 0)}
            for e in draft.batches
        ],
        "subjects": [
            {
                "id": pk,
                "label": f"{targets['offering'].subject.code} · {targets['offering'].subject.name}",
                "audience": ", ".join(targets["offering"].audience_labels()),
                "copy": not (problem or pk in draft.skipped or targets["offering"].subject_id in taught),
                "ready": targets["offering"].subject_id in taught,
                "problem": problem,
            }
            for pk, targets, problem in _subject_copies(draft)
        ],
        "groups": sorted(groups.values(), key=lambda g: (g["year"], g["label"])),
        "totals": totals,
        "away": [
            {"id": r["id"], "name": r["name"], "placement": placement_label(r["placement"].batch)}
            for r in plan.rows
            if r["away"]
        ],
        "planned": [r["name"] for r in plan.rows if r["planned"]],
        "reviewed": plan.fingerprints(),
    }


def students(actor, batch_id):
    require(actor)
    draft = current_draft()
    if draft is None:
        raise ValidationError("This year change is no longer open. Refresh the page.")
    plan = Plan(draft)
    return [_student(plan, row) for row in plan.rows if row["placement"].batch_id == batch_id]


def confirmed(now):
    """The confirmed year change that can still be undone, if there is one."""
    done = (
        YearChange.objects.filter(state="confirmed", operation__undone_by=None)
        .select_related("operation")
        .order_by("-pk")
        .first()
    )
    return done if done and now <= roster.undo_deadline(done.operation) else None


def moved_into(period):
    """Whether a confirmed year change moves the college into this academic year."""
    return YearChange.objects.filter(state="confirmed", target=period, operation__undone_by=None).exists()


def status(now):
    """What the Batches page says about the year change, if there is one."""
    draft = current_draft()
    if draft:
        return {
            "state": "draft",
            "name": draft.name,
            "starts": draft.starts.isoformat(),
            "by": draft.author.get_full_name() or draft.author.username,
        }
    done = confirmed(now)
    if done is None:
        return None
    return {
        "state": "confirmed",
        "name": done.name,
        "starts": done.operation.payload["at"],
        "undo_until": roster.undo_deadline(done.operation).isoformat(),
        "operation": str(done.operation_id),
        "count": Membership.objects.filter(roster_operation=done.operation, cancelled_at=None).count(),
    }


# Confirming ---------------------------------------------------------------------------------------


def _create_year(actor, draft):
    """The period, batches, labs and chosen subjects. Returns batches and labs by draft key."""
    values = {"name": draft.name, "starts": draft.starts, "ends": draft.ends}
    period = draft.target
    if period is None:
        period = academic.create_period(actor, values)
    elif not dates_locked(draft) and any(getattr(period, key) != value for key, value in values.items()):
        period = academic.change_period(actor, {"period": period, **values})
    years = {year.number: year for year in StudyYear.objects.all()}
    existing = {
        (b.year.number, b.name.strip().casefold()): b
        for b in Batch.objects.open().filter(period=period).select_related("year")
    }
    batches, labs = {}, {}
    for entry in draft.batches:
        batch = existing.get((entry["year"], entry["name"].strip().casefold()))
        if batch is None:
            if entry["year"] not in years:
                raise ValidationError(f"Add Year {entry['year']} in Years, batches & subjects first.")
            batch = academic.create_batch(
                actor,
                {
                    "name": entry["name"],
                    "year": years[entry["year"]],
                    "period": period,
                    "capacity": entry["capacity"],
                },
            )
        elif batch.capacity != entry["capacity"]:
            batch.capacity = entry["capacity"]
            batch.save(update_fields=["capacity"])
        batches[entry["key"]] = batch
        have = {lab.name.strip().casefold(): lab for lab in batch.lab_groups.open()}
        for name in entry["labs"]:
            lab = have.get(name.strip().casefold()) or LabGroup.objects.create(batch=batch, name=name)
            labs[entry["key"], name] = lab
        google_calendar.queue_labs(batch)
    taught = set(
        Offering.objects.filter(period=period).values_list("subject_id", flat=True)
    )  # A subject staff already added for next year is left as they set it up.
    copied = []
    for pk, targets, problem in _subject_copies(draft):
        subject = targets["offering"].subject
        if pk in draft.skipped or problem or subject.pk in taught:
            continue
        audience = {
            "years": targets["years"],
            "batches": [batches[key] for key in targets["batches"]],
            "labs": [labs[target] for target in targets["labs"]],
        }
        # Two entries of a subject can come down to the same students once a removed batch is left out.
        mark = (subject.pk, academic.reduced_audience(**audience))
        if mark in copied:
            continue
        copied.append(mark)
        academic.create_offering(actor, {"subject": subject, "period": period, **audience})
    return period, batches, labs


@transaction.atomic
def confirm(actor, change_id, reviewed, reason):
    """Create next year and place everyone in it, once, if nothing changed since it was reviewed."""
    require(actor)
    require(actor, "academic.manage")
    access.lock_portal()
    reason = access.clean_reason(reason)
    draft = (
        YearChange.objects.select_for_update(of=("self",))
        .select_related("source", "target")
        .get(pk=change_id)
    )
    if draft.state == "confirmed":
        return draft
    if draft.state != "draft":
        raise ValidationError("This year change was discarded. Start again.")
    plan = Plan(draft)
    marks = plan.fingerprints()
    if marks != reviewed:
        names = {str(row["placement"].batch_id): placement_label(row["placement"].batch) for row in plan.rows}
        changed = sorted(
            names.get(key, "the set-up" if key == "setup" else "a batch")
            for key in set(marks) | set(reviewed)
            if marks.get(key) != reviewed.get(key)
        )
        raise ValidationError(f"Changed since you reviewed it: {', '.join(changed)}. Check it again.")
    moving = plan.moving
    if problems := [row["name"] for row in moving if row["problem"]]:
        raise ValidationError(
            f"{len(problems)} {'student still needs' if len(problems) == 1 else 'students still need'} "
            f"a decision, such as {', '.join(problems[:3])}."
        )
    if not moving:
        raise ValidationError("There is nobody to move.")
    if len(moving) > MAX_STUDENTS:
        raise ValidationError(f"Move at most {MAX_STUDENTS} students at once.")
    period, batches, labs = _create_year(actor, draft)
    operation = RosterOperation.objects.create(
        id=uuid.uuid4(), actor=actor, kind="year", reason=reason, confirmed=True, payload={}
    )
    ended, created, moves = [], [], []
    for row in moving:
        old = row["placement"]
        batch = batches[row["batch"]] if row["batch"] else old.batch
        lab = labs.get((row["batch"], row["lab"])) if row["batch"] else old.lab_group
        old.ends = plan.at
        ended.append(old)
        created.append(
            Membership(
                student_id=row["id"],
                batch=batch,
                lab_group=lab,
                status=row["status"],
                starts=plan.at,
                roster_operation=operation,
            )
        )
        moves.append(
            {
                "student_id": row["id"],
                "batch_id": batch.pk,
                "lab_group_id": lab.pk if lab else None,
                "status": row["status"],
                "before": placement_label(old.batch, old.lab_group),
                "after": placement_label(batch, lab),
            }
        )
    Membership.objects.bulk_update(ended, ["ends"], batch_size=500)
    Membership.objects.bulk_create(created, batch_size=500)
    roster.rebuild_enrolments([row["id"] for row in moving], plan.at)
    operation.payload = {"at": plan.at.isoformat(), "moves": moves}
    operation.save(update_fields=["payload"])
    draft.state, draft.target, draft.operation = "confirmed", period, operation
    draft.save()
    access.audit(actor, "roster.year.confirm", draft.pk, reason, {"students": len(moves), "year": draft.name})
    return draft


def handle(request, route, method, data):
    """`roster/year…` requests; the caller has checked roster.manage."""
    user, action = request.user, route.removeprefix("roster/year").strip("/")
    if method == "GET" and not action:
        return {"draft": detail(user)}
    if method == "GET" and action == "students":
        batch = request.query_params.get("batch", "")
        if not batch.isdecimal():
            raise ValidationError("Choose a batch from the list.")
        return students(user, int(batch))
    schema = {
        "setup": academic_api.YearSetupInput,
        "students": academic_api.YearStudentsInput,
        "confirm": academic_api.YearConfirmInput,
    }.get(action)
    if method == "POST" and action == "start":
        start(user)
        return {"draft": detail(user)}
    if method == "POST" and action == "discard":
        discard(user)
        return {"draft": None}
    if method != "POST" or schema is None:
        raise ValidationError("Unknown year change request.")
    parsed = schema(data=data)
    parsed.is_valid(raise_exception=True)
    values = parsed.validated_data
    if action == "confirm":
        done = confirm(user, values["id"], values["reviewed"], values["reason"])
        return {"operation": str(done.operation_id), "count": len(done.operation.payload["moves"])}
    (save_setup if action == "setup" else save_students)(user, values)
    return {"draft": detail(user)}

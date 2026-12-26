"""Previewed setup of classroom and lab groups, and independent minor allocation."""

import random
import uuid
from collections import Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from . import access, academic, account_domains, google_calendar, onboarding, roster, roster_upload
from .academic_api import StrictInput
from .models import (
    AccountMail,
    AcademicPeriod,
    AdmissionCohort,
    Batch,
    GroupSetupPreview,
    LabGroup,
    Membership,
    Minor,
    MinorGroup,
    MinorPlacement,
    Scope,
    Student,
    StudyYear,
    with_labs,
)


class BatchSetup(StrictInput):
    name = serializers.CharField(max_length=40)
    labs = serializers.ListField(child=serializers.CharField(max_length=40), max_length=12)
    # Null takes the limit away. A batch that exists keeps its limit when this is left out.
    capacity = serializers.IntegerField(min_value=1, max_value=2000, allow_null=True, required=False)


class PreviewInput(StrictInput):
    period = serializers.IntegerField(min_value=1)
    cohort = serializers.IntegerField(min_value=1, required=False)
    admission_year = serializers.IntegerField(min_value=2000, max_value=2199, required=False)
    year = serializers.IntegerField(min_value=1, max_value=4)
    starts = serializers.DateField(required=False)
    batches = BatchSetup(many=True, min_length=1, max_length=4)
    strategy = serializers.ChoiceField(choices=["balanced", "file"])
    change_placements = serializers.BooleanField(default=False)
    send_welcome = serializers.BooleanField(default=False)
    students = serializers.ListField(
        child=serializers.IntegerField(min_value=1), max_length=2000, default=list
    )
    file_type = serializers.ChoiceField(choices=["csv", "xlsx"], default="csv")
    file = serializers.CharField(max_length=1_350_000, trim_whitespace=False, allow_blank=True, default="")


class ConfirmInput(StrictInput):
    operation_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500)


class UploadRow(StrictInput):
    name = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254)
    registration = serializers.CharField(max_length=40)
    batch = serializers.CharField(max_length=40, allow_blank=True, default="")
    lab = serializers.CharField(max_length=40, allow_blank=True, default="")
    minor = serializers.CharField(max_length=100, allow_blank=True, default="")
    minor_group = serializers.CharField(max_length=40, allow_blank=True, default="")


class MinorInput(StrictInput):
    name = serializers.CharField(max_length=100)
    groups = serializers.ListField(child=serializers.CharField(max_length=40), max_length=20, default=list)


class MinorGroupsInput(StrictInput):
    minor = serializers.IntegerField(min_value=1)
    groups = serializers.ListField(child=serializers.CharField(max_length=40), min_length=1, max_length=20)


class MinorAssignmentInput(StrictInput):
    students = serializers.ListField(
        child=serializers.IntegerField(min_value=1), min_length=1, max_length=2000
    )
    minor = serializers.IntegerField(min_value=1)
    group = serializers.IntegerField(min_value=1, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500)
    complete_groups = serializers.BooleanField(default=False)


def require(actor, capability):
    access.require(actor, capability, scope=Scope.objects.get(pk=1))


def instant(day):
    """When a placement of this day begins: at once for today or no day, else at its midnight."""
    if not day or day == academic.today():
        return timezone.now()
    return datetime.combine(day, time.min, tzinfo=ZoneInfo(settings.ACADEMIC_TIME_ZONE))


def rows_from_input(data):
    if not data["file"]:
        return []
    return roster_upload.read(data["file_type"], data["file"])


def cohort_for(data):
    if data.get("cohort"):
        return AdmissionCohort.objects.get(pk=data["cohort"])
    return AdmissionCohort.objects.filter(admission_year=data["admission_year"]).first()


def active_memberships(at):
    return Membership.objects.filter(
        starts__lte=at, cancelled_at=None, status__in=["active", "repeat"], student__user__is_active=True
    ).filter(Q(ends__isnull=True) | Q(ends__gt=at))


def minor_histories(students):
    """These students' minors by student."""
    found = {}
    for placement in (
        MinorPlacement.objects.filter(student__in=students).select_related("minor", "group").order_by("pk")
    ):
        found.setdefault(placement.student_id, []).append(placement)
    return found


def minor_at(known, at):
    return next((m for m in known if m.starts <= at and (m.ends is None or m.ends > at)), None)


def named(rows, name):
    return next((row for row in rows if row.name.upper() == name.upper()), None)


def minor_values(name, group, minors):
    if not name:
        if group:
            raise ValidationError("Enter a minor for this minor group.")
        return None, None
    minor = named(minors, name)
    if minor is None:
        raise ValidationError("Choose a configured minor.")
    if not group:
        return minor, None
    matched = named(minor.groups.all(), group)
    if matched is None:
        raise ValidationError("Choose a group belonging to the selected minor.")
    return minor, matched


def refuse_later_minor(student, known, at):
    later = next((m for m in known if m.starts > at), None)
    if later:
        day = timezone.localdate(later.starts, ZoneInfo(settings.ACADEMIC_TIME_ZONE))
        raise ValidationError(
            f"{roster.person(student)} already has a minor from {academic.spoken(day)}: {later.minor.name}."
        )


def save_minors(assignments, at, *, awaiting=False):
    """Give each student, once, their minor and group, in a fixed number of queries.

    With `awaiting`, only to students who have this minor but no group in it yet.
    """
    histories = minor_histories([student for student, *_ in assignments])
    changed, created = [], []
    for student, minor, group in assignments:
        known = histories.get(student.pk, [])
        prior = minor_at(known, at)
        if awaiting and (prior is None or prior.minor_id != minor.pk or prior.group_id):
            raise ValidationError("Selected students must be awaiting a group in this minor.")
        if group and group.minor_id != minor.pk:
            raise ValidationError("Choose a group belonging to the selected minor.")
        refuse_later_minor(student, known, at)
        if prior and (prior.minor_id, prior.group_id) == (minor.pk, group.pk if group else None):
            continue
        if prior:
            changed.append(prior)
        if prior and prior.starts == at:
            prior.minor, prior.group = minor, group
            continue
        if prior:
            prior.ends = at
        created.append(MinorPlacement(student=student, minor=minor, group=group, starts=at))
    MinorPlacement.objects.bulk_update(changed, ["minor", "group", "ends"], batch_size=500)
    MinorPlacement.objects.bulk_create(created, batch_size=500)


class Known:
    """Everything the rows of a setup are compared with, from a fixed number of queries."""

    def __init__(self, items):
        self.users = onboarding.by_text(User.objects, "email", [item["email"] for item in items])
        self.students = onboarding.by_text(
            Student.objects.select_related("user"), "registration", [item["registration"] for item in items]
        )
        found = [student for rows in self.students.values() for student in rows]
        self.placements = roster._histories(found)
        self.minor_placements = minor_histories(found)
        self.minors = list(Minor.objects.order_by("pk").prefetch_related("groups"))


def row_student(email, registration, known):
    users = known.users.get(email.upper(), [])
    students = known.students.get(registration.upper(), [])
    if not users and not students:
        return None
    if len(users) != 1 or len(students) != 1 or students[0].user_id != users[0].pk:
        raise ValidationError("Email and roll number must identify the same student.")
    user, student = users[0], students[0]
    if not user.is_active:
        raise ValidationError("This student's account is inactive.")
    return student


def existing_batch(period, study_year, name):
    matches = list(Batch.objects.open().filter(period=period, year=study_year, name__iexact=name)[:2])
    if len(matches) > 1:
        raise ValidationError(
            "More than one existing batch has this name. Resolve the duplicate names first."
        )
    return matches[0] if matches else None


def group_catalogue(data, period, study_year):
    groups = {}
    for spec in data["batches"]:
        key = spec["name"].casefold()
        if key in groups or len({name.casefold() for name in spec["labs"]}) != len(spec["labs"]):
            raise ValidationError("Use a different name for each batch, and for each lab group of a batch.")
        batch = existing_batch(period, study_year, spec["name"])
        original = {lab.name.casefold(): lab for lab in batch.lab_groups.open()} if batch else {}
        if set(original) - {name.casefold() for name in spec["labs"]}:
            raise ValidationError("Keep the lab names already in use for this batch.")
        groups[key] = {
            "key": key,
            "name": batch.name if batch else spec["name"],
            "id": batch.pk if batch else None,
            "previous_capacity": batch.capacity if batch else None,
            "capacity": spec.get("capacity", batch.capacity if batch else None),
            "labs": [
                {
                    "key": name.casefold(),
                    "name": original[name.casefold()].name if name.casefold() in original else name,
                    "id": original[name.casefold()].pk if name.casefold() in original else None,
                }
                for name in spec["labs"]
            ],
        }
    return groups


def resolve_candidate(values, student, cohort, data, at, groups, backdated, known):
    placements = known.placements.get(student.pk, []) if student else []
    if backdated and placements:
        raise ValidationError("Use an earlier date only for students without an existing batch placement.")
    old = roster._placed_at(placements, at)
    if student and student.admission_cohort_id != (cohort.pk if cohort else None):
        raise ValidationError("The selected admission year differs from this student's record.")
    if old and (old.batch.period_id != data["period"] or old.batch.year.number != data["year"]):
        raise ValidationError(
            "This student is in a batch of another academic or study year. Move them on the Batches page."
        )
    if old and old.status not in {"active", "repeat"}:
        raise ValidationError(
            "This student is on leave, deferred, withdrawn or graduated. Change that on the Batches page first."
        )

    if old and old.starts >= at and (data["change_placements"] or not old.lab_group_id):
        raise ValidationError("This student's placement begins only then. Change it on the Batches page.")

    requested_batch = values["batch"].casefold()
    requested_lab = values["lab"].casefold()
    fixed_batch = old.batch.name.casefold() if old and not data["change_placements"] else ""
    if fixed_batch and data["strategy"] == "file" and requested_batch and requested_batch != fixed_batch:
        raise ValidationError(
            "The student already has a different batch. Select permission to change placements."
        )
    batch = fixed_batch or (requested_batch if data["strategy"] == "file" else "")
    if not batch and len(groups) == 1:
        batch = next(iter(groups))
    if not batch and data["strategy"] == "file":
        raise ValidationError("Enter a batch in the file or use balanced distribution.")
    if batch and batch not in groups:
        raise ValidationError("The student's current or requested batch is not in this setup.")
    if data["strategy"] == "balanced":
        requested_lab = ""
    if old and not data["change_placements"] and old.lab_group_id:
        fixed_lab = old.lab_group.name.casefold()
        if requested_lab and requested_lab != fixed_lab:
            raise ValidationError(
                "The student already has a different lab. Select permission to change placements."
            )
        requested_lab = fixed_lab
    elif (
        data["strategy"] == "file"
        and not requested_lab
        and old
        and old.lab_group_id
        and batch == old.batch.name.casefold()
        and old.lab_group.name.casefold() in {row["key"] for row in groups[batch]["labs"]}
    ):
        # The file does not say, so whoever stays in a batch stays in their lab too.
        requested_lab = old.lab_group.name.casefold()
    if requested_lab and (not batch or requested_lab not in {row["key"] for row in groups[batch]["labs"]}):
        raise ValidationError("Choose a lab group inside the selected batch.")
    minor, minor_group = minor_values(values["minor"], values["minor_group"], known.minors)
    if minor and data["year"] < 2:
        raise ValidationError("Minor assignments begin in Year 2.")
    prior_minor = None
    if minor and student:
        had = known.minor_placements.get(student.pk, [])
        refuse_later_minor(student, had, at)
        prior_minor = minor_at(had, at)
    if prior_minor and prior_minor.minor_id == minor.pk and not minor_group:
        minor_group = prior_minor.group
    name = roster.person(student) if student else values["name"]
    return {
        "line": values.get("line"),
        "name": name,
        # A name is corrected in Students & accounts, so another one in the file is only pointed out.
        "file_name": values["name"] if name.casefold() != values["name"].casefold() else None,
        "email": values["email"].casefold(),
        "registration": values["registration"],
        "student": student.pk if student else None,
        "before": old.pk if old else None,
        "before_batch": old.batch.name if old else None,
        "before_lab": old.lab_group.name if old and old.lab_group_id else None,
        "before_minor": prior_minor.pk if prior_minor else None,
        "status": old.status if old else "active",
        "batch_key": batch,
        "lab_key": requested_lab,
        "minor": minor.pk if minor else None,
        "minor_name": minor.name if minor else None,
        "minor_group": minor_group.pk if minor_group else None,
        "minor_group_name": minor_group.name if minor_group else None,
    }


def allocate(candidates, groups, at, seed):
    batch_keys = {group["id"]: key for key, group in groups.items() if group["id"] is not None}
    selected = {row["student"] for row in candidates if row["student"]}
    unselected = (
        active_memberships(at)
        .filter(batch_id__in=batch_keys)
        .exclude(student_id__in=selected)
        .select_related("lab_group")
    )
    batches, labs = Counter(), Counter()
    for membership in unselected:
        key = batch_keys[membership.batch_id]
        batches[key] += 1
        if membership.lab_group_id:
            labs[key, membership.lab_group.name.casefold()] += 1

    rng = random.Random(seed)
    selection = candidates[:]
    rng.shuffle(selection)
    selection.sort(key=lambda row: not bool(row["batch_key"]))
    for row in selection:
        key = row["batch_key"]
        if not key:
            available = [
                name
                for name, group in groups.items()
                if group["capacity"] is None or batches[name] < group["capacity"]
            ]
            if not available:
                raise ValidationError("The selected batches have no space for all these students.")
            key = min(available, key=lambda name: (batches[name], rng.random()))
            row["batch_key"] = key
        batches[key] += 1
        limit = groups[key]["capacity"]
        if limit is not None and batches[key] > limit:
            raise ValidationError(f"{groups[key]['name']} would exceed its classroom capacity.")
    for key, group in groups.items():
        if group["capacity"] is not None and batches[key] > group["capacity"]:
            raise ValidationError(f"{group['name']} already exceeds the entered classroom capacity.")

    selection.sort(key=lambda row: not bool(row["lab_key"]))
    for row in selection:
        key = row["batch_key"]
        options = groups[key]["labs"]
        lab = row["lab_key"] or min(
            (option["key"] for option in options),
            key=lambda name: (labs[key, name], rng.random()),
            default="",
        )
        labs[key, lab] += 1
        row["lab_key"] = lab
        row["batch"] = groups[key]["name"]
        row["lab"] = next((option["name"] for option in options if option["key"] == lab), None)
        row["placement_changed"] = (row["batch"], row["lab"]) != (row["before_batch"], row["before_lab"])
    for key, group in groups.items():
        group["count"] = batches[key]
        for lab in group["labs"]:
            lab["count"] = labs[key, lab["key"]]


def build(actor, data, at, state, seed):
    period = AcademicPeriod.objects.get(pk=data["period"])
    study_year = StudyYear.objects.get(number=data["year"])
    cohort = cohort_for(data)
    zone = ZoneInfo(settings.ACADEMIC_TIME_ZONE)
    start_date = at.astimezone(zone).date()
    if start_date > period.ends:
        raise ValidationError("Batch membership must begin by the end of the selected academic period.")
    backdated = start_date < max(period.starts, timezone.localdate(timezone=zone))
    groups = group_catalogue(data, period, study_year)
    if any(
        batch["id"] is None
        or batch["capacity"] != batch["previous_capacity"]
        or any(lab["id"] is None for lab in batch["labs"])
        for batch in groups.values()
    ):
        require(actor, "academic.manage")
    if data["change_placements"]:
        require(actor, "roster.manage")

    picked = Student.objects.select_related("user").filter(pk__in=data["students"], user__is_active=True)
    if picked.count() != len(set(data["students"])):
        raise ValidationError("One or more selected students are unavailable.")
    values = list(data["rows"])
    for student in picked.order_by("pk"):
        values.append(
            {
                "name": student.user.get_full_name() or student.user.username,
                "email": student.user.email,
                "registration": student.registration,
            }
        )
    rows, errors = [], []
    emails, rolls = set(), set()
    checked = [
        (entry, UploadRow(data={key: value for key, value in entry.items() if key != "line"}))
        for entry in values
    ]
    known = Known([parsed.validated_data for _, parsed in checked if parsed.is_valid()])
    for entry, parsed in checked:
        try:
            if not parsed.is_valid():
                raise ValidationError(
                    [f"{field}: {messages[0]}" for field, messages in parsed.errors.items()]
                )
            item = {**parsed.validated_data, "line": entry.get("line")}
            email, registration = item["email"].casefold(), item["registration"].casefold()
            if email in emails or registration in rolls:
                raise ValidationError("Duplicate college email or roll number.")
            emails.add(email)
            rolls.add(registration)
            if not account_domains.allowed_email(email, "student", state):
                raise ValidationError("Use an approved student email domain.")
            student = row_student(email, registration, known)
            rows.append(resolve_candidate(item, student, cohort, data, at, groups, backdated, known))
        except ValidationError as error:
            message = " ".join(error.messages)
            if "line" not in entry:  # Ticked in the list, so only the name says who it is.
                message = f"{entry['name']}: {message}"
            errors.append({"line": entry.get("line"), "message": message})
    if not errors:
        allocate(rows, groups, at, seed)
        if any(row["student"] and row["placement_changed"] for row in rows):
            require(actor, "roster.manage")
    return {
        "rows": rows,
        "errors": errors,
        "batches": list(groups.values()),
        "cohort": cohort.pk if cohort else None,
    }


@transaction.atomic
def preview(actor, data):
    require(actor, "accounts.provision")
    state = access.lock_portal()
    if bool(data.get("cohort")) == bool(data.get("admission_year")):
        raise ValidationError("Select an existing admission year or enter one new year.")
    starts = data.get("starts")
    if starts == academic.today():
        starts = None
    at = instant(starts)
    inputs = {key: value for key, value in data.items() if key not in {"starts", "file", "file_type"}}
    inputs["rows"] = rows_from_input(data)
    if len(inputs["rows"]) + len(inputs["students"]) > 2000:
        raise ValidationError("Select or upload at most 2,000 students at once.")
    # Without a day, the placements begin when staff confirm them.
    inputs["starts"] = starts and starts.isoformat()
    identifier = uuid.uuid4()
    result = build(actor, inputs, at, state, identifier.hex)
    if not result["errors"]:
        GroupSetupPreview.objects.create(id=identifier, actor=actor, inputs=inputs, result=result)
    return {
        **result,
        "id": str(identifier) if not result["errors"] else None,
        "at": starts and at.isoformat(),
    }


def create_groups(actor, result, period, year):
    batches, labs = {}, {}
    for item in result["batches"]:
        batch = (
            Batch.objects.get(pk=item["id"])
            if item["id"]
            else academic.create_batch(
                actor, {"name": item["name"], "period": period, "year": year, "capacity": item["capacity"]}
            )
        )
        if batch.capacity != item["capacity"]:
            batch.capacity = item["capacity"]
            batch.save(update_fields=["capacity"])
        batches[item["key"]] = batch
        for lab in item["labs"]:
            if lab["id"] is None:
                group = LabGroup.objects.create(batch=batch, name=lab["name"])
            else:
                group = LabGroup.objects.get(pk=lab["id"])
            labs[item["key"], lab["key"]] = group
        if any(lab["id"] is None for lab in item["labs"]):
            google_calendar.queue_labs(batch)
    return batches, labs


@transaction.atomic
def confirm(actor, operation_id, reason):
    require(actor, "accounts.provision")
    state = access.lock_portal()
    operation = GroupSetupPreview.objects.select_for_update().filter(pk=operation_id, actor=actor).first()
    if operation is None:
        raise ValidationError("This preview expired. Preview the group setup again.")
    data, result = operation.inputs, operation.result
    if operation.confirmed:
        return {"count": len(result["rows"]), "confirmed": True}
    now = timezone.now()
    if operation.created < now - timedelta(minutes=30):
        raise ValidationError("This preview expired. Preview the group setup again.")
    at = instant(data["starts"] and date.fromisoformat(data["starts"]))
    if build(actor, data, at, state, operation.id.hex) != result:
        raise ValidationError("The roster or group setup changed. Preview the plan again.")
    cohort = cohort_for(data)
    if cohort is None:
        year = data["admission_year"]
        cohort = AdmissionCohort.objects.create(admission_year=year, name=academic.cohort_name(year))
    batches, labs = create_groups(
        actor,
        result,
        AcademicPeriod.objects.get(pk=data["period"]),
        StudyYear.objects.get(number=data["year"]),
    )

    students = Student.objects.select_related("user").in_bulk(
        [row["student"] for row in result["rows"] if row["student"]]
    )
    added = [row for row in result["rows"] if not row["student"]]
    users = onboarding.make_users(
        [
            {
                **row,
                "username": onboarding.student_username(row["registration"]),
                "first_name": row["name"],
                "last_name": "",
            }
            for row in added
        ],
        "student",
        state,
    )
    new = Student.objects.bulk_create(
        [
            Student(user=user, admission_cohort=cohort, registration=row["registration"])
            for row, user in zip(added, users)
        ],
        batch_size=500,
    )
    if data.get("send_welcome"):
        AccountMail.objects.bulk_create(
            [
                AccountMail(
                    user=user, requested_by=actor, purpose="welcome", credential_stamp=onboarding.stamp(user)
                )
                for user in users
            ],
            batch_size=500,
        )
    created = {student.registration: student for student in new}
    known = roster._histories(students)
    first, moves, minor_assignments = [], [], []
    for row in result["rows"]:
        batch = batches[row["batch_key"]]
        lab = labs.get((row["batch_key"], row["lab_key"]))  # None in a batch without lab groups
        student = students[row["student"]] if row["student"] else created[row["registration"]]
        placements = known.get(student.pk, [])
        old = roster._placed_at(placements, at)
        if not row["student"] or (old is None and at < now):
            # A new student, or a first placement from an earlier day.
            first.append(Membership(student=student, batch=batch, lab_group=lab, starts=at))
        elif old is None or (old.batch_id, old.lab_group_id) != (batch.pk, lab and lab.pk):
            moves.append(
                {
                    "student_id": student.pk,
                    "batch_id": batch.pk,
                    "lab_group_id": lab.pk if lab else None,
                    "status": row["status"],
                    "after": roster.placement_label(batch, lab),
                    # As on the Batches page, a move planned for later stays planned.
                    "keep_later": any(m.starts > at for m in placements),
                }
            )
        if row["minor"]:
            minor_assignments.append((student, row["minor"], row["minor_group"]))

    if first:
        Membership.objects.bulk_create(first, batch_size=500)
        roster.rebuild_enrolments([m.student_id for m in first], at)
    if moves:
        preview_operation = roster.prepare(actor, uuid.uuid4(), moves, at, reason=reason)
        roster.confirm(actor, preview_operation)
    if minor_assignments:
        minors = Minor.objects.in_bulk({minor for _, minor, _ in minor_assignments})
        minor_groups = MinorGroup.objects.in_bulk({group for *_, group in minor_assignments if group})
        save_minors(
            [
                (student, minors[minor], minor_groups.get(group))
                for student, minor, group in minor_assignments
            ],
            at,
        )
    operation.confirmed = True
    operation.save(update_fields=["confirmed"])
    details = {
        "new_students": sum(not row["student"] for row in result["rows"]),
        "moved_students": sum(bool(row["student"]) and row["placement_changed"] for row in result["rows"]),
        "minors": len(minor_assignments),
        "batches": {batch["name"]: batch["count"] for batch in result["batches"]},
        "new_batches": [batch["name"] for batch in result["batches"] if batch["id"] is None],
        "new_labs": [
            f"{batch['name']} · {lab['name']}"
            for batch in result["batches"]
            for lab in batch["labs"]
            if lab["id"] is None
        ],
        "capacity": {
            batch["name"]: [batch["previous_capacity"], batch["capacity"]]
            for batch in result["batches"]
            if batch["id"] is not None and batch["capacity"] != batch["previous_capacity"]
        },
    }
    access.audit(actor, "onboarding.groups.confirm", operation.pk, reason, details)
    return {"count": len(result["rows"]), "confirmed": True}


def directory(actor):
    require(actor, "accounts.provision")
    now = timezone.now()
    minors = list(Minor.objects.prefetch_related("groups").order_by("name"))
    split_minors = {minor.pk for minor in minors if minor.groups.count()}
    memberships = {
        item.student_id: item for item in active_memberships(now).select_related("batch__year", "lab_group")
    }
    assignments = {
        item.student_id: item
        for item in MinorPlacement.objects.filter(starts__lte=now)
        .filter(Q(ends__isnull=True) | Q(ends__gt=now))
        .select_related("minor", "group")
    }
    planned_minors = {
        item.student_id: item
        for item in MinorPlacement.objects.filter(starts__gt=now).select_related("minor").order_by("-starts")
    }
    # Whoever is on leave, withdrawn or graduated is placed again on the Batches page.
    away = (
        Membership.objects.filter(starts__lte=now, cancelled_at=None)
        .filter(Q(ends=None) | Q(ends__gt=now))
        .exclude(status__in=roster.STUDYING)
    )
    students = []
    for student in (
        Student.objects.filter(user__is_active=True)
        .exclude(pk__in=away.values("student"))
        .select_related("user")
        .order_by("registration")
    ):
        placement = memberships.get(student.pk)
        year = placement.batch.year.number if placement else None
        minor = assignments.get(student.pk) if year and year >= 2 else None
        planned = planned_minors.get(student.pk)
        students.append(
            {
                "id": student.pk,
                "name": student.user.get_full_name() or student.user.username,
                "registration": student.registration,
                "cohort": student.admission_cohort_id,
                "year": year,
                "period": placement.batch.period_id if placement else None,
                "batch": placement.batch.name if placement else None,
                "lab": placement.lab_group.name if placement and placement.lab_group_id else None,
                "minor_id": minor.minor_id if minor else None,
                "minor_group_id": minor.group_id if minor else None,
                "minor": minor.minor.name if minor else None,
                "minor_group": minor.group.name if minor and minor.group_id else None,
                "minor_planned": {"name": planned.minor.name, "starts": planned.starts} if planned else None,
                "minor_group_pending": bool(minor and not minor.group_id and minor.minor_id in split_minors),
            }
        )
    return {
        "can_setup": "academic.manage" in access.resolve(actor, scope=Scope.objects.get(pk=1))["permissions"],
        "can_move": "roster.manage" in access.resolve(actor, scope=Scope.objects.get(pk=1))["permissions"],
        "cohorts": list(AdmissionCohort.objects.order_by("name").values("id", "name", "admission_year")),
        "batches": [
            {
                "id": batch.pk,
                "name": batch.name,
                "year": batch.year.number,
                "period": batch.period_id,
                "capacity": batch.capacity,
                "labs": [lab.name for lab in batch.lab_groups.all()],
            }
            for batch in Batch.objects.open()
            .select_related("year")
            .prefetch_related(with_labs())
            .order_by("name")
        ],
        "minors": [
            {
                "id": minor.pk,
                "name": minor.name,
                "groups": [{"id": g.pk, "name": g.name} for g in minor.groups.all()],
            }
            for minor in minors
        ],
        "students": students,
    }


@transaction.atomic
def create_minor(actor, data):
    require(actor, "academic.manage")
    access.lock_portal()
    if Minor.objects.filter(name__iexact=data["name"]).exists():
        raise ValidationError("A minor with that name already exists.")
    minor = Minor.objects.create(name=data["name"])
    add_group_names(minor, data["groups"])
    access.audit(actor, "onboarding.minor.create", minor.pk)
    return minor


def add_group_names(minor, names):
    existing = {name.casefold() for name in minor.groups.values_list("name", flat=True)}
    submitted = {name.casefold() for name in names}
    if len(submitted) != len(names) or submitted & existing:
        raise ValidationError("Use different names for the minor groups.")
    MinorGroup.objects.bulk_create([MinorGroup(minor=minor, name=name) for name in names])


@transaction.atomic
def add_minor_groups(actor, data):
    require(actor, "academic.manage")
    access.lock_portal()
    minor = Minor.objects.filter(pk=data["minor"]).first()
    if minor is None:
        raise ValidationError("Choose an existing minor.")
    add_group_names(minor, data["groups"])
    access.audit(actor, "onboarding.minor.groups.add", minor.pk)
    return minor


@transaction.atomic
def assign_minors(actor, data):
    require(actor, "accounts.provision")
    access.lock_portal()
    minor = Minor.objects.filter(pk=data["minor"]).first()
    if minor is None:
        raise ValidationError("Choose an existing minor.")
    group = minor.groups.filter(pk=data["group"]).first() if data["group"] else None
    if data["group"] and group is None:
        raise ValidationError("Choose a group belonging to the selected minor.")
    if data.get("complete_groups") and group is None:
        raise ValidationError("Choose a group for the pending allocations.")
    at = timezone.now()
    students = Student.objects.filter(pk__in=data["students"], user__is_active=True).select_related("user")
    eligible = active_memberships(at).filter(student__in=students, batch__year__number__gte=2)
    if eligible.count() != len(set(data["students"])):
        raise ValidationError("All selected students need an active Year 2 or later placement.")
    save_minors([(s, minor, group) for s in students], at, awaiting=data.get("complete_groups", False))
    access.audit(actor, "onboarding.minor.assign", minor.pk, data["reason"])
    return len(students)

"""Academic setup services. Mutations share the roster transaction lock."""

import re
from datetime import timedelta

from django.contrib.auth.models import User
from django.conf import settings
from zoneinfo import ZoneInfo
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from . import access
from .models import (
    AcademicPeriod,
    AdmissionCohort,
    ContentItem,
    Holiday,
    YearChange,
    StudyYear,
    Batch,
    Subject,
    Offering,
    Student,
    Membership,
    Enrolment,
    Scope,
    Area,
    Category,
    AccountSecurity,
    Phone,
)


def require(actor, permission="academic.manage"):
    access.require(actor, permission, scope=Scope.objects.get(pk=1))


def save_record(record):
    record.full_clean()
    record.save()
    return record


def publishing_areas(scope):
    for category in Category.objects.all():
        Area.objects.get_or_create(scope=scope, category=category, defaults={"name": category.name})


def batch_scope_name(batch):
    return f"{batch.period.name} · Year {batch.year.number} · Batch {batch.name}"[:120]


def offering_name(offering):
    return f"{offering.subject.code} · {offering.period.name} · " + ", ".join(offering.audience_labels())


def refresh_offering_names(offerings):
    """The scope and area of a subject carry its name, so they follow a new year or batch name."""
    for offering in offerings.distinct().select_related("subject", "period"):
        label = offering_name(offering)
        Scope.objects.filter(offering=offering).update(name=label[:120])
        Area.objects.filter(scope__offering=offering, category__name="Academics").update(name=label[:100])


def today():
    return timezone.localdate(timezone=ZoneInfo(settings.ACADEMIC_TIME_ZONE))


def spoken(day):
    return f"{day.day} {day:%B %Y}"


def batch_areas(batch):
    year_scope, _ = Scope.objects.get_or_create(
        year=batch.year,
        period=None,
        batch=None,
        offering=None,
        defaults={"name": f"Year {batch.year.number}"},
    )
    publishing_areas(year_scope)
    scope, _ = Scope.objects.get_or_create(
        batch=batch,
        period=None,
        year=None,
        offering=None,
        defaults={"name": batch_scope_name(batch)},
    )
    publishing_areas(scope)
    return scope


@transaction.atomic
def create_period(actor, data):
    require(actor)
    access.lock_portal()
    if data["ends"] <= data["starts"]:
        raise ValidationError("The academic year must end after it starts.")
    if AcademicPeriod.objects.filter(starts__lte=data["ends"], ends__gte=data["starts"]).exists():
        raise ValidationError("The dates overlap another academic year.")
    period = save_record(AcademicPeriod(**data))
    scope = Scope.objects.create(name=period.name, period=period)
    publishing_areas(scope)
    # A year change that is open for these dates goes on with this year instead of clashing with it.
    YearChange.objects.filter(
        state="draft", target=None, starts__lte=period.ends, ends__gte=period.starts
    ).update(target=period, name=period.name, starts=period.starts, ends=period.ends)
    access.audit(actor, "academic.period.create", period.pk)
    return period


@transaction.atomic
def change_period(actor, data):
    """Correct a year's name and dates, unless something that already happened depends on them."""
    require(actor)
    access.lock_portal()
    period = AcademicPeriod.objects.select_for_update().get(pk=data["period"].pk)
    name, starts, ends = data["name"], data["starts"], data["ends"]
    if ends <= starts:
        raise ValidationError("The year must end after it starts.")
    clash = AcademicPeriod.objects.filter(starts__lte=ends, ends__gte=starts).exclude(pk=period.pk).first()
    if clash:
        raise ValidationError(f"These dates overlap {clash.name}.")
    day = today()
    if period.starts <= day <= period.ends and not starts <= day <= ends:
        raise ValidationError("This is the current year, so its dates must include today.")
    if (
        starts != period.starts
        and period.starts > day
        and Membership.objects.filter(batch__period=period, cancelled_at=None).exists()
    ):
        raise ValidationError(
            f"Students already join {period.name} on {spoken(period.starts)}, so its first day cannot change."
        )
    _keep_timetables(period, starts, ends)
    _keep_planned_moves(period, starts, ends)
    before = [period.name, period.starts.isoformat(), period.ends.isoformat()]
    renamed = name != period.name
    period.name, period.starts, period.ends = name, starts, ends
    save_record(period)
    # An open year change writes its own copy of these when it is confirmed.
    YearChange.objects.filter(state="draft", target=period).update(name=name, starts=starts, ends=ends)
    if renamed:
        Scope.objects.filter(period=period).update(name=name)
        for batch in Batch.objects.filter(period=period).select_related("year", "period"):
            Scope.objects.filter(batch=batch).update(name=batch_scope_name(batch))
        refresh_offering_names(Offering.objects.filter(period=period))
    access.audit(actor, "academic.period.change", period.pk, details={"before": before})
    return period


def _keep_timetables(period, starts, ends):
    """Refuse dates that leave classes students see now outside the year."""
    from . import documents

    batches = {b.pk: b for b in Batch.objects.filter(period=period).select_related("year")}
    for first, last in (
        (period.starts, starts - timedelta(days=1)),
        (ends + timedelta(days=1), period.ends),
    ):
        if last < first:
            continue
        for batch_id, found in documents.Shown(first, last, list(batches)).by_batch.items():
            raise ValidationError(
                f"The timetable of {documents.batch_name(batches[batch_id])} runs from "
                f"{spoken(found[0].starts)} to {spoken(found[0].ends)}. "
                "Take it down in Workspace first, or keep these days in the year."
            )


def _keep_planned_moves(period, starts, ends):
    """Refuse dates that leave a move planned for later outside the year.

    Whoever graduates or withdraws later only keeps their batch, so their day may be outside it.
    """
    from . import roster

    zone = ZoneInfo(settings.ACADEMIC_TIME_ZONE)
    planned = (
        Membership.objects.filter(batch__period=period, cancelled_at=None, starts__gt=timezone.now())
        .exclude(status__in=roster.LEFT)
        .select_related("student__user", "batch__year", "batch__period", "lab_group")
        .order_by("starts")
    )
    for move in planned:
        day = timezone.localdate(move.starts, zone)
        if not starts <= day <= ends:
            raise ValidationError(
                f"{roster.person(move.student)} is planned to join "
                f"{roster.placement_label(move.batch, move.lab_group)} on {spoken(day)}. "
                "Undo that on the Batches page first, or keep this day in the year."
            )


HOLIDAY_DAYS = 100


def may_announce(actor):
    """Whether this person may publish an announcement for the whole college."""
    from . import audiences

    area = audiences.area_for(access.college_scope(), "general")
    return all(access.content_allowed(actor, action, area, "general") for action in ("write", "publish"))


HOLIDAY_GONE = "This holiday was removed. Load the page again."


def holiday_dates(starts, ends, keep=None):
    """Check a holiday's dates against the others."""
    if ends < starts:
        raise ValidationError("The last day must not be before the first day.")
    if (ends - starts).days >= HOLIDAY_DAYS:
        raise ValidationError(f"A holiday can last at most {HOLIDAY_DAYS} days.")
    clash = Holiday.objects.filter(starts__lte=ends, ends__gte=starts).exclude(pk=keep and keep.pk).first()
    if clash:
        raise ValidationError(f"{clash.name} is already on these days.")


def classes_on(starts, ends):
    """How many classes students would have on these days."""
    from . import documents
    from .models import LabGroup

    batches = Batch.objects.open().filter(period__starts__lte=ends, period__ends__gte=starts)
    labs = LabGroup.objects.open().filter(batch__in=batches)
    ids = [list(rows.values_list("pk", flat=True)) for rows in (batches, labs)]
    return len(documents.classes(starts, (ends - starts).days + 1, *ids, on_holidays=True))


@transaction.atomic
def save_holiday(actor, data):
    """Add a holiday or change one. Its classes stay stored, so they come back when it goes."""
    from . import google_calendar

    require(actor)
    access.lock_portal()
    old, name, starts, ends = data.get("holiday"), data["name"], data["starts"], data["ends"]
    if old and data["tell"]:
        raise ValidationError("Students can be told only when a holiday is added.")
    if data["tell"] and ends < today():
        raise ValidationError("This holiday is over, so students cannot be told about it.")
    holiday = Holiday.objects.select_related("post").filter(pk=old.pk).first() if old else Holiday()
    if holiday is None:
        raise ValidationError(HOLIDAY_GONE)
    if old and (holiday.name, holiday.starts, holiday.ends) == (name, starts, ends):
        return holiday
    holiday_dates(starts, ends, old)
    dates = [(holiday.starts, holiday.ends)] if old else []
    before = [holiday.name, *(day.isoformat() for day in dates[0])] if old else None
    line = _no_classes(holiday) if old else ""
    holiday.name, holiday.starts, holiday.ends = name, starts, ends
    save_record(holiday)
    access.audit(
        actor,
        "academic.holiday.change" if old else "academic.holiday.create",
        holiday.pk,
        details={"before": before} if old else {"name": name, "dates": [str(starts), str(ends)]},
    )
    if data["tell"]:
        _announce(actor, holiday)
    elif holiday.told and max(ends, *(last for _, last in dates)) >= today():
        _correct_post(actor, holiday, line, moved=dates != [(starts, ends)])
    google_calendar.queue_holiday(*dates, (starts, ends))
    return holiday


def _no_classes(holiday):
    def said(day):
        return f"{day:%A} {spoken(day)}"

    one = holiday.starts == holiday.ends
    dates = said(holiday.starts) if one else f"{said(holiday.starts)} to {said(holiday.ends)}"
    return f"There are no classes {'on' if one else 'from'} {dates}."


def _announce(actor, holiday):
    from . import publishing

    if not may_announce(actor):
        raise PermissionDenied("You cannot publish an announcement for the whole college.")
    line = _no_classes(holiday)
    revision = publishing.write_revision(
        actor,
        {
            "kind": "general",
            "audience": ["college"],
            "title": f"Holiday: {holiday.name}",
            "body": line,
            "summary": line,
            "icon": "holiday",
        },
    )
    publishing.transition(actor, revision, "publish")
    holiday.post = revision.item
    holiday.save(update_fields=["post"])
    _remember(holiday)


def _remember(holiday):
    """Note on the announcement what it says, so that it is not put back once that is wrong."""
    ContentItem.objects.filter(pk=holiday.post_id).update(holiday=holiday.facts)


def _may_change_post(actor):
    if not may_announce(actor):
        raise PermissionDenied(
            "Students were told about this holiday with an announcement. "
            "Ask someone who may publish to the whole college to change it."
        )


def _may_require(actor, revision):
    return "notification.mandatory" in access.resolve(actor, revision.item.area)["permissions"]


def _correct_post(actor, holiday, old_line, moved):
    """Tell students again after a holiday they were told about got another name or other days."""
    from . import post_requests, publishing

    _may_change_post(actor)
    if holiday.ends < today():
        return publishing.take_down(actor, holiday.post, "The holiday was moved to days that are over.")
    line = _no_classes(holiday)
    last = publishing.latest_published([holiday.post_id])[holiday.post_id]
    revision = publishing.new_version(
        actor,
        {
            "title": f"Holiday: {holiday.name}",
            # What staff added to the announcement stays.
            "body": last.body.replace(old_line, line) if old_line in last.body else line,
            "summary": f"The dates changed. {line}" if moved else line,
            "icon": last.icon,
            "topics": publishing.usable_topics(last.topics, "general"),
            "links": last.links,
            "action_label": last.action_label,
            "action_url": last.action_url,
            **post_requests.repeated_asks(last, timezone.now()),
            # Only somebody who may set this can publish it again.
            "mandatory": last.mandatory and _may_require(actor, last),
            "mandatory_reason": last.mandatory_reason,
        },
        holiday.post,
        base=last,
    )
    # A version that is planned for later has the old days. Its text is in this one.
    publishing.transition(actor, revision, "publish", waiting="drop")
    _remember(holiday)


@transaction.atomic
def remove_holiday(actor, data):
    from . import google_calendar, publishing

    require(actor)
    access.lock_portal()
    holiday = Holiday.objects.select_related("post").filter(pk=data["holiday"].pk).first()
    if holiday is None:
        return data["holiday"]  # Somebody else removed it a moment ago.
    if holiday.told:
        _may_change_post(actor)
        publishing.take_down(actor, holiday.post, "The holiday was removed.")
    details = {"name": holiday.name, "dates": [str(holiday.starts), str(holiday.ends)]}
    access.audit(actor, "academic.holiday.remove", holiday.pk, details=details)
    dates = (holiday.starts, holiday.ends)
    Holiday.objects.filter(pk=holiday.pk).delete()  # Unlike holiday.delete(), this keeps its number.
    google_calendar.queue_holiday(dates)
    return holiday


@transaction.atomic
def create_year(actor, data):
    require(actor)
    access.lock_portal()
    if not 1 <= data["number"] <= 4:
        raise ValidationError("B.Tech CSIM uses study years 1 through 4.")
    year = save_record(StudyYear(**data))
    scope = Scope.objects.create(name=f"Year {year.number}", year=year)
    publishing_areas(scope)
    access.audit(actor, "academic.year.create", year.pk)
    return year


@transaction.atomic
def create_batch(actor, data):
    require(actor)
    access.lock_portal()
    # Names that differ only in capitals would look like the same batch.
    if (
        Batch.objects.open()
        .filter(year=data["year"], period=data["period"], name__iexact=data["name"].strip())
        .exists()
    ):
        raise ValidationError(f"Year {data['year'].number} already has a batch called {data['name']}.")
    batch = save_record(Batch(**{**data, "name": data["name"].strip()}))
    batch_areas(batch)
    access.audit(actor, "academic.batch.create", batch.pk)
    return batch


@transaction.atomic
def enable_batch_areas(actor, data):
    require(actor)
    access.lock_portal()
    [batch] = still_open([data["batch"]])
    batch_areas(batch)
    access.audit(actor, "academic.batch.areas", batch.pk)
    return batch


@transaction.atomic
def create_subject(actor, data):
    require(actor)
    access.lock_portal()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", data["code"]):
        raise ValidationError("Write the subject code with letters and numbers and no spaces, such as CS201.")
    # Codes that differ only in capitals would look like the same subject.
    if Subject.objects.filter(code__iexact=data["code"]).exists():
        raise ValidationError(f"There is already a subject with the code {data['code']}.")
    subject = save_record(Subject(**data))
    access.audit(actor, "academic.subject.create", subject.pk)
    return subject


def validate_membership_date(batch, at):
    if (
        not batch.period.starts
        <= at.astimezone(ZoneInfo(settings.ACADEMIC_TIME_ZONE)).date()
        <= batch.period.ends
    ):
        raise ValidationError("The membership date must fall within the target batch’s academic period.")


def sync_enrolments(membership):
    """Retain old intervals and open offerings for the new placement."""
    student = membership.student
    at = membership.starts
    eligible = (
        set(Offering.for_membership(membership).values_list("pk", flat=True))
        if membership.status in {"active", "repeat"}
        else set()
    )
    changed_after_preview = (
        Enrolment.objects.filter(student=student, starts__gt=at, cancelled_at=None)
        .filter(Q(ends=None) | Q(ends__gt=at))
        .exclude(offering_id__in=eligible)
        .exists()
    )
    if changed_after_preview:
        raise ValidationError(
            "Subject enrolments changed after the effective date. Create a new transfer preview."
        )
    active = Enrolment.objects.filter(student=student, starts__lte=at, cancelled_at=None).filter(
        Q(ends=None) | Q(ends__gt=at)
    )
    for enrolment in active:
        if enrolment.offering_id not in eligible:
            if enrolment.starts >= at:
                enrolment.cancelled_at = timezone.now()  # It would have begun at this very moment.
            else:
                enrolment.ends = at
            enrolment.save(update_fields=["ends", "cancelled_at"])
    for offering_id in eligible:
        if not active.filter(offering_id=offering_id).exists():
            Enrolment.objects.create(student=student, offering_id=offering_id, starts=at)


def still_open(chosen):
    """These batches or lab groups as they are under the lock. Somebody may have removed one meanwhile."""
    if not chosen:
        return []
    model = type(chosen[0])
    related = ("year", "period") if model is Batch else ("batch__year", "batch__period")
    found = model.objects.open().select_related(*related).in_bulk([row.pk for row in chosen])
    if any(row.pk not in found for row in chosen):
        what = "batch" if model is Batch else "lab group"
        raise ValidationError(f"Somebody removed this {what} a moment ago. Load the page again.")
    return [found[row.pk] for row in chosen]


def reduced_audience(years, batches, labs):
    """A whole year or batch already includes its descendants."""
    batches = {batch for batch in batches if batch.year not in years}
    labs = {lab for lab in labs if lab.batch not in batches and lab.batch.year not in years}
    return set(years), batches, labs


@transaction.atomic
def create_offering(actor, data):
    require(actor)
    access.lock_portal()
    period = AcademicPeriod.objects.get(pk=data["period"].pk)
    batches, years, labs = (data.get(key, []) for key in ("batches", "years", "labs"))
    if not (batches or years or labs):
        raise ValidationError("Select at least one study year, batch, or lab.")
    for groups in (batches, years, labs):
        if len(set(groups)) != len(groups):
            raise ValidationError("Choose distinct batches, years, or labs.")
    if any(batch.period_id != period.pk for batch in batches) or any(
        lab.batch.period_id != period.pk for lab in labs
    ):
        raise ValidationError("Choose distinct batches and labs from the offering’s academic period.")

    years, batches, labs = reduced_audience(years, still_open(batches), still_open(labs))
    for existing in Offering.objects.filter(subject=data["subject"], period=period).prefetch_related(
        "batches", "years", "labs"
    ):
        if (set(existing.batches.all()), set(existing.years.all()), set(existing.labs.all())) == (
            batches,
            years,
            labs,
        ):
            raise ValidationError("That subject offering already exists for this audience.")
    offering = Offering.objects.create(subject=data["subject"], period=period)
    offering.batches.set(batches)
    offering.years.set(years)
    offering.labs.set(labs)
    label = offering_name(offering)
    scope = Scope.objects.create(name=label[:120], offering=offering)
    category = Category.objects.get(name="Academics")
    Area.objects.create(name=label[:100], category=category, scope=scope)
    at = timezone.now()
    memberships = Membership.objects.filter(
        offering.membership_filter(),
        status__in=["active", "repeat"],
        student__user__is_active=True,
        cancelled_at=None,
    ).filter(Q(ends=None) | Q(ends__gt=at))
    for membership in memberships:
        starts = max(at, membership.starts)
        if membership.ends is None or membership.ends > starts:
            Enrolment.objects.create(
                student_id=membership.student_id, offering=offering, starts=starts, ends=membership.ends
            )
    access.audit(actor, "academic.offering.create", offering.pk)
    return offering


def cohort_name(admission_year):
    return f"{admission_year}–{admission_year + 4}"


def study_year_for_admission(period_start, admission_year):
    number = period_start.year - admission_year + 1
    return number if 1 <= number <= 4 else None


@transaction.atomic
def create_student(actor, data):
    from . import onboarding

    require(actor, "accounts.provision")
    state = access.lock_portal()
    [batch] = still_open([data["batch"]])
    cohort = data["admission_cohort"]
    if not batch.period.starts <= today() <= batch.period.ends:
        raise ValidationError("Choose a batch from the current academic period.")
    validate_membership_date(batch, data["starts"])
    expected_year = study_year_for_admission(batch.period.starts, cohort.admission_year)
    exception = batch.year.number != expected_year
    if exception and not data.get("placement_exception"):
        raise ValidationError(
            "Choose a batch in the study year for this admission year, or confirm a different placement."
        )
    if cohort.pk is None:  # The first student of this admission year.
        cohort, _ = AdmissionCohort.objects.get_or_create(
            admission_year=cohort.admission_year, defaults={"name": cohort.name}
        )
    user = onboarding.make_user(
        {**data, "username": onboarding.student_username(data["registration"])}, "student", state
    )
    student = save_record(Student(user=user, registration=data["registration"], admission_cohort=cohort))
    membership = Membership.objects.create(student=student, batch=batch, starts=data["starts"])
    sync_enrolments(membership)
    detail = f"Placement exception: Year {batch.year.number}" if exception else "Google-only student account"
    access.audit(actor, "student.create", student.pk, detail)
    return student


@transaction.atomic
def edit_student(actor, data):
    """Correct a student's name or roll number. Email address and batch have their own steps."""
    from . import onboarding

    require(actor, "accounts.provision")
    access.lock_portal()
    reason = access.clean_reason(data["reason"])
    student = Student.objects.select_related("user").get(pk=data["student"].pk)
    user, registration = student.user, data["registration"]
    before = [user.first_name, user.last_name, student.registration]
    if before == [data["first_name"], data["last_name"], registration]:
        return student
    if Student.objects.filter(registration__iexact=registration).exclude(pk=student.pk).exists():
        raise ValidationError("Another student already has this roll number.")
    # The hidden username is made from the roll number, so the old number must become free.
    if user.username == onboarding.student_username(student.registration):
        user.username = onboarding.student_username(registration)
    user.first_name, user.last_name = data["first_name"], data["last_name"]
    student.registration = registration
    save_record(user)
    save_record(student)
    access.audit(actor, "student.edit", student.pk, reason, {"before": before})
    return student


@transaction.atomic
def set_student_active(actor, data):
    from . import google_calendar, meetings, roster

    require(actor, "accounts.provision")
    access.lock_portal()
    student = Student.objects.select_related("user").get(pk=data["student"].pk)
    if actor.pk == student.user_id or access.is_owner(student.user):
        raise PermissionDenied("You cannot deactivate your own account.")
    if (
        not access.resolve(actor, scope=Scope.objects.get(pk=1))["bypass"]
        and access.held_assignments(student.user).exists()
    ):
        raise PermissionDenied(
            "A college-wide administrator must manage an account with delegated responsibilities."
        )
    if student.user.is_active == data["active"]:
        return student  # Somebody else did it first. A second entry would hide when the student was away.
    student.user.is_active = data["active"]
    student.user.save(update_fields=["is_active"])
    if data["active"]:
        meetings.came_back(student.user)
        google_calendar.came_back(student.user)
        # Subjects that were added meanwhile left this student out.
        roster.rebuild_enrolments([student.pk], timezone.now())
    else:
        access.sign_out_everywhere(student.user)
    access.audit(
        actor, "student.activate" if data["active"] else "student.deactivate", student.pk, data["reason"]
    )
    return student


class WrongPassword(ValidationError):
    """The current password that was typed is not the right one."""


@transaction.atomic
def change_password(user, old_password, new_password, phone=""):
    """Set a new password. Only this device stays signed in, and only this `phone` keeps notifications."""
    from .access import is_student

    if is_student(user):
        raise PermissionDenied("Students sign in with Google.")
    # The account lock also serializes duplicate first-login password changes.
    user = User.objects.select_for_update().get(pk=user.pk)
    if not user.has_usable_password():
        raise ValidationError(
            "You sign in with Google and have no password yet. To choose one, sign out and use Forgot password?"
        )
    if not user.check_password(old_password):
        raise WrongPassword("Your current password is incorrect.")
    if old_password == new_password:
        raise ValidationError("Choose a different password.")
    validate_password(new_password, user)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    AccountSecurity.objects.update_or_create(user=user, defaults={"must_change_password": False})
    Phone.objects.filter(user=user).exclude(endpoint=phone).delete()
    access.audit(user, "account.password.change", user.pk)
    return user

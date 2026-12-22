"""Academic setup services. Mutations share the roster transaction lock."""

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
        raise ValidationError("The academic period must end after it starts.")
    if AcademicPeriod.objects.filter(starts__lte=data["ends"], ends__gte=data["starts"]).exists():
        raise ValidationError("The dates overlap an existing academic period.")
    period = save_record(AcademicPeriod(**data))
    scope = Scope.objects.create(name=period.name, period=period)
    publishing_areas(scope)
    access.audit(actor, "academic.period.create", period.pk)
    return period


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
    batch_areas(data["batch"])
    access.audit(actor, "academic.batch.areas", data["batch"].pk)
    return data["batch"]


@transaction.atomic
def create_subject(actor, data):
    require(actor)
    access.lock_portal()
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


@transaction.atomic
def create_offering(actor, data):
    require(actor)
    access.lock_portal()
    period = data["period"]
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

    # A whole year or batch already includes its descendants.
    batches = {batch for batch in batches if batch.year not in years}
    labs = {lab for lab in labs if lab.batch not in batches and lab.batch.year not in years}
    years = set(years)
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


def study_year_for_admission(period_start, admission_year):
    number = period_start.year - admission_year + 1
    return number if 1 <= number <= 4 else None


@transaction.atomic
def create_student(actor, data):
    from . import onboarding

    require(actor, "accounts.provision")
    state = access.lock_portal()
    batch = data["batch"]
    cohort = data["admission_cohort"]
    today = timezone.localdate(timezone=ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    if not batch.period.starts <= today <= batch.period.ends:
        raise ValidationError("Choose a batch from the current academic period.")
    validate_membership_date(batch, data["starts"])
    expected_year = study_year_for_admission(batch.period.starts, cohort.admission_year)
    exception = batch.year.number != expected_year
    if exception and not data.get("placement_exception"):
        raise ValidationError(
            "Choose a batch in the study year for this admission year, or confirm a different placement."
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
def set_student_active(actor, data):
    require(actor, "accounts.provision")
    access.lock_portal()
    student = data["student"]
    if actor.pk == student.user_id or access.is_owner(student.user):
        raise PermissionDenied("You cannot deactivate your own account.")
    if (
        not access.resolve(actor, scope=Scope.objects.get(pk=1))["bypass"]
        and access.active_assignments(student.user).exists()
    ):
        raise PermissionDenied(
            "A college-wide administrator must manage an account with delegated responsibilities."
        )
    student.user.is_active = data["active"]
    student.user.save(update_fields=["is_active"])
    access.audit(
        actor, "student.activate" if data["active"] else "student.deactivate", student.pk, data["reason"]
    )
    return student


@transaction.atomic
def change_password(user, old_password, new_password):
    from .access import is_student

    if is_student(user):
        raise PermissionDenied("Students sign in with Google.")
    # The account lock also serializes duplicate first-login password changes.
    user = User.objects.select_for_update().get(pk=user.pk)
    if not user.check_password(old_password):
        raise ValidationError("Your current password is incorrect.")
    if old_password == new_password:
        raise ValidationError("Choose a different password.")
    validate_password(new_password, user)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    AccountSecurity.objects.update_or_create(user=user, defaults={"must_change_password": False})
    access.audit(user, "account.password.change", user.pk)
    return user

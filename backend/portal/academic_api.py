"""DRF input schemas for academic administration; permissions live in the services."""

from datetime import date
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied, ValidationError
from django.conf import settings
from django.utils import timezone
from django.db.models import Count, Prefetch, Q
from rest_framework import serializers
from rest_framework.response import Response
from . import academic, access
from .dates import sensible
from .models import (
    AcademicPeriod,
    Holiday,
    StudyYear,
    Batch,
    LabGroup,
    Membership,
    with_labs,
    AdmissionCohort,
    Subject,
    Offering,
    Student,
    Scope,
    Enrolment,
    Area,
)


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) - set(self.fields):
            raise serializers.ValidationError("Unexpected input fields.")
        values = super().to_internal_value(data)
        for field, value in values.items():
            if isinstance(value, date):  # a datetime is one too
                try:
                    sensible(value)
                except ValidationError as error:
                    raise serializers.ValidationError({field: error.messages}) from None
        return values


class PeriodInput(StrictInput):
    name = serializers.CharField(max_length=80)
    starts = serializers.DateField()
    ends = serializers.DateField()


class PeriodChangeInput(PeriodInput):
    period = serializers.PrimaryKeyRelatedField(queryset=AcademicPeriod.objects.all())


class HolidayInput(StrictInput):
    holiday = serializers.PrimaryKeyRelatedField(queryset=Holiday.objects.all(), required=False)
    name = serializers.CharField(max_length=80)
    starts = serializers.DateField()
    ends = serializers.DateField()
    tell = serializers.BooleanField(default=False)


class HolidayRemoveInput(StrictInput):
    holiday = serializers.PrimaryKeyRelatedField(queryset=Holiday.objects.all())


class HolidayDatesInput(StrictInput):
    starts = serializers.DateField()
    ends = serializers.DateField()


class YearInput(StrictInput):
    number = serializers.IntegerField(min_value=1, max_value=4)


class BatchAreasInput(StrictInput):
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.open())


class SubjectInput(StrictInput):
    name = serializers.CharField(max_length=100)
    code = serializers.CharField(max_length=30)


class OfferingInput(StrictInput):
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.all())
    period = serializers.PrimaryKeyRelatedField(queryset=AcademicPeriod.objects.all())
    batches = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.open(), many=True, required=False)
    years = serializers.PrimaryKeyRelatedField(queryset=StudyYear.objects.all(), many=True, required=False)
    labs = serializers.PrimaryKeyRelatedField(
        queryset=LabGroup.objects.open().select_related("batch"), many=True, required=False
    )


class StudentInput(StrictInput):
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, allow_blank=True, default="")
    registration = serializers.CharField(max_length=40)
    admission_cohort = serializers.PrimaryKeyRelatedField(
        queryset=AdmissionCohort.objects.all(), required=False
    )
    admission_year = serializers.IntegerField(min_value=2000, max_value=2199, required=False)
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.open())
    placement_exception = serializers.BooleanField(default=False)
    starts = serializers.DateTimeField(default=timezone.now)

    def validate(self, attrs):
        year = attrs.pop("admission_year", None)
        if (year is None) == ("admission_cohort" not in attrs):
            raise serializers.ValidationError({"admission_year": "Choose one admission year."})
        if year:
            # A year without students has no record yet. It is saved with its first student.
            attrs["admission_cohort"] = AdmissionCohort.objects.filter(
                admission_year=year
            ).first() or AdmissionCohort(admission_year=year, name=academic.cohort_name(year))
        return attrs


class StudentEditInput(StrictInput):
    student = serializers.PrimaryKeyRelatedField(queryset=Student.objects.select_related("user"))
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, allow_blank=True)
    registration = serializers.CharField(max_length=40)
    reason = serializers.CharField(max_length=500)


class StudentStatusInput(StrictInput):
    student = serializers.PrimaryKeyRelatedField(queryset=Student.objects.select_related("user"))
    active = serializers.BooleanField()
    reason = serializers.CharField(max_length=500)


class MoveCheckInput(StrictInput):
    students = serializers.ListField(
        child=serializers.IntegerField(min_value=1), min_length=1, max_length=500
    )
    status = serializers.ChoiceField(
        choices=["active", "repeat", "defer", "leave", "withdraw", "graduate"], default="active"
    )
    batch = serializers.PrimaryKeyRelatedField(
        queryset=Batch.objects.open().select_related("year", "period"), allow_null=True, default=None
    )
    lab = serializers.PrimaryKeyRelatedField(queryset=LabGroup.objects.open(), allow_null=True, default=None)
    starts = serializers.DateTimeField(allow_null=True, default=None)
    # Change the students' planned placement instead of the one they have now.
    planned = serializers.BooleanField(default=False)

    def validate(self, attrs):
        if attrs["planned"] and attrs["starts"]:
            raise serializers.ValidationError("A planned move keeps its start date.")
        return attrs


class MoveInput(MoveCheckInput):
    operation_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500)
    acknowledged = serializers.BooleanField(default=False)
    # What the person was asked to confirm. Something else may have become serious since.
    warnings = serializers.ListField(
        child=serializers.CharField(max_length=300), max_length=20, allow_null=True, default=None
    )


class UndoInput(StrictInput):
    operation_id = serializers.UUIDField()
    undoes = serializers.UUIDField()
    reason = serializers.CharField(max_length=500)


class YearBatchInput(StrictInput):
    key = serializers.CharField(max_length=40)
    year = serializers.IntegerField(min_value=1, max_value=4)
    name = serializers.CharField(max_length=40)
    capacity = serializers.IntegerField(min_value=1, max_value=2000, allow_null=True, default=None)
    labs = serializers.ListField(child=serializers.CharField(max_length=40), max_length=12)


class YearSetupInput(StrictInput):
    name = serializers.CharField(max_length=80)
    starts = serializers.DateField()
    ends = serializers.DateField()
    batches = YearBatchInput(many=True, allow_empty=False, max_length=60)
    skipped = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=500)
    # The set-up this was edited from, so that two people never overwrite each other.
    reviewed = serializers.CharField(max_length=64)


class YearStudentsInput(StrictInput):
    students = serializers.ListField(
        child=serializers.IntegerField(min_value=1), min_length=1, max_length=500
    )
    status = serializers.ChoiceField(
        choices=["default", "active", "repeat", "defer", "leave", "withdraw", "graduate"]
    )
    batch = serializers.CharField(max_length=40, allow_null=True, default=None)
    lab = serializers.CharField(max_length=40, allow_null=True, default=None)


class YearConfirmInput(StrictInput):
    id = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=500)
    reviewed = serializers.DictField(child=serializers.CharField(max_length=64))


class BatchAddInput(StrictInput):
    period = serializers.PrimaryKeyRelatedField(queryset=AcademicPeriod.objects.all())
    year = serializers.IntegerField(min_value=1, max_value=4)
    name = serializers.CharField(max_length=40)
    capacity = serializers.IntegerField(min_value=1, max_value=2000, allow_null=True, default=None)
    labs = serializers.ListField(child=serializers.CharField(max_length=40), max_length=12, default=list)


class BatchEditInput(StrictInput):
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.open().select_related("year", "period"))
    name = serializers.CharField(max_length=40)
    capacity = serializers.IntegerField(min_value=1, max_value=2000, allow_null=True)


class LabInput(StrictInput):
    id = serializers.IntegerField(min_value=1, allow_null=True)
    name = serializers.CharField(max_length=40)


class RemovedLabInput(StrictInput):
    id = serializers.IntegerField(min_value=1)
    # The name of the lab its students join, or null for none.
    to = serializers.CharField(max_length=40, allow_null=True)


class LabsInput(StrictInput):
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.open().select_related("year", "period"))
    labs = LabInput(many=True, max_length=12)
    removed = RemovedLabInput(many=True, max_length=12)
    split = serializers.ChoiceField(choices=["everyone", "unassigned", "none"])
    reviewed = serializers.CharField(max_length=64, allow_null=True, default=None)


class BatchRemoveInput(StrictInput):
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.open().select_related("year", "period"))
    reason = serializers.CharField(max_length=500, allow_null=True, default=None)


class PasswordInput(StrictInput):
    current_password = serializers.CharField(trim_whitespace=False, max_length=128)
    new_password = serializers.CharField(trim_whitespace=False, min_length=12, max_length=128)
    # The address of the phone in use, which keeps its notifications.
    phone = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


ACTIONS = {
    "periods": (PeriodInput, academic.create_period),
    "period-change": (PeriodChangeInput, academic.change_period),
    "holidays": (HolidayInput, academic.save_holiday),
    "holiday-remove": (HolidayRemoveInput, academic.remove_holiday),
    "years": (YearInput, academic.create_year),
    "batch-areas": (BatchAreasInput, academic.enable_batch_areas),
    "subjects": (SubjectInput, academic.create_subject),
    "offerings": (OfferingInput, academic.create_offering),
    "students": (StudentInput, academic.create_student),
    "student-edit": (StudentEditInput, academic.edit_student),
    "student-status": (StudentStatusInput, academic.set_student_active),
}
CREATES = {"periods", "years", "subjects", "offerings", "students"}


def holiday_classes(request):
    """How many classes a holiday on these dates hides, while staff choose them."""
    academic.require(request.user)
    parsed = HolidayDatesInput(data=dict(request.query_params.items()))
    parsed.is_valid(raise_exception=True)
    starts, ends = parsed.validated_data["starts"], parsed.validated_data["ends"]
    if not 0 <= (ends - starts).days < academic.HOLIDAY_DAYS:
        return Response({"classes": None})
    return Response({"classes": academic.classes_on(starts, ends)})


def mutate(request, action):
    if action not in ACTIONS:
        return Response({"detail": "Academic action not found."}, status=404)
    academic.require(
        request.user,
        "accounts.provision"
        if action in {"students", "student-edit", "student-status"}
        else "academic.manage",
    )
    serializer, handler = ACTIONS[action]
    parsed = serializer(data=request.data)
    parsed.is_valid(raise_exception=True)
    result = handler(request.user, parsed.validated_data)
    return Response({"id": result.pk}, status=201 if action in CREATES else 200)


def admission_years(period):
    """Every admission year with students, and those of the current study years, newest first."""
    names = dict(AdmissionCohort.objects.values_list("admission_year", "name"))
    if period:
        for number in StudyYear.objects.values_list("number", flat=True):
            year = period["starts"].year - number + 1
            names.setdefault(year, academic.cohort_name(year))
    return [
        {
            "year": year,
            "name": names[year],
            "study_year": academic.study_year_for_admission(period["starts"], year) if period else None,
        }
        for year in sorted(names, reverse=True)
    ]


def metadata(user):
    permissions = access.resolve(user, scope=Scope.objects.get(pk=1))["permissions"]
    if not {
        "academic.manage",
        "accounts.provision",
        "accounts.recover",
        "accounts.domains",
        "roster.manage",
    }.intersection(permissions):
        raise PermissionDenied("Academic administration permission is required.")
    students = []
    if {"accounts.provision", "accounts.recover", "roster.manage"}.intersection(permissions):
        now = timezone.now()
        placements = Membership.objects.select_related(
            "batch__period", "batch__year", "cancelled_by"
        ).order_by("-starts")
        for student in (
            Student.objects.select_related("user", "admission_cohort")
            .prefetch_related(Prefetch("membership_set", placements))
            .order_by("registration")
        ):
            history = student.membership_set.all()
            membership = next(
                (
                    m
                    for m in history
                    if m.starts <= now and not m.cancelled_at and (m.ends is None or m.ends > now)
                ),
                None,
            )
            students.append(
                {
                    "id": student.pk,
                    "user_id": student.user_id,
                    "username": student.user.username,
                    "name": student.user.get_full_name(),
                    "first_name": student.user.first_name,
                    "last_name": student.user.last_name,
                    "registration": student.registration,
                    "email": student.user.email,
                    "cohort": student.admission_cohort.name,
                    "active": student.user.is_active,
                    "batch": str(membership.batch) if membership else None,
                    "batch_id": membership.batch_id if membership else None,
                    "status": membership.status if membership else None,
                    "history": [
                        {
                            "id": m.pk,
                            "cancelled_at": m.cancelled_at.isoformat() if m.cancelled_at else None,
                            "correction_reason": m.cancelled_by.reason if m.cancelled_by else None,
                            "batch": str(m.batch),
                            "starts": m.starts.isoformat(),
                            "ends": m.ends.isoformat() if m.ends else None,
                            "status": m.status,
                        }
                        for m in history
                    ],
                }
            )
    batch_areas, offering_areas = {}, {}
    for area in Area.objects.order_by("pk").values(
        "id", "category__name", "scope__batch_id", "scope__offering_id"
    ):
        batch, offering = area.pop("scope__batch_id"), area.pop("scope__offering_id")
        batch_areas.setdefault(batch, []).append(area)
        offering_areas.setdefault(offering, area["id"])
    now = timezone.now()
    enrolled = dict(
        Enrolment.objects.filter(
            Q(ends=None) | Q(ends__gt=now),
            starts__lte=now,
            cancelled_at=None,
            student__user__is_active=True,
        )
        .values_list("offering_id")
        .annotate(Count("pk"))
    )
    today = timezone.localdate(timezone=ZoneInfo(settings.ACADEMIC_TIME_ZONE))
    periods = list(AcademicPeriod.objects.order_by("-starts").values("id", "name", "starts", "ends"))
    current_period = next((period for period in periods if period["starts"] <= today <= period["ends"]), None)
    return {
        "time_zone": settings.ACADEMIC_TIME_ZONE,
        "calendar_date": today,
        "current_period_id": current_period["id"] if current_period else None,
        "years": list(StudyYear.objects.order_by("number").values("id", "number")),
        "periods": periods,
        # This year's holidays and later ones, first to last.
        "holidays": [
            {
                "id": holiday.pk,
                "name": holiday.name,
                "starts": holiday.starts,
                "ends": holiday.ends,
                "told": holiday.told,
            }
            for holiday in Holiday.objects.filter(
                ends__gte=current_period["starts"] if current_period else today
            ).select_related("post")
        ],
        "can_announce": "academic.manage" in permissions and academic.may_announce(user),
        "batches": [
            {
                "id": b.pk,
                "name": b.name,
                "label": str(b),
                "year": b.year_id,
                "period": b.period_id,
                "labs": [{"id": lab.pk, "name": lab.name} for lab in b.lab_groups.all()],
                "area_count": len(batch_areas.get(b.pk, [])),
                "areas": batch_areas.get(b.pk, []),
            }
            for b in Batch.objects.open()
            .select_related("year", "period")
            .prefetch_related(with_labs())
            .order_by("-period__starts", "year__number", "name")
        ],
        "admission_years": admission_years(current_period),
        "subjects": list(Subject.objects.order_by("code").values("id", "name", "code")),
        "offerings": [
            {
                "id": o.pk,
                "subject": o.subject_id,
                "area_id": offering_areas.get(o.pk),
                "period": o.period_id,
                "audience": o.audience_labels(),
                "enrolled": enrolled.get(o.pk, 0),
            }
            for o in Offering.objects.prefetch_related("batches__year", "years", "labs__batch__year")
            if o.audience_labels()  # Nobody has a subject whose batches and labs were all removed.
        ],
        "students": students,
    }

import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

USER = settings.AUTH_USER_MODEL


class AcademicPeriod(models.Model):
    name = models.CharField(max_length=80, unique=True)
    starts = models.DateField()
    ends = models.DateField()

    def __str__(self):
        return self.name


class Holiday(models.Model):
    """Days without classes for the whole college. The classes stay stored, and only stop showing."""

    name = models.CharField(max_length=80)
    starts = models.DateField()
    ends = models.DateField()
    # The announcement that told students, if staff chose to tell them.
    post = models.ForeignKey(
        "ContentItem", null=True, blank=True, editable=False, related_name="+", on_delete=models.PROTECT
    )

    class Meta:
        ordering = ["starts"]
        constraints = [
            models.CheckConstraint(condition=Q(ends__gte=models.F("starts")), name="holiday_in_order")
        ]

    @property
    def told(self):
        """Whether an announcement about it is up, so that it has to follow every change."""
        return bool(self.post_id and not self.post.withdrawn)

    @property
    def facts(self):
        """What its announcement tells students."""
        return [self.name, self.starts.isoformat(), self.ends.isoformat()]


class StudyYear(models.Model):
    number = models.PositiveSmallIntegerField(unique=True)

    def __str__(self):
        return f"Year {self.number}"


class Archivable(models.QuerySet):
    def open(self):
        """Leave out what staff removed. Archived records stay only for history."""
        return self.filter(archived_at=None)


class Batch(models.Model):
    capacity = models.PositiveIntegerField(null=True, blank=True)
    name = models.CharField(max_length=40)
    year = models.ForeignKey(StudyYear, on_delete=models.PROTECT)
    period = models.ForeignKey(AcademicPeriod, on_delete=models.PROTECT)
    archived_at = models.DateTimeField(null=True, blank=True)

    objects = Archivable.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["name", "year", "period"], condition=Q(archived_at=None), name="unique_batch"
            )
        ]

    def __str__(self):
        return f"{self.period} · {self.year} · {self.name}"


class LabGroup(models.Model):
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="lab_groups")
    name = models.CharField(max_length=40)
    archived_at = models.DateTimeField(null=True, blank=True)

    objects = Archivable.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "name"], condition=Q(archived_at=None), name="unique_batch_lab"
            )
        ]


def with_labs():
    """Prefetch a batch's lab groups without the archived ones."""
    return models.Prefetch("lab_groups", queryset=LabGroup.objects.open())


class Minor(models.Model):
    name = models.CharField(max_length=100, unique=True)


class MinorGroup(models.Model):
    minor = models.ForeignKey(Minor, on_delete=models.PROTECT, related_name="groups")
    name = models.CharField(max_length=40)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["minor", "name"], name="unique_minor_group")]


class AdmissionCohort(models.Model):
    admission_year = models.PositiveSmallIntegerField(unique=True)
    name = models.CharField(max_length=40, unique=True)


class Subject(models.Model):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=30, unique=True)


class Student(models.Model):
    user = models.OneToOneField(USER, on_delete=models.PROTECT)
    registration = models.CharField(max_length=40, unique=True)
    admission_cohort = models.ForeignKey(AdmissionCohort, on_delete=models.PROTECT)
    degree = models.CharField(max_length=30, default="B.Tech CSIM", editable=False)


class AccountSecurity(models.Model):
    user = models.OneToOneField(USER, on_delete=models.CASCADE)
    must_change_password = models.BooleanField(default=True)


class Membership(models.Model):
    lab_group = models.ForeignKey(LabGroup, null=True, blank=True, on_delete=models.PROTECT)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    roster_operation = models.ForeignKey("RosterOperation", null=True, blank=True, on_delete=models.PROTECT)
    # The undo, or the changed plan, that cancelled this placement before it started.
    cancelled_by = models.ForeignKey(
        "RosterOperation", null=True, blank=True, related_name="cancelled", on_delete=models.PROTECT
    )
    student = models.ForeignKey(Student, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    starts = models.DateTimeField()
    ends = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=15,
        choices=[(x, x) for x in ["active", "repeat", "defer", "leave", "withdraw", "graduate"]],
        default="active",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(ends__isnull=True) | Q(ends__gt=models.F("starts")),
                name="membership_positive_interval",
            )
        ]


class MinorPlacement(models.Model):
    student = models.ForeignKey(Student, on_delete=models.PROTECT)
    minor = models.ForeignKey(Minor, on_delete=models.PROTECT)
    group = models.ForeignKey(MinorGroup, null=True, blank=True, on_delete=models.PROTECT)
    starts = models.DateTimeField()
    ends = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(ends__isnull=True) | Q(ends__gt=models.F("starts")),
                name="minor_placement_positive_interval",
            ),
            models.UniqueConstraint(fields=["student", "starts"], name="unique_minor_placement_start"),
        ]


class GroupSetupPreview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(USER, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    inputs = models.JSONField()
    result = models.JSONField()
    confirmed = models.BooleanField(default=False)


class Offering(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    period = models.ForeignKey(AcademicPeriod, on_delete=models.PROTECT)
    batches = models.ManyToManyField(Batch, blank=True)
    years = models.ManyToManyField(StudyYear, blank=True)
    labs = models.ManyToManyField(LabGroup, blank=True)

    def membership_filter(self):
        return Q(batch__period_id=self.period_id) & (
            Q(batch__year__in=self.years.all())
            | Q(batch__in=self.batches.all())
            | Q(lab_group__in=self.labs.all())
        )

    @classmethod
    def for_membership(cls, membership):
        target = Q(years=membership.batch.year_id) | Q(batches=membership.batch_id)
        if membership.lab_group_id:
            target |= Q(labs=membership.lab_group_id)
        return cls.objects.filter(target, period_id=membership.batch.period_id).distinct()

    def audience_labels(self):
        return [
            *(f"Year {year.number} · All batches" for year in self.years.all()),
            *(
                f"Year {batch.year.number} · {batch.name}"
                for batch in self.batches.all()
                if not batch.archived_at
            ),
            *(
                f"Year {lab.batch.year.number} · {lab.batch.name} · {lab.name}"
                for lab in self.labs.all()
                if not lab.archived_at
            ),
        ]


class Enrolment(models.Model):
    cancelled_at = models.DateTimeField(null=True, blank=True)
    student = models.ForeignKey(Student, on_delete=models.PROTECT)
    offering = models.ForeignKey(Offering, on_delete=models.PROTECT)
    starts = models.DateTimeField()
    ends = models.DateTimeField(null=True, blank=True)


class Scope(models.Model):
    name = models.CharField(max_length=120)
    period = models.ForeignKey(AcademicPeriod, null=True, blank=True, on_delete=models.PROTECT)
    year = models.ForeignKey(StudyYear, null=True, blank=True, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT)
    offering = models.ForeignKey(Offering, null=True, blank=True, on_delete=models.PROTECT)

    def __str__(self):
        return self.name


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    notification_rule = models.CharField(
        max_length=12, choices=[(x, x) for x in ["inherit", "forced", "choice", "optional"]], default="choice"
    )

    def __str__(self):
        return self.name


class Area(models.Model):
    name = models.CharField(max_length=100)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    synced = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class Role(models.Model):
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    rank = models.PositiveIntegerField(default=1)
    capabilities = models.JSONField(default=list, blank=True)
    google_required = models.BooleanField(default=False)
    # Deleted roles that people held are archived so assignment history keeps its role.
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                condition=Q(archived_at=None),
                name="role_name_once",
                violation_error_message="There is already a role with this name.",
            )
        ]


class Assignment(models.Model):
    user = models.ForeignKey(USER, on_delete=models.PROTECT)
    role = models.ForeignKey(Role, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    starts = models.DateTimeField(default=timezone.now)
    ends = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(USER, related_name="assigned_roles", on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    revoked_at = models.DateTimeField(null=True, blank=True)


class Overwrite(models.Model):
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.CASCADE)
    area = models.ForeignKey(Area, null=True, blank=True, on_delete=models.CASCADE)
    role = models.ForeignKey(Role, null=True, blank=True, on_delete=models.CASCADE)
    member = models.ForeignKey(USER, null=True, blank=True, on_delete=models.CASCADE)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    allows = models.JSONField(default=list)
    denies = models.JSONField(default=list)
    expires = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(category__isnull=False, area__isnull=True)
                    | Q(category__isnull=True, area__isnull=False)
                ),
                name="overwrite_one_container",
            ),
            models.CheckConstraint(
                condition=~Q(role__isnull=False, member__isnull=False), name="overwrite_one_subject"
            ),
        ]


def default_student_domains():
    return ["adypu.edu.in"]


def default_management_domains():
    return ["newtonschool.co"]


class PortalState(models.Model):
    owner = models.OneToOneField(USER, on_delete=models.PROTECT)
    student_domains = models.JSONField(default=default_student_domains)
    management_domains = models.JSONField(default=default_management_domains)


class StudentRecovery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(USER, on_delete=models.PROTECT)
    issued_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="issued_student_recoveries")
    email = models.EmailField()
    expires = models.DateTimeField()
    redeemed_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)


class GoogleSignInAttempt(models.Model):
    state_hash = models.CharField(max_length=64, primary_key=True)
    session_hash = models.CharField(max_length=64)
    expires = models.DateTimeField()


class Audit(models.Model):
    actor = models.ForeignKey(USER, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=80)
    target = models.CharField(max_length=100)
    reason = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    at = models.DateTimeField(default=timezone.now)


class RosterOperation(models.Model):
    id = models.UUIDField(primary_key=True)
    actor = models.ForeignKey(USER, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=[(x, x) for x in ["move", "year", "undo"]], default="move")
    reason = models.CharField(max_length=500, blank=True)
    undoes = models.ForeignKey(
        "self", null=True, blank=True, related_name="undone_by", on_delete=models.PROTECT
    )
    payload = models.JSONField()
    confirmed = models.BooleanField(default=False)
    created = models.DateTimeField(default=timezone.now)


class YearChange(models.Model):
    """A saved plan for moving the college into its next academic year. At most one is being prepared."""

    author = models.ForeignKey(USER, on_delete=models.PROTECT)
    state = models.CharField(
        max_length=10, choices=[(x, x) for x in ["draft", "confirmed", "discarded"]], default="draft"
    )
    source = models.ForeignKey(AcademicPeriod, related_name="+", on_delete=models.PROTECT)
    # Set when the next academic period already exists, and on confirmation.
    target = models.ForeignKey(AcademicPeriod, null=True, related_name="+", on_delete=models.PROTECT)
    name = models.CharField(max_length=80)
    starts = models.DateField()
    ends = models.DateField()
    batches = models.JSONField(default=list)
    # Subjects of this year that staff chose not to copy. One added later is copied unless they say so.
    skipped = models.JSONField(default=list)
    exceptions = models.JSONField(default=dict)
    operation = models.OneToOneField(RosterOperation, null=True, on_delete=models.PROTECT)
    created = models.DateTimeField(default=timezone.now)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["state"], condition=Q(state="draft"), name="one_year_change_draft"
            )
        ]


class AnnouncementTopic(models.Model):
    """A category staff can put on announcements, policies, or both."""

    class Usage(models.TextChoices):
        ANNOUNCEMENTS = "announcements", "Announcements"
        POLICIES = "policies", "Policies"
        BOTH = "both", "Announcements and policies"

    slug = models.SlugField(max_length=80, unique=True, allow_unicode=True)
    label = models.CharField(max_length=60)
    usage = models.CharField(max_length=13, choices=Usage, default=Usage.ANNOUNCEMENTS)

    def supports(self, kind):
        own = {"general": self.Usage.ANNOUNCEMENTS, "policy": self.Usage.POLICIES}.get(kind)
        return own is not None and self.usage in (own, self.Usage.BOTH)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(models.functions.Lower("label"), name="unique_announcement_topic_label")
        ]


class ContentItem(models.Model):
    title = models.CharField(max_length=200)
    kind = models.CharField(
        max_length=20,
        choices=[(x, x) for x in ["general", "subject", "exam", "policy", "timetable", "meeting"]],
    )
    area = models.ForeignKey(Area, on_delete=models.PROTECT)
    withdrawn = models.BooleanField(default=False)
    audience_keys = models.JSONField(default=list, blank=True)
    audience_label = models.CharField(max_length=500, blank=True)
    # For the announcement of a holiday: the name, first and last day it tells, also once that is removed.
    holiday = models.JSONField(null=True, blank=True, editable=False)


class Revision(models.Model):
    class Icon(models.TextChoices):
        """The picture beside an announcement. Drawn in frontend/components/post-icon.tsx."""

        ANNOUNCEMENT = "announcement", "Announcement"
        LAB = "lab", "Lab"
        EXAM = "exam", "Exam"
        POLICY = "policy", "Policy"
        LIBRARY = "library", "Library"
        SUBJECT = "subject", "Subject"
        CALENDAR = "calendar", "Date or timetable"
        HOLIDAY = "holiday", "Holiday"
        SPORT = "sport", "Sports"
        AWARD = "award", "Result or award"
        TRANSPORT = "transport", "Transport"
        FOOD = "food", "Food and mess"
        HOSTEL = "hostel", "Hostel"
        FEES = "fees", "Fees"
        COMPUTER = "computer", "Computers and Wi-Fi"
        HEALTH = "health", "Health"
        EVENT = "event", "Event"
        PLACEMENT = "placement", "Placement"
        IMPORTANT = "important", "Important"
        FORM = "form", "Form"

    item = models.ForeignKey(ContentItem, related_name="revisions", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    body = models.TextField()
    topics = models.JSONField(default=list, blank=True)
    links = models.JSONField(default=list, blank=True)
    action_label = models.CharField(max_length=80, blank=True)
    action_url = models.URLField(max_length=2000, blank=True)
    reminder_of = models.ForeignKey(
        ContentItem, null=True, blank=True, on_delete=models.PROTECT, related_name="reminder_revisions"
    )
    announce = models.BooleanField(default=False)
    author = models.ForeignKey(USER, related_name="authored", on_delete=models.PROTECT)
    # The published version whose text this one started from.
    base = models.ForeignKey(
        "self", null=True, blank=True, editable=False, related_name="+", on_delete=models.PROTECT
    )
    summary = models.CharField(max_length=500)
    # Policies only: one line that says what the policy is about, shown under its title in lists.
    description = models.CharField(max_length=140, blank=True)
    # Announcements, subject updates and exam notices only. Without a choice, a post uses the icon of its kind.
    icon = models.CharField(max_length=20, choices=Icon.choices, blank=True)
    # A dropped version was published, but another one took its place before it started.
    state = models.CharField(
        max_length=12,
        choices=[(x, x) for x in ["draft", "review", "approved", "published", "dropped"]],
        default="draft",
    )
    # Empty while nobody chose a start: publishing it sets the time then.
    effective_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    # What recipients are asked to do. See post_requests.py.
    acknowledgement = models.BooleanField(default=False)
    question = models.CharField(max_length=300, blank=True)
    options = models.JSONField(default=list, blank=True)
    form = models.ForeignKey("Form", null=True, blank=True, on_delete=models.PROTECT, related_name="asked_by")
    poll = models.ForeignKey("Poll", null=True, blank=True, on_delete=models.PROTECT, related_name="asked_by")
    open_link = models.BooleanField(default=False)
    open_file = models.BooleanField(default=False)
    deadline = models.DateTimeField(null=True, blank=True)
    mandatory = models.BooleanField(default=False)
    mandatory_reason = models.CharField(max_length=500, blank=True)
    resolved_rule = models.CharField(max_length=12, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "number"], name="unique_revision_number")]


class Approval(models.Model):
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT)
    approver = models.ForeignKey(USER, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    at = models.DateTimeField(default=timezone.now)


class Recipient(models.Model):
    revision = models.ForeignKey(Revision, related_name="recipients", on_delete=models.PROTECT)
    user = models.ForeignKey(USER, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, null=True, on_delete=models.PROTECT)
    inbox = models.BooleanField(default=True)
    # Set only for a student who joined after publication.
    added_at = models.DateTimeField(null=True)
    opened_at = models.DateTimeField(null=True)
    # When the student last opened it or marked it as read. Only the inbox uses this: marking a post
    # as read is not opening it, so reports count opened_at.
    read_at = models.DateTimeField(null=True)
    acknowledged_at = models.DateTimeField(null=True)
    # Kept only when the post asks for it. Opening is not proof of reading.
    link_opened_at = models.DateTimeField(null=True)
    file_opened_at = models.DateTimeField(null=True)
    exempt_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "user"], name="unique_recipient")]


class Reply(models.Model):
    """A recipient's answer to the post's own question: one of its options, or their own words."""

    recipient = models.OneToOneField(Recipient, related_name="reply", on_delete=models.PROTECT)
    choice = models.PositiveSmallIntegerField(null=True)
    text = models.CharField(max_length=500, blank=True)
    at = models.DateTimeField(default=timezone.now)
    changed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(choice__isnull=False, text="") | (Q(choice__isnull=True) & ~Q(text="")),
                name="reply_is_choice_or_text",
            )
        ]


class Reminder(models.Model):
    """One reminder about a published version, sent to the students who still had to act on it."""

    class Kind(models.TextChoices):
        STAFF = "staff", "Sent by staff"
        DUE = "due", "Day before the deadline"
        LATE = "late", "After the deadline"
        WEEKLY = "weekly", "Weekly, no deadline"

    revision = models.ForeignKey(Revision, related_name="reminders", on_delete=models.PROTECT)
    kind = models.CharField(max_length=6, choices=Kind)
    sent_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT)
    note = models.CharField(max_length=300, blank=True)
    # The deadline an automatic reminder was about. A form or poll keeps its own.
    deadline = models.DateTimeField(null=True, blank=True)
    at = models.DateTimeField(default=timezone.now)
    recipients = models.ManyToManyField(Recipient, related_name="reminders")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kind="staff", sent_by__isnull=False)
                | (~Q(kind="staff") & Q(sent_by__isnull=True)),
                name="staff_reminder_has_sender",
            )
        ]


class PublicView(models.Model):
    revision = models.OneToOneField(Revision, on_delete=models.PROTECT)
    count = models.PositiveBigIntegerField(default=0)


class Preference(models.Model):
    user = models.ForeignKey(USER, on_delete=models.CASCADE)
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    inbox = models.BooleanField(default=True)
    email = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "category"], name="unique_preference")]


class Phone(models.Model):
    """A phone or computer that shows notifications. Its address lets anyone who has it send to it: keep it private."""

    user = models.ForeignKey(USER, on_delete=models.CASCADE)
    endpoint = models.CharField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=100)
    auth = models.CharField(max_length=40)
    added_at = models.DateTimeField(default=timezone.now)


class Outbox(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "email"
        PHONE = "phone"

    recipient = models.ForeignKey(Recipient, on_delete=models.PROTECT)
    channel = models.CharField(max_length=5, choices=Channel, default=Channel.EMAIL)
    reason = models.CharField(max_length=80, default="publication")
    status = models.CharField(max_length=12, default="queued")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["recipient", "reason", "channel"], name="unique_delivery")
        ]
        # Almost every row is sent. The few others are looked for with each message that goes out.
        indexes = [
            models.Index(fields=["status", "id"], condition=~Q(status="sent"), name="unsent_delivery"),
            # Not `status__in`: PostgreSQL words that rule anew when a backup is restored, and then
            # `check_tables` would take the tables for those of another version.
            models.Index(
                fields=["id"], condition=Q(status="queued") | Q(status="retry"), name="next_delivery"
            ),
        ]


class DeliveryAttempt(models.Model):
    outbox = models.ForeignKey(Outbox, on_delete=models.PROTECT)
    at = models.DateTimeField(default=timezone.now)
    outcome = models.CharField(max_length=15)
    detail = models.CharField(max_length=200, blank=True)


class ScanOverrideAlert(models.Model):
    """Staff email sent when an announcement is published with an attachment that skipped scanning."""

    revision = models.ForeignKey(Revision, related_name="scan_alerts", on_delete=models.PROTECT)
    user = models.ForeignKey(USER, on_delete=models.PROTECT)
    published_by = models.ForeignKey(USER, related_name="+", on_delete=models.PROTECT)
    queued_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=12, default="queued")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "user"], name="one_scan_alert")]


class Form(models.Model):
    title = models.CharField(max_length=200)
    area = models.ForeignKey(Area, on_delete=models.PROTECT)
    author = models.ForeignKey(USER, on_delete=models.PROTECT)
    audience_keys = models.JSONField(default=list, blank=True)
    audience_label = models.CharField(max_length=500, blank=True)


class FormVersion(models.Model):
    form = models.ForeignKey(Form, related_name="versions", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=200, blank=True, default="")
    # What the form is for, in one or two sentences above its questions.
    description = models.CharField(max_length=500, blank=True)
    icon = models.CharField(max_length=20, choices=Revision.Icon.choices, default=Revision.Icon.FORM)
    schema = models.JSONField()
    published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField()
    editable = models.BooleanField(default=False)
    audience = models.ManyToManyField(USER, related_name="eligible_forms")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["form", "number"], name="unique_form_version")]

    def save(self, *args, **kwargs):
        if self.published and not self.published_at:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)

    @property
    def replaced(self):
        """Whether a newer version of the form is out, so that nobody can answer this one any more."""
        return FormVersion.objects.filter(form=self.form_id, published=True, number__gt=self.number).exists()


class Submission(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey(FormVersion, on_delete=models.PROTECT)
    user = models.ForeignKey(USER, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["version", "user"], name="one_form_response")]


class SubmissionRevision(models.Model):
    submission = models.ForeignKey(Submission, related_name="revisions", on_delete=models.PROTECT)
    data = models.JSONField()
    at = models.DateTimeField(default=timezone.now)


class Upload(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(USER, on_delete=models.PROTECT)
    filename = models.CharField(max_length=150)
    mime = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    scan = models.CharField(max_length=15, default="quarantined")
    scan_detail = models.CharField(max_length=200, blank=True)
    scan_attempts = models.PositiveSmallIntegerField(default=0)
    scan_started = models.DateTimeField(null=True)
    next_scan = models.DateTimeField(default=timezone.now)
    scanned_at = models.DateTimeField(null=True)
    removed_at = models.DateTimeField(null=True)
    revision = models.ForeignKey(
        Revision, null=True, blank=True, related_name="attachments", on_delete=models.PROTECT
    )
    form_version = models.ForeignKey(FormVersion, null=True, blank=True, on_delete=models.PROTECT)
    submission = models.ForeignKey(Submission, null=True, blank=True, on_delete=models.PROTECT)
    public = models.BooleanField(default=False)
    alt = models.CharField(max_length=200, blank=True)
    added_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["added_at", "pk"]


class Poll(models.Model):
    title = models.CharField(max_length=200)
    area = models.ForeignKey(Area, on_delete=models.PROTECT)
    author = models.ForeignKey(USER, on_delete=models.PROTECT)
    audience_keys = models.JSONField(default=list, blank=True)
    audience_label = models.CharField(max_length=500, blank=True)
    mode = models.CharField(
        max_length=12, choices=[("identified", "Identified"), ("anonymous", "Anonymous answers")]
    )
    options = models.JSONField()
    opened = models.BooleanField(default=False)
    deadline = models.DateTimeField()
    threshold = models.PositiveSmallIntegerField(default=5)
    audience = models.ManyToManyField(USER, related_name="eligible_polls")
    operation = models.UUIDField(null=True, unique=True)


class Participation(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.PROTECT)
    user = models.ForeignKey(USER, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["poll", "user"], name="one_poll_participation")]


class IdentifiedAnswer(models.Model):
    participation = models.OneToOneField(Participation, on_delete=models.PROTECT)
    choice = models.PositiveSmallIntegerField()


class AnonymousAnswer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poll = models.ForeignKey(Poll, on_delete=models.PROTECT)
    choice = models.PositiveSmallIntegerField()


class GoogleIdentity(models.Model):
    user = models.OneToOneField(USER, on_delete=models.PROTECT)
    subject = models.CharField(max_length=200, unique=True)


class FormerGoogleIdentity(models.Model):
    """A Google account that somebody used before. The attendance of older calls still names it."""

    user = models.ForeignKey(USER, on_delete=models.CASCADE)
    subject = models.CharField(max_length=200, unique=True)


class MeetAccount(models.Model):
    """The Google account that makes the college's Meet links.

    One is in use. One that was used before stays for the attendance of its meetings. A removed account
    keeps its row, because meetings point to it, but no permission.
    """

    subject = models.CharField(max_length=200, unique=True)
    email = models.EmailField()
    token_ciphertext = models.TextField(blank=True)
    # Google does not say which plan an account has, so staff enter how many people one call takes.
    capacity = models.PositiveIntegerField(default=100)
    current = models.BooleanField(default=False)
    connected_by = models.ForeignKey(USER, on_delete=models.PROTECT)
    connected_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["current"], condition=Q(current=True), name="one_current_meet_account"
            )
        ]


class Meeting(models.Model):
    title = models.CharField(max_length=200)
    area = models.ForeignKey(Area, on_delete=models.PROTECT)
    organizer = models.ForeignKey(USER, on_delete=models.PROTECT)
    audience_keys = models.JSONField(default=list, blank=True)
    audience_label = models.CharField(max_length=500, blank=True)
    starts = models.DateTimeField()
    space = models.CharField(max_length=200, blank=True)
    join_uri = models.URLField(blank=True)
    status = models.CharField(max_length=20, default="unavailable")
    error = models.CharField(max_length=300, blank=True)
    operation = models.UUIDField(null=True, unique=True)
    request_fingerprint = models.CharField(max_length=64, blank=True)
    creation_mode = models.CharField(max_length=12, default="link")
    # The Google account that made the link. A link that staff typed in has none.
    account = models.ForeignKey(MeetAccount, null=True, blank=True, on_delete=models.PROTECT)
    # Who gets in without asking: "open" is anyone with the link, "invited" only the audience.
    entry = models.CharField(max_length=8, default="open")
    # The calls of one divided meeting share this. Each has its own students, link and message.
    group = models.UUIDField(null=True, blank=True, db_index=True)
    minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    audience = models.ManyToManyField(USER, related_name="meeting_audience", blank=True)
    audience_snapshotted = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=500, blank=True)
    # What the invited people have in their inbox about it. Every message is a version of this.
    notice = models.OneToOneField(ContentItem, null=True, blank=True, on_delete=models.PROTECT)


class MeetGuest(models.Model):
    """Someone on a call's guest list at Google, who gets in without asking."""

    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="guests")
    user = models.ForeignKey(USER, on_delete=models.PROTECT)
    cohost = models.BooleanField(default=False)
    status = models.CharField(max_length=8, default="waiting")  # waiting, added or refused
    tried_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["meeting", "user"], name="unique_meet_guest")]


class Conference(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.PROTECT)
    resource = models.CharField(max_length=200, unique=True)
    status = models.CharField(max_length=20, default="unavailable")
    imported_at = models.DateTimeField(null=True)
    starts = models.DateTimeField(null=True)
    ends = models.DateTimeField(null=True)


class AttendanceSession(models.Model):
    conference = models.ForeignKey(Conference, on_delete=models.PROTECT)
    resource = models.CharField(max_length=250, unique=True)
    google_subject = models.CharField(max_length=200, blank=True)
    display_name = models.CharField(max_length=200)
    starts = models.DateTimeField()
    ends = models.DateTimeField()


class AccountMail(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(USER, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(
        USER, null=True, related_name="requested_account_mail", on_delete=models.PROTECT
    )
    purpose = models.CharField(
        max_length=10,
        choices=[("invite", "invite"), ("reset", "reset"), ("recovery", "recovery"), ("welcome", "welcome")],
    )
    recovery = models.OneToOneField(StudentRecovery, null=True, on_delete=models.PROTECT)
    credential_stamp = models.CharField(max_length=64)
    status = models.CharField(max_length=10, default="queued")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    error = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(default=timezone.now)


class AuthRateLimit(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    starts = models.DateTimeField(default=timezone.now)
    count = models.PositiveIntegerField(default=0)


class GuestViewDaily(models.Model):
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT)
    day = models.DateField()
    views = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "day"], name="guest_view_revision_day")]


class MeetAuthorization(models.Model):
    state_hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(USER, on_delete=models.CASCADE)
    session_hash = models.CharField(max_length=64)
    verifier_ciphertext = models.TextField()
    purpose = models.CharField(max_length=12)
    expires = models.DateTimeField()


class MeetJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    meeting = models.ForeignKey(Meeting, on_delete=models.PROTECT)
    conference = models.ForeignKey(Conference, null=True, on_delete=models.PROTECT)
    actor = models.ForeignKey(USER, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12)
    request_fingerprint = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=12, default="queued")
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    started = models.DateTimeField(null=True)
    error = models.CharField(max_length=300, blank=True)


class DocumentImport(models.Model):
    """An exam seating plan or class timetable: uploaded or typed in, checked and then published.

    A typed timetable has no files; `result` says so and `edits` holds its classes.
    """

    KINDS = [("seating", "Exam seating plan"), ("timetable", "Class timetable")]
    STATES = ["scanning", "review", "failed", "published", "discarded", "withdrawn"]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=12, choices=KINDS)
    title = models.CharField(max_length=200)
    author = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="document_imports")
    created = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=12, choices=[(x, x) for x in STATES], default="scanning")
    error = models.CharField(max_length=300, blank=True)
    parser_version = models.CharField(max_length=10, blank=True)
    result = models.JSONField(default=dict, blank=True)
    edits = models.JSONField(default=dict, blank=True)
    excluded = models.JSONField(default=dict, blank=True)
    resolved = models.JSONField(default=dict, blank=True)
    context = models.JSONField(default=dict, blank=True)
    replaces = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="replacements"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        USER, null=True, blank=True, on_delete=models.PROTECT, related_name="published_documents"
    )
    revisions = models.ManyToManyField(Revision, blank=True, related_name="documents")


class DocumentFile(models.Model):
    document = models.ForeignKey(DocumentImport, on_delete=models.PROTECT, related_name="files")
    upload = models.OneToOneField(Upload, on_delete=models.PROTECT, related_name="document_file")


class LabelAlias(models.Model):
    """A label written in a document, mapped once to a portal record and reused on later imports."""

    kind = models.CharField(max_length=10, choices=[(x, x) for x in ["batch", "group", "subject"]])
    label = models.CharField(max_length=120)
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.CASCADE)
    lab_group = models.ForeignKey(LabGroup, null=True, blank=True, on_delete=models.CASCADE)
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.CASCADE)
    updated_by = models.ForeignKey(USER, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "label"], name="unique_label_alias")]


class Seat(models.Model):
    document = models.ForeignKey(DocumentImport, on_delete=models.PROTECT, related_name="seats")
    student = models.ForeignKey(Student, on_delete=models.PROTECT)
    room = models.CharField(max_length=40)
    position = models.CharField(max_length=200)
    starts = models.DateTimeField()
    ends = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "student"], name="unique_document_seat")]


class TimetableCoverage(models.Model):
    """The dates a published timetable decides for one batch, including days off without classes.

    The newest published timetable covering a batch and date is the one everybody sees.
    """

    document = models.ForeignKey(DocumentImport, on_delete=models.PROTECT, related_name="coverages")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="timetables")
    starts = models.DateField()
    ends = models.DateField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(ends__gte=models.F("starts")), name="coverage_in_order"),
            models.UniqueConstraint(fields=["document", "batch"], name="unique_document_batch"),
        ]


class ClassSession(models.Model):
    """One class on one date. A timetable that runs for weeks has a session for each of them."""

    document = models.ForeignKey(DocumentImport, on_delete=models.PROTECT, related_name="sessions")
    key = models.CharField(max_length=20)
    starts = models.DateTimeField()
    ends = models.DateTimeField()
    subject_label = models.CharField(max_length=120)
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    rooms = models.JSONField(default=list, blank=True)
    batches = models.ManyToManyField(Batch, blank=True)
    lab_groups = models.ManyToManyField(LabGroup, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(ends__gt=models.F("starts")), name="class_session_positive"),
            models.UniqueConstraint(fields=["document", "key"], name="unique_document_session"),
        ]
        indexes = [models.Index(fields=["starts"], name="class_session_starts")]


class CalendarEvent(models.Model):
    """One Google Calendar event the portal owns, kept in step with a seat or class session."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    calendar = models.CharField(max_length=200)
    owner = models.ForeignKey(USER, null=True, blank=True, on_delete=models.CASCADE)
    seat = models.ForeignKey(Seat, null=True, blank=True, on_delete=models.CASCADE)
    session = models.ForeignKey(ClassSession, null=True, blank=True, on_delete=models.CASCADE)
    lab_group = models.ForeignKey(LabGroup, null=True, blank=True, on_delete=models.CASCADE)
    google_id = models.CharField(max_length=200, blank=True)
    address = models.EmailField(blank=True)  # the student's Google account that has the event
    fingerprint = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=12, default="queued")
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    error = models.CharField(max_length=300, blank=True)
    deleted = models.BooleanField(default=False)

    class Meta:
        # Every class of every year stays here, and the next job is looked for before each one.
        indexes = [
            models.Index(
                fields=["next_attempt"],
                condition=Q(status="queued") | Q(status="running"),
                name="next_event",
            )
        ]


class CalendarShare(models.Model):
    """A lab group's class calendar, and which members it is shared with."""

    lab_group = models.OneToOneField(LabGroup, on_delete=models.CASCADE)
    calendar_id = models.CharField(max_length=200, blank=True)
    key = models.UUIDField(default=uuid.uuid4, editable=False)  # written on the calendar, to find it again
    shared_with = models.JSONField(default=list, blank=True)
    asked = models.JSONField(default=list, blank=True)  # Google may have given these access
    status = models.CharField(max_length=12, default="queued")
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    error = models.CharField(max_length=300, blank=True)

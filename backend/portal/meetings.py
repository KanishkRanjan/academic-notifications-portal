"""Meeting notices, persistent connector jobs and private attendance read models."""

import re
import hashlib
import json
import logging
from datetime import timedelta
from urllib.parse import urlsplit
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from . import access, audiences, google_meet as google, publishing, reports
from .academic_api import StrictInput
from .models import (
    AttendanceSession,
    Conference,
    ContentItem,
    GoogleIdentity,
    MeetJob,
    Meeting,
    Organizer,
    Outbox,
    Recipient,
    Revision,
)

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


class CreateInput(StrictInput):
    operation = serializers.UUIDField()
    title = serializers.CharField(max_length=200)
    audience = serializers.ListField(child=serializers.CharField(max_length=80), allow_empty=True)
    starts = serializers.DateTimeField()
    mode = serializers.ChoiceField(choices=["link", "create", "associate"])
    join_uri = serializers.CharField(required=False, default="", max_length=200, allow_blank=True)


class ChangeInput(StrictInput):
    title = serializers.CharField(max_length=200)
    starts = serializers.DateTimeField()
    join_uri = serializers.CharField(required=False, max_length=200)


class CancelInput(StrictInput):
    reason = serializers.CharField(max_length=500)


class JobInput(StrictInput):
    operation = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["discover", "import", "associate"])
    conference_id = serializers.IntegerField(required=False, min_value=1)
    join_uri = serializers.CharField(required=False, default="", max_length=200, allow_blank=True)

    def validate(self, attrs):
        if (attrs["kind"] == "import") != ("conference_id" in attrs):
            raise serializers.ValidationError("Choose exactly one conference for an import.")
        if attrs["kind"] != "associate" and attrs["join_uri"]:
            raise serializers.ValidationError("Only association accepts a meeting link.")
        return attrs


def capability(kind):
    return {"create": "meeting.create", "associate": "meeting.manage"}.get(kind, "meeting.attendance.import")


def member(user, meeting):
    return (
        meeting.audience.filter(pk=user.pk).exists()
        if meeting.audience_snapshotted
        else user.pk in audiences.recipients(meeting.audience_keys)
    )


def link(value):
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "meet.google.com"
        or not re.fullmatch(r"/[a-z]{3}-[a-z]{4}-[a-z]{3}", parsed.path)
        or parsed.query
        or parsed.fragment
    ):
        raise ValidationError("Use a Google Meet link such as https://meet.google.com/abc-defg-hij.")
    return value


@transaction.atomic
def create(user, values):
    access.lock_portal()
    chosen = audiences.plan(user, "meeting", values["audience"])
    area = chosen.area
    old = Meeting.objects.filter(operation=values["operation"]).first()
    uri = link(values["join_uri"]) if values["mode"] != "create" else ""
    if old:
        if (
            (old.organizer_id, old.audience_keys, old.title, old.starts)
            != (user.pk, chosen.keys, values["title"], values["starts"])
            or old.creation_mode != values["mode"]
            or (values["mode"] != "create" and old.join_uri != uri)
        ):
            raise ValidationError("This operation was already used for different meeting details.")
        return old
    if values["mode"] != "link":
        google.require_configuration()
        if not Organizer.objects.filter(user=user).exists():
            raise ValidationError("Connect your organizer Google account first.")
    meeting = Meeting.objects.create(
        title=values["title"],
        starts=values["starts"],
        area=area,
        audience_keys=chosen.keys,
        audience_label=chosen.label,
        organizer=user,
        join_uri=uri,
        status="linked" if values["mode"] == "link" else "queued",
        operation=values["operation"],
        creation_mode=values["mode"],
        audience_snapshotted=True,
    )
    meeting.audience.set(audiences.recipients(chosen.keys))
    if values["mode"] != "link":
        if values["mode"] == "associate":
            access.require(user, "meeting.manage", area)
        MeetJob.objects.create(
            id=values["operation"],
            meeting=meeting,
            actor=user,
            kind="create" if values["mode"] == "create" else "associate",
        )
    access.audit(user, "meeting.created", meeting.pk, "Meeting audience captured")
    if meeting.starts > timezone.now():
        _tell(user, meeting, NEW)
    return meeting


# --- changing and cancelling ----------------------------------------------------------------------

NEW, MOVED, CANCELLED = "New meeting", "New meeting time", "Meeting cancelled"


def over(meeting):
    """A meeting has no end time, so it is over when its day is."""
    return reports.local_day(meeting.starts) < reports.local_day(timezone.now())


def may_change(user, meeting, permissions=None):
    """Whoever made the meeting, or staff who manage meetings there."""
    if permissions is None:
        permissions = access.resolve(user, meeting.area)["permissions"]
    return "meeting.manage" in permissions or (
        user.pk == meeting.organizer_id and "meeting.create" in permissions
    )


def _changeable(user, meeting):
    access.lock_portal()
    meeting = Meeting.objects.select_for_update().get(pk=meeting.pk)
    if not may_change(user, meeting):
        raise PermissionDenied("Only its organizer, or staff who manage meetings here, can change it.")
    if meeting.cancelled_at:
        raise ValidationError("This meeting is cancelled.")
    if over(meeting):
        raise ValidationError("This meeting is over.")
    return meeting


def _tell(actor, meeting, news):
    """Send the invited people one more version of this meeting's message, and stop the older ones."""
    if meeting.notice is None:
        meeting.notice = ContentItem.objects.create(
            title=meeting.title,
            kind="meeting",
            area=meeting.area,
            audience_keys=meeting.audience_keys,
            audience_label=meeting.audience_label,
        )
        meeting.save(update_fields=["notice"])
    item, now = meeting.notice, timezone.now()
    number = item.revisions.count() + 1
    revision = Revision.objects.create(
        item=item,
        number=number,
        author=actor,
        title=meeting.title,
        summary=news,
        body=meeting.cancel_reason if news == CANCELLED else "",
        state="published",
        effective_at=now,
        published_at=now,
        resolved_rule=publishing.notification_rule(item.area.category),
    )
    if number > 1:
        # Read the people first: one update across the three tables can take minutes on a full outbox.
        told = list(Recipient.objects.filter(revision__item=item).values_list("pk", flat=True))
        Outbox.objects.filter(recipient__in=told, status__in=["queued", "retry"]).update(
            status="skipped", error="A newer message about this meeting took its place."
        )
    batches = audiences.recipients(meeting.audience_keys)
    invited = meeting.audience.filter(is_active=True).values_list("pk", flat=True)
    publishing.send_out(revision, {pk: batches.get(pk) for pk in invited})


@transaction.atomic
def change(user, meeting, values):
    """Correct a meeting. Only a new time is worth a message."""
    meeting = _changeable(user, meeting)
    before = {"title": meeting.title, "starts": meeting.starts.isoformat()}
    moved = values["starts"] != meeting.starts
    if moved and values["starts"] <= timezone.now():
        raise ValidationError("Choose a time in the future.")
    if "join_uri" in values:
        if meeting.creation_mode != "link" or meeting.space:
            raise ValidationError("Google made the link of this meeting, so it cannot be changed here.")
        meeting.join_uri = link(values["join_uri"])
    meeting.title, meeting.starts = values["title"], values["starts"]
    meeting.save()
    access.audit(user, "meeting.change", meeting.pk, details={"before": before})
    if meeting.notice_id and before["title"] != meeting.title:
        meeting.notice.revisions.update(title=meeting.title)
        ContentItem.objects.filter(pk=meeting.notice_id).update(title=meeting.title)
    if moved:
        _tell(user, meeting, MOVED)
    return meeting


@transaction.atomic
def cancel(user, meeting, reason):
    """Call a meeting off. It stays in the list with the reason, and nobody can join it."""
    meeting = _changeable(user, meeting)
    meeting.cancel_reason, meeting.cancelled_at = access.clean_reason(reason), timezone.now()
    meeting.save()
    MeetJob.objects.filter(meeting=meeting, status="queued").update(
        status="failed", error="The meeting was cancelled."
    )
    access.audit(user, "meeting.cancel", meeting.pk, meeting.cancel_reason)
    _tell(user, meeting, CANCELLED)
    return meeting


def join(user, meeting):
    if user.pk != meeting.organizer_id and not member(user, meeting):
        access.require(user, "meeting.manage", meeting.area)
    if meeting.cancelled_at:
        raise ValidationError("This meeting is cancelled.")
    if not meeting.join_uri:
        raise ValidationError("This meeting has no available join link yet.")
    return link(meeting.join_uri)


@transaction.atomic
def queue(user, meeting, values):
    access.require(user, capability(values["kind"]), meeting.area)
    google.require_configuration()
    meeting = Meeting.objects.select_for_update().get(pk=meeting.pk)
    if meeting.cancelled_at:
        raise ValidationError("This meeting is cancelled.")
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "meeting": meeting.pk,
                "kind": values["kind"],
                "conference": values.get("conference_id"),
                "uri": values.get("join_uri", ""),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    old = MeetJob.objects.filter(pk=values["operation"]).first()
    if old:
        if old.actor_id != user.pk or old.request_fingerprint != fingerprint:
            raise ValidationError("This job identifier was already used for another request.")
        return old
    if MeetJob.objects.filter(meeting=meeting, status__in=["queued", "running"]).exists():
        raise ValidationError("A connector job is pending for this meeting. Wait for it to finish.")
    if not meeting.space and values["kind"] != "associate":
        raise ValidationError("Associate this meeting with a Google space first.")
    if values["kind"] == "associate":
        if not Organizer.objects.filter(user_id=meeting.organizer_id).exists():
            raise ValidationError("The organizer must connect their Google account first.")
        uri = link(values["join_uri"])
        if meeting.space:
            raise ValidationError("This meeting already has a verified Google space.")
        meeting.join_uri = uri
        meeting.save(update_fields=["join_uri"])
    conference = None
    if values["kind"] == "import":
        conference = get_object_or_404(Conference, pk=values.get("conference_id"), meeting=meeting)
    job = MeetJob.objects.create(
        id=values["operation"],
        meeting=meeting,
        conference=conference,
        actor=user,
        kind=values["kind"],
        request_fingerprint=fingerprint,
    )
    access.audit(user, "meeting.job_queued", job.pk, values["kind"])
    return job


def resource(value, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise google.ProviderError("Google returned an invalid resource identifier.")
    return value


def timestamp(value):
    try:
        parsed = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None or timezone.is_naive(parsed):
        raise google.ProviderError("Google returned an invalid attendance timestamp.")
    return parsed


def conference_data(row, space):
    name = resource(row.get("name"), r"conferenceRecords/[A-Za-z0-9_-]+")
    if row.get("space") != space:
        raise google.ProviderError("The conference belongs to a different Google space.")
    start = timestamp(row.get("startTime"))
    end = timestamp(row.get("endTime")) if row.get("endTime") else None
    if end and end < start:
        raise google.ProviderError("Google returned an invalid conference interval.")
    return name, start, end


def fetch_sessions(meeting, conference):
    record = google.api(meeting.organizer_id, "GET", conference.resource)
    name, start, end = conference_data(record, meeting.space)
    if name != conference.resource or not end:
        raise google.ProviderError("Wait until this exact conference has ended before importing attendance.")
    rows = []
    names = set()
    for participant in google.pages(meeting.organizer_id, name + "/participants", "participants"):
        parent = resource(participant.get("name"), re.escape(name) + r"/participants/[A-Za-z0-9_-]+")
        signed = participant.get("signedinUser", {})
        identity = signed or participant.get("anonymousUser") or participant.get("phoneUser") or {}
        if not isinstance(identity, dict):
            raise google.ProviderError("Google returned invalid participant details.")
        subject = ""
        if signed:
            subject = resource(signed.get("user"), r"users/[0-9]{1,200}").split("/")[1]
        display = identity.get("displayName", "Unidentified participant")
        if not isinstance(display, str):
            raise google.ProviderError("Google returned an invalid display name.")
        for session in google.pages(
            meeting.organizer_id, parent + "/participantSessions", "participantSessions"
        ):
            session_name = resource(
                session.get("name"), re.escape(parent) + r"/participantSessions/[A-Za-z0-9_-]+"
            )
            first, last = timestamp(session.get("startTime")), timestamp(session.get("endTime"))
            if first < start or last > end or last < first or session_name in names:
                raise google.ProviderError("Google returned inconsistent participant sessions.")
            names.add(session_name)
            rows.append(
                AttendanceSession(
                    conference=conference,
                    resource=session_name,
                    google_subject=subject,
                    display_name=display[:200],
                    starts=first,
                    ends=last,
                )
            )
    return rows, start, end


def run_remote(job):
    meeting = job.meeting
    if job.kind in {"create", "associate"}:
        data = (
            google.api(meeting.organizer_id, "POST", "spaces", json={})
            if job.kind == "create"
            else google.api(meeting.organizer_id, "GET", "spaces/" + link(meeting.join_uri).rsplit("/", 1)[1])
        )
        try:
            space = resource(data.get("name"), r"spaces/[A-Za-z0-9_-]+")
            uri = link(data.get("meetingUri", ""))
        except (ValidationError, google.ProviderError):
            raise google.ProviderError(
                "Google returned an invalid meeting space.", uncertain=job.kind == "create"
            ) from None
        return (space, uri)
    if job.kind == "discover":
        return [
            conference_data(row, meeting.space)
            for row in google.pages(
                meeting.organizer_id,
                "conferenceRecords",
                "conferenceRecords",
                {"filter": 'space.name = "' + meeting.space + '"'},
            )
        ]
    return fetch_sessions(meeting, job.conference)


def process_one():
    now = timezone.now()
    with transaction.atomic():
        # A lost response to spaces.create cannot safely be repeated: Google supplies no request id.
        for stale in MeetJob.objects.select_for_update().filter(
            status="running", started__lt=now - timedelta(minutes=10)
        ):
            if stale.kind == "create":
                stale.status = "uncertain"
                stale.error = "Worker interrupted. Reconcile Google space manually."
            elif stale.attempts < MAX_ATTEMPTS:
                stale.status, stale.error = "queued", "Worker interrupted; import will retry."
            else:
                stale.status, stale.error = "failed", "This job was interrupted too often."
            stale.save()
            if stale.kind == "create" or (stale.kind == "associate" and stale.status == "failed"):
                Meeting.objects.filter(pk=stale.meeting_id).update(status=stale.status, error=stale.error)
        job = (
            MeetJob.objects.select_for_update(skip_locked=True)
            .filter(status="queued", next_attempt__lte=now)
            .order_by("next_attempt")
            .first()
        )
        if not job:
            return False
        job.status, job.started, job.attempts = "running", now, job.attempts + 1
        job.save()
    remote_succeeded = False
    try:
        access.require(job.actor, capability(job.kind), job.meeting.area)
        if not job.actor.is_active or not job.meeting.organizer.is_active:
            raise PermissionDenied("A required account is inactive.")
        result = run_remote(job)
        remote_succeeded = True
        with transaction.atomic():
            current = MeetJob.objects.select_for_update().get(pk=job.pk)
            if current.status != "running" or current.started != job.started:
                return True
            job.actor.refresh_from_db(fields=["is_active"])
            job.meeting.organizer.refresh_from_db(fields=["is_active"])
            access.require(job.actor, capability(job.kind), job.meeting.area)
            if not job.meeting.organizer.is_active:
                raise PermissionDenied("The organizer account is inactive.")
            if job.kind in {"create", "associate"}:
                Meeting.objects.filter(pk=job.meeting_id).update(
                    space=result[0], join_uri=result[1], status="ready", error=""
                )
            elif job.kind == "discover":
                for name, start, end in result:
                    conference, fresh = Conference.objects.get_or_create(
                        resource=name,
                        defaults={
                            "meeting": job.meeting,
                            "starts": start,
                            "ends": end,
                            "status": "available" if end else "active",
                        },
                    )
                    if conference.meeting_id != job.meeting_id:
                        raise google.ProviderError(
                            "That conference is already associated with another portal meeting."
                        )
                    if not fresh:
                        conference.starts, conference.ends = start, end
                        if not conference.imported_at:
                            conference.status = "available" if end else "active"
                        conference.save()
            else:
                rows, start, end = result
                AttendanceSession.objects.filter(conference=job.conference).delete()
                AttendanceSession.objects.bulk_create(rows)
                Conference.objects.filter(pk=job.conference_id).update(
                    status="imported", imported_at=timezone.now(), starts=start, ends=end
                )
            current.status, current.error = "succeeded", ""
            current.save()
    except Exception as error:
        known = isinstance(error, (google.ProviderError, ValidationError, PermissionDenied))
        if not known:
            # Only the kind: the text of an error can hold an address or a name.
            logger.error("Meeting job failed: %s", type(error).__name__)
        message = (
            str(error)
            if isinstance(error, google.ProviderError)
            else "This job stopped because of an unexpected problem."
            if not known
            else "Meeting configuration or permissions are unavailable. Check access and reconnect."
        )
        uncertain = job.kind == "create" and (
            remote_succeeded or not known or (isinstance(error, google.ProviderError) and error.uncertain)
        )
        retry = (
            (not known or (isinstance(error, google.ProviderError) and error.retryable))
            and job.kind != "create"
            and job.attempts < MAX_ATTEMPTS
        )
        with transaction.atomic():
            current = MeetJob.objects.select_for_update().get(pk=job.pk)
            if current.status != "running" or current.started != job.started:
                return True
            current.status = "uncertain" if uncertain else "queued" if retry else "failed"
            current.error, current.next_attempt = (
                message[:300],
                timezone.now() + timedelta(minutes=2**job.attempts),
            )
            current.save()
            if job.kind in {"create", "associate"}:
                Meeting.objects.filter(pk=job.meeting_id).update(status=current.status, error=message[:300])
    return True


def merge_seconds(intervals):
    total, previous_start, previous_end = 0, None, None
    for start, end in sorted(intervals):
        if previous_end is None:
            previous_start, previous_end = start, end
        elif start <= previous_end:
            previous_end = max(previous_end, end)
        else:
            total += (previous_end - previous_start).total_seconds()
            previous_start, previous_end = start, end
    if previous_end is not None:
        total += (previous_end - previous_start).total_seconds()
    return int(total)


def report(user, conference):
    meeting = conference.meeting
    access.require(user, "meeting.attendance.read", meeting.area)
    groups = {}
    identities = {
        identity.subject: identity.user for identity in GoogleIdentity.objects.select_related("user")
    }
    targets = (
        set(meeting.audience.values_list("pk", flat=True))
        if meeting.audience_snapshotted
        else set(audiences.recipients(meeting.audience_keys))
    )
    for row in AttendanceSession.objects.filter(conference=conference):
        identity = identities.get(row.google_subject)
        user_id = identity.pk if identity else None
        key = (
            ("user", user_id)
            if user_id
            else ("guest", row.google_subject or row.resource.split("/participantSessions/")[0])
        )
        group = groups.setdefault(
            key,
            {
                "user_id": user_id,
                "display_name": row.display_name,
                "portal_name": (identity.get_full_name() or identity.username) if identity else None,
                "in_audience": user_id in targets,
                "intervals": [],
            },
        )
        group["intervals"].append((row.starts, row.ends))
    rows = [
        {
            "user_id": g["user_id"],
            "display_name": g["display_name"],
            "portal_name": g["portal_name"],
            "in_audience": g["in_audience"],
            "seconds": merge_seconds(g["intervals"]),
            "sessions": len(g["intervals"]),
        }
        for g in groups.values()
    ]
    matched = {g["user_id"] for g in groups.values() if g["user_id"]}
    from django.contrib.auth.models import User

    return {
        "conference_id": conference.pk,
        "resource": conference.resource,
        "status": conference.status,
        "imported_at": conference.imported_at.isoformat() if conference.imported_at else None,
        "rows": rows,
        "without_matched_session": [
            {"user_id": u.pk, "name": u.get_full_name() or u.username}
            for u in User.objects.filter(pk__in=targets - matched)
        ],
        "explanation": "Connection duration is not proof of attention. No matched session is not evidence of absence. Unlinked, anonymous and phone participants remain unmatched.",
    }


STAFF = {"meeting.manage", "meeting.attendance.import", "meeting.attendance.read"}
JOBS_SHOWN = 10


def listing(user):
    """The meetings this person was invited to, organizes or looks after, with a fixed number of queries."""
    resolver, permissions, rows = access.Resolver(user), {}, []
    invited = set(user.meeting_audience.values_list("pk", flat=True))
    for meeting in Meeting.objects.select_related("area__scope__batch", "area__scope__offering").order_by(
        "pk"
    ):
        if meeting.area_id not in permissions:
            permissions[meeting.area_id] = set(resolver.resolve(meeting.area)["permissions"])
        perms = permissions[meeting.area_id]
        staff = bool(perms & STAFF) or user.pk == meeting.organizer_id
        if staff or (meeting.pk in invited if meeting.audience_snapshotted else member(user, meeting)):
            rows.append((meeting, perms, staff))
    managed = [meeting.pk for meeting, _, staff in rows if staff]
    conferences, jobs, sizes = {}, {}, {}
    if managed:
        for row in (
            Conference.objects.filter(meeting__in=managed)
            .order_by("pk")
            .values("meeting_id", "id", "resource", "status", "starts", "ends", "imported_at")
        ):
            conferences.setdefault(row.pop("meeting_id"), []).append(row)
        for row in (
            MeetJob.objects.filter(meeting__in=managed)
            .order_by("-next_attempt")
            .values("meeting_id", "id", "kind", "status", "attempts", "error")
        ):
            jobs.setdefault(row.pop("meeting_id"), []).append(row)
        sizes = dict(
            Meeting.audience.through.objects.filter(meeting__in=managed, user__is_active=True)
            .values_list("meeting_id")
            .annotate(Count("pk"))
        )
    return [_listed(user, meeting, perms, staff, conferences, jobs, sizes) for meeting, perms, staff in rows]


def _listed(user, meeting, perms, staff, conferences, jobs, sizes):
    changes = not meeting.cancelled_at and not over(meeting) and may_change(user, meeting, perms)
    return {
        "id": meeting.pk,
        "title": meeting.title,
        "starts": meeting.starts.isoformat(),
        "status": meeting.status,
        "area_id": meeting.area_id,
        "audience": meeting.audience_label,
        "joinable": bool(meeting.join_uri) and not meeting.cancelled_at,
        "cancelled": bool(meeting.cancelled_at),
        "cancel_reason": meeting.cancel_reason,
        # What staff need to change it: how many people get a message, and the link they typed.
        "change": {
            "invited": sizes.get(meeting.pk, 0),
            "join_uri": meeting.join_uri if meeting.creation_mode == "link" and not meeting.space else None,
        }
        if changes
        else None,
        "can_import": "meeting.attendance.import" in perms
        and bool(meeting.space)
        and not meeting.cancelled_at
        and google.configured(),
        "can_read": "meeting.attendance.read" in perms,
        "can_associate": "meeting.manage" in perms
        and not meeting.space
        and not meeting.cancelled_at
        and google.configured(),
        "error": meeting.error if staff else "",
        "conferences": conferences.get(meeting.pk, []) if staff else [],
        "jobs": jobs.get(meeting.pk, [])[:JOBS_SHOWN] if staff else [],
    }

"""Meetings: their Google Meet links, divided calls, messages, and private attendance read models."""

import re
import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from . import access, audiences, google_meet as google, publishing, reports
from .academic_api import StrictInput
from .dates import sensible
from .models import (
    AttendanceSession,
    Conference,
    ContentItem,
    FormerGoogleIdentity,
    GoogleIdentity,
    MeetGuest,
    MeetJob,
    Meeting,
    Outbox,
    Recipient,
    Revision,
)

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


class DivideInput(StrictInput):
    audience = serializers.ListField(child=serializers.CharField(max_length=80), allow_empty=True)
    starts = serializers.DateTimeField()
    # How a large audience is divided. Without it Campus decides by the limit of one call.
    divide = serializers.ChoiceField(choices=audiences.PART_SIZES, required=False, allow_null=True)
    # The length of a call when the calls follow each other. Without it they are at the same time.
    minutes = serializers.IntegerField(required=False, allow_null=True, min_value=5, max_value=240)
    gap = serializers.IntegerField(required=False, default=0, min_value=0, max_value=120)
    # The start of each call, when staff changed one.
    times = serializers.ListField(child=serializers.DateTimeField(), required=False, allow_null=True)

    def validate_times(self, value):
        for start in value or []:
            sensible(start)
        return value


class CreateInput(DivideInput):
    operation = serializers.UUIDField()
    title = serializers.CharField(max_length=200)
    mode = serializers.ChoiceField(choices=["link", "create"])
    join_uri = serializers.CharField(required=False, default="", max_length=200, allow_blank=True)
    entry = serializers.ChoiceField(choices=["open", "invited"], required=False, default="open")


class ChangeInput(StrictInput):
    """Only what somebody changed, so that a window that was open for a while undoes nothing."""

    title = serializers.CharField(required=False, max_length=200)
    starts = serializers.DateTimeField(required=False)
    join_uri = serializers.CharField(required=False, max_length=200)
    entry = serializers.ChoiceField(choices=["open", "invited"], required=False)
    all_calls = serializers.BooleanField(required=False, default=False)


class CancelInput(StrictInput):
    reason = serializers.CharField(max_length=500)
    all_calls = serializers.BooleanField(required=False, default=False)


class JobInput(StrictInput):
    operation = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["create", "entry", "guests", "discover", "import"])
    conference_id = serializers.IntegerField(required=False, min_value=1)

    def validate(self, attrs):
        if (attrs["kind"] == "import") != ("conference_id" in attrs):
            raise serializers.ValidationError("Choose exactly one conference for an import.")
        return attrs


# Who sees a meeting without being invited to it, and who of them can also join it.
RUNS = {"meeting.manage", "meeting.attendance.import", "meeting.attendance.read"}
JOINS = {"meeting.join", "meeting.manage"}
STAFF = RUNS | JOINS


def may_ask_google(user, meeting, kind):
    """Whether this person may start, and still have done, this kind of request to Google."""
    if kind in {"discover", "import"}:
        return "meeting.attendance.import" in access.resolve(user, meeting.area)["permissions"]
    return may_change(user, meeting)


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


# --- dividing a large audience --------------------------------------------------------------------


@dataclass
class Call:
    part: audiences.Part
    starts: datetime
    minutes: int | None
    # Whether it starts before the one before it is over, so that nobody can be in both.
    overlaps: bool = False


def _days(calls, by=timedelta()):
    """The days that these calls touch, or would touch when they are moved by this much."""
    return {
        reports.local_day(call.starts + by + timedelta(minutes=length))
        for call in calls
        # One that ends at midnight does not touch the next day.
        for length in (0, call.minutes - 1 if call.minutes else 0)
    }


def divide(values):
    """The calls a meeting needs, with their students and times, and the limit they were made for.

    The page shows this before anything is sent, and `create` works it out again. Times that staff
    set count only while there are as many of them as calls.
    """
    limit = google.capacity()
    keys, starts, minutes = values["audience"], values["starts"], values.get("minutes")
    by = values.get("divide")
    if by is None:
        by = "all" if len(audiences.recipients(keys)) <= limit else "fit"
    parts = audiences.split(keys, by, limit)
    if len(parts) == 1:
        minutes = None
    step = timedelta(minutes=minutes + values.get("gap", 0)) if minutes else timedelta()
    times = values.get("times") or []
    if len(times) != len(parts):
        times = [starts + step * number for number in range(len(parts))]
    calls = [Call(part, time, minutes) for part, time in zip(parts, times)]
    if len(calls) > 1 and len(_days(calls)) > 1:
        raise ValidationError(
            "These calls do not all fit in one day. Start earlier, make them shorter, or have them at the same time."
        )
    if minutes:
        length = timedelta(minutes=minutes)
        in_order = sorted(calls, key=lambda call: call.starts)
        for before, call in zip(in_order, in_order[1:]):
            call.overlaps = call.starts < before.starts + length
    return by, limit, calls


def _places(user, chosen, calls):
    """Where each call belongs. One for some of the students needs the permission for exactly those."""
    if len(calls) == 1:
        return [chosen]
    return audiences.plans(user, "meeting", [call.part.keys for call in calls])


def preview(user, values):
    """What the window shows while staff fill it in."""
    chosen = audiences.plan(user, "meeting", values["audience"])
    by, limit, calls = divide(values)
    _places(user, chosen, calls)
    return {
        "divide": by,
        "limit": limit,
        "students": sum(len(call.part.users) for call in calls),
        "calls": [
            {
                "audience": call.part.label,
                "students": len(call.part.users),
                "starts": call.starts.isoformat(),
                "overlaps": call.overlaps,
            }
            for call in calls
        ],
    }


# --- creating -------------------------------------------------------------------------------------

JUST_NOW = timedelta(minutes=10)  # a meeting that starts now is a little late once it is saved


def _check_start(starts):
    if starts < timezone.now() - JUST_NOW:
        raise ValidationError("Choose a time in the future.")


def create(user, values):
    """Save a meeting, or all calls of a divided one, and get its links from Google at once if it answers."""
    made, fresh = _save(user, values)
    if fresh and values["mode"] == "create":
        _links_now([meeting.pk for meeting in made])
    return made[0]


@transaction.atomic
def _save(user, values):
    access.lock_portal()
    chosen = audiences.plan(user, "meeting", values["audience"])
    operation = values["operation"]
    fingerprint = _fingerprint({**values, "operation": None, "audience": chosen.keys, "user": user.pk})
    old = list(Meeting.objects.filter(Q(operation=operation) | Q(group=operation)).order_by("pk"))
    if old:
        if old[0].request_fingerprint != fingerprint:
            raise ValidationError("This operation was already used for different meeting details.")
        return old, False
    uri, account = "", None
    if values["mode"] == "link":
        uri = link(values["join_uri"])
        # One link is one call, however many students there are.
        calls = [
            Call(
                audiences.Part(chosen.keys, chosen.label, audiences.recipients(chosen.keys)),
                values["starts"],
                None,
            )
        ]
    else:
        account = google.current()
        if account is None:
            raise ValidationError(
                "Google Meet is not connected. Use your own Meet link, or ask an administrator."
            )
        _, _, calls = divide(values)
        if values.get("times") and len(values["times"]) != len(calls):
            raise ValidationError("The batches changed in the meantime. Check the calls again.")
    _check_start(min(call.starts for call in calls))
    made = []
    for number, (call, place) in enumerate(zip(calls, _places(user, chosen, calls))):
        meeting = Meeting.objects.create(
            title=values["title"],
            starts=call.starts,
            minutes=call.minutes,
            area=place.area,
            audience_keys=place.keys,
            audience_label=place.label,
            organizer=user,
            join_uri=uri,
            status="queued" if account else "linked",
            operation=operation if number == 0 else uuid.uuid5(operation, str(number)),
            group=operation if len(calls) > 1 else None,
            request_fingerprint=fingerprint,
            creation_mode=values["mode"],
            account=account,
            entry=values.get("entry", "open") if account else "open",
            audience_snapshotted=True,
        )
        meeting.audience.set(call.part.users)
        if account:
            MeetJob.objects.create(meeting=meeting, actor=user, kind="create")
        access.audit(user, "meeting.created", meeting.pk, "Meeting audience captured")
        _tell(user, meeting, NEW)
        made.append(meeting)
    return made, True


def _fingerprint(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


AT_ONCE = 4  # seconds
ONE_LINK = 1  # with less time than this left, Google is not asked for another one


def _links_now(meetings):
    """Ask Google for the links while the person waits. What takes longer, the job does within a minute."""
    until = time.monotonic() + AT_ONCE
    for job in MeetJob.objects.filter(meeting__in=meetings, kind="create", status="queued").order_by(
        "meeting"
    ):
        left = until - time.monotonic()
        if left < ONE_LINK or not process_one(job.pk, left):
            break
        job.refresh_from_db()
        if job.status != "succeeded":
            break


# --- changing and cancelling ----------------------------------------------------------------------

NEW, MOVED, CANCELLED = "New meeting", "New meeting time", "Meeting cancelled"


# One that starts late in the evening goes on after midnight.
LONGEST = timedelta(hours=3)


def not_over_since():
    """A meeting has no end time. It is over when its day is, but never within some hours of its start."""
    now = timezone.now()
    today = datetime.combine(reports.local_day(now), datetime.min.time(), reports.zone())
    return min(today, now - LONGEST)


def over(meeting):
    return meeting.starts < not_over_since()


def ended(meeting):
    """Whether a call took place already. Only one of a divided meeting has a length to tell by."""
    length = meeting.minutes and timedelta(minutes=meeting.minutes)
    return over(meeting) or bool(length and meeting.starts + length <= timezone.now())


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
    invited = list(meeting.audience.filter(is_active=True).values_list("pk", flat=True))
    batches = audiences.batches_of(invited)
    publishing.send_out(revision, {pk: batches.get(pk) for pk in invited})


def _calls(user, meeting, all_calls):
    """This meeting, or every call of a divided one that did not take place yet and that they may change."""
    first = _changeable(user, meeting)
    if not all_calls or not first.group:
        return [first]
    calls = [
        call
        for call in Meeting.objects.select_for_update()
        .filter(group=first.group, cancelled_at=None)
        .order_by("starts", "pk")
        if not ended(call) and may_change(user, call)
    ]
    if not calls:
        raise ValidationError("These calls are over.")
    return calls


@transaction.atomic
def change(user, meeting, values):
    """Correct a meeting. Only a new time is worth a message."""
    calls = _calls(user, meeting, values.get("all_calls"))
    meeting.refresh_from_db()
    # All calls of a divided meeting move by the same amount, so that they still follow each other.
    by = values["starts"] - meeting.starts if "starts" in values else timedelta()
    if len(calls) > 1 and "join_uri" in values:
        raise ValidationError("Each call has its own link. Change them one at a time.")
    if by:
        _check_start(min(call.starts for call in calls) + by)
    if by and len(calls) > 1:
        # Staff may have moved one to another day. The calls of each day have to stay on one day.
        together = {}
        for call in calls:
            together.setdefault(reports.local_day(call.starts), []).append(call)
        if any(len(_days(day, by)) > len(_days(day)) for day in together.values()):
            raise ValidationError("These calls would go on after midnight. Choose another start.")
    for call in calls:
        _change(user, call, values, by)


def _change(user, meeting, values, by):
    before = {"title": meeting.title, "starts": meeting.starts.isoformat()}
    if "join_uri" in values and values["join_uri"] != meeting.join_uri:
        if meeting.space:
            raise ValidationError("Google made the link of this meeting, so it cannot be changed here.")
        meeting.join_uri = link(values["join_uri"])
        meeting.creation_mode, meeting.status, meeting.error = "link", "linked", ""
        meeting.account, meeting.entry = None, "open"
        MeetJob.objects.filter(meeting=meeting, status="queued").update(
            status="failed", error="Staff used a link of their own."
        )
    entry = values.get("entry", meeting.entry)
    if meeting.account_id and (entry != meeting.entry or _entry_state(meeting) == "failed"):
        meeting.entry = entry
        if meeting.space:
            _queue_entry(user, meeting)
    meeting.title, meeting.starts = values.get("title", meeting.title), meeting.starts + by
    meeting.save()
    access.audit(user, "meeting.change", meeting.pk, details={"before": before})
    if meeting.notice_id and before["title"] != meeting.title:
        meeting.notice.revisions.update(title=meeting.title)
        ContentItem.objects.filter(pk=meeting.notice_id).update(title=meeting.title)
    if by:
        _tell(user, meeting, MOVED)


@transaction.atomic
def cancel(user, meeting, reason, all_calls=False):
    """Call a meeting off. It stays in the list with the reason, and nobody can join it."""
    reason = access.clean_reason(reason)
    calls = _calls(user, meeting, all_calls)
    for call in calls:
        call.cancel_reason, call.cancelled_at = reason, timezone.now()
        call.save()
        MeetJob.objects.filter(meeting=call, status="queued").update(
            status="failed", error="The meeting was cancelled."
        )
        access.audit(user, "meeting.cancel", call.pk, reason)
        _tell(user, call, CANCELLED)


def may_join(user, meeting, permissions):
    """Whether somebody who was not invited can join: whoever made the meeting, and staff with the permission."""
    return user.pk == meeting.organizer_id or bool(JOINS & set(permissions))


def join(user, meeting):
    staff = may_join(user, meeting, access.resolve(user, meeting.area)["permissions"])
    if not staff and not member(user, meeting):
        raise PermissionDenied("This meeting is not for you.")
    if meeting.cancelled_at:
        raise ValidationError("This meeting is cancelled.")
    if not meeting.join_uri:
        raise ValidationError("This meeting has no available join link yet.")
    if staff:
        _let_run(user, meeting)
    return link(meeting.join_uri)


def _let_run(user, meeting):
    """Make a staff member a co-host at Google, so that they get in at once and can let others in."""
    if not meeting.space or not meeting.account_id or not user.email:
        return
    if user.email.casefold() == meeting.account.email.casefold():
        return  # The call is theirs already.
    if MeetGuest.objects.filter(meeting=meeting, user=user, cohost=True, status="added").exists():
        return
    try:
        _add_guest(meeting, user.email, cohost=True)
    except (google.ProviderError, ValidationError):
        return  # They still get the link, and Google asks somebody in the call to let them in.
    MeetGuest.objects.update_or_create(
        meeting=meeting, user=user, defaults={"cohost": True, "status": "added", "tried_at": timezone.now()}
    )


def _add_guest(meeting, email, cohost=False):
    """Put an address on the call's guest list. Whoever is on it already counts as added."""
    try:
        google.api(
            meeting.account_id,
            "POST",
            meeting.space + "/members",
            json={"email": email, **({"role": "COHOST"} if cohost else {})},
            timeout=6,
        )
    except google.ProviderError as error:
        if error.status != 409:
            raise


# --- requests to Google ---------------------------------------------------------------------------


@transaction.atomic
def queue(user, meeting, values):
    kind = values["kind"]
    meeting = Meeting.objects.select_for_update().get(pk=meeting.pk)
    if not may_ask_google(user, meeting, kind):
        raise PermissionDenied("You do not have the permission for this.")
    google.require_configuration()
    if meeting.cancelled_at:
        raise ValidationError("This meeting is cancelled.")
    fingerprint = _fingerprint(
        {"meeting": meeting.pk, "kind": kind, "conference": values.get("conference_id")}
    )
    old = MeetJob.objects.filter(pk=values["operation"]).first()
    if old:
        if old.actor_id != user.pk or old.request_fingerprint != fingerprint:
            raise ValidationError("This job identifier was already used for another request.")
        return old
    if MeetJob.objects.filter(meeting=meeting, status__in=["queued", "running"]).exists():
        raise ValidationError("Google is still busy with this meeting. Wait until that is done.")
    if kind == "create":
        account = google.current()
        if meeting.space or meeting.creation_mode != "create":
            raise ValidationError("This meeting already has a link.")
        if account is None:
            raise ValidationError("Google Meet is not connected.")
        meeting.account, meeting.status, meeting.error = account, "queued", ""
        meeting.save(update_fields=["account", "status", "error"])
    elif not meeting.space:
        raise ValidationError("Campus did not make the link of this meeting.")
    if kind == "guests":
        meeting.guests.filter(status="refused").update(status="waiting")
    conference = None
    if kind == "import":
        conference = get_object_or_404(Conference, pk=values.get("conference_id"), meeting=meeting)
    job = MeetJob.objects.create(
        id=values["operation"],
        meeting=meeting,
        conference=conference,
        actor=user,
        kind=kind,
        request_fingerprint=fingerprint,
    )
    access.audit(user, "meeting.job_queued", job.pk, kind)
    return job


def _queue_entry(user, meeting):
    """Tell Google who gets in without asking. The newest wish counts, so one waiting request is enough."""
    if not MeetJob.objects.filter(meeting=meeting, kind="entry", status="queued").exists():
        MeetJob.objects.create(meeting=meeting, actor=user, kind="entry")


def _state_of(requests):
    """Whether Google did what the last request about who gets in asked for: "set", "waiting" or "failed".

    Takes the status and the start of each. Without any, the link was made the right way at once.
    """
    if any(status in {"queued", "running"} for status, _ in requests):
        return "waiting"
    begun = [(started, status) for status, started in requests if started]
    return "failed" if begun and max(begun)[1] == "failed" else "set"


def _entry_state(meeting):
    return _state_of(list(meeting.meetjob_set.filter(kind="entry").values_list("status", "started")))


ACCESS = {"open": "OPEN", "invited": "RESTRICTED"}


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


def fetch_sessions(meeting, conference, carry_on):
    record = google.api(meeting.account_id, "GET", conference.resource)
    name, start, end = conference_data(record, meeting.space)
    if name != conference.resource or not end:
        raise google.ProviderError("Wait until this exact conference has ended before importing attendance.")
    rows = []
    names = set()
    for participant in google.pages(meeting.account_id, name + "/participants", "participants"):
        carry_on()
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
            meeting.account_id, parent + "/participantSessions", "participantSessions"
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


class Stopped(Exception):
    """The worker has to end. What is left of the request waits for its next start."""


def _carry_on(job, go_on):
    """Between the parts of a long request: end when the worker stops, and say that somebody still works on it."""
    if not go_on():
        raise Stopped
    now = timezone.now()
    if now - job.started < timedelta(minutes=1):
        return
    if not MeetJob.objects.filter(pk=job.pk, status="running", started=job.started).update(started=now):
        raise google.ProviderError("This request was started again.")
    job.started = now


def run_remote(job, timeout=google.PATIENCE, go_on=lambda: True):
    meeting = job.meeting
    if job.kind == "create":
        wanted = ACCESS[meeting.entry]
        data = google.api(
            meeting.account_id, "POST", "spaces", timeout=timeout, json={"config": {"accessType": wanted}}
        )
        try:
            space = resource(data.get("name"), r"spaces/[A-Za-z0-9_-]+")
            uri = link(data.get("meetingUri", ""))
        except (ValidationError, google.ProviderError):
            raise google.ProviderError("Google returned an invalid meeting space.") from None
        config = data.get("config")
        return space, uri, config.get("accessType") if isinstance(config, dict) else None
    if job.kind == "entry":
        return google.api(
            meeting.account_id,
            "PATCH",
            meeting.space,
            params={"updateMask": "config.accessType"},
            json={"config": {"accessType": ACCESS[meeting.entry]}},
        )
    if job.kind == "guests":
        return add_guests(meeting, lambda: _carry_on(job, go_on))
    if job.kind == "discover":
        return [
            conference_data(row, meeting.space)
            for row in google.pages(
                meeting.account_id,
                "conferenceRecords",
                "conferenceRecords",
                {"filter": 'space.name = "' + meeting.space + '"'},
            )
        ]
    return fetch_sessions(meeting, job.conference, lambda: _carry_on(job, go_on))


# Google allows an account 10 new links and 100 other changes a minute. Some room is left for people who join.
LINKS_A_MINUTE, GUESTS_A_MINUTE = 8, 80
# So many addresses that Google does not allow, and none that it does, is about the account.
TOO_MANY_REFUSED = 5


def add_guests(meeting, carry_on):
    """Put the next invited students on the guest list, and say whether some are left for the next minute."""
    listed = set(meeting.guests.values_list("user_id", flat=True))
    MeetGuest.objects.bulk_create(
        [
            MeetGuest(meeting=meeting, user_id=pk)
            for pk in meeting.audience.filter(is_active=True).values_list("pk", flat=True)
            if pk not in listed
        ],
        ignore_conflicts=True,
    )
    just_now = MeetGuest.objects.filter(
        meeting__account=meeting.account_id, tried_at__gt=timezone.now() - timedelta(minutes=1)
    ).count()
    waiting = (
        meeting.guests.filter(status="waiting", user__is_active=True).select_related("user").order_by("pk")
    )
    added, forbidden = 0, []
    for pk in list(waiting.values_list("pk", flat=True)[: max(0, GUESTS_A_MINUTE - just_now)]):
        carry_on()
        # Since the round began, staff may have opened or cancelled the call.
        guest = waiting.filter(pk=pk, meeting__entry="invited", meeting__cancelled_at=None).first()
        if guest is None:
            continue
        email, status = guest.user.email, "added"
        try:
            if not email:
                raise google.ProviderError("No address.", status=400)
            _add_guest(meeting, email)
            added += 1
        except google.ProviderError as error:
            # Something about this one address. Anything else stops the round, and the others wait.
            if error.status not in {400, 403, 404}:
                raise
            if error.status == 403:
                # This can also be about the account itself, and then nobody is to blame for their address.
                if not forbidden:
                    google.api(meeting.account_id, "GET", meeting.space)
                forbidden.append(guest.pk)
                if not added and len(forbidden) >= TOO_MANY_REFUSED:
                    meeting.guests.filter(pk__in=forbidden).update(status="waiting")
                    raise
            status = "refused"
        _note_guest(pk, email, status)
    return waiting.exists()


@transaction.atomic
def _note_guest(pk, email, status):
    """Keep what Google said about an address, unless the student got another one while it answered."""
    guest = MeetGuest.objects.select_for_update().filter(pk=pk).first()
    if guest is None:
        return
    guest.tried_at = timezone.now()
    if guest.user.email == email:
        guest.status = status
    guest.save(update_fields=["status", "tried_at"])


def _claim(pk):
    """Take the next request that is due, or this one."""
    now = timezone.now()
    for stale in MeetJob.objects.select_for_update().filter(
        status="running", started__lt=now - timedelta(minutes=10)
    ):
        if stale.attempts < MAX_ATTEMPTS:
            stale.status, stale.error = "queued", "This was interrupted and starts again."
        else:
            stale.status, stale.error = "failed", "This job was interrupted too often."
            if stale.kind == "create":
                Meeting.objects.filter(pk=stale.meeting_id).update(status="failed", error=stale.error)
        stale.save()
    busy = [
        row["meeting__account"]
        for row in MeetJob.objects.filter(kind="create", started__gt=now - timedelta(minutes=1))
        .values("meeting__account")
        .annotate(links=Count("pk"))
        if row["links"] >= LINKS_A_MINUTE
    ]
    due = MeetJob.objects.select_for_update(skip_locked=True).filter(status="queued", next_attempt__lte=now)
    if pk:
        due = due.filter(pk=pk)
    if busy:
        due = due.exclude(kind="create", meeting__in=Meeting.objects.filter(account__in=busy))
    job = due.order_by("next_attempt").first()
    if job:
        job.status, job.started, job.attempts = "running", now, job.attempts + 1
        job.save()
    return job


def _still_allowed(job, meeting):
    """Refuse what somebody asked for who may no longer do so.

    A guest list only carries out what the meeting itself says, so it goes on when whoever made the
    meeting has left.
    """
    if job.kind != "guests" and not (job.actor.is_active and may_ask_google(job.actor, meeting, job.kind)):
        raise PermissionDenied("A required permission is missing.")


def process_one(pk=None, timeout=google.PATIENCE, go_on=lambda: True):
    """Do one request. A long one asks `go_on` between its parts, and stays queued when that says no."""
    with transaction.atomic():
        job = _claim(pk)
    if not job:
        return False
    try:
        if job.meeting.cancelled_at:
            raise google.ProviderError("The meeting was cancelled.")
        _still_allowed(job, job.meeting)
        result = run_remote(job, timeout, go_on)
        with transaction.atomic():
            current = MeetJob.objects.select_for_update().get(pk=job.pk)
            if current.status != "running" or current.started != job.started:
                return True
            meeting = Meeting.objects.select_for_update().get(pk=job.meeting_id)
            job.actor.refresh_from_db(fields=["is_active"])
            _still_allowed(job, meeting)
            current.status, current.error = "succeeded", ""
            if job.kind == "create":
                _use_space(job.actor, meeting, *result)
            elif job.kind == "entry":
                if meeting.entry != job.meeting.entry:
                    current.status, current.next_attempt = "queued", timezone.now()
                elif meeting.entry == "invited":
                    _queue_guests(job.actor, meeting)
            elif job.kind == "guests":
                if result and meeting.entry == "invited" and not meeting.cancelled_at:
                    # Not a failure: Google takes only so many in a minute.
                    current.status, current.attempts = "queued", 0
                    current.next_attempt = timezone.now() + timedelta(seconds=45)
            elif job.kind == "discover":
                for name, start, end in result:
                    conference, fresh = Conference.objects.get_or_create(
                        resource=name,
                        defaults={
                            "meeting": meeting,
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
            current.save()
    except Stopped:
        # Not a try: nothing went wrong.
        MeetJob.objects.filter(pk=job.pk, status="running", started=job.started).update(
            status="queued", attempts=job.attempts - 1, next_attempt=timezone.now()
        )
    except Exception as error:
        _failed(job, error)
    return True


def _use_space(actor, meeting, space, uri, entry):
    """Give a meeting the link that Google made, unless staff typed one in while Google was working."""
    if meeting.creation_mode != "create" or meeting.space:
        return
    meeting.space, meeting.join_uri, meeting.status, meeting.error = space, uri, "ready", ""
    meeting.save(update_fields=["space", "join_uri", "status", "error"])
    if meeting.cancelled_at:
        return
    if entry != ACCESS[meeting.entry]:
        _queue_entry(actor, meeting)
    elif meeting.entry == "invited":
        _queue_guests(actor, meeting)


def _queue_guests(actor, meeting):
    if not MeetJob.objects.filter(meeting=meeting, kind="guests", status="queued").exists():
        MeetJob.objects.create(meeting=meeting, actor=actor, kind="guests")


def address_changed(user):
    """Invite somebody again, under their new address, to the calls they were on the guest list of."""
    guests = MeetGuest.objects.filter(
        user=user, meeting__cancelled_at=None, meeting__starts__gte=not_over_since()
    ).select_related("meeting__organizer")
    # A co-host is added again when they press Join.
    guests.filter(cohost=True).delete()
    for guest in guests.filter(cohost=False):
        guest.status = "waiting"
        guest.save(update_fields=["status"])
        # A call that is open to everyone needs the new address only when staff close it again.
        if guest.meeting.entry == "invited":
            _queue_guests(guest.meeting.organizer, guest.meeting)


def came_back(user):
    """Tell somebody whose account was off what happened to their meetings meanwhile, and invite them to
    the calls that nobody told Google about."""
    for meeting in Meeting.objects.filter(
        audience=user, notice__isnull=False, starts__gte=not_over_since()
    ).select_related("notice"):
        newest = meeting.notice.revisions.filter(state="published").order_by("-number").first()
        told = Recipient.objects.filter(revision__item=meeting.notice, user=user)
        # A meeting that they never heard of and that was cancelled is no news.
        if (
            newest is None
            or told.filter(revision=newest).exists()
            or (meeting.cancelled_at and not told.exists())
        ):
            continue
        publishing.send_out(newest, {user.pk: audiences.batches_of([user.pk]).get(user.pk)})
    for meeting in Meeting.objects.filter(
        audience=user, entry="invited", cancelled_at=None, starts__gte=not_over_since()
    ).exclude(space=""):
        if not meeting.guests.filter(user=user, status="added").exists():
            _queue_guests(meeting.organizer, meeting)


def _failed(job, error):
    known = isinstance(error, (google.ProviderError, ValidationError, PermissionDenied))
    if not known:
        # Only the kind: the text of an error can hold an address or a name.
        logger.error("Meeting job failed: %s", type(error).__name__)
    message = (
        str(error)
        if isinstance(error, google.ProviderError)
        else "This job stopped because of an unexpected problem."
        if not known
        else "Whoever asked for this may no longer do it, or Google Meet is not set up."
    )[:300]
    # A link that was made but got lost is not used by anybody, so making another one does no harm.
    retry = (not known or getattr(error, "retryable", False)) and job.attempts < MAX_ATTEMPTS
    with transaction.atomic():
        current = MeetJob.objects.select_for_update().get(pk=job.pk)
        if current.status != "running" or current.started != job.started:
            return
        current.status, current.error = "queued" if retry else "failed", message
        current.next_attempt = timezone.now() + timedelta(minutes=2 ** (job.attempts - 1))
        current.save()
        if job.kind == "create":
            Meeting.objects.filter(pk=job.meeting_id, space="", creation_mode="create").update(
                status=current.status, error=message
            )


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


def _registration(user):
    """The roll number, which tells two students with the same name apart. Staff have none."""
    return user.student.registration if hasattr(user, "student") else ""


def report(user, conference):
    meeting = conference.meeting
    access.require(user, "meeting.attendance.read", meeting.area)
    groups = {}
    # An account that somebody uses now counts before one that somebody used earlier.
    identities = {
        identity.subject: identity.user
        for accounts in (FormerGoogleIdentity, GoogleIdentity)
        for identity in accounts.objects.select_related("user__student")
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
                "registration": _registration(identity),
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
            "registration": g["registration"],
            "in_audience": g["in_audience"],
            "seconds": merge_seconds(g["intervals"]),
            "sessions": len(g["intervals"]),
        }
        for g in sorted(
            groups.values(),
            key=lambda g: ((g["portal_name"] or g["display_name"]).casefold(), g["registration"]),
        )
    ]
    matched = {g["user_id"] for g in groups.values() if g["user_id"]}
    from django.contrib.auth.models import User

    return {
        "conference_id": conference.pk,
        "resource": conference.resource,
        "status": conference.status,
        "imported_at": conference.imported_at.isoformat() if conference.imported_at else None,
        "rows": rows,
        "without_matched_session": sorted(
            (
                {
                    "user_id": u.pk,
                    "name": u.get_full_name() or u.username,
                    "registration": _registration(u),
                }
                for u in User.objects.filter(pk__in=targets - matched).select_related("student")
            ),
            key=lambda u: (u["name"].casefold(), u["registration"]),
        ),
        "explanation": "Connection duration is not proof of attention. No matched session is not evidence of absence. Unlinked, anonymous and phone participants remain unmatched.",
    }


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
    conferences, jobs, sizes, guests, entries = {}, {}, {}, {}, {}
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
            .values("meeting_id", "id", "kind", "status", "attempts", "error", "started")
        ):
            pk, started = row.pop("meeting_id"), row.pop("started")
            jobs.setdefault(pk, []).append(row)
            if row["kind"] == "entry":
                entries.setdefault(pk, []).append((row["status"], started))
        sizes = dict(
            Meeting.audience.through.objects.filter(meeting__in=managed, user__is_active=True)
            .values_list("meeting_id")
            .annotate(Count("pk"))
        )
        for pk, status, count in (
            MeetGuest.objects.filter(meeting__in=managed, cohost=False, user__is_active=True)
            .values_list("meeting_id", "status")
            .annotate(Count("pk"))
        ):
            guests.setdefault(pk, {})[status] = count
    found = {
        "conferences": conferences,
        "jobs": jobs,
        "sizes": sizes,
        "guests": guests,
        "entries": entries,
    }
    return [
        _listed(
            meeting,
            perms,
            staff,
            may_change(user, meeting, perms),
            not staff or may_join(user, meeting, perms) or meeting.pk in invited,
            found,
        )
        for meeting, perms, staff in rows
    ]


def _listed(meeting, perms, staff, changes, joins, found):
    changes = changes and not meeting.cancelled_at and not over(meeting)
    invited, listed = found["sizes"].get(meeting.pk, 0), found["guests"].get(meeting.pk, {})
    return {
        "id": meeting.pk,
        "title": meeting.title,
        "starts": meeting.starts.isoformat(),
        "minutes": meeting.minutes,
        # A student sees one meeting, and nothing about the calls of the others.
        "group": str(meeting.group) if meeting.group and staff else None,
        "invited": invited if staff else None,
        "status": meeting.status,
        "area_id": meeting.area_id,
        "audience": meeting.audience_label,
        "joinable": joins and bool(meeting.join_uri) and not meeting.cancelled_at,
        # For staff to pass on. A student joins with the button, so that the right account is used.
        "link": meeting.join_uri if staff and joins and not meeting.cancelled_at else "",
        "cancelled": bool(meeting.cancelled_at),
        "cancel_reason": meeting.cancel_reason,
        # What staff need to change it: the link they typed, or who gets in at the one that Google made.
        "change": {
            "join_uri": None if meeting.space else meeting.join_uri,
            "entry": meeting.entry if meeting.account_id else None,
        }
        if changes
        else None,
        # Who gets in at the link that Google made, and whether Google has set it that way.
        "entry": {"wanted": meeting.entry, "state": _state_of(found["entries"].get(meeting.pk, []))}
        if staff and meeting.space
        else None,
        "guests": {
            "added": listed.get("added", 0),
            "refused": listed.get("refused", 0),
            "waiting": max(0, invited - listed.get("added", 0) - listed.get("refused", 0)),
        }
        if staff and meeting.entry == "invited" and meeting.space
        else None,
        "can_import": "meeting.attendance.import" in perms
        and bool(meeting.space)
        and not meeting.cancelled_at
        and google.configured(),
        "can_read": "meeting.attendance.read" in perms,
        "error": meeting.error if staff else "",
        "conferences": found["conferences"].get(meeting.pk, []) if staff else [],
        "jobs": found["jobs"].get(meeting.pk, [])[:JOBS_SHOWN] if staff else [],
    }

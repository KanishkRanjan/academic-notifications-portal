"""Google Calendar sync for published exam seats and class sessions. Off until configured.

The college's Google Workspace grants a service account domain-wide delegation for the Calendar
scope. Each lab group gets one portal-owned class calendar, shared read-only with its current
members and added to their calendar lists, so a week of classes costs one event per session and
lab group, not one per student. Each exam seat becomes an event in the student's own calendar.

Every event carries the portal's id in extendedProperties.private, so a retried create finds the
event it already made instead of making a second one. Without configuration nothing is queued and
the status says so: the portal never reports a sync that did not happen.
"""

import hashlib
import json
import logging
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from . import documents
from .models import Batch, CalendarEvent, CalendarShare, LabGroup, Membership, Seat, TimetableCoverage

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/calendar"
API = "https://www.googleapis.com/calendar/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
MAX_ATTEMPTS = 6
AGAIN = timedelta(days=1)  # after this a class calendar that some students did not get is tried again
LONGEST = timedelta(minutes=15)  # a job that runs longer was interrupted
transport = None  # tests install an httpx.MockTransport here; nothing else sets it
_tokens = {}


class ProviderError(Exception):
    def __init__(self, message, retryable=False, status=None):
        self.retryable = retryable
        self.status = status
        super().__init__(message)


def configured():
    path = settings.GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE
    return bool(
        path and Path(path).is_file() and settings.GOOGLE_CALENDAR_OWNER and settings.GOOGLE_CALENDAR_DOMAIN
    )


def status():
    events = {
        s: CalendarEvent.objects.filter(status=s).count()
        for s in ("queued", "running", "synced", "failed", "skipped")
    }
    if not configured():
        return {
            "configured": False,
            "detail": "Calendar sync is off. Set GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE, GOOGLE_CALENDAR_OWNER and "
            "GOOGLE_CALENDAR_DOMAIN as described in docs/CALENDAR.md. Students still see their seats and "
            "classes in the portal.",
            "events": events,
            "calendars": {},
            "failures": [],
            "without_groups": [],
        }
    return {
        "configured": True,
        "detail": "Calendar sync is on. Synced means Google accepted the change.",
        "events": events,
        "calendars": {
            s: CalendarShare.objects.filter(status=s).count()
            for s in ("queued", "running", "synced", "failed")
        },
        "failures": sorted(
            set(CalendarEvent.objects.filter(status="failed").values_list("error", flat=True)[:50])
            | set(CalendarShare.objects.filter(status="failed").values_list("error", flat=True)[:50])
        )[:10],
        "without_groups": _without_groups(),
    }


def _without_groups():
    """Batches with classes ahead but no lab group, so nobody there gets them in a calendar."""
    found = (
        Batch.objects.open()
        .filter(
            pk__in=TimetableCoverage.objects.filter(
                document__status="published", ends__gte=documents.today()
            ).values("batch")
        )
        .exclude(pk__in=LabGroup.objects.open().values("batch"))
    )
    return [documents.batch_name(b) for b in found.select_related("year", "period").order_by("name")]


# Queueing -------------------------------------------------------------------------------------


def _nothing_to_do():
    """While sync is off nothing is added, but what no longer counts is still marked for removal."""
    return not configured() and not CalendarEvent.objects.filter(deleted=False).exists()


def queue_document(document):
    """Queue calendar changes after a document is published or taken down."""
    if _nothing_to_do():
        return 0
    if document.kind == "timetable":
        return _queue_classes(document)
    if document.status == "withdrawn":
        return _remove(CalendarEvent.objects.filter(seat__document=document, deleted=False))
    queued = 0
    if document.replaces_id:
        queued += _remove(CalendarEvent.objects.filter(seat__document_id=document.replaces_id, deleted=False))
    if not configured():
        return queued
    events = CalendarEvent.objects.bulk_create(
        CalendarEvent(owner=seat.student.user, calendar="primary", seat=seat)
        for seat in Seat.objects.filter(document=document).select_related("student__user")
    )
    return queued + len(events)


def _upcoming(user):
    return CalendarEvent.objects.filter(owner=user, seat__ends__gt=timezone.now(), deleted=False)


def address_changed(user, before):
    """Move somebody's coming exams from the Google account of their old address to the new one."""
    if before.casefold() == user.email.casefold():
        return
    events = list(_upcoming(user).select_for_update(of=("self",)))
    # One that is being written right now may still reach the old account.
    moved = [e for e in events if e.address or e.status == "running"]
    for event in moved:
        event.address = event.address or before
    CalendarEvent.objects.bulk_update(moved, ["address"])
    _remove(CalendarEvent.objects.filter(pk__in=[e.pk for e in moved]))
    CalendarEvent.objects.bulk_create(
        CalendarEvent(owner=user, calendar="primary", seat_id=event.seat_id) for event in moved
    )
    _again(user)


def came_back(user):
    """Write the exams that were left out while this account was off."""
    _again(user)


def _again(user):
    _upcoming(user).filter(status__in=["skipped", "failed"]).update(
        status="queued", attempts=0, next_attempt=timezone.now(), error=""
    )


def _remove(events):
    return events.update(deleted=True, status="queued", attempts=0, next_attempt=timezone.now(), error="")


def _queue_classes(document):
    first, last = documents.span(document)
    return _queue_dates(documents.batch_ids(document), first, last)


def queue_holiday(*dates):
    """Queue calendar changes after a holiday is added, moved or removed. Takes (first, last) pairs."""
    if _nothing_to_do():
        return 0
    first, last = min(d for d, _ in dates), max(d for _, d in dates)
    return _queue_dates(list(documents.Shown(first, last).by_batch), first, last)


def _queue_dates(batches, first, last):
    """Bring the class calendars in line with what students see on these dates, from today on.

    An event for a class that did not change moves to the new timetable's record without a call to
    Google, so changing one class of a long timetable changes only that class's events.
    """
    first = max(first, documents.today())
    if last < first:
        return 0
    labs = {}
    for lab in LabGroup.objects.open().filter(batch__in=batches):
        labs.setdefault(lab.batch_id, []).append(lab.pk)
    every = [pk for found in labs.values() for pk in found]
    wanted = {}
    for session in documents.classes(first, (last - first).days + 1, batches, every):
        groups = {pk for b in session.for_batches for pk in labs.get(b.pk, [])}
        for pk in groups | {g.pk for g in session.for_labs}:
            wanted[_class_key(pk, session)] = (pk, session)
    moved, stale = [], []
    for event in CalendarEvent.objects.filter(
        lab_group__batch__in=batches,
        deleted=False,
        session__starts__gte=documents.at(first, "00:00"),
        session__starts__lt=documents.at(last + timedelta(days=1), "00:00"),
    ).select_related("session"):
        current = wanted.pop(_class_key(event.lab_group_id, event.session), None)
        if current is None:
            stale.append(event.pk)
        elif event.session_id != current[1].pk:
            event.session = current[1]
            moved.append(event)
    CalendarEvent.objects.bulk_update(moved, ["session"], batch_size=1000)
    if not configured():
        return _remove(CalendarEvent.objects.filter(pk__in=stale))
    groups = {pk for pk, _ in wanted.values()}
    CalendarShare.objects.filter(lab_group__in=groups, status="synced").update(
        status="queued", attempts=0, next_attempt=timezone.now()
    )
    CalendarShare.objects.bulk_create(
        (CalendarShare(lab_group_id=pk) for pk in sorted(groups)), ignore_conflicts=True
    )
    CalendarEvent.objects.bulk_create(
        (
            CalendarEvent(calendar=f"group:{pk}", lab_group_id=pk, session=session)
            for pk, session in wanted.values()
        ),
        batch_size=1000,
    )
    return _remove(CalendarEvent.objects.filter(pk__in=stale)) + len(wanted)


def queue_members():
    """Queue every class calendar whose readers are no longer the current members of its lab group.

    People move, leave and come back in many places, and some of it is planned ahead. So each run
    compares, instead of every one of those places having to tell. A calendar that failed is tried
    again once a day, for those who are still missing. While somebody still has to lose it, that is
    as often as for any other job.
    """
    current, due, now = members(), [], timezone.now()
    for share in CalendarShare.objects.filter(status__in=["synced", "failed"]).exclude(calendar_id=""):
        wanted, has = current.get(share.lab_group_id, set()), set(share.shared_with)
        leaving = (has | set(share.asked)) - wanted
        # The time in a failed job is when its last try would have been over.
        fresh = share.status == "synced" or share.next_attempt < now - AGAIN
        if (wanted != has or leaving) and (fresh or (leaving and share.attempts < MAX_ATTEMPTS)):
            share.attempts = 0 if fresh else share.attempts
            share.status, share.next_attempt = "queued", now
            due.append(share)
    CalendarShare.objects.bulk_update(due, ["status", "attempts", "next_attempt"])
    return len(due)


def queue_labs(batch):
    """After lab groups were added, removed or renamed: calendars for the new ones, and the names as they are now."""
    if not configured():
        return 0
    last = TimetableCoverage.objects.filter(batch=batch, document__status="published").aggregate(
        last=Max("ends")
    )["last"]
    queue_names(batch)
    return _queue_dates([batch.pk], documents.today(), last) if last else 0


def queue_names(batch):
    """Bring the names of a batch's class calendars up to date."""
    if configured():
        CalendarShare.objects.filter(lab_group__batch=batch).exclude(calendar_id="").update(
            status="queued", attempts=0, next_attempt=timezone.now(), error=""
        )


def _class_key(lab_id, session):
    return (
        lab_id,
        session.starts,
        session.ends,
        session.subject_label,
        session.kind,
        tuple(session.rooms),
    )


def retry_failed():
    now = timezone.now()
    count = CalendarEvent.objects.filter(status="failed").update(
        status="queued", attempts=0, next_attempt=now, error=""
    )
    count += CalendarShare.objects.filter(status="failed").update(
        status="queued", attempts=0, next_attempt=now, error=""
    )
    return count


# Google access --------------------------------------------------------------------------------


def token(subject):
    cached = _tokens.get(subject)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    from google.auth import crypt, jwt

    path = settings.GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE
    info = json.loads(Path(path).read_text())
    signer = crypt.RSASigner.from_service_account_info(info)
    now = int(time.time())
    claims = {
        "iss": info["client_email"],
        "scope": SCOPE,
        "aud": TOKEN_URL,
        "sub": subject,
        "iat": now,
        "exp": now + 3600,
    }
    data = call(
        "POST",
        TOKEN_URL,
        None,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": jwt.encode(signer, claims).decode(),
        },
    )
    if not isinstance(data.get("access_token"), str):
        raise ProviderError("Google did not issue an access token.")
    _tokens[subject] = (data["access_token"], now + int(data.get("expires_in", 3600)))
    return data["access_token"]


def call(method, url, subject, **kwargs):
    headers = {"Authorization": f"Bearer {token(subject)}"} if subject else {}
    try:
        with httpx.Client(transport=transport, timeout=20, follow_redirects=False) as client:
            response = client.request(method, url, headers=headers, **kwargs)
    except httpx.TransportError:
        raise ProviderError("Google could not be reached.", retryable=True) from None
    if response.status_code == 204:
        return {}
    if response.status_code >= 300:
        reason = ""
        try:
            error = response.json().get("error")
            reason = (
                error.get("errors", [{}])[0].get("reason", "")
                if isinstance(error, dict)
                else str(error or "")
            )
        except (ValueError, AttributeError, IndexError, TypeError):
            pass
        reason = "".join(ch for ch in reason if ch.isalnum() or ch in "_-")[:60]
        retryable = response.status_code in {429, 500, 502, 503, 504} or reason in {
            "rateLimitExceeded",
            "userRateLimitExceeded",
        }
        raise ProviderError(
            f"Google answered {response.status_code}{f' ({reason})' if reason else ''}.",
            retryable=retryable,
            status=response.status_code,
        )
    try:
        data = response.json()
    except ValueError:
        raise ProviderError("Google returned an invalid response.") from None
    if not isinstance(data, dict):
        raise ProviderError("Google returned an invalid response.")
    return data


# Work -----------------------------------------------------------------------------------------


def body_for(event):
    zone = settings.ACADEMIC_TIME_ZONE
    private = {"private": {"portal": str(event.pk)}}
    if event.seat_id:
        seat = event.seat
        return {
            "summary": f"Exam: {seat.document.title}",
            "location": f"Room {seat.room}",
            "description": f"Your seat: Room {seat.room} · {seat.position}. From the published seating plan.",
            "start": {"dateTime": seat.starts.isoformat(), "timeZone": zone},
            "end": {"dateTime": seat.ends.isoformat(), "timeZone": zone},
            "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 60}]},
            "extendedProperties": private,
        }
    session = event.session
    rooms = ", ".join(session.rooms)
    return {
        "summary": documents.class_title(session.subject_label, session.kind),
        "location": f"Room {rooms}" if rooms else "",
        "description": "From the published timetable.",
        "start": {"dateTime": session.starts.isoformat(), "timeZone": zone},
        "end": {"dateTime": session.ends.isoformat(), "timeZone": zone},
        "extendedProperties": private,
    }


def in_domain(email):
    return bool(email) and email.lower().endswith("@" + settings.GOOGLE_CALENDAR_DOMAIN.lower())


ACCOUNT_OFF = "The student's account is deactivated."


def sync_event(event):
    if event.seat_id:
        if event.deleted and not event.address and not event.google_id:
            event.status = "synced"  # it was never written
            return
        subject, calendar = event.address or event.owner.email, "primary"
        if not event.address:
            if not event.owner.is_active:
                event.status, event.error = "skipped", ACCOUNT_OFF
                return
            if not in_domain(subject):
                event.status, event.error = (
                    "skipped",
                    "The student's account is outside the Workspace domain.",
                )
                return
            # Kept before Google is asked: the event is found there again even if the address changes.
            event.address = subject
            event.save(update_fields=["address"])
    else:
        subject = settings.GOOGLE_CALENDAR_OWNER
        calendar = (
            CalendarShare.objects.filter(lab_group=event.lab_group)
            .values_list("calendar_id", flat=True)
            .first()
        )
        if not calendar:
            raise ProviderError("The class calendar is not created yet.", retryable=True)
    base = f"{API}/calendars/{quote(calendar, safe='')}/events"
    if not event.google_id:
        found = call(
            "GET", base, subject, params={"privateExtendedProperty": f"portal={event.pk}", "maxResults": 2}
        )
        items = found.get("items") or []
        event.google_id = items[0]["id"] if items else ""
        if event.seat_id and not (event.google_id or event.deleted or event.owner.is_active):
            # Turned off since an earlier try, which wrote nothing.
            event.status, event.error = "skipped", ACCOUNT_OFF
            return
    if event.deleted:
        if event.google_id:
            try:
                call("DELETE", f"{base}/{quote(event.google_id, safe='')}", subject)
            except ProviderError as error:
                if error.status not in {404, 410}:
                    raise
        event.status = "synced"
        return
    body = body_for(event)
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    if event.google_id and event.fingerprint == fingerprint:
        event.status = "synced"
        return
    if event.google_id:
        call("PUT", f"{base}/{quote(event.google_id, safe='')}", subject, json=body)
    else:
        event.google_id = call("POST", base, subject, json=body)["id"]
    event.fingerprint = fingerprint
    event.status = "synced"


def members(**only):
    """The addresses that may read each lab group's calendar, by lab group."""
    now, found = timezone.now(), {}
    for lab_group, email in (
        Membership.objects.filter(
            lab_group__isnull=False,
            cancelled_at=None,
            starts__lte=now,
            status__in=["active", "repeat"],
            student__user__is_active=True,
            **only,
        )
        .filter(Q(ends__isnull=True) | Q(ends__gt=now))
        .values_list("lab_group", "student__user__email")
    ):
        if in_domain(email):
            found.setdefault(lab_group, set()).add(email.lower())
    return found


def sync_share(share):
    owner, group = settings.GOOGLE_CALENDAR_OWNER, share.lab_group
    name = f"Classes · {group.batch.name} · {group.name}"
    fresh = False
    if not share.calendar_id:
        share.calendar_id = _made_before(share)
        if not share.calendar_id:
            made = call(
                "POST",
                f"{API}/calendars",
                owner,
                json={
                    "summary": name,
                    "description": f"Weekly classes from the academic portal. Read-only. Portal id: {share.key}",
                    "timeZone": settings.ACADEMIC_TIME_ZONE,
                },
            )
            share.calendar_id, fresh = made["id"], True
        share.save(update_fields=["calendar_id"])
    calendar = quote(share.calendar_id, safe="")
    wanted = members(lab_group=share.lab_group_id).get(share.lab_group_id, set())
    # Whoever left goes first: a problem with a new member must not keep the calendar open to them.
    for email in sorted({*share.shared_with, *share.asked} - wanted):
        _stop_sharing(share.calendar_id, email)
        share.shared_with = sorted(set(share.shared_with) - {email})
        share.asked = sorted(set(share.asked) - {email})
        share.save(update_fields=["shared_with", "asked"])
    refused = 0
    for email in sorted(wanted - set(share.shared_with)):
        # Kept before Google is asked, so that access given without an answer is taken back later.
        share.asked = sorted({*share.asked, email})
        share.save(update_fields=["asked"])
        try:
            _share_with(share.calendar_id, email)
        except ProviderError as error:
            # Something about this one address. Anything else stops the round.
            if error.retryable or error.status not in {400, 403, 404}:
                raise
            refused += 1
        else:
            share.shared_with = sorted({*share.shared_with, email})
        share.asked = sorted(set(share.asked) - {email})
        share.save(update_fields=["shared_with", "asked"])
    if not fresh:
        call("PATCH", f"{API}/calendars/{calendar}", owner, json={"summary": name})
    if refused:
        students = "1 student" if refused == 1 else f"{refused} students"
        raise ProviderError(
            f"{name}: Google refused the address of {students}. The others have the calendar."
        )
    share.status = "synced"


def _made_before(share):
    """The calendar of this lab group if Google made it but the answer was lost."""
    params = {"minAccessRole": "owner", "maxResults": 250}
    while True:
        found = call("GET", f"{API}/users/me/calendarList", settings.GOOGLE_CALENDAR_OWNER, params=params)
        for item in found.get("items") or []:
            if str(share.key) in item.get("description", ""):
                return item["id"]
        if not found.get("nextPageToken"):
            return ""
        params = {**params, "pageToken": found["nextPageToken"]}


def _share_with(calendar_id, email):
    """Let one student read a class calendar and put it in their list, or neither."""
    owner, access = settings.GOOGLE_CALENDAR_OWNER, f"{API}/calendars/{quote(calendar_id, safe='')}/acl"
    call(
        "POST",
        access,
        owner,
        params={"sendNotifications": "false"},
        json={"role": "reader", "scope": {"type": "user", "value": email}},
    )
    try:
        call("POST", f"{API}/users/me/calendarList", email, json={"id": calendar_id})
    except ProviderError as error:
        if error.status == 409:  # already in the list
            return
        if not error.retryable:
            try:
                _stop_sharing(calendar_id, email)
            except ProviderError:
                raise ProviderError(
                    "Google did not take back access to a calendar.", retryable=True
                ) from None
        raise


def _stop_sharing(calendar_id, email):
    owner, rule = settings.GOOGLE_CALENDAR_OWNER, quote("user:" + email, safe="")
    try:
        call("DELETE", f"{API}/calendars/{quote(calendar_id, safe='')}/acl/{rule}", owner)
    except ProviderError as error:
        if error.status not in {404, 410}:
            raise


def _claim(model):
    """Take one job. An interrupted one is done again: Google keeps one event for each portal id."""
    now = timezone.now()
    model.objects.filter(status="running", next_attempt__lte=now, attempts__gte=MAX_ATTEMPTS).update(
        status="failed", error="This job was interrupted too often."
    )
    with transaction.atomic():
        row = (
            model.objects.select_for_update(skip_locked=True)
            .filter(status__in=["queued", "running"], next_attempt__lte=now)
            .order_by("next_attempt")
            .first()
        )
        if row:
            row.attempts += 1
            row.status = "running"
            row.next_attempt = now + LONGEST
            row.save(update_fields=["attempts", "status", "next_attempt"])
        return row


def _finish(row, work):
    claimed = row.next_attempt
    try:
        work(row)
        if row.status != "skipped":
            row.error = ""
    except Exception as error:
        known = isinstance(error, ProviderError)
        if not known:
            # Only the kind: the text of an error can hold an address or a name.
            logger.error("Calendar job failed: %s", type(error).__name__)
        row.error = str(error)[:300] if known else "This job stopped because of an unexpected problem."
        if (not known or error.retryable) and row.attempts < MAX_ATTEMPTS:
            row.status = "queued"
            row.next_attempt = timezone.now() + timedelta(seconds=30 * 2**row.attempts)
        else:
            row.status = "failed"
    # Somebody may have queued this row again meanwhile, to remove an event or point it at another class. That
    # wish stays, and only what Google just said is added to it.
    kept = [f for f in ("google_id", "fingerprint") if hasattr(row, f)]
    mine = type(row).objects.filter(pk=row.pk)
    values = {f: getattr(row, f) for f in [*kept, "status", "attempts", "next_attempt", "error"]}
    if not mine.filter(status="running", next_attempt=claimed).update(**values) and kept:
        mine.update(**{f: values[f] for f in kept})


def process_one():
    """Do one queued calendar job: class calendars and their sharing first, then events."""
    if not configured():
        return False
    for model, work in ((CalendarShare, sync_share), (CalendarEvent, sync_event)):
        row = _claim(model)
        if row:
            _finish(row, work)
            return True
    return False

"""Reminders about a post, sent only to recipients who still have to open it or act on it.

Staff send one from the report. `queue_reminders` sends the automatic ones, only for posts that ask
for something: the day before the deadline, once after it, or weekly when there is no deadline. A
student hears about the same post at most once a day, whoever sends it.

Students who are away or have left the college hear nothing. A reminder moves the post to the top of the
student's inbox and queues an email where they receive emails for that type of post. A phone that is
turned on rings too. It is not proof that it was read.
"""

import datetime
import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, Max, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from . import access, phones, post_requests, reports
from .models import Outbox, Recipient, Reminder, Revision
from .roster import studying

logger = logging.getLogger(__name__)

PREFIX = "reminder:"
WEEK = 7  # days


def is_current(revision, now):
    """Whether students see this version now. A replaced or withdrawn one is never reminded about."""
    if revision.state != "published" or revision.item.withdrawn or revision.effective_at > now:
        return False
    newest = (
        revision.item.revisions.filter(state="published", effective_at__lte=now)
        .order_by("-effective_at", "-number")
        .values_list("pk", flat=True)
        .first()
    )
    return newest == revision.pk


def waiting(revision, now, asks):
    """Current students who can still act on this version and were not reminded today."""
    midnight = now.astimezone(reports.zone()).replace(hour=0, minute=0, second=0, microsecond=0)
    current = Recipient.objects.filter(revision=revision, user__is_active=True, user__in=studying(now))
    if revision.item.kind == "timetable":
        # Whoever left the batch can no longer open its notice.
        current = current.filter(user__in=access.class_card_readers(revision.item.area.scope.batch_id))
    return (
        asks.annotate(current)
        .filter(reports.MISSING)
        .filter(Q(asks=False) | Q(left_open=True))
        .exclude(reminders__at__gte=midnight)
        .select_related("user")
    )


def _send(revision, recipients, kind, now, actor=None, note="", deadline=None):
    """Record one reminder and queue its emails and notifications. Returns the recipients it reaches."""
    recipients = list(recipients)
    email = reports.wants_email(revision, [r.user_id for r in recipients])
    by_email = {r.pk for r in recipients if r.user_id in email and r.user.email}
    # Those who turned such posts off since it was published hear nothing.
    inbox = reports.wants_inbox(revision, recipients)
    shown = {r.pk for r in inbox}
    reached = [r for r in recipients if r.pk in shown or r.pk in by_email]
    if not reached:
        return []
    reminder = Reminder.objects.create(
        revision=revision, kind=kind, sent_by=actor, note=note, deadline=deadline, at=now
    )
    reminder.recipients.set(reached)
    Outbox.objects.bulk_create(
        Outbox(recipient=r, reason=f"{PREFIX}{reminder.pk}") for r in reached if r.pk in by_email
    )
    phones.queue(inbox, f"{PREFIX}{reminder.pk}")
    return reached


@transaction.atomic
def remind(actor, revision_id, recipient_ids, note):
    """Remind chosen recipients now. Anyone done, excused or already reminded today is left out."""
    if (
        not isinstance(recipient_ids, list)
        or not recipient_ids
        or len(recipient_ids) > 5000
        or any(type(pk) is not int for pk in recipient_ids)
    ):
        raise ValidationError("Choose the students to remind.")
    if not isinstance(note, str) or len(note.strip()) > 300:
        raise ValidationError("Keep the note to 300 characters.")
    access.lock_portal()
    revision = get_object_or_404(Revision.objects.select_related(*reports.REPORT_FIELDS), pk=revision_id)
    viewer, wanted = reports.Viewer(actor), set(recipient_ids)
    chosen = list(Recipient.objects.filter(pk__in=wanted, revision=revision))
    if len(chosen) != len(wanted) or not all(
        viewer.covers(revision, r.batch_id, action) for r in chosen for action in ("reports", "publish")
    ):
        raise PermissionDenied("You cannot remind some of these students about this post.")
    if not is_current(revision, viewer.now):
        raise ValidationError(
            "Students no longer see this version, so there is nothing to remind them about."
        )
    reached = _send(
        revision,
        waiting(revision, viewer.now, viewer.asks([revision])).filter(pk__in=wanted),
        Reminder.Kind.STAFF,
        viewer.now,
        actor,
        note.strip(),
    )
    if not reached:
        raise ValidationError(
            "Nobody was reminded. They are done or excused, were already reminded today, turned off these "
            "notices, left the batch or are not studying at the moment."
        )
    access.audit(actor, "post.remind", revision.pk, note.strip(), {"students": len(reached)})
    return {"reminded": len(reached), "left_out": len(wanted) - len(reached)}


def _due(revision, now, asks):
    """The automatic reminders a post may need today, one deadline at a time.

    A form or poll keeps its own deadline, and once that has passed there is nothing left to do.
    """
    shown, today = reports.visible_from(revision), reports.local_day(now)
    if reports.local_day(shown) == today:
        return  # the notice itself only just went out
    deadlines = {}
    for kind in asks.kinds(revision):
        deadlines.setdefault(asks.due(revision, kind), []).append(kind)
    for deadline, kinds in sorted(deadlines.items(), key=lambda d: (d[0] is None, d[0] or now)):
        own = [k for k in kinds if k in post_requests.OWN]
        # Someone who joined after the deadline has none, so they hear about it weekly.
        weekly = asks.left(kinds) if deadline is None else asks.left(own) & post_requests.NOT_THEIRS
        if deadline is None or own:
            rows = waiting(revision, now, asks).filter(weekly).annotate(last=Max("reminders__at"))
            yield (
                Reminder.Kind.WEEKLY,
                None,
                # By the day, not the hour: the daily job does not start at the same second each morning.
                [
                    r
                    for r in rows
                    if (today - reports.local_day(max(r.last or shown, r.added_at or shown, shown))).days
                    >= WEEK
                ],
            )
        if deadline is None:
            continue
        last_day = reports.local_day(deadline)
        if now < deadline and today >= last_day - datetime.timedelta(days=1):
            kind = Reminder.Kind.DUE
        elif now >= deadline and today > last_day:
            kind, kinds = Reminder.Kind.LATE, own
        else:
            continue
        if kinds:
            sent = Reminder.objects.filter(kind=kind, deadline=deadline, recipients=OuterRef("pk"))
            rows = waiting(revision, now, asks).filter(asks.left(kinds))
            if kind == Reminder.Kind.LATE:
                rows = rows.filter(Q(added_at=None) | ~post_requests.NOT_THEIRS)
            yield kind, deadline, list(rows.filter(~Exists(sent)))


@transaction.atomic
def _send_due(item):
    """Send the automatic reminders of one post. Somebody may have answered or changed it a moment ago."""
    access.lock_portal()
    now, total = timezone.now(), 0
    for revision in reports.current_versions(now, item=item):
        for kind, deadline, recipients in _due(revision, now, post_requests.Asks([revision], now)):
            if recipients:
                total += len(_send(revision, recipients, kind, now, deadline=deadline))
    return total


def queue_automatic():
    """Send the automatic reminders due today. Running it again the same day sends nothing more.

    Looking through the posts of all years takes a while, so the portal is locked only for a post that
    has some to send. A post with a problem is left out and named in the log, so that the others still
    get theirs.
    """
    now, total = timezone.now(), 0
    for revision in reports.current_versions(now):
        if not post_requests.asked(revision):
            continue
        try:
            with transaction.atomic():
                # Read again: this post may have been corrected since the round began.
                due = any(
                    rows
                    for newest in reports.current_versions(now, item=revision.item_id)
                    for *_, rows in _due(newest, now, post_requests.Asks([newest], now))
                )
            total += _send_due(revision.item_id) if due else 0
        except Exception as error:
            # Only the kind: the text of an error can hold an address or a name.
            logger.error("Reminders for version %s failed: %s", revision.pk, type(error).__name__)
    return total


def still_needed(recipient, now):
    """Whether a queued reminder still has a reason to go out."""
    if (
        not is_current(recipient.revision, now)
        or not studying(now).filter(student__user=recipient.user_id).exists()
    ):
        return False
    asks = post_requests.Asks([recipient.revision], now).load([recipient])
    return "missing" in asks.groups(recipient) and asks.left_open(recipient)


def latest(recipients):
    """The newest reminder for each recipient who still has to act, for their inbox."""
    found = {}
    for link in (
        Reminder.recipients.through.objects.filter(recipient__in=recipients)
        .select_related("reminder")
        .order_by("reminder__at", "pk")
    ):
        found[link.recipient_id] = link.reminder
    return found

"""Reminders about a post, sent only to recipients who still have to open it or act on it.

Staff send one from the report. `queue_reminders` sends the automatic ones, only for posts that ask
for something: the day before the deadline, once after it, or weekly when there is no deadline. A
student hears about the same post at most once a day, whoever sends it.

A reminder moves the post to the top of the student's inbox and queues an email where they receive
emails for that type of post. It is not proof that either was read.
"""

import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, Max, OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone

from . import access, reports
from .models import Outbox, Recipient, Reminder, Revision

PREFIX = "reminder:"
WEEK = datetime.timedelta(days=7)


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


def waiting(revision, now):
    """Active recipients who are still missing this version and were not reminded today."""
    midnight = now.astimezone(reports.zone()).replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        Recipient.objects.filter(reports.MISSING, revision=revision, user__is_active=True)
        .exclude(reminders__at__gte=midnight)
        .select_related("user")
    )


def _send(revision, recipients, kind, now, actor=None, note=""):
    """Record one reminder and queue its emails. Returns the recipients it reaches."""
    recipients = list(recipients)
    email = reports.wants_email(revision, [r.user_id for r in recipients])
    by_email = {r.pk for r in recipients if r.user_id in email and r.user.email}
    reached = [r for r in recipients if r.inbox or r.pk in by_email]
    if not reached:
        return []
    reminder = Reminder.objects.create(revision=revision, kind=kind, sent_by=actor, note=note, at=now)
    reminder.recipients.set(reached)
    Outbox.objects.bulk_create(
        Outbox(recipient=r, reason=f"{PREFIX}{reminder.pk}") for r in reached if r.pk in by_email
    )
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
        waiting(revision, viewer.now).filter(pk__in=wanted),
        Reminder.Kind.STAFF,
        viewer.now,
        actor,
        note.strip(),
    )
    if not reached:
        raise ValidationError("Nobody was reminded. They are done, excused or were already reminded today.")
    access.audit(actor, "post.remind", revision.pk, note.strip(), {"students": len(reached)})
    return {"reminded": len(reached), "left_out": len(wanted) - len(reached)}


def _due(revision, now):
    """The automatic reminder a post may need today, with the recipients it has not reached yet."""
    shown, today = reports.visible_from(revision), reports.local_day(now)
    if reports.local_day(shown) == today:
        return None, None  # the notice itself only just went out
    rows = waiting(revision, now)
    if revision.deadline is None:
        rows = rows.annotate(last=Max("reminders__at"))
        return Reminder.Kind.WEEKLY, [r for r in rows if now - max(r.last or shown, shown) >= WEEK]
    last_day = reports.local_day(revision.deadline)
    if now < revision.deadline and today >= last_day - datetime.timedelta(days=1):
        kind = Reminder.Kind.DUE
    elif now >= revision.deadline and today > last_day:
        kind = Reminder.Kind.LATE
    else:
        return None, None
    sent = Reminder.objects.filter(kind=kind, recipients=OuterRef("pk"))
    return kind, list(rows.filter(~Exists(sent)))


@transaction.atomic
def queue_automatic():
    """Send the automatic reminders due today. Running it again the same day sends nothing more."""
    access.lock_portal()
    now, total = timezone.now(), 0
    for revision in reports.current_versions(now):
        if not revision.acknowledgement:
            continue
        kind, recipients = _due(revision, now)
        if recipients:
            total += len(_send(revision, recipients, kind, now))
    return total


def still_needed(recipient, now):
    """Whether a queued reminder email still has a reason to go out."""
    return is_current(recipient.revision, now) and "missing" in reports.groups(
        recipient, recipient.revision, now
    )


def message(row):
    """Subject and body of a queued reminder. It repeats the post, so nobody has to sign in to read it."""
    revision = row.recipient.revision
    reminder = Reminder.objects.get(pk=int(row.reason.removeprefix(PREFIX)))
    lines = []
    if reminder.note:
        lines += [reminder.note, ""]
    if revision.acknowledgement:
        lines.append("You have not confirmed this post yet. Open it in the portal to confirm.")
    else:
        lines.append("The portal has no record of you opening this post while signed in.")
    if revision.deadline:
        moment = revision.deadline.astimezone(reports.zone())
        lines.append(f"Deadline: {moment:%d %b %Y, %H:%M}")
    return f"Reminder: {revision.title}", "\n".join([*lines, "", revision.body])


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

from datetime import timedelta
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from portal import emails, meetings, phones, reminders, reports
from portal.models import DeliveryAttempt, Outbox, Preference, ScanOverrideAlert, Seat
from portal.access import class_card_batch_id, has_global
from portal.publishing import SCAN_ALERT, scan_alert_message, told_newer
from portal.ses_mail import NO_ANSWER, NOT_SENT


class Command(BaseCommand):
    help = "Deliver due emails and phone notifications. The default email transport writes local files."
    stealth_options = ("go_on",)  # `run_jobs` says with it when to stop.

    def handle(self, *args, go_on=lambda: True, **kwargs):
        delivered = 0
        channels = list(Outbox.Channel)
        self.down = set()  # push services that could not be reached in this run
        while go_on():
            with transaction.atomic():
                row = (
                    # Only this row. Whoever answers the post must not wait for a slow mail service.
                    Outbox.objects.select_for_update(skip_locked=True, of=("self",))
                    .filter(
                        channel__in=channels,
                        status__in=["queued", "retry"],
                        next_attempt__lte=timezone.now(),
                        recipient__revision__effective_at__lte=timezone.now(),
                        recipient__revision__item__withdrawn=False,
                    )
                    .select_related("recipient__user", "recipient__revision__item")
                    .first()
                )
                if row is None:
                    break
                reminding = row.reason.startswith(reminders.PREFIX)
                if needless := self.needless(row, reminding):
                    row.status, row.error = "skipped", needless
                    row.save(update_fields=["status", "error"])
                    DeliveryAttempt.objects.create(outbox=row, outcome="skipped", detail=row.error)
                    continue
                row.attempts += 1
                if row.channel == Outbox.Channel.PHONE:
                    delivered += self.notify(row, reminding)
                    continue
                try:
                    # No unique student tracking links. Provider delivery is not a read receipt.
                    subject, body = (
                        emails.reminder(row, reminders.PREFIX) if reminding else emails.post(row.recipient)
                    )
                    # A title may hold a line break, and an email's subject may not.
                    subject = " ".join(subject.split())
                    send_mail(subject, body, None, [row.recipient.user.email], fail_silently=False)
                    row.status = "sent"
                    row.error = ""
                    delivered += 1
                except NOT_SENT:
                    # The emails stay as they are for a later run. Phones do not have to wait.
                    channels.remove(Outbox.Channel.EMAIL)
                    continue
                except Exception as error:
                    if isinstance(error, NO_ANSWER):
                        # The others wait for a later run, so that they do not use up their tries.
                        channels.remove(Outbox.Channel.EMAIL)
                    row.status = "failed" if row.attempts >= 5 else "retry"
                    row.next_attempt = timezone.now() + timedelta(minutes=2**row.attempts)
                    row.error = (
                        "Email transport failed. Check provider logs without logging message contents."
                    )
                row.save()
                DeliveryAttempt.objects.create(outbox=row, outcome=row.status, detail=row.error)
        if Outbox.Channel.EMAIL in channels:
            delivered += self.deliver_scan_alerts(go_on)
        else:
            self.stdout.write("The email service cannot send now. The other emails stay queued.")
        self.stdout.write(
            f"{delivered} messages accepted by the configured transport. This does not confirm inbox arrival."
        )

    def needless(self, row, reminding):
        """Why a waiting message must not go out any more, or nothing when it must."""
        recipient, revision = row.recipient, row.recipient.revision
        item, now = revision.item, timezone.now()
        if not recipient.user.is_active:
            return "The account is inactive."
        if item.kind == "timetable":
            batch_id = item.area.scope.batch_id
            if batch_id is None or batch_id != class_card_batch_id(recipient.user):
                return "Class card does not match the recipient’s current batch."
        if reminding and not reminders.still_needed(recipient, now):
            return "Reminder is no longer required."
        if not reminding and told_newer(recipient):
            return "A newer version of this post took its place."
        if self.over(revision, now):
            return "What this message is about is over."
        if not reports.mandatory(revision):
            chosen = Preference.objects.filter(user=recipient.user_id, category=item.area.category_id).first()
            if chosen and not (chosen.email if row.channel == Outbox.Channel.EMAIL else chosen.inbox):
                return "The student has turned off these messages."
        return ""

    def over(self, revision, now):
        """Whether the meeting or the exam that this message announces has already been."""
        if revision.item.kind == "meeting":
            meeting = revision.item.meeting
            if meeting.cancelled_at:
                return meetings.over(meeting)
            return meeting.starts + meetings.LONGEST < now
        if revision.item.kind == "exam":
            seats = Seat.objects.filter(document__revisions=revision)
            last = seats.aggregate(last=Max("ends"))["last"]
            return last is not None and last < now
        return False

    def notify(self, row, reminding):
        """Send a phone notification. Returns 1 when a push service accepted it."""
        try:
            if not phones.enabled():
                row.status, row.error = "skipped", "Phone notifications are not set up on this portal."
            elif phones.send(row, reminding, self.down):
                row.status, row.error = "sent", ""
            else:
                row.status, row.error = "skipped", "No phone is turned on any more."
        except phones.Unreachable:
            # Nothing was sent, so it is not a try. The rows after this one get their turn first.
            row.attempts -= 1
            row.next_attempt = timezone.now() + timedelta(minutes=2)
            row.save(update_fields=["next_attempt"])
            return 0
        except Exception:
            row.status = "failed" if row.attempts >= 5 else "retry"
            row.next_attempt = timezone.now() + timedelta(minutes=2**row.attempts)
            row.error = "No push service accepted the notification."
        row.save()
        DeliveryAttempt.objects.create(outbox=row, outcome=row.status, detail=row.error)
        return int(row.status == "sent")

    def deliver_scan_alerts(self, go_on):
        """Staff alerts for announcements published with an overridden attachment scan."""
        delivered, answers = 0, True
        while answers and go_on():
            with transaction.atomic():
                alert = (
                    ScanOverrideAlert.objects.select_for_update(skip_locked=True, of=("self",))
                    .filter(status__in=["queued", "retry"], next_attempt__lte=timezone.now())
                    .select_related("user", "published_by", "revision__item__area__scope")
                    .first()
                )
                if alert is None:
                    break
                user = alert.user
                skip = (
                    "The account is inactive."
                    if not user.is_active
                    else "The account has no email address."
                    if not user.email
                    else "The person no longer holds Receive scan override alerts."
                    if not has_global(user, SCAN_ALERT)
                    else ""
                )
                if skip:
                    alert.status, alert.error = "skipped", skip
                    alert.save(update_fields=["status", "error"])
                    continue
                alert.attempts += 1
                try:
                    subject, body = scan_alert_message(alert)
                    send_mail(subject, body, None, [user.email], fail_silently=False)
                    alert.status, alert.error, alert.sent_at = "sent", "", timezone.now()
                    delivered += 1
                except NOT_SENT:
                    return delivered
                except Exception as error:
                    answers = not isinstance(error, NO_ANSWER)
                    alert.status = "failed" if alert.attempts >= 5 else "retry"
                    alert.next_attempt = timezone.now() + timedelta(minutes=2**alert.attempts)
                    alert.error = (
                        "Email transport failed. Check provider logs without logging message contents."
                    )
                alert.save()
        return delivered

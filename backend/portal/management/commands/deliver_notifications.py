from datetime import timedelta
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from portal import emails, phones, reminders
from portal.models import Outbox, DeliveryAttempt, ScanOverrideAlert
from portal.access import class_card_batch_id, has_global
from portal.publishing import SCAN_ALERT, scan_alert_message, told_newer
from portal.ses_mail import Postponed


class Command(BaseCommand):
    help = "Deliver due emails and phone notifications. The default email transport writes local files."
    stealth_options = ("go_on",)  # `run_jobs` says with it when to stop.

    def handle(self, *args, go_on=lambda: True, **kwargs):
        delivered = 0
        channels = list(Outbox.Channel)
        while go_on():
            with transaction.atomic():
                row = (
                    Outbox.objects.select_for_update(skip_locked=True)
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
                revision = row.recipient.revision
                if not row.recipient.user.is_active:
                    row.status = "skipped"
                    row.error = "The account is inactive."
                    row.save(update_fields=["status", "error"])
                    DeliveryAttempt.objects.create(outbox=row, outcome="skipped", detail=row.error)
                    continue
                if revision.item.kind == "timetable":
                    batch_id = revision.item.area.scope.batch_id
                    if batch_id is None or batch_id != class_card_batch_id(row.recipient.user):
                        row.status = "skipped"
                        row.error = "Class card does not match the recipient’s current batch."
                        row.save(update_fields=["status", "error"])
                        DeliveryAttempt.objects.create(outbox=row, outcome="skipped", detail=row.error)
                        continue
                reminding = row.reason.startswith(reminders.PREFIX)
                if reminding and not reminders.still_needed(row.recipient, timezone.now()):
                    row.status = "skipped"
                    row.error = "Reminder is no longer required."
                    row.save(update_fields=["status", "error"])
                    DeliveryAttempt.objects.create(outbox=row, outcome="skipped", detail=row.error)
                    continue
                if not reminding and told_newer(row.recipient):
                    row.status = "skipped"
                    row.error = "A newer version of this post took its place."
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
                except Postponed:
                    # The emails stay as they are for a later run. Phones do not have to wait.
                    channels.remove(Outbox.Channel.EMAIL)
                    continue
                except Exception:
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
            self.stdout.write("The email service asks to wait. The other emails stay queued.")
        self.stdout.write(
            f"{delivered} messages accepted by the configured transport. This does not confirm inbox arrival."
        )

    def notify(self, row, reminding):
        """Send a phone notification. Returns 1 when a push service accepted it."""
        try:
            if not phones.enabled():
                row.status, row.error = "skipped", "Phone notifications are not set up on this portal."
            elif phones.send(row, reminding):
                row.status, row.error = "sent", ""
            else:
                row.status, row.error = "skipped", "No phone is turned on any more."
        except Exception:
            row.status = "failed" if row.attempts >= 5 else "retry"
            row.next_attempt = timezone.now() + timedelta(minutes=2**row.attempts)
            row.error = "No push service accepted the notification."
        row.save()
        DeliveryAttempt.objects.create(outbox=row, outcome=row.status, detail=row.error)
        return int(row.status == "sent")

    def deliver_scan_alerts(self, go_on):
        """Staff alerts for announcements published with an overridden attachment scan."""
        delivered = 0
        while go_on():
            with transaction.atomic():
                alert = (
                    ScanOverrideAlert.objects.select_for_update(skip_locked=True)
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
                except Postponed:
                    break
                except Exception:
                    alert.status = "failed" if alert.attempts >= 5 else "retry"
                    alert.next_attempt = timezone.now() + timedelta(minutes=2**alert.attempts)
                    alert.error = (
                        "Email transport failed. Check provider logs without logging message contents."
                    )
                alert.save()
        return delivered

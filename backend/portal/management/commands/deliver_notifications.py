from datetime import timedelta
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from portal.models import Outbox, DeliveryAttempt
from portal.access import class_card_batch_id
from portal.documents import personal_lines


class Command(BaseCommand):
    help = "Deliver due email outbox records. Default transport writes local files."

    def handle(self, *args, **kwargs):
        delivered = 0
        while True:
            with transaction.atomic():
                row = (
                    Outbox.objects.select_for_update(skip_locked=True)
                    .filter(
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
                if revision.item.kind == "timetable":
                    batch_id = revision.item.area.scope.batch_id
                    if batch_id is None or batch_id != class_card_batch_id(row.recipient.user):
                        row.status = "skipped"
                        row.error = "Class card does not match the recipient’s current batch."
                        row.save(update_fields=["status", "error"])
                        DeliveryAttempt.objects.create(outbox=row, outcome="skipped", detail=row.error)
                        continue
                if row.reason.startswith("reminder:"):
                    from portal.publishing import operative

                    current = operative(revision.item)
                    if (
                        row.recipient.acknowledged_at
                        or row.recipient.exempt_reason
                        or not current
                        or current.pk != revision.pk
                    ):
                        row.status = "skipped"
                        row.error = "Reminder is no longer required."
                        row.save(update_fields=["status", "error"])
                        DeliveryAttempt.objects.create(outbox=row, outcome="skipped", detail=row.error)
                        continue
                row.attempts += 1
                try:
                    # No unique student tracking links. Provider delivery is not a read receipt.
                    # A seating plan or timetable adds the recipient's own seat or classes.
                    own = (
                        personal_lines(revision, row.recipient.user)
                        if revision.item.kind in {"exam", "timetable"}
                        else []
                    )
                    body = revision.body + ("\n\n" + "\n".join(own) if own else "")
                    send_mail(revision.title, body, None, [row.recipient.user.email], fail_silently=False)
                    row.status = "sent"
                    row.error = ""
                    delivered += 1
                except Exception:
                    row.status = "failed" if row.attempts >= 5 else "retry"
                    row.next_attempt = timezone.now() + timedelta(minutes=2**row.attempts)
                    row.error = (
                        "Email transport failed. Check provider logs without logging message contents."
                    )
                row.save()
                DeliveryAttempt.objects.create(outbox=row, outcome=row.status, detail=row.error)
        self.stdout.write(
            f"{delivered} messages accepted by the configured transport. This does not confirm inbox arrival."
        )

from django.core.management.base import BaseCommand
from django.utils import timezone
from portal.models import Recipient, Outbox


class Command(BaseCommand):
    help = "Queue one daily reminder per pending current policy obligation."

    def handle(self, *args, **kwargs):
        from portal.publishing import operative

        count = 0
        for recipient in Recipient.objects.filter(
            acknowledged_at=None,
            exempt_reason="",
            revision__acknowledgement=True,
            revision__state="published",
            revision__effective_at__lte=timezone.now(),
            revision__item__withdrawn=False,
        ).select_related("revision__item"):
            revision = recipient.revision
            if operative(revision.item).pk != revision.pk:
                continue
            _, created = Outbox.objects.get_or_create(
                recipient=recipient, reason="reminder:" + timezone.now().date().isoformat()
            )
            count += int(created)
        self.stdout.write(
            f"{count} reminders queued. Run deliver_notifications to use the configured transport."
        )

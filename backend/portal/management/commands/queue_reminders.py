from django.core.management.base import BaseCommand

from portal import reminders


class Command(BaseCommand):
    help = (
        "Remind students who still have to act on a post: the day before its deadline, once after it, "
        "or weekly without one. Run it daily."
    )

    def handle(self, *args, **kwargs):
        count = reminders.queue_automatic()
        self.stdout.write(
            f"{count} students reminded. Run deliver_notifications to send the emails with the configured "
            "transport."
        )

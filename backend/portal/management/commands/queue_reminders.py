from django.core.management.base import BaseCommand

from portal import newcomers, reminders


class Command(BaseCommand):
    help = (
        "Remind students who still have to act on a post: the day before its deadline, once after it, "
        "or weekly without one. First asks students who joined late for the current policies. Run it daily."
    )

    def handle(self, *args, **kwargs):
        asked = newcomers.ask()
        count = reminders.queue_automatic()
        self.stdout.write(
            f"{asked} policies sent to students who joined later. {count} students reminded. Run deliver_notifications to send the emails with the configured "
            "transport."
        )

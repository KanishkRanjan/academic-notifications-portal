from django.core.management.base import BaseCommand

from portal import google_calendar


class Command(BaseCommand):
    help = "Push queued exam seats and class sessions to Google Calendar. Does nothing until configured."
    stealth_options = ("go_on",)  # `run_jobs` says with it when to stop.

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=200)

    def handle(self, *args, go_on=lambda: True, **options):
        if not google_calendar.configured():
            self.stdout.write("Calendar sync is off; see docs/CALENDAR.md.")
            return
        google_calendar.queue_members()
        count = 0
        while count < max(0, options["limit"]) and go_on() and google_calendar.process_one():
            count += 1
        self.stdout.write(f"{count} calendar jobs processed. Inspect their recorded status for results.")

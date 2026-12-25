import logging
import signal
import time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

logger = logging.getLogger(__name__)

OFTEN = (
    ("deliver_account_mail", {}),
    ("deliver_notifications", {}),
    ("process_calendar_jobs", {"limit": 200}),
    ("process_meet_jobs", {"limit": 20}),
)
# After a restart these run again on the same day. That asks nobody twice.
DAILY = (
    ("queue_reminders", {}),
    ("prune_auth_limits", {}),
    ("prune_uploads", {}),
    ("prune_previews", {}),
    ("clearsessions", {}),
)
MORNING = 7  # o’clock at the college


class Command(BaseCommand):
    help = "Run the background jobs: the due ones now, or with --watch every minute until stopped."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=60)

    def handle(self, *args, **options):
        self.stopping, self.done = False, {}
        if not options["watch"]:
            return self.once(options["verbosity"])

        def stop(signum, frame):
            # Let the running job end. Cut off in the middle, an email could go out twice.
            self.stopping = True

        previous = {number: signal.signal(number, stop) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            while not self.stopping:
                until = time.monotonic() + max(1, options["interval"])
                self.once(options["verbosity"])
                while not self.stopping and time.monotonic() < until:
                    time.sleep(0.5)
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)

    def once(self, verbosity=1):
        now = timezone.now().astimezone(ZoneInfo(settings.ACADEMIC_TIME_ZONE))
        if now.hour >= MORNING:
            # One that failed is tried again in the next round, until it worked once today.
            waiting = [job for job in DAILY if self.done.get(job[0]) != now.date()]
            for name in self.run_all(waiting, verbosity):
                self.done[name] = now.date()
        self.run_all(OFTEN, verbosity)

    def run_all(self, jobs, verbosity):
        """Each job stands alone, so that one with a problem does not hold up the others. Names what worked."""
        worked = []
        for name, options in jobs:
            if self.stopping:
                break
            close_old_connections()
            try:
                call_command(name, verbosity=verbosity, stdout=self.stdout, **options)
                worked.append(name)
            except Exception as error:
                # Only the kind: the text of an error can hold an address or a name.
                logger.error("Background job %s failed: %s", name, type(error).__name__)
        return worked

import signal
import time
from django.core.management.base import BaseCommand
from portal.upload_scanning import process_one


class Command(BaseCommand):
    help = "Scan due quarantined uploads; scanner failures never release a file."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=5)

    def handle(self, *args, **options):
        previous = None
        if options["watch"]:

            def stop(signum, frame):
                raise KeyboardInterrupt

            previous = signal.signal(signal.SIGTERM, stop)
        try:
            while True:
                count = 0
                while count < max(0, options["limit"]) and process_one():
                    count += 1
                if count or not options["watch"]:
                    self.stdout.write(
                        f"{count} upload scan attempts processed. Inspect their recorded outcomes."
                    )
                if not options["watch"]:
                    return
                time.sleep(max(1, options["interval"]))
        except KeyboardInterrupt:
            return
        finally:
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)

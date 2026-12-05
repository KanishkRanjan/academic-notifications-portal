from django.core.management.base import BaseCommand
from portal.meetings import process_one


class Command(BaseCommand):
    help = "Process queued Google Meet jobs. Does not host or relay calls."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        count = 0
        while count < max(0, options["limit"]) and process_one():
            count += 1
        self.stdout.write(f"{count} connector jobs processed. Inspect their recorded status for results.")

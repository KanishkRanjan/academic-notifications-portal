from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from portal.models import GroupSetupPreview

# A preview can be confirmed for half an hour. After that only its answer is asked for again.
KEEP = timedelta(days=1)


class Command(BaseCommand):
    help = "Delete the previews of uploaded student lists. They hold names and email addresses."

    def handle(self, *args, **options):
        count, _ = GroupSetupPreview.objects.filter(created__lt=timezone.now() - KEEP).delete()
        self.stdout.write(f"Removed {count} previews of student lists.")

from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from portal.models import AuthRateLimit


class Command(BaseCommand):
    help = "Remove expired authentication rate counters; no raw identifiers are stored."

    def handle(self, *args, **kwargs):
        count, _ = AuthRateLimit.objects.filter(starts__lt=timezone.now() - timedelta(days=2)).delete()
        self.stdout.write(f"Removed {count} expired counters.")

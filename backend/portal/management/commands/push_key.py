from django.core.management.base import BaseCommand

from portal.phones import new_key


class Command(BaseCommand):
    help = "Make a new key for device notifications. Every device has to be turned on again after a change."

    def handle(self, *args, **kwargs):
        self.stdout.write(f"PUSH_PRIVATE_KEY={new_key()}")

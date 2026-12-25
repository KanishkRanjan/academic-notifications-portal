from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from portal import upload_storage
from portal.models import FormVersion, Upload

# A form that is not sent keeps its answers on the student's device for two weeks, and names its files.
KEEP = timedelta(days=15)


class Command(BaseCommand):
    help = "Delete files that were added to a form and can no longer be sent with it."

    def handle(self, *args, **options):
        now = timezone.now()
        newer = FormVersion.objects.filter(
            form=OuterRef("form_version__form"), published=True, number__gt=OuterRef("form_version__number")
        )
        # `next_scan` is when the file was added, or when its scan was last tried again.
        old = Upload.objects.filter(
            Q(form_version__deadline__lte=now) | Q(Exists(newer)) | Q(scan="rejected"),
            form_version__isnull=False,
            submission=None,
            next_scan__lt=now - KEEP,
        )
        count = 0
        for pk in list(old.values_list("pk", flat=True)):
            with transaction.atomic():
                upload = old.select_for_update(skip_locked=True, of=("self",)).filter(pk=pk).first()
                if upload and upload_storage.delete(upload):
                    upload.delete()
                    count += 1
        self.stdout.write(f"Removed {count} files that were never sent.")

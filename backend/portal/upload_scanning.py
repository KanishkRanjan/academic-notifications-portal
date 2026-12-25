"""Fail-closed scanner worker. Exit 0 is clean, 1 detected, all others errors."""

import subprocess
import os
import signal
import tempfile
import hashlib
from datetime import timedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from . import files
from .access import audit
from .models import Upload


def process_one():
    if not settings.UPLOAD_S3_BUCKET or not settings.UPLOAD_SCAN_COMMAND:
        return False
    now = timezone.now()
    with transaction.atomic():
        Upload.objects.filter(
            scan="scanning", scan_started__lt=now - timedelta(seconds=settings.UPLOAD_SCAN_TIMEOUT + 300)
        ).update(scan="error", scan_detail="Scanner worker interrupted; retry required.")
        upload = (
            Upload.objects.select_for_update(skip_locked=True)
            .filter(scan="quarantined", removed_at=None, next_scan__lte=now)
            .order_by("next_scan")
            .first()
        )
        if not upload:
            return False
        upload.scan = "scanning"
        upload.scan_started = now
        upload.scan_attempts += 1
        upload.save()
    try:
        raw = files.verified_bytes(upload)
        with tempfile.NamedTemporaryFile(prefix="portal-scan-") as staged:
            staged.write(raw)
            staged.flush()
            # The temporary file has no user-controlled path, and the worker never persists it.
            process = subprocess.Popen(
                [settings.UPLOAD_SCAN_COMMAND, staged.name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                returncode = process.wait(timeout=settings.UPLOAD_SCAN_TIMEOUT)
            finally:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            with open(staged.name, "rb") as scanned:
                if hashlib.sha256(scanned.read(files.MAX_SIZE + 1)).hexdigest() != upload.digest:
                    raise ValidationError("Scan input changed.")
        outcome, detail = {
            0: ("clean", "Scanner completed without a detection."),
            1: ("rejected", "Scanner rejected this file. Replace it with a safe, unencrypted file."),
        }.get(returncode, ("error", "Scanner failed. Check scanner configuration and signature updates."))
    except (OSError, subprocess.TimeoutExpired):
        outcome, detail = "error", "Scanner unavailable or timed out. File remains blocked."
    except ValidationError:
        outcome, detail = "error", "Stored file missing or changed. File remains blocked."
    with transaction.atomic():
        # A file that is not used after all may be deleted while it is scanned.
        current = Upload.objects.select_for_update().filter(pk=upload.pk).first()
        if not current or current.scan != "scanning" or current.scan_started != now or current.removed_at:
            return True
        current.scan = "quarantined" if outcome == "error" and current.scan_attempts < 3 else outcome
        current.scan_detail = detail
        current.scanned_at = timezone.now() if outcome in {"clean", "rejected"} else None
        current.next_scan = timezone.now() + timedelta(minutes=2**current.scan_attempts)
        current.save()
        audit(None, "upload.scan_result", current.pk, outcome)
    return True

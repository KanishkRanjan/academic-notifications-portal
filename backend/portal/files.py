import hashlib
import io
from pathlib import Path
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse
from django.db import transaction
from PIL import Image
from django.utils import timezone
from . import account_recovery, publishing, upload_storage
from .access import require, content_allowed, lock_portal, audit
from .models import Audit, DocumentFile, Upload, AccountSecurity, Revision, FormVersion

MAX_SIZE = 10 * 1024 * 1024
MAX_ENTRIES = 1000  # parts of one Office document
A_DAY = 30  # files that one person may add to forms in a day
UNSENT = 10  # files on one form that is not sent, or more when the form asks for many
RELEASABLE_SCANS = ("clean", "bypassed")
TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def store(user, file, revision=None, form_version=None, *, scan_override_reason=None):
    if form_version and not account_recovery.allowed("form-files", str(user.pk), A_DAY, 86400):
        raise ValidationError("You have added many files today. Try again tomorrow.")
    name = Path(file.name).name
    ext = Path(name).suffix.lower()
    if ext not in TYPES or file.size > MAX_SIZE or file.size == 0:
        raise ValidationError("Upload a PDF, PNG, JPEG, DOCX or XLSX up to 10 MB.")
    raw = file.read(MAX_SIZE + 1)
    if not raw or len(raw) > MAX_SIZE:
        raise ValidationError("File is empty or exceeds 10 MB.")
    if ext == ".pdf" and not raw.startswith(b"%PDF-"):
        raise ValidationError("Invalid PDF.")
    if ext in {".docx", ".xlsx"}:
        import zipfile

        # Opening an archive builds an object for every entry, before any of them can be counted.
        if raw.count(b"PK\x01\x02") > 5 * MAX_ENTRIES:  # with those of documents inside this one
            raise ValidationError("Invalid or macro-enabled Office document.")
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = archive.namelist()
                prefix = "word/" if ext == ".docx" else "xl/"
                if (
                    "[Content_Types].xml" not in names
                    or ("word/document.xml" if prefix == "word/" else "xl/workbook.xml") not in names
                    or len(names) > MAX_ENTRIES
                    or sum(f.file_size for f in archive.infolist()) > 100 * 1024 * 1024
                    or any(f.flag_bits & 1 for f in archive.infolist())
                    or any("vbaproject" in n.lower() for n in names)
                ):
                    raise ValidationError("Invalid or macro-enabled Office document.")
        except (zipfile.BadZipFile, NotImplementedError, ValueError) as exc:
            raise ValidationError("Invalid Office document.") from exc
    if ext in {".png", ".jpg", ".jpeg"}:
        try:
            with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG"]) as img:
                img.verify()
        except Exception as exc:
            raise ValidationError("Invalid image.") from exc
    revision, form_version = _may_add(user, revision, form_version, scan_override_reason)
    upload = Upload(
        owner=user,
        filename=name[: 150 - len(ext)] + name[-len(ext) :] if len(name) > 150 else name,
        mime=TYPES[ext],
        size=len(raw),
        digest=hashlib.sha256(raw).hexdigest(),
        revision=revision,
        form_version=form_version,
        scan="bypassed" if scan_override_reason is not None else "quarantined",
        scan_detail="An authorized publisher skipped the malware scan."
        if scan_override_reason is not None
        else "",
    )
    # Storage can take many seconds, and whoever holds the lock of the portal makes everybody wait.
    # So the file goes there first, and what allowed it is checked again under the lock.
    upload_storage.put(upload, raw)
    try:
        with transaction.atomic():
            lock_portal()
            upload.revision, upload.form_version = _may_add(
                user, revision, form_version, scan_override_reason
            )
            upload.save(force_insert=True)
            if revision:
                audit(user, "revision.file.add", revision.pk, details={"file": upload.filename})
            if scan_override_reason is not None:
                audit(user, "upload.scan_bypassed", upload.pk, scan_override_reason.strip())
    except Exception:
        upload_storage.delete(upload)
        raise
    return upload


def forget(upload):
    """Remove a stored file that nothing uses yet."""
    upload_storage.delete(upload)
    Upload.objects.filter(pk=upload.pk).delete()


def _may_add(user, revision, form_version, scan_override_reason):
    """Refuse a file that this person may not add here now. Returns both records as they are now."""
    if (
        not user.is_authenticated
        or not User.objects.filter(pk=user.pk, is_active=True).exists()
        or AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
    ):
        raise PermissionDenied("Use an active account with its password set.")
    if revision:
        revision = Revision.objects.get(pk=revision.pk)
        require_write(user, revision)
    if scan_override_reason is not None:
        if not revision or revision.item.kind != "general" or form_version:
            raise PermissionDenied("Scan overrides are available only for announcement attachments.")
        require(user, "files.scan.skip", revision.item.area)
        if not isinstance(scan_override_reason, str) or not 1 <= len(scan_override_reason.strip()) <= 500:
            raise ValidationError("Enter a reason for skipping the scan, up to 500 characters.")
    if form_version:
        form_version = FormVersion.objects.get(pk=form_version.pk)
        if (
            not form_version.published
            or form_version.deadline <= timezone.now()
            or not form_version.audience.filter(pk=user.pk).exists()
        ):
            raise PermissionDenied("You cannot upload to this form.")
        if form_version.replaced:
            raise ValidationError("This version was replaced. Open the current form.")
        asked = sum(field["type"] == "upload" for field in form_version.schema["fields"])
        unsent = Upload.objects.filter(owner=user, form_version=form_version, submission=None)
        if unsent.count() >= max(UNSENT, 3 * asked):
            raise ValidationError("You have added many files to this form. Send it first.")
    return revision, form_version


def require_write(user, revision):
    if revision.state != "draft":
        raise ValidationError("Only draft attachments may change.")
    if not content_allowed(user, "write", revision.item.area, revision.item.kind):
        raise PermissionDenied("You cannot change these attachments.")


def verified_bytes(upload):
    """Verify the bounded S3 response before scanning or serving those bytes."""
    raw = upload_storage.read(upload, MAX_SIZE + 1)
    if len(raw) != upload.size or hashlib.sha256(raw).hexdigest() != upload.digest:
        raise ValidationError("Stored file integrity check failed. Contact support.")
    return raw


def inspect_allowed(user, upload):
    if not user.is_authenticated:
        raise PermissionDenied("Sign in to inspect an upload.")
    if user.pk == upload.owner_id:
        return
    if upload.revision_id:
        rev = upload.revision
        if any(
            content_allowed(user, action, rev.item.area, rev.item.kind)
            for action in ["write", "review", "approve", "publish"]
        ):
            return
        require(user, "files.scan", rev.item.area)
    elif upload.submission_id:
        require(user, "form.responses", upload.submission.version.form.area)
    else:
        raise PermissionDenied("Private upload.")


def retry_allowed(user, upload):
    if upload.removed_at or upload.scan not in {"quarantined", "error"}:
        return False
    if user.pk == upload.owner_id:
        if DocumentFile.objects.filter(upload=upload, document__status="scanning").exists():
            return True
        if upload.form_version_id and not upload.submission_id:
            return True
        if (
            upload.revision_id
            and upload.revision.state == "draft"
            and content_allowed(user, "write", upload.revision.item.area, upload.revision.item.kind)
        ):
            return True
    area = (
        upload.revision.item.area
        if upload.revision_id
        else upload.form_version.form.area
        if upload.form_version_id
        else None
    )
    if area:
        from .access import resolve

        return "files.scan" in resolve(user, area)["permissions"]
    return False


def can_retry(user, upload):
    """Whether a scan that did not work can be started again now."""
    return (
        bool(settings.UPLOAD_SCAN_COMMAND)
        and (upload.scan == "error" or upload.scan_attempts > 0)
        and retry_allowed(user, upload)
    )


def status(user, upload):
    inspect_allowed(user, upload)
    return {
        "id": str(upload.pk),
        "filename": upload.filename,
        "scan": upload.scan,
        "detail": upload.scan_detail
        or (
            "Waiting for the scan worker."
            if settings.UPLOAD_SCAN_COMMAND
            else "Scanner is not configured. File remains quarantined."
        ),
        "attempts": upload.scan_attempts,
        "scanned_at": upload.scanned_at.isoformat() if upload.scanned_at else None,
        "can_retry": can_retry(user, upload),
        "removed": bool(upload.removed_at),
    }


@transaction.atomic
def retry(user, upload):
    upload = Upload.objects.select_for_update().get(pk=upload.pk)
    inspect_allowed(user, upload)
    if not retry_allowed(user, upload):
        raise PermissionDenied("This scan cannot be retried. Rejected files must be replaced.")
    if not settings.UPLOAD_SCAN_COMMAND:
        raise ValidationError("A scanner must be configured before retrying.")
    if upload.scan == "quarantined" and upload.scan_attempts == 0:
        return
    upload.scan, upload.scan_detail, upload.scan_attempts, upload.next_scan = (
        "quarantined",
        "Scan retry queued.",
        0,
        timezone.now(),
    )
    upload.save()
    audit(user, "upload.scan_retry", upload.pk, "Retry scanner error")


@transaction.atomic
def remove(user, upload):
    lock_portal()
    upload = Upload.objects.select_for_update().get(pk=upload.pk)
    if not upload.revision_id:
        raise ValidationError("Only a draft attachment can be removed here.")
    require_write(user, upload.revision)
    audit(user, "revision.file.remove", upload.revision_id, details={"file": upload.filename})
    detach(user, upload)


def detach(user, upload):
    """Take a file off a draft. The stored record stays for the activity log."""
    upload.removed_at = timezone.now()
    upload.revision = None
    upload.public = False
    upload.save()
    audit(user, "upload.detached", upload.pk, "Removed from draft; stored record retained")


def kept_files(source, leave_out=()):
    """The files of a published version that its correction starts with."""
    kept = source.attachments.filter(removed_at=None, scan__in=RELEASABLE_SCANS).order_by("pk")
    return [upload for upload in kept if str(upload.pk) not in leave_out]


def copy_files(uploads):
    """Store these files once more, for another version. Call it without the lock of the portal, because
    storage can take many seconds. The caller deletes the copies when it does not use them."""
    copies = []
    try:
        for upload in uploads:
            copy = Upload(
                **{
                    field: getattr(upload, field)
                    for field in (
                        "owner",
                        "filename",
                        "mime",
                        "size",
                        "digest",
                        "scan",
                        "scan_detail",
                        "scanned_at",
                        "alt",
                    )
                }
            )
            upload_storage.put(copy, verified_bytes(upload))
            copies.append((upload, copy))
    except Exception:
        discard(copies)
        raise
    return copies


def discard(copies):
    for _, copy in copies:
        upload_storage.delete(copy)


def attach_copies(user, copies, target):
    """Give a new draft its files. A scan result belongs to the bytes, so it stays valid, and so does a
    recorded reason for skipping the scan."""
    for upload, copy in copies:
        copy.revision = target
        copy.save(force_insert=True)
        skipped = Audit.objects.filter(action="upload.scan_bypassed", target=str(upload.pk)).first()
        if skipped:
            audit(user, skipped.action, copy.pk, skipped.reason, {"copied_from": str(upload.pk)})


def publish_files(revision):
    # Files stay outside web roots; the download endpoint enforces publication.
    revision.attachments.filter(scan__in=RELEASABLE_SCANS).update(public=True)


def download(user, upload):
    bypassed_announcement = (
        upload.scan == "bypassed" and upload.revision_id and upload.revision.item.kind == "general"
    )
    if upload.removed_at or (upload.scan != "clean" and not bypassed_announcement):
        raise PermissionDenied("File is quarantined or rejected.")
    begun = bool(
        upload.revision_id
        and upload.revision.state == "published"
        and upload.revision.effective_at <= timezone.now()
        and not upload.revision.item.withdrawn
    )
    published = begun and not publishing.replaced(upload.revision)
    if (
        not published
        and user.is_authenticated
        and AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
    ):
        raise PermissionDenied("Change your initial password before accessing private files.")
    if upload.revision_id:
        rev = upload.revision
        if begun:
            if not published and not publishing.reads_old(user, rev.item):
                raise PermissionDenied(
                    "This file belongs to a version that was replaced. Open the post again."
                )
        elif not any(
            content_allowed(user, action, rev.item.area, rev.item.kind)
            for action in ["write", "review", "approve", "publish"]
        ):
            raise PermissionDenied("You cannot inspect this draft attachment.")
    elif upload.submission_id:
        if not user.is_authenticated:
            raise PermissionDenied("Sign in to access this file.")
        if upload.owner_id != user.pk:
            require(user, "form.responses", upload.submission.version.form.area)
    elif upload.owner_id != getattr(user, "pk", None):
        raise PermissionDenied("Private upload.")
    response = FileResponse(
        io.BytesIO(verified_bytes(upload)),
        content_type=upload.mime,
        as_attachment=upload.mime not in {"application/pdf", "image/png", "image/jpeg"},
        filename=upload.filename,
    )
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, no-store"
    return response

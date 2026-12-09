import hashlib
import io
import os
import stat
from pathlib import Path
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse
from django.db import transaction
from PIL import Image
from django.utils import timezone
from .access import require, content_allowed, can_read_class_card, lock_portal, audit
from .models import Upload, AccountSecurity, Revision, FormVersion

MAX_SIZE = 10 * 1024 * 1024
TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def store(user, file, revision=None, form_version=None):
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

        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = archive.namelist()
                prefix = "word/" if ext == ".docx" else "xl/"
                if (
                    "[Content_Types].xml" not in names
                    or ("word/document.xml" if prefix == "word/" else "xl/workbook.xml") not in names
                    or len(names) > 1000
                    or sum(f.file_size for f in archive.infolist()) > 100 * 1024 * 1024
                    or any(f.flag_bits & 1 for f in archive.infolist())
                    or any("vbaproject" in n.lower() for n in names)
                ):
                    raise ValidationError("Invalid or macro-enabled Office document.")
        except zipfile.BadZipFile as exc:
            raise ValidationError("Invalid Office document.") from exc
    if ext in {".png", ".jpg", ".jpeg"}:
        try:
            with Image.open(io.BytesIO(raw)) as img:
                img.verify()
        except Exception as exc:
            raise ValidationError("Invalid image.") from exc
    path = None
    created = False
    try:
        with transaction.atomic():
            lock_portal()
            if (
                not user.is_authenticated
                or not user.is_active
                or AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
            ):
                raise PermissionDenied("Use an active account with its password set.")
            if revision:
                revision = Revision.objects.get(pk=revision.pk)
                require_write(user, revision)
            if form_version:
                form_version = FormVersion.objects.get(pk=form_version.pk)
                if (
                    not form_version.published
                    or form_version.deadline <= timezone.now()
                    or not form_version.audience.filter(pk=user.pk).exists()
                ):
                    raise PermissionDenied("You cannot upload to this form.")
            upload = Upload.objects.create(
                owner=user,
                filename=name[:150],
                mime=TYPES[ext],
                size=len(raw),
                digest=hashlib.sha256(raw).hexdigest(),
                revision=revision,
                form_version=form_version,
            )
            root = Path(settings.PRIVATE_STORAGE)
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = root / str(upload.pk)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            with os.fdopen(fd, "wb") as output:
                output.write(raw)
            return upload
    except Exception:
        if created:
            path.unlink(missing_ok=True)
        raise


def require_write(user, revision):
    if revision.state != "draft":
        raise ValidationError("Only draft attachments may change.")
    if not content_allowed(user, "write", revision.item.area, revision.item.kind):
        raise PermissionDenied("You cannot change these attachments.")


def verified_bytes(upload):
    """Read one bounded regular file and verify those same bytes before serving."""
    path = Path(settings.PRIVATE_STORAGE) / str(upload.pk)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise OSError
            raw = source.read(MAX_SIZE + 1)
    except OSError:
        raise ValidationError("Stored file is unavailable. Contact support.") from None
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
        "can_retry": bool(settings.UPLOAD_SCAN_COMMAND)
        and retry_allowed(user, upload)
        and (upload.scan == "error" or upload.scan_attempts > 0),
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
    if upload.removed_at:
        return
    upload.removed_at = timezone.now()
    upload.revision = None
    upload.public = False
    upload.save()
    audit(user, "upload.detached", upload.pk, "Removed from draft; stored record retained")


def publish_files(revision):
    # Files stay outside web roots; the download endpoint enforces publication.
    revision.attachments.filter(scan="clean").update(public=revision.item.kind != "timetable")


def download(user, upload):
    if upload.removed_at or upload.scan != "clean":
        raise PermissionDenied("File is quarantined or rejected.")
    published = bool(
        upload.revision_id
        and upload.revision.state == "published"
        and upload.revision.effective_at <= timezone.now()
        and not upload.revision.item.withdrawn
    )
    class_card = upload.revision_id and upload.revision.item.kind == "timetable"
    if (
        (not published or class_card)
        and user.is_authenticated
        and AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
    ):
        raise PermissionDenied("Change your initial password before accessing private files.")
    if upload.revision_id:
        rev = upload.revision
        if published and class_card and not can_read_class_card(user, rev.item.area):
            raise PermissionDenied("This class card belongs to another batch.")
        if not published:
            if not any(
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

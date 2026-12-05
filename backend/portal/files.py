import hashlib
import subprocess
from pathlib import Path
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse
from PIL import Image
from django.utils import timezone
from .access import require, content_allowed
from .models import Upload, AccountSecurity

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
    if ext not in TYPES or file.size > MAX_SIZE:
        raise ValidationError("Upload a PDF, PNG, JPEG, DOCX or XLSX up to 10 MB.")
    raw = file.read()
    if ext == ".pdf" and not raw.startswith(b"%PDF-"):
        raise ValidationError("Invalid PDF.")
    if ext in {".docx", ".xlsx"}:
        import io
        import zipfile

        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = archive.namelist()
                prefix = "word/" if ext == ".docx" else "xl/"
                if (
                    "[Content_Types].xml" not in names
                    or not any(n.startswith(prefix) for n in names)
                    or any("vbaproject" in n.lower() for n in names)
                ):
                    raise ValidationError("Invalid or macro-enabled Office document.")
        except zipfile.BadZipFile as exc:
            raise ValidationError("Invalid Office document.") from exc
    if ext in {".png", ".jpg", ".jpeg"}:
        import io

        try:
            with Image.open(io.BytesIO(raw)) as img:
                img.verify()
        except Exception as exc:
            raise ValidationError("Invalid image.") from exc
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
    root.mkdir(parents=True, exist_ok=True)
    path = root / str(upload.pk)
    path.write_bytes(raw)
    if settings.UPLOAD_SCAN_COMMAND:
        # Configuration is a trusted executable path. No shell expansion.
        result = subprocess.run([settings.UPLOAD_SCAN_COMMAND, str(path)], capture_output=True, timeout=60)
        upload.scan = "clean" if result.returncode == 0 else "rejected"
        upload.scan_detail = "Configured scanner exit code: " + str(result.returncode)
        upload.save()
    return upload


def publish_files(revision):
    # Files stay outside web roots; the download endpoint enforces publication.
    revision.attachments.filter(scan="clean").update(public=True)


def download(user, upload):
    if upload.scan != "clean":
        raise PermissionDenied("File is quarantined or rejected.")
    public = bool(
        upload.revision_id
        and upload.revision.state == "published"
        and upload.revision.effective_at <= timezone.now()
        and not upload.revision.item.withdrawn
    )
    if (
        not public
        and user.is_authenticated
        and AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
    ):
        raise PermissionDenied("Change your initial password before accessing private files.")
    if upload.revision_id:
        rev = upload.revision
        if rev.state != "published" or rev.effective_at > timezone.now() or rev.item.withdrawn:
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
        open(Path(settings.PRIVATE_STORAGE) / str(upload.pk), "rb"),
        content_type=upload.mime,
        as_attachment=upload.mime not in {"application/pdf", "image/png", "image/jpeg"},
        filename=upload.filename,
    )
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, no-store"
    return response

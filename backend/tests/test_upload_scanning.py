import io
import os
import tempfile
import textwrap
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from PIL import Image
from portal import files, forms, publishing, upload_scanning
from portal.models import FormVersion, Upload, Revision


@override_settings(DEBUG=True, UPLOAD_SCAN_COMMAND="")
class UploadScanningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(PRIVATE_STORAGE=Path(self.temp.name))
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.owner = User.objects.get(username="owner")
        self.publisher = User.objects.get(username="publisher")
        self.student = User.objects.get(username="student")
        self.other = User.objects.get(username="student2")
        self.version = FormVersion.objects.first()
        self.client.force_login(self.student)

    def pdf(self):
        return files.store(
            self.student,
            SimpleUploadedFile("response.pdf", b"%PDF-1.4\nSynthetic response"),
            form_version=self.version,
        )

    def scanner(self, body):
        script = Path(self.temp.name) / "scanner"
        script.write_text(
            "#!" + os.path.realpath(__import__("sys").executable) + "\n" + textwrap.dedent(body)
        )
        script.chmod(0o700)
        return str(script)

    def scan(self, upload, body="raise SystemExit(0)"):
        with override_settings(UPLOAD_SCAN_COMMAND=self.scanner(body)):
            self.assertTrue(upload_scanning.process_one())
        upload.refresh_from_db()

    def test_class_card_attachment_requires_batch_access(self):
        previous = Revision.objects.get(item__kind="timetable", state="published")
        revision = publishing.write_revision(
            self.publisher,
            {
                "area": previous.item.area,
                "kind": "timetable",
                "title": "Class card with a file",
                "body": "Schedule details",
                "summary": "Updated timetable",
                "effective_at": timezone.now(),
            },
            previous.item,
        )
        upload = files.store(
            self.publisher,
            SimpleUploadedFile("schedule.pdf", b"%PDF-1.4\nSynthetic schedule"),
            revision=revision,
        )
        self.scan(upload)
        publishing.transition(self.publisher, revision, "publish")
        upload.refresh_from_db()
        self.assertFalse(upload.public)
        url = f"/api/files/{upload.pk}"
        other = Client()
        other.force_login(self.other)
        self.assertEqual(Client().get(url).status_code, 403)
        self.assertEqual(other.get(url).status_code, 403)
        own = self.client.get(url)
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own["Cache-Control"], "private, no-store")
        self.assertIn(b"Synthetic schedule", b"".join(own.streaming_content))

    def test_upload_is_queued_and_disabled_scanner_does_not_release(self):
        with patch("portal.upload_scanning.subprocess.Popen") as run:
            upload = self.pdf()
            run.assert_not_called()
        self.assertEqual(upload.scan, "quarantined")
        self.assertFalse(upload_scanning.process_one())
        self.assertEqual(self.client.get(f"/api/files/{upload.pk}").status_code, 403)
        status = self.client.get(f"/api/files/{upload.pk}/status").json()
        self.assertFalse(status["can_retry"])
        self.assertIn("not configured", status["detail"])
        self.assertEqual((Path(self.temp.name) / str(upload.pk)).stat().st_mode & 0o777, 0o600)

    def test_error_exit_timeout_missing_binary_and_retry_are_distinct_from_detection(self):
        upload = self.pdf()
        self.scan(upload, "raise SystemExit(2)")
        self.assertEqual(upload.scan, "quarantined")
        self.assertIsNone(upload.scanned_at)
        self.assertIn("failed", upload.scan_detail)
        for _ in range(2):
            Upload.objects.filter(pk=upload.pk).update(next_scan=timezone.now())
            self.scan(upload, "raise SystemExit(2)")
        self.assertEqual(upload.scan, "error")
        with override_settings(UPLOAD_SCAN_COMMAND="/missing/scanner"):
            response = self.client.post(f"/api/files/{upload.pk}/retry", {}, content_type="application/json")
            self.assertEqual(response.status_code, 200)
            upload_scanning.process_one()
        upload.refresh_from_db()
        self.assertEqual(upload.scan, "quarantined")
        self.assertIn("unavailable", upload.scan_detail)
        Upload.objects.filter(pk=upload.pk).update(next_scan=timezone.now())
        with override_settings(
            UPLOAD_SCAN_COMMAND=self.scanner("import time\ntime.sleep(1)"), UPLOAD_SCAN_TIMEOUT=0.05
        ):
            upload_scanning.process_one()
        upload.refresh_from_db()
        self.assertNotEqual(upload.scan, "clean")
        self.assertIn("timed out", upload.scan_detail)

    def test_detection_never_downloads_submits_or_accepts_client_status(self):
        upload = self.pdf()
        self.scan(upload, "raise SystemExit(1)")
        self.version.schema = {
            "fields": [{"id": "document", "type": "upload", "label": "Document", "required": True}]
        }
        self.version.save()
        with self.assertRaises(ValidationError):
            forms.submit(self.student, self.version, {"document": str(upload.pk)})
        self.assertEqual(upload.scan, "rejected")
        self.assertIsNotNone(upload.scanned_at)
        self.assertEqual(self.client.get(f"/api/files/{upload.pk}").status_code, 403)
        self.assertEqual(
            self.client.post(
                f"/api/files/{upload.pk}/retry", {}, content_type="application/json"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/files/{upload.pk}/retry", {"scan": "clean"}, content_type="application/json"
            ).status_code,
            400,
        )
        self.assertFalse(files.status(self.student, upload)["can_retry"])

    def test_status_and_download_authorization_remain_private(self):
        upload = self.pdf()
        self.scan(upload)
        guest = Client()
        other = Client()
        other.force_login(self.other)
        self.assertEqual(guest.get(f"/api/files/{upload.pk}/status").status_code, 403)
        self.assertEqual(other.get(f"/api/files/{upload.pk}/status").status_code, 403)
        self.assertEqual(other.get(f"/api/files/{upload.pk}").status_code, 403)
        response = self.client.get(f"/api/files/{upload.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4\nSynthetic response")
        self.assertIn("no-store", response["Cache-Control"])

    def test_changed_bytes_missing_file_and_symlink_fail_closed(self):
        upload = self.pdf()
        self.scan(upload)
        path = Path(self.temp.name) / str(upload.pk)
        path.write_bytes(b"%PDF-1.4 replaced")
        self.assertEqual(self.client.get(f"/api/files/{upload.pk}").status_code, 400)
        Upload.objects.filter(pk=upload.pk).update(scan="quarantined")
        with override_settings(UPLOAD_SCAN_COMMAND=self.scanner("raise SystemExit(0)")):
            upload_scanning.process_one()
        upload.refresh_from_db()
        self.assertNotEqual(upload.scan, "clean")
        path.unlink()
        target = Path(self.temp.name) / "elsewhere"
        target.write_bytes(b"%PDF-1.4\nSynthetic response")
        path.symlink_to(target)
        with self.assertRaises(ValidationError):
            files.verified_bytes(upload)
        path.unlink()
        with self.assertRaises(ValidationError):
            files.verified_bytes(upload)

    def test_scanner_cannot_approve_different_bytes_than_it_was_given(self):
        upload = self.pdf()
        self.scan(
            upload,
            "import pathlib,sys\npathlib.Path(sys.argv[1]).write_bytes(b'changed')\nraise SystemExit(0)",
        )
        self.assertNotEqual(upload.scan, "clean")
        self.assertIn("changed", upload.scan_detail)

    def draft(self):
        current = Revision.objects.filter(item__kind="general", state="published").first()
        return publishing.write_revision(
            self.publisher,
            {
                "area": current.item.area,
                "kind": "general",
                "title": "Attachment test",
                "body": "Synthetic body",
                "summary": "File flow",
            },
        )

    def test_rejected_attachment_can_be_removed_from_draft_without_deleting_history(self):
        revision = self.draft()
        upload = files.store(
            self.publisher,
            SimpleUploadedFile("guidance.pdf", b"%PDF-1.4\nSynthetic guidance"),
            revision=revision,
        )
        self.scan(upload, "raise SystemExit(1)")
        with self.assertRaises(ValidationError):
            publishing.transition(self.publisher, revision, "publish")
        self.client.force_login(self.publisher)
        response = self.client.post(f"/api/files/{upload.pk}/remove", {}, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        upload.refresh_from_db()
        self.assertIsNotNone(upload.removed_at)
        self.assertIsNone(upload.revision_id)
        self.assertTrue((Path(self.temp.name) / str(upload.pk)).exists())
        self.assertEqual(self.client.get(f"/api/files/{upload.pk}").status_code, 403)
        publishing.transition(self.publisher, revision, "publish")
        with self.assertRaises(ValidationError):
            files.store(self.publisher, SimpleUploadedFile("later.pdf", b"%PDF-1.4 text"), revision=revision)

    def test_stale_claim_recovers_as_error_and_removed_upload_is_not_scanned(self):
        upload = self.pdf()
        Upload.objects.filter(pk=upload.pk).update(
            scan="scanning", scan_started=timezone.now() - timedelta(minutes=20)
        )
        with override_settings(UPLOAD_SCAN_COMMAND=self.scanner("raise SystemExit(0)")):
            self.assertFalse(upload_scanning.process_one())
        upload.refresh_from_db()
        self.assertEqual(upload.scan, "error")
        Upload.objects.filter(pk=upload.pk).update(scan="quarantined", removed_at=timezone.now())
        with override_settings(UPLOAD_SCAN_COMMAND=self.scanner("raise SystemExit(0)")):
            self.assertFalse(upload_scanning.process_one())

    def test_write_failure_rolls_back_record_and_rejects_oversized_or_macro_documents(self):
        with patch("portal.files.os.open", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.pdf()
        self.assertFalse(Upload.objects.exists())
        for filename, raw in [
            ("empty.pdf", b""),
            ("wrong.pdf", b"not a pdf"),
            ("large.pdf", b"%PDF-" + b"x" * files.MAX_SIZE),
        ]:
            with self.assertRaises(ValidationError):
                files.store(self.student, SimpleUploadedFile(filename, raw), form_version=self.version)
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
            archive.writestr("word/vbaProject.bin", "macro")
        with self.assertRaises(ValidationError):
            files.store(
                self.student, SimpleUploadedFile("macro.docx", raw.getvalue()), form_version=self.version
            )


@override_settings(DEBUG=True)
class RealClamAVTests(TestCase):
    """Opt-in engine tests. Use official database locally; CI uses a controlled test signature."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        command = os.environ.get("PORTAL_TEST_SCAN_COMMAND", "")
        if not command:
            self.skipTest("Set PORTAL_TEST_SCAN_COMMAND to run real ClamAV integration.")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(PRIVATE_STORAGE=Path(self.temp.name), UPLOAD_SCAN_COMMAND=command)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.student = User.objects.get(username="student")
        self.publisher = User.objects.get(username="publisher")
        self.version = FormVersion.objects.first()

    def process(self, upload):
        self.assertTrue(upload_scanning.process_one())
        upload.refresh_from_db()

    def test_engine_clean_formats_and_public_private_downloads(self):
        image = io.BytesIO()
        Image.new("RGB", (3, 3), (70, 110, 160)).save(image, format="PNG")
        content = [("image.png", image.getvalue()), ("guide.pdf", b"%PDF-1.4\nSynthetic clean PDF\n%%EOF")]
        for ext, path in [("docx", "word/document.xml"), ("xlsx", "xl/workbook.xml")]:
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, "w") as archive:
                archive.writestr(
                    "[Content_Types].xml",
                    '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
                )
                archive.writestr(path, '<?xml version="1.0"?><document/>')
            content.append(("document." + ext, raw.getvalue()))
        revision = publishing.write_revision(
            self.publisher,
            {
                "area": Revision.objects.filter(state="published", item__kind="general").first().item.area,
                "kind": "general",
                "title": "Real scanner integration",
                "body": "Synthetic files",
                "summary": "Scanning",
            },
        )
        for filename, raw in content:
            upload = files.store(self.publisher, SimpleUploadedFile(filename, raw), revision=revision)
            self.process(upload)
            self.assertEqual(upload.scan, "clean", upload.scan_detail)
        publishing.transition(self.publisher, revision, "publish")
        for upload in revision.attachments.all():
            response = Client().get(f"/api/files/{upload.pk}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), files.verified_bytes(upload))
            self.assertEqual(response["Content-Type"], upload.mime)
            self.assertEqual(
                response["Content-Disposition"].startswith("attachment"),
                upload.filename.endswith(("docx", "xlsx")),
            )
        private = files.store(
            self.student, SimpleUploadedFile("private.pdf", content[1][1]), form_version=self.version
        )
        self.process(private)
        self.assertEqual(private.scan, "clean", private.scan_detail)
        # Exercise actual submit authorization and persist the private file reference.
        self.version.schema = {
            "fields": [{"id": "document", "type": "upload", "label": "Document", "required": True}]
        }
        self.version.save()
        submission = forms.submit(self.student, self.version, {"document": str(private.pk)})
        private.refresh_from_db()
        self.assertEqual(private.submission_id, submission.pk)
        self.assertEqual(Client().get(f"/api/files/{private.pk}").status_code, 403)
        client = Client()
        client.force_login(self.student)
        response = client.get(f"/api/files/{private.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), content[1][1])

    def test_engine_eicar_is_rejected_and_never_downloaded(self):
        # EICAR is a harmless industry-standard antivirus test string, not executable malware.
        eicar = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as document:
            document.writestr("[Content_Types].xml", "<Types/>")
            document.writestr("word/document.xml", "<document/>")
            document.writestr("word/eicar.txt", eicar)
        upload = files.store(
            self.student,
            SimpleUploadedFile("scanner-test.docx", archive.getvalue()),
            form_version=self.version,
        )
        self.process(upload)
        self.assertEqual(upload.scan, "rejected", upload.scan_detail)
        client = Client()
        client.force_login(self.student)
        self.assertEqual(client.get(f"/api/files/{upload.pk}").status_code, 403)

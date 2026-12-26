import io
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from PIL import Image
from portal import files, forms, publishing, upload_scanning, upload_storage
from botocore.exceptions import ClientError, MissingDependencyException, ReadTimeoutError
from s3_test_support import mock_upload_bucket
from portal.models import FormVersion, Upload, Revision


@override_settings(DEBUG=True, UPLOAD_SCAN_COMMAND="")
class UploadScanningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.s3 = self.enterContext(mock_upload_bucket())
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
        stored = self.s3.head_object(**upload_storage.object_params(upload))
        self.assertEqual(stored["ContentLength"], upload.size)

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

    def test_changed_s3_bytes_and_missing_object_fail_closed(self):
        upload = self.pdf()
        self.scan(upload)
        params = upload_storage.object_params(upload)
        self.s3.put_object(**params, Body=b"x" * upload.size)
        self.assertEqual(self.client.get(f"/api/files/{upload.pk}").status_code, 400)
        Upload.objects.filter(pk=upload.pk).update(scan="quarantined")
        with override_settings(UPLOAD_SCAN_COMMAND=self.scanner("raise SystemExit(0)")):
            upload_scanning.process_one()
        upload.refresh_from_db()
        self.assertNotEqual(upload.scan, "clean")
        self.s3.delete_object(**params)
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
        saved = {
            "revision_id": revision.pk,
            "kind": revision.item.kind,
            "title": revision.title,
            "body": revision.body,
            "summary": revision.summary,
            "remove_files": [str(upload.pk)],
        }
        response = self.client.post("/api/posts", saved, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        upload.refresh_from_db()
        self.assertIsNotNone(upload.removed_at)
        self.assertIsNone(upload.revision_id)
        self.s3.head_object(**upload_storage.object_params(upload))
        self.assertEqual(self.client.get(f"/api/files/{upload.pk}").status_code, 403)
        publishing.transition(self.publisher, revision, "publish")
        with self.assertRaises(ValidationError):
            files.store(self.publisher, SimpleUploadedFile("later.pdf", b"%PDF-1.4 text"), revision=revision)

    def test_announcement_scan_override_requires_scoped_permission_and_reason(self):
        from portal.models import Area, Assignment, Audit, Batch, Role, Scope

        announcement = self.draft()
        role = Role.objects.create(
            name="Emergency attachment publisher",
            capabilities=["content.general.write", "content.general.publish", "files.scan.skip"],
        )
        batch = Batch.objects.get(year__number=2, name="A")
        scope = Scope.objects.get(batch=batch)
        area = Area.objects.create(
            name="General",
            scope=scope,
            category=announcement.item.area.category,
        )
        staff = User.objects.create_user(username="scan-override-staff")
        Assignment.objects.create(
            user=staff, role=role, scope=scope, assigned_by=self.owner, reason="Test scope"
        )
        scoped = publishing.write_revision(
            self.owner,
            {
                "kind": "general",
                "area": area,
                "title": "Urgent update",
                "body": "Test announcement",
                "summary": "Urgent update",
            },
        )

        def upload_as(user, revision, reason="Urgent correction"):
            client = Client()
            client.force_login(user)
            return client.post(
                f"/api/revisions/{revision.pk}/upload-without-scan",
                {"reason": reason, "file": SimpleUploadedFile("guide.pdf", b"%PDF-1.4 test")},
            )

        self.assertEqual(upload_as(self.publisher, announcement).status_code, 403)
        self.assertEqual(upload_as(staff, announcement).status_code, 403)
        self.assertEqual(upload_as(self.student, scoped).status_code, 403)
        self.assertEqual(upload_as(staff, scoped, reason=" ").status_code, 400)
        self.assertFalse(Upload.objects.exists())

        response = upload_as(staff, scoped)
        self.assertEqual(response.status_code, 200, response.content)
        attachment = Upload.objects.get(pk=response.json()["id"])
        self.assertEqual(attachment.scan, "bypassed")
        self.assertIsNone(attachment.scanned_at)
        entry = Audit.objects.get(action="upload.scan_bypassed", target=str(attachment.pk))
        self.assertEqual(entry.actor, staff)
        self.assertEqual(entry.reason, "Urgent correction")
        path = f"/api/files/{attachment.pk}"
        self.assertEqual(Client().get(path).status_code, 403)
        publishing.transition(staff, scoped, "publish")
        public = Client().get(path)
        self.assertEqual(public.status_code, 200)
        self.assertEqual(b"".join(public.streaming_content), b"%PDF-1.4 test")
        detail = Client().get(f"/api/public/posts/{scoped.item_id}").json()
        self.assertEqual(detail["attachments"][0]["scan"], "bypassed")
        self.assertNotIn("Urgent correction", str(detail))

    def test_scan_override_does_not_apply_to_other_content_or_replace_validation(self):
        policy = Revision.objects.filter(item__kind="policy").first().item
        draft = publishing.write_revision(
            self.owner, {"title": "Policy draft", "body": "Test", "summary": "Test"}, policy
        )
        client = Client()
        client.force_login(self.owner)
        for revision, raw, status in [
            (draft, b"%PDF-1.4 test", 403),
            (self.draft(), b"invalid PDF", 400),
        ]:
            response = client.post(
                f"/api/revisions/{revision.pk}/upload-without-scan",
                {"reason": "Urgent correction", "file": SimpleUploadedFile("guide.pdf", raw)},
            )
            self.assertEqual(response.status_code, status)
        self.assertFalse(Upload.objects.exists())
        with self.assertRaisesMessage(ValidationError, "wait for its scan to pass"):
            upload = self.pdf()
            upload.scan = "bypassed"
            upload.save(update_fields=["scan"])
            # Form submissions still require a passed scan, even if a record has this state.
            self.version.schema = {
                "fields": [{"id": "document", "type": "upload", "label": "Document", "required": True}]
            }
            self.version.save()
            forms.submit(self.student, self.version, {"document": str(upload.pk)})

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

    def test_storage_failures_log_the_kind_of_error_and_nothing_private(self):
        upload = self.pdf()
        denied = ClientError({"Error": {"Code": "AccessDenied", "Message": "private-arn"}}, "PutObject")
        missing = MissingDependencyException(msg="private-text")
        steps = [
            ("put_object", lambda: upload_storage.put(upload, b"private-content")),
            ("get_object", lambda: upload_storage.read(upload, 10)),
            ("delete_object", lambda: upload_storage.delete(upload)),
        ]
        for method, call in steps:
            for error, kind in [
                (denied, "ClientError AccessDenied"),
                (missing, "MissingDependencyException"),
            ]:
                with (
                    self.subTest(method=method, kind=kind),
                    patch.object(self.s3, method, side_effect=error),
                    self.assertLogs("portal.upload_storage", "WARNING") as logs,
                ):
                    if method == "delete_object":
                        call()
                    else:
                        with self.assertRaisesMessage(ValidationError, "unavailable"):
                            call()
                self.assertEqual(len(logs.records), 1)
                line = logs.output[0]
                self.assertTrue(line.endswith(f"{upload.pk}: {kind}"), line)
                self.assertIsNone(logs.records[0].exc_info)
                for private in ["private", "portal-test-uploads", upload.filename]:
                    self.assertNotIn(private, line)

    def test_a_lost_answer_of_the_storage_leaves_no_file_behind(self):
        """The file arrives and the storage's answer does not, once or every time."""
        endpoint = upload_storage.client("us-east-1")._endpoint
        answer = endpoint._do_get_response
        for lost, stored in ((1, 1), (3, 0)):
            tries = []

            def ask(request, model, context):
                result = answer(request, model, context)
                if model.name == "PutObject":
                    tries.append(result)
                    if len(tries) <= lost:
                        return None, ReadTimeoutError(endpoint_url="https://example.invalid")
                return result

            with self.subTest(lost=lost), patch.object(endpoint, "_do_get_response", ask):
                if stored:
                    self.assertEqual(files.verified_bytes(self.pdf()), b"%PDF-1.4\nSynthetic response")
                else:
                    with self.assertRaisesMessage(ValidationError, "File storage is unavailable"):
                        self.pdf()
                self.assertGreater(len(tries), 1)
            self.assertEqual(Upload.objects.count(), stored)
            self.assertEqual(self.s3.list_objects_v2(Bucket="portal-test-uploads")["KeyCount"], stored)
            for upload in Upload.objects.all():
                files.forget(upload)

    def test_a_file_deleted_during_its_scan_does_not_stop_the_worker(self):
        upload = self.pdf()
        read = files.verified_bytes

        def read_and_forget(one):
            raw = read(one)
            files.forget(Upload.objects.get(pk=one.pk))
            return raw

        with (
            override_settings(UPLOAD_SCAN_COMMAND=self.scanner("raise SystemExit(0)")),
            patch("portal.files.verified_bytes", read_and_forget),
        ):
            self.assertTrue(upload_scanning.process_one())
        self.assertFalse(Upload.objects.filter(pk=upload.pk).exists())

    def test_a_long_name_keeps_its_ending_and_an_unknown_archive_is_refused(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
        raw = bytearray(raw.getvalue())

        def add(name):
            return files.store(
                self.student, SimpleUploadedFile(name, bytes(raw)), form_version=self.version
            ).filename

        self.assertEqual(add("a" * 160 + ".DOCX"), "a" * 145 + ".DOCX")
        self.assertEqual(add("a" * 145 + ".docx"), "a" * 145 + ".docx")
        raw[raw.find(b"PK\x01\x02") + 6] = 99  # the version of zip that is needed to read it
        with self.assertRaisesMessage(ValidationError, "Invalid Office document."):
            add("new.docx")

    def test_write_failure_rolls_back_record_and_rejects_oversized_or_macro_documents(self):
        with override_settings(UPLOAD_S3_BUCKET=""):
            with self.assertRaisesMessage(ValidationError, "File storage is not configured"):
                self.pdf()
        error = ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
        with patch.object(self.s3, "put_object", side_effect=error):
            with self.assertRaisesMessage(ValidationError, "File storage is unavailable"):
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
        self.enterContext(mock_upload_bucket())
        self.override = override_settings(UPLOAD_SCAN_COMMAND=command)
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


class ScanServiceTests(SimpleTestCase):
    """The part that opens files from strangers runs apart, and answers the portal over a socket."""

    SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

    def setUp(self):
        runtime = self.SCRIPTS.parent / ".runtime"
        runtime.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=runtime, prefix="s")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        # Stands in for ClamAV: the file itself says how its scan ends.
        clamscan = self.folder / "clamscan"
        clamscan.write_text(
            f"#!{sys.executable}\nimport os, sys, time\n"
            "word = open(sys.argv[-1]).read().strip()\n"
            "open(os.environ['PIDS'], 'a').write(f'{os.getpid()}\\n')\n"
            "time.sleep(60) if word == 'slow' else sys.exit({'good': 0, 'bad': 1}.get(word, 2))\n"
        )
        clamscan.chmod(0o700)
        self.pids = self.folder / "pids"
        self.env = {
            "PATH": os.environ["PATH"],
            "CLAMAV_BINARY": str(clamscan),
            "CLAMAV_DATABASE": temp.name,
            "CLAMAV_TMPDIR": temp.name,
            "CLAMAV_SOCKET": str(self.folder / "socket"),
            "PIDS": str(self.pids),
        }

    def serve(self):
        service = subprocess.Popen([sys.executable, self.SCRIPTS / "clamav-service"], env=self.env)
        self.addCleanup(service.wait)
        self.addCleanup(service.kill)
        self.until(lambda: (self.folder / "socket").exists())

    def until(self, ready):
        for _ in range(200):
            if ready():
                return
            time.sleep(0.05)
        self.fail("It took too long.")

    def ask(self, text, **options):
        file = self.folder / "file"
        file.write_text(text)
        command = [sys.executable, self.SCRIPTS / "clamav-ask", file]
        return subprocess.run(command, env=self.env, **options).returncode

    def test_only_a_finished_scan_lets_a_file_through(self):
        self.assertEqual(self.ask("good"), 2)  # nobody answers yet
        self.serve()
        self.assertEqual([self.ask(word) for word in ("good", "bad", "odd", "", "good")], [0, 1, 2, 2, 0])
        self.assertEqual(list(self.folder.glob("scan-*")), [])

    def test_a_scan_that_nobody_waits_for_ends_and_the_next_one_runs(self):
        self.serve()
        with self.assertRaises(subprocess.TimeoutExpired):
            self.ask("slow", timeout=2)
        self.assertEqual(self.ask("good"), 0)
        slow = int(self.pids.read_text().split()[0])

        def gone():
            try:
                os.kill(slow, 0)
            except ProcessLookupError:
                return True

        self.until(gone)

    def test_a_message_cut_off_or_too_large_is_an_error(self):
        self.serve()
        for size, sent in ((10, b"good"), (13 * 1024 * 1024, b""), (0, b"")):
            with self.subTest(size), socket.socket(socket.AF_UNIX) as asker:
                asker.connect(self.env["CLAMAV_SOCKET"])
                asker.sendall(size.to_bytes(8, "big") + sent)
                asker.shutdown(socket.SHUT_WR)
                self.assertEqual(asker.recv(1), b"2")

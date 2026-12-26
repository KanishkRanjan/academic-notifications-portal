"""What staff and students with some rights must not reach with them, one test for each way that once worked."""

import io
import json
import time
import uuid
import zipfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.admin import site
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from openpyxl import Workbook

from portal import academic, access, batches, documents, emails, files, forms, onboarding, overview, polls
from portal.document_import import apart
from portal.management_views import area_controls
from portal.models import (
    AnonymousAnswer,
    Area,
    Assignment,
    Form,
    FormVersion,
    Overwrite,
    Poll,
    Revision,
    Role,
    Scope,
    Student,
    Upload,
)
from s3_test_support import mock_upload_bucket
from test_reports import ReportData

PASSWORD = "Long-Enough#4821"


@override_settings(DEBUG=True)
class Misuse(ReportData, TestCase):
    def setUp(self):
        cache.clear()
        self.enterContext(mock_upload_bucket())
        self.college = Scope.objects.get(pk=1)

    def send(self, user, route, data=None, status=200):
        response = self.client_for(user).post(
            f"/api/{route}", json.dumps(data or {}), content_type="application/json"
        )
        self.assertEqual(response.status_code, status, f"{route}: {response.content[:300]}")
        return response.json()


class ApprovalTests(Misuse):
    def policy(self):
        values = {
            "kind": "policy",
            "title": "Library rules",
            "body": "Closes at 18:00.",
            "summary": "Rules",
            "acknowledgement": True,
            "links": [],
        }
        saved = self.send(self.publisher, "posts", {**values, "audience": ["college"]}, status=201)
        return Revision.objects.get(pk=saved["revision_id"]), values

    def attach(self, user, revision):
        upload = files.store(user, SimpleUploadedFile("rules.pdf", b"%PDF-1.4 rules"), revision=revision)
        Upload.objects.filter(pk=upload.pk).update(scan="clean")
        return upload

    def row(self, user, revision):
        rows = self.read(user, "workspace")["drafts"]
        return next(row for row in rows if row["revision_id"] == revision.pk)

    def waits_for(self, user, revision):
        viewer = overview.reports.Viewer(user)
        return next((p["step"] for p in overview.posts_waiting(viewer) if p["id"] == revision.pk), None)

    def test_whoever_adds_or_removes_a_file_cannot_approve(self):
        checker = self.staff("checker", ["content.policy.approve"])
        for change in ("add", "remove"):
            with self.subTest(change):
                draft, _ = self.policy()
                upload = self.attach(self.owner if change == "add" else self.publisher, draft)
                if change == "remove":
                    files.remove(self.owner, upload)
                self.send(self.publisher, f"revisions/{draft.pk}/review")
                self.assertTrue(self.row(self.owner, draft)["own_work"])
                self.assertIsNone(self.waits_for(self.owner, draft))
                self.send(self.owner, f"revisions/{draft.pk}/approve", status=400)
                self.assertEqual(self.waits_for(checker, draft), "approve")
                self.send(checker, f"revisions/{draft.pk}/approve")

    def test_an_earlier_author_cannot_approve_after_somebody_else_saved(self):
        draft, values = self.policy()
        self.send(self.owner, "posts", {**values, "revision_id": draft.pk, "title": "Changed"})
        self.send(self.publisher, "posts", {**values, "revision_id": draft.pk, "title": "Again"})
        self.send(self.publisher, f"revisions/{draft.pk}/review")
        self.send(self.owner, f"revisions/{draft.pk}/approve", status=400)

    def test_only_what_was_on_the_screen_is_approved_and_published(self):
        draft, values = self.policy()
        self.send(self.publisher, f"revisions/{draft.pk}/review")
        old = self.row(self.owner, draft)["version"]
        self.send(self.publisher, "posts", {**values, "revision_id": draft.pk, "body": "Closes at 12:00."})
        self.send(self.publisher, f"revisions/{draft.pk}/review")
        self.send(self.owner, f"revisions/{draft.pk}/approve", {"version": old}, status=400)
        self.send(self.owner, f"revisions/{draft.pk}/approve", {"version": 5}, status=400)
        seen = self.row(self.owner, draft)["version"]
        self.assertNotEqual(seen, old)
        self.send(self.owner, f"revisions/{draft.pk}/approve", {"version": seen})
        self.send(self.owner, f"revisions/{draft.pk}/publish", {"version": old}, status=400)
        self.send(self.owner, f"revisions/{draft.pk}/publish", {"version": seen})
        draft.refresh_from_db()
        self.assertEqual(draft.state, "published")

    def test_a_new_file_changes_the_version(self):
        draft, _ = self.policy()
        before = self.row(self.owner, draft)["version"]
        self.attach(self.publisher, draft)
        self.assertNotEqual(self.row(self.owner, draft)["version"], before)


class AnswerTests(Misuse):
    def test_one_more_vote_in_an_open_anonymous_poll_tells_nothing(self):
        poll = Poll.objects.get(mode="anonymous")
        poll.audience.set(self.people.values())
        *early, last = self.people.values()
        for user in early:
            polls.vote(user, poll, 0)
        self.assertGreater(len(early), poll.threshold)
        reads = []
        for vote in (None, last):
            if vote:
                polls.vote(vote, poll, 1)
            student = next(p for p in self.read(early[0], "polls") if p["id"] == poll.pk)
            reads.append([self.read(self.owner, f"reports/polls/{poll.pk}")["results"], student["results"]])
        for shown in sum(reads, []):
            self.assertEqual((shown["suppressed"], shown["counts"]), (True, []))
        self.assertNotIn(AnonymousAnswer, site._registry)

    def form(self):
        version = FormVersion.objects.create(
            form=Form.objects.first(),
            number=90,
            title="Marks",
            schema={"fields": [{"id": "n", "type": "number", "label": "Number", "required": True}]},
            published=True,
            deadline=timezone.now() + timedelta(days=1),
            editable=True,
        )
        version.audience.set([self.people["a1"]])
        return version

    def test_answers_can_be_changed_only_so_often_in_a_day(self):
        version, student = self.form(), self.people["a1"]
        submission = forms.submit(student, version, {"n": 0})
        for _ in range(forms.CHANGES + 5):
            forms.submit(student, version, {"n": 0})  # the same answers again are not a change
        self.assertEqual(submission.revisions.count(), 1)
        for number in range(1, forms.CHANGES + 1):
            forms.submit(student, version, {"n": number})
        with self.assertRaisesMessage(ValidationError, "Try again tomorrow"):
            forms.submit(student, version, {"n": 1000})
        self.assertEqual(submission.revisions.count(), forms.CHANGES + 1)
        row = next(f for f in self.read(student, "forms") if f["version_id"] == version.pk)
        self.assertEqual(row["answers"], {"n": forms.CHANGES})
        self.assertLess(row["submitted_at"], row["updated_at"])

    def test_a_number_too_large_for_a_report_is_refused(self):
        version, student = self.form(), self.people["a1"]
        for number in (10**400, -(10**400), 1e300, float("nan"), float("inf")):
            with self.subTest(str(number)[:9]), self.assertRaises(ValidationError):
                forms.submit(student, version, {"n": number})
        forms.submit(student, version, {"n": 10**15})
        self.read(self.owner, f"reports/forms/{version.pk}")


class PermissionTests(Misuse):
    def setUp(self):
        super().setUp()
        self.area = Area.objects.select_related("scope", "category").filter(scope=self.college).first()
        self.manager = self.staff("manager", ["overwrites.manage", "overwrites.sync", "overwrites.baseline"])
        self.role = Role.objects.create(name="Below", rank=1, capabilities=["content.publish"])

    def staff(self, *args):
        """Ranked above everybody they manage here, so that only the rule under test can refuse them."""
        user = super().staff(*args)
        Role.objects.filter(assignment__user=user).update(rank=5)
        return user

    def override(self, **data):
        values = {"role_id": self.role.pk, "allows": [], "denies": [], "reason": "Test", **data}
        return access.set_overwrite(self.manager, self.area, values)

    def test_lifting_a_denial_needs_the_permission_it_denies(self):
        rule = Overwrite.objects.create(
            category=self.area.category if self.area.synced else None,
            area=None if self.area.synced else self.area,
            scope=self.area.scope,
            role=self.role,
            denies=["content.publish"],
        )
        with self.assertRaises(PermissionDenied):
            self.override()
        with self.assertRaises(PermissionDenied):
            self.override(denies=["content.publish"], expires=timezone.now() + timedelta(minutes=1))
        self.override(denies=["content.publish", "content.write"])
        # Their own denial may go again, and one that is over binds nobody.
        with self.assertRaises(PermissionDenied):
            self.override(denies=["content.publish"])
        rule.refresh_from_db()
        self.assertEqual(rule.denies, ["content.publish", "content.write"])
        Overwrite.objects.filter(pk=rule.pk).update(expires=timezone.now() - timedelta(minutes=1))
        self.override()

    def test_changing_the_source_of_the_rules_lifts_no_denial(self):
        category, scope = self.area.category, self.area.scope
        self.area.synced = False
        self.area.save()
        own = Overwrite.objects.create(
            area=self.area, scope=scope, role=self.role, denies=["content.publish"]
        )
        with self.assertRaises(PermissionDenied):
            access.set_area_sync(self.manager, self.area, True, "Test")
        Overwrite.objects.create(category=category, scope=scope, role=self.role, denies=["content.publish"])
        access.set_area_sync(self.manager, self.area, True, "Test")
        self.assertTrue(Overwrite.objects.filter(pk=own.pk).exists())

    def test_nobody_reaches_their_own_rights_with_a_number_as_text(self):
        with self.assertRaises(PermissionDenied):
            self.override(role_id=None, member_id=str(self.manager.pk), denies=["content.write"])
        assigner = self.staff("assigner", ["roles.assign", "content.publish"])
        with self.assertRaisesMessage(PermissionDenied, "your own"):
            access.assign_role(
                assigner,
                {
                    "user_id": str(assigner.pk),
                    "role_id": self.role.pk,
                    "scope_id": 1,
                    "starts": timezone.now(),
                    "reason": "Test",
                },
            )

    def test_a_rank_in_one_batch_does_not_count_for_roles_of_the_college(self):
        batch = Scope.objects.filter(batch__isnull=False).first()
        editor = self.staff("editor", ["roles.manage", "content.write"])
        high = Role.objects.create(name="High", rank=9, capabilities=["content.write"])
        Assignment.objects.create(user=editor, role=high, scope=batch, assigned_by=self.owner, reason="Test")
        values = {"name": "New", "rank": 7, "capabilities": ["content.write"], "reason": "Test"}
        with self.assertRaises(PermissionDenied):
            access.save_role(editor, {**values, "scope_id": batch.pk})
        access.save_role(editor, {**values, "rank": 4, "scope_id": batch.pk})

    def test_a_role_that_starts_later_is_already_ones_own(self):
        editor = self.staff("later", ["roles.manage", "content.write", "content.publish"])
        Assignment.objects.create(
            user=editor,
            role=self.role,
            scope=self.college,
            assigned_by=self.owner,
            starts=timezone.now() + timedelta(days=1),
            reason="Test",
        )
        with self.assertRaisesMessage(PermissionDenied, "your own authority"):
            access.save_role(
                editor,
                {
                    "name": "Below",
                    "rank": 1,
                    "capabilities": ["content.publish", "content.write"],
                    "reason": "Test",
                },
                self.role.pk,
            )

    def test_somebody_whose_higher_role_starts_later_is_protected_already(self):
        clerk = self.staff("clerk", ["accounts.provision", "roles.assign"])
        dean = User.objects.create_user("next.dean", email="next.dean@example.invalid")
        high = Role.objects.create(name="Dean", rank=99, capabilities=["accounts.provision"])
        low = Role.objects.create(name="Helper", rank=1, capabilities=["accounts.provision"])
        Assignment.objects.create(
            user=dean,
            role=high,
            scope=self.college,
            assigned_by=self.owner,
            starts=timezone.now() + timedelta(days=1),
            reason="Test",
        )
        self.send(
            clerk, "onboarding/staff-status", {"user_id": dean.pk, "active": False, "reason": "Test"}, 403
        )
        dean.refresh_from_db()
        self.assertTrue(dean.is_active)
        with self.assertRaisesMessage(PermissionDenied, "higher or equal authority"):
            access.assign_role(
                clerk,
                {"user_id": dean.pk, "role_id": low.pk, "scope_id": self.college.pk, "reason": "Test"},
            )

    def test_students_are_not_listed_among_the_people_with_rights(self):
        listed = {person["id"] for person in area_controls(self.manager, self.area)["users"]}
        self.assertIn(
            User.objects.create_user("no.roles").pk,
            {person["id"] for person in area_controls(self.manager, self.area)["users"]},
        )
        self.assertFalse(listed & set(Student.objects.values_list("user_id", flat=True)))

    def test_roll_numbers_need_the_right_to_see_students(self):
        planner = self.staff("planner", ["academic.manage"])
        labs = [{"id": lab.pk, "name": lab.name} for lab in self.a.lab_groups.open()]
        plan = {"batch": self.a, "labs": [*labs, {"id": None, "name": "New"}], "removed": [], "split": True}
        full, hidden = batches.check_labs(self.owner, plan), batches.check_labs(planner, plan)
        self.assertTrue(any(lab["first"] for lab in full["labs"]))
        self.assertFalse(any(lab["first"] or lab["last"] for lab in hidden["labs"]))
        self.assertEqual(hidden["reviewed"], full["reviewed"])


class AccountTests(Misuse):
    def signed_in(self, user):
        client = self.client_for(user)
        self.assertIsNotNone(client.get("/api/session").json()["user"])
        return client

    def test_an_account_that_is_active_again_has_no_old_sessions(self):
        staff, student = self.staff("leaver", []), self.people["a1"]
        other = self.signed_in(self.people["a2"])

        def staff_active(active):
            onboarding.staff_status(self.owner, {"user_id": staff.pk, "active": active, "reason": "Test"})

        def student_active(active):
            academic.set_student_active(
                self.owner, {"student": student.student, "active": active, "reason": "Test"}
            )

        for user, change in ((staff, staff_active), (student, student_active)):
            with self.subTest(user.username):
                client = self.signed_in(user)
                change(False)
                change(True)
                self.assertIsNone(client.get("/api/session").json()["user"])
        self.assertIsNotNone(other.get("/api/session").json()["user"])

    def test_guessing_the_password_of_an_open_session_has_a_limit(self):
        self.publisher.set_password(PASSWORD)
        self.publisher.save()
        client = self.client_for(self.publisher)

        def change(old, new="Another-One#5932"):
            return client.post(
                "/api/password",
                {"current_password": old, "new_password": new},
                content_type="application/json",
            )

        for _ in range(10):
            self.assertContains(change("wrong"), "incorrect", status_code=400)
        self.assertContains(change(PASSWORD), "Too many attempts", status_code=400)
        self.publisher.refresh_from_db()
        self.assertTrue(self.publisher.check_password(PASSWORD))

    def test_only_wrong_passwords_use_up_the_limit(self):
        self.publisher.set_password(PASSWORD)
        self.publisher.save()
        client = self.client_for(self.publisher)

        def change(old, new):
            sent = {"current_password": old, "new_password": new}
            return client.post("/api/password", sent, content_type="application/json")

        for turn in range(9):
            self.assertContains(change("wrong", "Another-One#5932"), "incorrect", status_code=400)
            self.assertContains(change(PASSWORD, "password1234"), "too common", status_code=400)
            self.assertContains(change(PASSWORD, PASSWORD), "different password", status_code=400)
        self.assertContains(change("wrong", "password1234"), "incorrect", status_code=400)
        # Ten were wrong, so now the right one is refused as well, and does not take anything back.
        for new in ("password1234", "Another-One#5932"):
            for old in (PASSWORD, "wrong"):
                self.assertContains(change(old, new), "Too many attempts", status_code=400)

    def test_the_data_inspector_has_no_sign_in_of_its_own(self):
        self.owner.set_password(PASSWORD)
        self.owner.is_staff = True
        self.owner.save()
        client = Client()
        sent = {"username": self.owner.username, "password": PASSWORD}
        self.assertRedirects(client.post("/admin/login/", sent), "/", fetch_redirect_response=False)
        self.assertIsNone(client.get("/api/session").json()["user"])
        signed_in = self.client_for(self.owner)
        self.assertEqual(signed_in.get("/admin/").status_code, 200)
        changed = signed_in.post("/admin/password_change/", {"old_password": PASSWORD})
        self.assertRedirects(changed, "/", fetch_redirect_response=False)

    def test_a_new_password_ends_the_trust_in_earlier_devices(self):
        def sign_in(client, password, address="10.0.0.1"):
            sent = {"username": "publisher", "password": password}
            response = client.post("/api/login", sent, content_type="application/json", REMOTE_ADDR=address)
            client.post("/api/logout", content_type="application/json")
            return response.status_code

        self.publisher.set_password(PASSWORD)
        self.publisher.save()
        device = Client()
        self.assertEqual(sign_in(device, PASSWORD), 200)
        self.publisher.set_password("Another-One#5932")
        self.publisher.save()
        for _ in range(10):
            sign_in(Client(), "wrong")
        self.assertEqual(sign_in(device, "Another-One#5932"), 400)
        self.assertEqual(sign_in(Client(), "Another-One#5932", "10.0.0.2"), 200)


def workbook(change=lambda sheet: sheet):
    """A small workbook with one merged range, whose sheet is changed as text."""
    book, plain, out = Workbook(), io.BytesIO(), io.BytesIO()
    book.active["A1"] = "Roll"
    book.active.merge_cells("A1:B2")
    book.save(plain)
    with zipfile.ZipFile(plain) as source, zipfile.ZipFile(out, "w") as archive:
        for name in source.namelist():
            part = source.read(name)
            archive.writestr(name, change(part) if "sheet1" in name else part)
    return out.getvalue()


HUGE = workbook(lambda sheet: sheet.replace(b"A1:B2", b"A1:XFD1048576"))
BROKEN = workbook(lambda sheet: b"<broken")


class HostileFileTests(SimpleTestCase):
    def test_a_file_that_asks_for_too_much_is_refused_in_time(self):
        for name, raw in (("merged", HUGE), ("broken", BROKEN)):
            with self.subTest(name):
                started = time.monotonic()
                with patch.object(apart, "SECONDS", 5), self.assertRaises(ValidationError):
                    apart.parse("seating", raw, "plan.xlsx")
                self.assertLess(time.monotonic() - started, 15)

    def test_the_first_line_of_a_message_is_found_quickly(self):
        started = time.monotonic()
        for body in ("\n" * 100_000, "[" * 100_000, "[a](" * 25_000):
            emails.opening(body)
        self.assertLess(time.monotonic() - started, 2)


class UnreadableDocumentTests(Misuse):
    def test_an_archive_with_endless_entries_is_not_opened(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            for number in range(5 * files.MAX_ENTRIES + 1):
                archive.writestr(str(number), b"")
        with patch("zipfile.ZipFile") as opened, self.assertRaises(ValidationError):
            files.store(self.owner, SimpleUploadedFile("endless.xlsx", out.getvalue()))
        opened.assert_not_called()

    def test_a_document_nobody_can_read_fails_alone_and_can_be_discarded(self):
        def add(raw):
            document = documents.create(
                self.owner, "timetable", "Week", [SimpleUploadedFile("week.xlsx", raw)], None
            )
            Upload.objects.filter(document_file__document=document).update(scan="clean")
            return document

        waiting = documents.create(
            self.owner, "timetable", "Week", [SimpleUploadedFile("week.xlsx", workbook())], None
        )
        documents.discard(self.owner, waiting, "Not needed")
        broken = add(BROKEN)
        self.read(self.owner, f"documents/{broken.pk}")
        broken.refresh_from_db()
        self.assertEqual((broken.status, broken.error), ("failed", apart.UNREADABLE))
        documents.discard(self.owner, broken, "Not readable")
        broken.refresh_from_db()
        self.assertEqual(broken.status, "discarded")


class DateTests(Misuse):
    def test_a_year_that_no_college_means_is_refused_everywhere(self):
        form = {"schema": {"fields": [{"id": "a", "type": "text", "label": "A"}]}, "title": "Form"}
        post = {
            "kind": "general",
            "title": "Post",
            "body": "Text",
            "summary": "Text",
            "audience": ["college"],
        }
        poll = {"title": "Poll", "options": ["1", "2"], "mode": "anonymous", "audience": ["college"]}
        poll["operation"] = str(uuid.uuid4())
        meeting = {
            "operation": "6f0c2a52-0d0c-4d7e-9a3c-0a1b2c3d4e5f",
            "title": "Meeting",
            "audience": ["college"],
            "mode": "link",
            "join_uri": "https://meet.google.com/abc-defg-hij",
        }
        soon = (self.now + timedelta(days=2)).isoformat()
        opened = self.send(self.owner, "polls", {**poll, "deadline": soon}, 201)["id"]
        made = self.send(self.owner, "meetings", {**meeting, "starts": soon})["id"]
        role = Role.objects.create(name="Helper", rank=1, capabilities=["form.manage"])
        why, area = {"reason": "Test"}, Area.objects.first().pk
        person = self.staff("helper", []).pk
        far = (
            ("posts", post, "deadline"),
            ("posts", post, "effective_at"),
            ("forms", {**form, "audience": ["college"]}, "deadline"),
            ("polls", poll, "deadline"),
            (f"polls/{opened}/change", {}, "deadline"),
            ("meetings", {**meeting, "operation": "6f0c2a52-0d0c-4d7e-9a3c-0a1b2c3d4e60"}, "starts"),
            (f"meetings/{made}/change", {"title": "Meeting"}, "starts"),
            ("assignments", {"user_id": person, "role_id": role.pk, "scope_id": 1, **why}, "ends"),
            ("overwrites", {"area_id": area, "role_id": role.pk, "allow": ["form.manage"], **why}, "expires"),
        )
        days = (
            ("academic/periods", {"name": "Period", "starts": "2031-01-01"}, "ends"),
            ("academic/holidays", {"name": "Holiday", "starts": "2031-01-01"}, "ends"),
        )
        for route, values, field in far + days:
            for year in (9999, 2100, 1):
                with self.subTest(route=route, field=field, year=year):
                    when = f"{year:04}-12-30" + ("" if (route, values, field) in days else "T20:00:00Z")
                    answer = self.send(self.owner, route, {**values, field: when}, 400)
                    self.assertIn("Choose a year from 2000 to 2099", json.dumps(answer))
        self.read(self.owner, "meetings")

    def test_a_timetable_cannot_run_in_such_a_year(self):
        with self.assertRaisesMessage(ValidationError, "Choose a year"):
            documents.create(
                self.owner, "timetable", "Week", [], None,
                {"batches": [self.a.pk], "starts_on": "2031-01-01", "ends_on": "9999-12-31"},
            )  # fmt: skip


class DownloadTests(Misuse):
    def test_a_download_needs_the_right_to_see_what_is_in_it(self):
        version = FormVersion.objects.filter(published=True).first()
        poll = Poll.objects.first()
        for route, see, export in (
            (f"form/{version.pk}", "form.responses", "form.export"),
            (f"poll/{poll.pk}", "poll.participation", "poll.export"),
        ):
            with self.subTest(route):
                kind = route.split("/")[0]
                for name, rights, page, download in (
                    ("export", [export], 403, 403),
                    ("see", [see], 200, 403),
                    ("both", [see, export], 200, 200),
                ):
                    user = self.staff(f"{kind}.{name}", rights)
                    shown = self.read(user, f"reports/{route.replace('/', 's/')}", page)
                    self.read(user, f"export/{route}", download)
                    if page == 200:
                        self.assertEqual(shown["can_export"], download == 200)


class RepeatedAnswerTests(Misuse):
    def test_sending_answers_reads_their_files_only_so_often(self):
        student = self.people["a1"]
        form = Form.objects.create(title="Proof", area=Area.objects.first(), author=self.owner)
        version = FormVersion.objects.create(
            form=form,
            title="Proof",
            number=1,
            schema={
                "fields": [
                    {"id": "proof", "type": "upload", "label": "Proof", "required": True},
                    {"id": "why", "type": "text", "label": "Why", "required": True},
                ]
            },
            published=True,
            deadline=timezone.now() + timedelta(days=1),
            editable=True,
        )
        version.audience.set([student])
        file = files.store(student, SimpleUploadedFile("proof.pdf", b"%PDF-1.4 proof"), form_version=version)
        Upload.objects.filter(pk=file.pk).update(scan="clean")
        route, proof = f"forms/{version.pk}/submit", {"proof": str(file.pk)}
        with patch("portal.files.verified_bytes") as read:
            for _ in range(5):  # refused for the other question, before the file is read
                self.send(student, route, {"answers": proof}, 400)
            self.assertEqual(read.call_count, 0)
            for _ in range(5):  # sent again unchanged
                self.send(student, route, {"answers": {**proof, "why": "0"}})
            self.assertEqual(read.call_count, 1)
            for number in range(1, forms.CHANGES + 5):
                status = 200 if number <= forms.CHANGES else 400
                self.send(student, route, {"answers": {**proof, "why": str(number)}}, status)
            self.assertEqual(read.call_count, forms.CHANGES + 1)

    def test_no_file_goes_to_a_form_that_was_replaced(self):
        student = self.people["a1"]
        form = Form.objects.create(title="Proof", area=Area.objects.first(), author=self.owner)
        schema = {"fields": [{"id": "proof", "type": "upload", "label": "Proof", "required": True}]}
        old, new = (
            FormVersion.objects.create(
                form=form,
                title="Proof",
                number=number,
                schema=schema,
                published=number == 1,
                deadline=timezone.now() + timedelta(days=1),
            )
            for number in (1, 2)
        )

        def add(version):
            version.audience.add(student)
            file = SimpleUploadedFile("proof.pdf", b"%PDF-1.4 proof")
            return files.store(student, file, form_version=version)

        add(old)  # The newer one is only a draft.
        new.published = True
        new.save()
        with self.assertRaisesMessage(ValidationError, "This version was replaced"):
            add(old)
        add(new)
        self.assertEqual(Upload.objects.filter(form_version__form=form).count(), 2)

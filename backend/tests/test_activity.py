"""The activity log: what each entry is about, and who may read which names."""

import ast
import re
import uuid
from datetime import timedelta
from pathlib import Path

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from test_reports import ReportData

from portal import academic, access, management_views, polls, publishing
from portal.models import Audit, DocumentImport, FormVersion, Meeting, Outbox, Recipient, Reminder, Upload

ROOT = Path(__file__).resolve().parents[2]


def written_actions():
    """Every action that the code writes, read from its `audit(actor, action, …)` calls."""
    found = set()
    for path in (ROOT / "backend/portal").glob("*.py"):
        for call in ast.walk(ast.parse(path.read_text())):
            name = getattr(
                getattr(call, "func", None), "attr", getattr(getattr(call, "func", None), "id", "")
            )
            if not isinstance(call, ast.Call) or name != "audit":
                continue
            action = call.args[1]
            if isinstance(action, ast.JoinedStr):
                start = action.values[0].value
                ends = {
                    "revision.": ("review", "approve", "publish"),
                    "academic.batch.": ("delete", "archive"),
                }
                found |= {start + end for end in ends[start]}
                continue
            choices = [action.body, action.orelse] if isinstance(action, ast.IfExp) else [action]
            found |= {c.value for c in choices if isinstance(c, ast.Constant)}
    return found


@override_settings(DEBUG=True)
class ActivityLogTests(ReportData, TestCase):
    def setUp(self):
        Audit.objects.all().delete()

    def log(self, user):
        return self.read(user, "audit")["rows"]

    def about(self, user):
        """What the newest entry of each action is about, for this reader."""
        return {row["action"]: row["about"] for row in reversed(self.log(user))}

    def test_every_action_has_a_name_on_the_page(self):
        page = (ROOT / "frontend/components/roles.tsx").read_text()
        labels = re.search(r"const ACTION_LABELS[^{]*\{(.*?)\n\};", page, re.S).group(1)
        written = written_actions()
        self.assertGreater(len(written), 60)
        self.assertEqual(written - set(re.findall(r'"([\w.]+)":', labels)), set())

    def test_students_are_named_only_for_those_who_manage_or_report_on_them(self):
        student, name = self.people["a1"], "Syn A1"
        post = self.publish("Exam rules", kind="exam")
        Audit.objects.all().delete()
        academic.set_student_active(
            self.owner, {"student": student.student, "active": False, "reason": "Left the college"}
        )
        academic.edit_student(
            self.owner,
            {
                "student": student.student,
                "first_name": "Syn",
                "last_name": "A1",
                "registration": "NEW-1",
                "reason": "Typing mistake",
            },
        )
        got = Recipient.objects.get(revision=post, user=student)
        management_views.exempt(self.owner, got, "Ill")
        plain = self.staff("plain", ["audit.read"])
        roster = self.staff("roster", ["audit.read", "accounts.provision"])
        reporter = self.staff("reporter", ["audit.read", "content.reports"])
        managed = ("student.deactivate", "student.edit")
        for reader, student_name, about_post in (
            (self.owner, name, f"{name} · Exam rules"),
            (roster, name, "Exam rules"),
            (reporter, "", f"{name} · Exam rules"),
            (plain, "", "Exam rules"),
        ):
            with self.subTest(reader=reader.username):
                found = self.about(reader)
                self.assertEqual([found[action] for action in managed], [student_name] * 2)
                self.assertEqual(found["recipient.exempt"], about_post)
        # A student is an actor when they win their account back.
        access.audit(student, "student.recovery.completed", uuid.uuid4())
        self.assertEqual([self.log(reader)[0]["actor"] for reader in (roster, plain)], [name, "A student"])
        # The entry of a recovery link keeps the student's name as well.
        access.audit(self.owner, "student.recovery.cancelled", student.pk, "Mistake", {"person": name})
        self.assertEqual([self.log(reader)[0]["about"] for reader in (roster, plain)], [name, ""])
        # The details kept for the owner hold the old name and number, which the page never shows.
        self.assertNotIn("ROLL-A1", str(self.log(plain)))
        self.assertNotIn(name, str(self.log(plain)))

    def test_drafts_and_posts_that_are_taken_down_keep_their_title_from_other_staff(self):
        post = self.publish("Public title")
        draft = publishing.write_revision(
            self.publisher, {"title": "Secret title", "body": "Text", "summary": "Change"}, post.item
        )
        alone = publishing.write_revision(
            self.publisher,
            {"audience": ["college"], "kind": "general", "title": "Secret post", "body": "T", "summary": "S"},
        )
        publishing.delete_draft(self.publisher, alone)
        plain = self.staff("plain", ["audit.read"])
        writer = self.staff("writer", ["audit.read", "content.write"])
        created = {row["about"] for row in self.log(plain) if row["action"] == "revision.create"}
        self.assertEqual(created, {"Public title", ""})
        self.assertEqual(self.about(plain)["revision.delete"], "")
        self.assertEqual(self.about(writer)["revision.delete"], "Secret post")
        self.assertIn(draft.title, {row["about"] for row in self.log(writer)})
        publishing.take_down(self.publisher, post.item, "Wrong date")
        self.assertEqual(self.about(plain)["post.take_down"], "")
        self.assertEqual(self.about(writer)["post.take_down"], "Public title")

    def reasons(self, user):
        return {row["reason"] for row in self.log(user)}

    def test_a_reason_is_kept_from_those_who_may_not_see_what_it_is_about(self):
        def write(summary, item=None, **data):
            words = {"title": "Secret", "body": "Text", "summary": summary, **data}
            new = {} if item else {"audience": ["college"], "kind": "general"}
            return publishing.write_revision(self.publisher, {**words, **new}, item)

        post = self.publish("Public title")
        change = write("Hostel fees rise", post.item)
        publishing.edit_draft(
            self.publisher, change, {"title": "New", "body": "Text", "summary": "Fees changed"}
        )
        planned = write(
            "Exam centre moves", self.publish("Exam").item, effective_at=self.now + timedelta(days=2)
        )
        publishing.transition(self.publisher, planned, "publish")
        publishing.delete_draft(self.publisher, write("Principal resigns"))
        write("Bus stops running")
        gone = self.publish("Gone")
        publishing.take_down(self.publisher, gone.item, "It named a student")
        got = Recipient.objects.get(revision=post, user=self.people["a1"])
        management_views.exempt(self.owner, got, "Syn A1 is ill")
        meeting = Meeting.objects.create(
            title="Talk", starts=self.now, minutes=30, area=post.item.area, organizer=self.owner
        )
        for action, target, reason in (
            ("student.edit", got.user.student.pk, "Syn A1 married"),
            ("meeting.cancel", meeting.pk, "The guest fell ill"),
            ("document.discard", self.document().pk, "Wrong rooms"),
            ("upload.scan_bypassed", self.file(change).pk, "Fees are due today"),
            ("upload.scan_bypassed", self.file(None).pk, "Taken out again"),
        ):
            access.audit(self.owner, action, target, reason)
        drafts = {"Hostel fees rise", "Fees changed", "Exam centre moves", "Principal resigns"}
        drafts |= {"Bus stops running", "It named a student", "Fees are due today", "Taken out again"}
        students = {"Syn A1 is ill", "Syn A1 married"}
        others = {"The guest fell ill", "Wrong rooms"}
        plain = self.staff("plain", ["audit.read"])
        writer = self.staff("writer", ["audit.read", "content.write"])
        reporter = self.staff("reporter", ["audit.read", "content.reports"])
        self.assertLessEqual(drafts | students | others, self.reasons(self.owner))
        self.assertEqual(self.reasons(plain) & (drafts | students | others), set())
        self.assertEqual(self.reasons(writer) & (drafts | students | others), drafts)
        # Reports show a planned version and who was excused, but no draft.
        self.assertEqual(
            self.reasons(reporter) & (drafts | students | others), {"Exam centre moves", "Syn A1 is ill"}
        )
        self.assertEqual(
            {
                row["about"]
                for row in self.log(reporter)
                if row["reason"] == "" and row["action"] == "revision.edit"
            },
            {"Public title"},
        )
        # Once the change is published everybody reads its last words, but never the earlier ones.
        publishing.transition(self.publisher, change, "publish")
        self.assertEqual(self.reasons(plain) & drafts, {"Fees changed", "Fees are due today"})

    def document(self):
        return DocumentImport.objects.create(kind="seating", title="Hall plan", author=self.owner)

    def file(self, revision):
        return Upload.objects.create(
            owner=self.owner, filename="a.pdf", size=1, scan="clean", revision=revision
        )

    def test_nobody_learns_from_the_log_who_took_part_in_a_poll(self):
        words = polls.clean("Food", ["Good", "Bad"], "anonymous")
        made = polls.create(self.owner, words, self.now + timedelta(days=2), ["college"], uuid.uuid4())
        post = self.publish("Vote", poll_id=made.pk, ack=False)
        voter, waiting = self.people["a1"], self.people["a2"]
        before = Audit.objects.count()
        polls.vote(voter, made, 0)
        self.assertEqual(Audit.objects.count(), before)
        reminder = Reminder.objects.create(revision=post, kind="due")
        message = Outbox.objects.create(
            recipient=Recipient.objects.get(revision=post, user=waiting),
            reason=f"reminder:{reminder.pk}",
            status="failed",
        )
        management_views.retry(self.owner, "Repaired", message)
        sender = self.staff("sender", ["audit.read", "notification.retry", "content.reports"])
        counted = self.staff("counted", ["audit.read", "notification.retry", "poll.participation"])
        # A reminder says that someone has not voted, so it follows the permission to see that.
        self.assertEqual(self.about(sender)["notification.retry"], "Vote")
        self.assertEqual(self.about(counted)["notification.retry"], "Syn A2 · Vote")
        self.assertEqual((self.about(sender)["poll.open"], self.about(counted)["poll.open"]), ("", "Food"))
        for reader in (self.owner, sender, counted):
            self.assertNotIn("Syn A1", str(self.log(reader)))

    def test_other_entries_say_what_they_were_about(self):
        member = self.staff("member", ["content.write"])
        version = FormVersion.objects.filter(published=True).select_related("form").first()
        subject = academic.create_subject(self.owner, {"name": "Optics", "code": "PH1"})
        area = version.form.area
        access.set_overwrite(
            self.owner,
            area,
            {"member_id": member.pk, "allows": [], "denies": ["content.write"], "reason": "Break"},
        )
        for action, target, details in (
            ("academic.batch.create", self.a.pk, {}),
            ("academic.batch.delete", 999999, {"batch": "Year 9 · Batch Z"}),
            ("academic.holiday.remove", 999999, {"name": "Snow day"}),
            ("accounts.staff.status", member.pk, {"active": False}),
            ("form.publish", version.pk, {}),
            ("notification.rule", area.category_id, {}),
            ("student.recovery.completed", "not a number", {}),
            ("upload.scan_result", "not a number", {}),
            ("something.unknown", "x", {}),
        ):
            access.audit(self.owner, action, target, "", details)
        access.audit(self.owner, "report.export", version.pk, "Form responses")
        found = self.about(self.owner)
        title = version.title or version.form.title
        self.assertEqual(
            {k: v for k, v in found.items() if v},
            {
                "academic.subject.create": f"{subject.code} · Optics",
                "academic.batch.create": f"Year 2 · Batch {self.a.name}",
                "academic.batch.delete": "Year 9 · Batch Z",
                "academic.holiday.remove": "Snow day",
                "accounts.staff.status": "member",
                "form.publish": title,
                "report.export": title,
                "notification.rule": area.category.name,
            },
        )
        saved = next(row for row in self.log(self.owner) if row["action"] == "overwrite.save")
        self.assertEqual(saved["details"]["applies_to"], "member")

    def test_a_full_page_needs_a_fixed_number_of_queries(self):
        post = self.publish()
        received = list(Recipient.objects.filter(revision=post))

        def queries(count):
            Audit.objects.all().delete()
            for n in range(count):
                access.audit(self.owner, "recipient.exempt", received[n % len(received)].pk, "Ill")
                access.audit(self.owner, "revision.publish", post.pk)
                access.audit(self.owner, "student.edit", received[n % len(received)].user.student.pk)
            with CaptureQueriesContext(connection) as found:
                self.log(self.owner)
            return len(found)

        self.assertEqual(queries(1), queries(60))

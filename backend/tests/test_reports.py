"""Reports: totals against lists, who may see whom, forms, polls and downloads."""

import csv
import io
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import academic, documents, polls, post_requests, publishing, reminders, reports
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Area,
    AnonymousAnswer,
    Assignment,
    Audit,
    Batch,
    ContentItem,
    Form,
    FormVersion,
    Membership,
    Outbox,
    Poll,
    Recipient,
    Revision,
    Role,
    Scope,
    Student,
    Submission,
    TimetableCoverage,
    Upload,
)


class ReportData:
    """Seeded college plus helpers to publish posts and add students and staff."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.publisher = User.objects.get(username="publisher")
        cls.a, cls.b = Batch.objects.filter(year__number=2).order_by("name")[:2]
        cls.first = Batch.objects.filter(year__number=1).order_by("name").first()
        cls.people = {}
        for name, batch in [
            ("a1", cls.a), ("a2", cls.a), ("a3", cls.a), ("a4", cls.a), ("a5", cls.a),
            ("b1", cls.b), ("b2", cls.b), ("y1", cls.first),
        ]:  # fmt: skip
            cls.people[name] = cls.add_student(name, batch)
        cls.now = timezone.now()

    @classmethod
    def add_student(cls, name, batch):
        user = User.objects.create_user(
            username=f"syn.{name}", first_name="Syn", last_name=name.upper(), email=f"{name}@example.invalid"
        )
        student = Student.objects.create(
            user=user, registration=f"ROLL-{name.upper()}", admission_cohort=AdmissionCohort.objects.first()
        )
        Membership.objects.create(student=student, batch=batch, starts=timezone.now() - timedelta(days=90))
        return user

    def staff(self, name, permissions, scope=None):
        user = User.objects.create_user(username=name)
        role = Role.objects.create(name=f"Role {name}", rank=1, capabilities=permissions)
        Assignment.objects.create(
            user=user,
            role=role,
            scope=scope or Scope.objects.get(pk=1),
            assigned_by=self.owner,
            reason="Test",
        )
        return user

    def publish(
        self, title="Notice", days=5, deadline=None, ack=True, kind="general", audience=None, **extra
    ):
        due = self.now + timedelta(days=deadline) if deadline is not None else None
        over = due is not None and due <= self.now
        revision = publishing.write_revision(
            self.publisher,
            {
                "audience": audience or ["college"],
                "kind": kind,
                "title": title,
                "body": "Synthetic body.",
                "summary": "Synthetic",
                "acknowledgement": ack,
                "effective_at": self.now - timedelta(days=days),
                "deadline": None if over else due,
                **extra,
            },
        )
        publishing.transition(self.publisher, revision, "publish")
        revision.refresh_from_db()
        revision.published_at = revision.effective_at
        if over:  # It was still to come when the post went out.
            revision.deadline = due
        revision.save(update_fields=["published_at", "deadline"])
        return revision

    def set(self, revision, name, **values):
        Recipient.objects.filter(revision=revision, user=self.people[name]).update(**values)

    def client_for(self, user=None):
        client = Client()
        if user:
            client.force_login(user)
        return client

    def read(self, user, route, status=200):
        response = self.client_for(user).get(f"/api/{route}")
        self.assertEqual(response.status_code, status, f"{route}: {response.content[:300]}")
        return response.json() if response["Content-Type"].startswith("application/json") else response

    def rows(self, user, route):
        response = self.client_for(user).get(f"/api/export/{route}")
        self.assertEqual(response.status_code, 200, response.content[:300])
        return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


@override_settings(DEBUG=True)
class PostReportTests(ReportData, TestCase):
    def mixed(self, **extra):
        """A post past its deadline with a recipient in every state."""
        post = self.publish(deadline=-1, **extra)
        ago = lambda hours: self.now - timedelta(hours=hours)  # noqa: E731
        self.set(post, "a1", opened_at=ago(90), acknowledged_at=ago(80))  # done in time
        self.set(post, "a2", opened_at=ago(90), acknowledged_at=ago(2))  # done late
        self.set(post, "a3", opened_at=ago(90))  # opened, not done
        self.set(post, "a4", exempt_reason="On leave")  # excused
        self.set(post, "b1", acknowledged_at=ago(70))  # confirmed without a recorded open
        self.set(post, "b2", opened_at=ago(1), acknowledged_at=ago(80), exempt_reason="Not needed")
        return post

    def test_totals_match_lists_downloads_and_queries_for_every_state(self):
        for ack in (True, False):
            with self.subTest(ack=ack):
                post = self.mixed(title=f"Mixed {ack}", ack=ack)
                report = self.read(self.owner, f"reports/posts/{post.item_id}")
                rows = report["recipients"]
                self.assertEqual(len(rows), 10)
                for name in reports.STATES:
                    listed = [r for r in rows if name in r["groups"]]
                    self.assertEqual(report["totals"][name], len(listed), name)
                    self.assertEqual(
                        len(self.rows(self.owner, f"content/{post.pk}?show={name}")), len(listed), name
                    )
                summary = next(
                    p for p in self.read(self.owner, "reports/posts") if p["revision_id"] == post.pk
                )
                self.assertEqual(summary["sent"], report["totals"]["sent"])
                self.assertEqual(summary["opened"], report["totals"]["opened"])
                self.assertEqual(summary["done"], report["totals"]["done"])
                self.assertEqual(summary["missing"], report["totals"]["missing"])
                late_and_missing = [r for r in rows if {"late", "missing"} <= set(r["groups"])]
                self.assertEqual(summary["overdue"], len(late_and_missing))
                # Everyone is in exactly one of done, missing and excused.
                for row in rows:
                    self.assertEqual(len({"done", "missing", "excused"} & set(row["groups"])), 1, row)
                for key in ("sent", "opened", "done", "missing"):
                    self.assertEqual(
                        sum(b[key] for b in report["batches"]), report["totals"].get(key, len(rows)), key
                    )

    def test_states_and_late_work(self):
        report = self.read(self.owner, f"reports/posts/{self.mixed().item_id}")
        found = {r["registration"]: r["groups"] for r in report["recipients"]}
        self.assertEqual(found["ROLL-A1"], ["done"])
        self.assertEqual(found["ROLL-A2"], ["done", "late"])
        self.assertEqual(found["ROLL-A3"], ["missing", "opened_not_done", "late", "todo_confirm"])
        self.assertEqual(found["ROLL-A4"], ["excused"])
        self.assertEqual(found["ROLL-A5"], ["missing", "not_opened", "late", "todo_confirm"])
        self.assertEqual(found["ROLL-B1"], ["done"])
        self.assertEqual(found["ROLL-B2"], ["done"])

    def test_a_deadline_alone_never_makes_an_unopened_post_overdue(self):
        post = self.publish(ack=False, deadline=-1)
        report = self.read(self.owner, f"reports/posts/{post.item_id}")
        self.assertEqual((report["totals"]["late"], report["totals"]["missing"]), (0, 10))

    def test_possible_reasons_come_from_recorded_facts(self):
        post = self.publish()
        before, after = self.now - timedelta(days=20), self.now - timedelta(days=1)
        for name, login in [("a2", before), ("a3", after), ("a4", after), ("a5", before), ("b1", after)]:
            User.objects.filter(pk=self.people[name].pk).update(last_login=login)
        Outbox.objects.filter(recipient__revision=post, recipient__user=self.people["a3"]).update(
            status="failed"
        )
        Outbox.objects.filter(recipient__revision=post, recipient__user=self.people["a4"]).delete()
        self.set(post, "b2", opened_at=after)
        # a5 signed in long ago but opened another post since, so they have been here.
        other = self.publish("Other", ack=False)
        self.set(other, "a5", opened_at=after)
        found = {
            r["registration"]: r["reason"]
            for r in self.read(self.owner, f"reports/posts/{post.item_id}")["recipients"]
        }
        self.assertEqual(found["ROLL-A1"], "Has never signed in")
        self.assertEqual(found["ROLL-A2"], "Has not signed in since it was posted")
        self.assertEqual(found["ROLL-A3"], "The email could not be delivered")
        self.assertEqual(found["ROLL-A4"], "Has turned off emails for these posts")
        self.assertEqual(found["ROLL-A5"], "Has used the portal since, without opening it")
        self.assertEqual(found["ROLL-B1"], "Has used the portal since, without opening it")
        self.assertEqual(found["ROLL-B2"], "Opened it, but has not done everything it asks")

    def test_only_the_current_version_counts_and_older_ones_stay_readable(self):
        old = self.publish("Versioned", days=9)
        self.set(old, "a1", opened_at=self.now, acknowledged_at=self.now)
        new = publishing.write_revision(
            self.publisher,
            {
                "title": "Versioned",
                "body": "New",
                "summary": "New",
                "acknowledgement": True,
                "effective_at": self.now - timedelta(days=1),
            },
            old.item,
        )
        publishing.transition(self.publisher, new, "publish")
        listed = [p for p in self.read(self.owner, "reports/posts") if p["id"] == old.item_id]
        self.assertEqual([(p["revision_id"], p["done"]) for p in listed], [(new.pk, 0)])
        report = self.read(self.owner, f"reports/posts/{old.item_id}")
        self.assertEqual([(v["revision_id"], v["state"]) for v in report["versions"]],
                         [(new.pk, "current"), (old.pk, "replaced")])  # fmt: skip
        earlier = self.read(self.owner, f"reports/posts/{old.item_id}?version={old.pk}")
        self.assertEqual((earlier["state"], earlier["totals"]["done"]), ("replaced", 1))
        self.assertFalse(earlier["can_remind"])
        self.assertFalse(any(r["can_remind"] for r in earlier["recipients"]))
        other = self.publish("Another")
        self.read(self.owner, f"reports/posts/{old.item_id}?version={other.pk}", 404)
        ContentItem.objects.filter(pk=old.item_id).update(withdrawn=True)
        self.assertNotIn(old.item_id, [p["id"] for p in self.read(self.owner, "reports/posts")])
        self.assertEqual(self.read(self.owner, f"reports/posts/{old.item_id}")["state"], "withdrawn")

    def test_filters_and_overview_order(self):
        overdue = self.publish("Overdue", deadline=-1)
        soon = self.publish("Soon", deadline=2)
        self.publish("Plain", ack=False)
        exam = self.publish("Exam", kind="exam", ack=False, days=40)
        overview = self.read(self.owner, "reports/overview?kind=general")
        self.assertEqual([p["title"] for p in overview["attention"]], ["Overdue", "Soon"])
        self.assertEqual(overview["attention"][0]["overdue"], 10)
        self.assertEqual(overview["students"][0]["overdue"], 1)
        batch = self.read(self.owner, f"reports/overview?batch={self.b.pk}")
        self.assertEqual([b["id"] for b in batch["batches"]], [self.b.pk])
        self.assertEqual(batch["attention"][0]["sent"], 3)
        month = {p["id"] for p in self.read(self.owner, "reports/posts?since=30")}
        self.assertNotIn(exam.item_id, month)
        self.assertLessEqual({overdue.item_id, soon.item_id}, month)
        self.assertIn(exam.item_id, {p["id"] for p in self.read(self.owner, "reports/posts?since=all")})
        for bad in ("since=5", "kind=memo", "batch=x"):
            self.read(self.owner, f"reports/posts?{bad}", 400)

    def test_timeline_counts_every_open_once(self):
        post = self.publish(days=6)
        for name, days in [("a1", 6), ("a2", 5), ("a3", 5), ("b1", 0)]:
            self.set(post, name, opened_at=self.now - timedelta(days=days))
        for days in (6, 1):
            post.effective_at = post.published_at = self.now - timedelta(days=days)
            post.save(update_fields=["effective_at", "published_at"])
            line = self.read(self.owner, f"reports/posts/{post.item_id}")["timeline"]
            self.assertEqual(line["unit"], "day" if days == 6 else "hour")
            self.assertEqual(sum(p["opened"] for p in line["points"]) + line["later"], 4)
            self.assertEqual(line["points"][-1]["total"] + line["later"], 4)

    def test_this_year_after_its_last_day_is_still_the_year_that_ended(self):
        recent, old = self.publish("Recent", days=5, deadline=-1), self.publish("Old", days=5, deadline=-1)
        AcademicPeriod.objects.filter(pk=self.a.period_id).update(ends=academic.today() - timedelta(days=2))
        long_ago = self.now - timedelta(days=900)
        Revision.objects.filter(pk=old.pk).update(effective_at=long_ago, published_at=long_ago)
        for found in (
            self.read(self.owner, "reports/overview")["attention"],
            self.read(self.owner, "overview")["staff"]["missing"],
        ):
            titles = [p["title"] for p in found]
            self.assertIn(recent.title, titles)
            self.assertNotIn(old.title, titles)

    def test_batches_of_another_year_say_which_year(self):
        now, post = self.a.period, self.publish()
        before = AcademicPeriod.objects.create(
            name="Year before", starts=now.starts - timedelta(days=365), ends=now.starts - timedelta(days=1)
        )
        twin = Batch.objects.create(name=self.a.name, year=self.a.year, period=before)
        self.set(post, "a1", batch=twin)
        label = f"Year 2 · {self.a.name}"
        wanted = {self.a.pk: label, twin.pk: f"{label} · Year before"}
        for found in (
            self.read(self.owner, "reports/overview")["batches"],
            self.read(self.owner, "reports/choices")["batches"],
            self.read(self.owner, f"reports/posts/{post.item_id}")["batches"],
        ):
            self.assertEqual({b["id"]: b["label"] for b in found if b["id"] in wanted}, wanted)
        rows = self.rows(self.owner, f"content/{post.pk}")
        self.assertEqual({r["Batch"] for r in rows if r["Username"] == "syn.a1"}, {wanted[twin.pk]})


@override_settings(DEBUG=True)
class RetryTests(ReportData, TestCase):
    def setUp(self):
        Outbox.objects.all().delete()

    def failed(self, revision, *names, **extra):
        return [
            Outbox.objects.create(
                recipient=Recipient.objects.get(revision=revision, user=self.people[name]),
                channel=extra.get("channel", "email"),
                reason=extra.get("reason", "reminder:1"),
                status="failed",
                attempts=5,
            )
            for name in names
        ]

    def retry(self, user, status=200, **data):
        response = self.client_for(user).post(
            "/api/notification-retry", {"reason": "Repaired", **data}, content_type="application/json"
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def counts(self, user):
        """What the start page and the list of deliveries ask this person to send again."""
        waiting = self.read(user, "overview")["staff"]["waiting"]
        emails = sum(row["count"] for row in waiting if row["type"] == "email")
        return emails, self.read(user, "management/deliveries?status=failed")["failed"]

    def test_messages_that_could_not_go_out_are_not_offered_and_say_why(self):
        gone, old, plain = self.publish("Gone"), self.publish("Old"), self.publish("Plain")
        newer = publishing.write_revision(
            self.publisher, {"title": "Newer", "body": "Text", "summary": "Changed"}, old.item
        )
        publishing.transition(self.publisher, newer, "publish")
        publishing.take_down(self.publisher, gone.item, "Wrong date")
        Outbox.objects.all().delete()
        User.objects.filter(pk=self.people["b1"].pk).update(is_active=False)
        rows = {
            "taken down": self.failed(gone, "a1")[0],
            "newer version": self.failed(old, "a1")[0],
            "turned off": self.failed(plain, "b1")[0],
        }
        # Someone the newer version did not go to still gets the first message, but no reminder of it.
        Recipient.objects.filter(revision=newer, user=self.people["a2"]).delete()
        first = self.failed(old, "a2", reason="publication")[0]
        rows["newer version "] = self.failed(old, "a2")[0]
        self.assertEqual(self.counts(self.owner), (1, 1))
        listed = {r["id"]: r["blocked"] for r in self.read(self.owner, "management/deliveries")["rows"]}
        self.assertEqual(listed[first.pk], "")
        for why, row in rows.items():
            self.assertIn(why.strip(), listed[row.pk])
            self.assertIn(why.strip(), str(self.retry(self.owner, 400, outbox_id=row.pk)))
        self.assertEqual(self.retry(self.owner, all=True), {"count": 1})
        self.assertEqual(list(Outbox.objects.filter(status="retry")), [first])
        self.assertEqual(self.counts(self.owner), (0, 0))
        self.retry(self.owner, 400, all=True)
        publishing.put_back(self.publisher, gone.item)
        self.assertEqual(self.counts(self.owner), (1, 1))

    def test_one_reason_sends_everything_a_person_may_send_again(self):
        exam = self.publish(kind="exam", audience=[f"batch:{self.a.pk}"])
        notice = self.publish(audience=[f"batch:{self.b.pk}"])
        Outbox.objects.all().delete()
        mine = self.failed(exam, "a1", "a2", "a3") + self.failed(exam, "a1", channel="phone")
        other = self.failed(notice, "b1")[0]
        mentor = self.staff("mentor", ["notification.retry"], academic.batch_areas(self.a))
        self.assertEqual(self.counts(mentor), (3, 4))
        self.retry(mentor, 403, outbox_id=other.pk)
        self.retry(mentor, 400, all="yes")
        self.assertEqual(self.retry(mentor, all=True), {"count": 4})
        self.assertEqual(set(Outbox.objects.filter(status="retry")), set(mine))
        entry = Audit.objects.filter(action="notification.retry").get()
        self.assertEqual((entry.target, entry.reason, entry.details), ("all", "Repaired", {"count": 4}))
        self.retry(self.staff("plain", ["content.reports"]), 403, all=True)


@override_settings(DEBUG=True)
class ReportAccessTests(ReportData, TestCase):
    def setUp(self):
        self.post_all = self.publish("College")
        self.set(self.post_all, "a1", opened_at=self.now, acknowledged_at=self.now)
        scope = academic.batch_areas(self.a)
        self.mentor = self.staff("mentor", ["content.reports", "content.export"], scope)

    def names(self, value):
        """Every synthetic roll number that appears anywhere in a response."""
        text = value.content.decode() if hasattr(value, "content") else str(value)
        return {name for name in self.people if f"ROLL-{name.upper()}" in text}

    def test_guests_students_and_staff_without_the_permission_get_nothing(self):
        plain = self.staff("plain", ["content.write", "content.publish"])
        item, revision = self.post_all.item_id, self.post_all.pk
        for user in (None, self.people["a1"], plain):
            for route in (
                "reports/overview", "reports/posts", "reports/students", f"reports/posts/{item}",
                f"reports/students/{self.people['a1'].pk}", f"export/content/{revision}", "export/students",
                f"export/views/{revision}",
            ):  # fmt: skip
                with self.subTest(user=str(user), route=route):
                    self.read(user, route, 403)
            if user:
                self.assertEqual(self.read(user, "reports/forms"), {"forms": [], "polls": []})

    def test_batch_staff_see_only_their_own_students_everywhere(self):
        own = {"a1", "a2", "a3", "a4", "a5"}
        report = self.read(self.mentor, f"reports/posts/{self.post_all.item_id}")
        self.assertTrue(report["own_batches_only"])
        self.assertIsNone(report["guest_views"])
        self.assertEqual((self.names(report), report["totals"]["sent"]), (own, 6))
        self.assertEqual([b["id"] for b in report["batches"]], [self.a.pk])
        self.assertEqual(self.names(self.read(self.mentor, "reports/students")), own)
        overview = self.read(self.mentor, "reports/overview")
        self.assertEqual([b["id"] for b in overview["batches"]], [self.a.pk])
        self.assertEqual([b["id"] for b in self.read(self.mentor, "reports/choices")["batches"]], [self.a.pk])
        self.assertLessEqual(self.names(overview), own)
        self.assertTrue(all(p["sent"] <= 6 for p in self.read(self.mentor, "reports/posts")))
        self.assertEqual(self.names(self.read(self.mentor, f"export/content/{self.post_all.pk}")), own)
        self.assertEqual(self.names(self.read(self.mentor, "export/students")), own)
        # Asking for another batch, student or post by address reveals nothing.
        self.assertEqual(self.read(self.mentor, f"reports/posts?batch={self.b.pk}"), [])
        self.assertEqual(self.read(self.mentor, f"reports/students?batch={self.b.pk}"), [])
        self.assertEqual(self.read(self.mentor, f"reports/overview?batch={self.b.pk}")["attention"], [])
        self.assertEqual(self.rows(self.mentor, f"content/{self.post_all.pk}?batch={self.b.pk}"), [])
        self.read(self.mentor, f"reports/students/{self.people['b1'].pk}", 403)
        self.read(self.mentor, f"reports/students/{self.people['a1'].pk}")
        elsewhere = self.publish("Only B", audience=[f"batch:{self.b.pk}"])
        self.read(self.mentor, f"reports/posts/{elsewhere.item_id}", 403)
        self.assertNotIn(elsewhere.item_id, [p["id"] for p in self.read(self.mentor, "reports/posts")])
        self.read(self.mentor, f"export/views/{self.post_all.pk}", 403)
        # Who reads every report but downloads those of one batch is not offered the views of the post.
        reader = self.staff("reader", ["content.reports"])
        role = Role.objects.create(name="Batch downloads", rank=1, capabilities=["content.export"])
        scope = academic.batch_areas(self.a)
        Assignment.objects.create(user=reader, role=role, scope=scope, assigned_by=self.owner, reason="Test")
        for user, may in ((reader, False), (self.owner, True)):
            report = self.read(user, f"reports/posts/{self.post_all.item_id}")
            self.assertEqual((report["can_export"], report["guest_views"]["can_export"]), (True, may))
            self.read(user, f"export/views/{self.post_all.pk}", 200 if may else 403)

    def test_year_staff_and_single_type_permissions(self):
        year = Scope.objects.get(year=self.a.year, period=None, batch=None, offering=None)
        head = self.staff("head", ["content.general.reports"], year)
        report = self.read(head, f"reports/posts/{self.post_all.item_id}")
        self.assertEqual(self.names(report), set(self.people) - {"y1"})
        exam = self.publish("Exam", kind="exam")
        self.read(head, f"reports/posts/{exam.item_id}", 403)
        self.assertEqual({p["kind"] for p in self.read(head, "reports/posts")}, {"general"})
        self.read(head, "export/students", 403)
        self.read(head, f"export/content/{self.post_all.pk}", 403)
        self.assertFalse(report["can_export"] or report["can_remind"])

    def test_an_empty_student_list_is_an_empty_file_for_those_who_may_download(self):
        exams = self.staff("exams", ["content.reports", "content.general.export"])
        self.publish(kind="exam")
        self.assertTrue(self.read(exams, "reports/students?kind=exam"))
        self.assertEqual(self.rows(exams, "students?kind=exam"), [])
        self.assertEqual(self.rows(self.owner, "students?batch=99999"), [])
        self.assertTrue(self.rows(exams, "students?kind=general"))

    def test_excel_keeps_every_digit_of_a_number_written_as_text(self):
        response = reports.safe_csv([["0012", "123456789012", "2024001", "0", "00a", 12, "=1"]])
        row = next(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(row, ['="0012"', '="123456789012"', "2024001", "0", "00a", "12", "'=1"])
        changed = ["22E0145", "1e5", "2.5E+3", "22-05", "3/4", "22-05-013", "1.10"]
        kept = ["2026-12-31", "2026-12-31 10:00", "22CS0145", "1.5", "E12", "22-CS-05", "Year 2 · A"]
        response = reports.safe_csv([changed, [*kept, 1.10, 1e20]])
        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(rows, [[f'="{text}"' for text in changed], [*kept, "1.1", "1e+20"]])

    def test_form_staff_see_the_batch_of_a_student_without_posts_they_may_see(self):
        version = FormVersion.objects.filter(published=True).first()
        version.audience.add(self.people["a1"])
        reader = self.staff("reader", ["form.responses"])
        found = self.read(reader, f"reports/students/{self.people['a1'].pk}")
        self.assertEqual((found["posts"], found["batch"]), ([], f"Year 2 · {self.a.name}"))

    def test_reports_follow_the_batch_at_publication(self):
        placed = Membership.objects.get(student__user=self.people["a2"])
        placed.ends = self.now - timedelta(minutes=1)
        placed.save()
        Membership.objects.create(student=placed.student, batch=self.b, starts=self.now)
        later = self.publish("After the move", days=0)
        self.assertIn("a2", self.names(self.read(self.mentor, f"reports/posts/{self.post_all.item_id}")))
        self.assertNotIn("a2", self.names(self.read(self.mentor, f"reports/posts/{later.item_id}")))

    def test_excusing_follows_the_same_batches(self):
        def excuse(name):
            recipient = Recipient.objects.get(revision=self.post_all, user=self.people[name])
            return (
                self.client_for(self.mentor)
                .post(
                    "/api/recipient-exemption",
                    {"recipient_id": recipient.pk, "exempt": True, "reason": "On leave"},
                    content_type="application/json",
                )
                .status_code
            )

        self.assertEqual((excuse("a2"), excuse("b1")), (200, 403))

    def test_downloads_are_recorded(self):
        self.rows(self.owner, f"content/{self.post_all.pk}?show=missing")
        entry = Audit.objects.filter(action="report.export").latest("pk")
        self.assertEqual((entry.actor, entry.details), (self.owner, {"show": "missing", "students": 9}))
        rows = self.rows(self.owner, f"content/{self.post_all.pk}?q=roll-b")
        self.assertEqual({r["Roll number"] for r in rows}, {"ROLL-B1", "ROLL-B2"})
        self.read(self.owner, f"export/content/{self.post_all.pk}?show=everyone", 400)


@override_settings(DEBUG=True)
class StudentReportTests(ReportData, TestCase):
    def test_missing_things_come_first_and_forms_need_their_own_permission(self):
        self.publish("Opened later", ack=False, days=1)
        overdue = self.publish("Overdue", deadline=-1)
        due = self.publish("Due", deadline=3, days=2)
        done = self.publish("Done", days=1)
        self.set(done, "a1", opened_at=self.now, acknowledged_at=self.now)
        report = self.read(self.owner, f"reports/students/{self.people['a1'].pk}")
        self.assertEqual([p["item_id"] for p in report["posts"][:2]], [overdue.item_id, due.item_id])
        self.assertEqual(report["posts"][-1]["item_id"], done.item_id)
        self.assertEqual((report["registration"], report["batch"]), ("ROLL-A1", reports.batch_label(self.a)))
        viewer = self.staff("viewer", ["content.reports"])
        self.assertEqual(self.read(viewer, f"reports/students/{self.people['a1'].pk}")["forms"], [])
        self.read(self.owner, "reports/students/abc", 400)
        self.read(self.owner, f"reports/students/{self.publisher.pk}", 403)

    def test_students_are_ordered_by_what_they_owe(self):
        post = self.publish("Overdue", deadline=-1)
        for name in self.people:
            if name != "a3":
                self.set(post, name, opened_at=self.now, acknowledged_at=self.now - timedelta(days=2))
        rows = self.read(self.owner, "reports/students")
        self.assertEqual({r["overdue"] for r in rows[:3]}, {1})
        self.assertIn("ROLL-A3", {r["registration"] for r in rows[:3]})


@override_settings(DEBUG=True)
class FormAndPollReportTests(ReportData, TestCase):
    FIELDS = [
        ("text", "text", {}), ("long", "textarea", {}), ("number", "number", {}), ("day", "date", {}),
        ("pick", "select", {"options": ["X", "Y"]}), ("one", "radio", {"options": ["X", "Y"]}),
        ("many", "multi", {"options": ["X", "Y"]}), ("tick", "checkbox", {}), ("file", "upload", {}),
    ]  # fmt: skip

    def form(self, deadline=5):
        area = Area.objects.get(name="General", scope_id=1)
        form = Form.objects.create(title="Synthetic form", area=area, author=self.publisher)
        version = FormVersion.objects.create(
            form=form,
            number=1,
            published=True,
            deadline=self.now + timedelta(days=deadline),
            schema={
                "fields": [
                    {"id": key, "type": kind, "label": key, "required": False, **more}
                    for key, kind, more in self.FIELDS
                ]
            },
        )
        version.audience.set([self.people[n] for n in ("a1", "a2", "b1", "b2")])
        return version

    def answer(self, version, name, data):
        submission = Submission.objects.create(version=version, user=self.people[name])
        submission.revisions.create(data=data, at=self.now - timedelta(hours=2))
        return submission

    def test_the_download_has_a_column_for_each_question_that_excel_can_read(self):
        version = self.form()
        labels = {
            "text": "Which hostel?",
            "number": "Change",
            "many": "Days",
            "tick": "Agreed",
            "file": "Proof",
        }
        for field in version.schema["fields"]:
            field["label"] = labels.get(field["id"], field["label"])
        version.save()
        User.objects.filter(pk=self.people["a1"].pk).update(first_name="नमिता")
        sent = self.answer(
            version,
            "a1",
            {"text": "=1+1", "long": "घर", "number": -4, "many": ["X", "Y"], "tick": True, "file": "abc"},
        )
        self.answer(version, "a2", {"text": "  "})
        response = self.client_for(self.owner).get(f"/api/export/form/{version.pk}")
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        self.assertIn("utf-8", response["Content-Type"])
        rows = {r["Username"]: r for r in self.rows(self.owner, f"form/{version.pk}")}
        row = rows["syn.a1"]
        self.assertEqual((row["Name"], row["Roll number"]), ("नमिता A1", "ROLL-A1"))
        self.assertEqual(row["Batch"], reports.batch_label(self.a))
        self.assertEqual(row["Receipt"], str(sent.pk))
        self.assertEqual(row["Sent"], reports._when(self.now - timedelta(hours=2)))
        self.assertEqual(row["Last changed"], "")
        self.assertEqual(row["Which hostel?"], "'=1+1")
        self.assertEqual((row["long"], row["Change"], row["Days"]), ("घर", "-4", "X, Y"))
        self.assertEqual(row["Agreed"], "Yes")
        self.assertTrue(row["Proof"].endswith("/api/files/abc"))
        self.assertEqual(rows["syn.a2"]["Which hostel?"], "")

    def test_every_question_counts_blanks_and_uses_the_latest_answers(self):
        version = self.form()
        upload = Upload.objects.create(
            owner=self.people["a1"], filename="work.pdf", mime="application/pdf", size=1, digest="0", scan="clean",
            form_version=version,
        )  # fmt: skip
        full = {
            "text": "Hello", "long": "Long", "number": 4, "day": "2026-12-01", "pick": "X", "one": "Y",
            "many": ["X", "Y"], "tick": True, "file": str(upload.pk),
        }  # fmt: skip
        first = self.answer(version, "a1", {"text": "Old answer"})
        first.revisions.create(data=full, at=self.now)
        Upload.objects.filter(pk=upload.pk).update(submission=first)
        self.answer(version, "a2", {"text": "", "number": 0, "many": [], "tick": False})
        report = self.read(self.owner, f"reports/forms/{version.pk}")
        questions = {q["id"]: q for q in report["questions"]}
        self.assertEqual({k: q["blank"] for k, q in questions.items()}, {
            "text": 1, "long": 1, "number": 0, "day": 1, "pick": 1, "one": 1, "many": 1, "tick": 1, "file": 1,
        })  # fmt: skip
        self.assertEqual(
            questions["many"]["options"], [{"label": "X", "count": 1}, {"label": "Y", "count": 1}]
        )
        self.assertEqual(questions["number"]["range"], {"lowest": "0", "highest": "4", "average": "2.0"})
        people = {p["registration"]: p for p in report["people"]}
        self.assertEqual({k for k, p in people.items() if p["finished"]}, {"ROLL-A1", "ROLL-A2"})
        self.assertEqual(people["ROLL-A1"]["answers"][0], "Hello")
        self.assertEqual(people["ROLL-A1"]["answers"][-1]["filename"], "work.pdf")
        self.assertIsNotNone(people["ROLL-A1"]["edited_at"])
        self.assertEqual(people["ROLL-A2"]["answers"][2], 0)
        self.assertIsNone(people["ROLL-B1"]["answers"])
        listed = next(f for f in self.read(self.owner, "reports/forms")["forms"] if f["id"] == version.pk)
        self.assertEqual((listed["asked"], listed["finished"]), (4, 2))

    def test_closed_forms_keep_the_batch_at_the_deadline(self):
        version = self.form(deadline=-10)
        placed = Membership.objects.get(student__user=self.people["a1"])
        placed.ends = self.now - timedelta(days=2)
        placed.save()
        Membership.objects.create(student=placed.student, batch=self.b, starts=self.now - timedelta(days=2))
        people = self.read(self.owner, f"reports/forms/{version.pk}")["people"]
        self.assertEqual(next(p for p in people if p["registration"] == "ROLL-A1")["batch_id"], self.a.pk)
        FormVersion.objects.filter(pk=version.pk).update(deadline=self.now + timedelta(days=1))
        people = self.read(self.owner, f"reports/forms/{version.pk}")["people"]
        self.assertEqual(next(p for p in people if p["registration"] == "ROLL-A1")["batch_id"], self.b.pk)

    def test_forms_and_polls_keep_their_own_permissions(self):
        version, poll = self.form(), Poll.objects.get(mode="identified")
        content = self.staff("content", ["content.reports"])
        batch = self.staff(
            "batch", ["form.responses", "poll.participation", "poll.answers"], academic.batch_areas(self.a)
        )
        for user in (content, batch, self.people["a1"]):
            self.read(user, f"reports/forms/{version.pk}", 403)
            self.read(user, f"reports/polls/{poll.pk}", 403)
            self.assertEqual(self.read(user, "reports/forms"), {"forms": [], "polls": []})
        counter = self.staff("counter", ["poll.participation"])
        polls.vote(User.objects.get(username="student"), poll, 1)
        seen = self.read(counter, f"reports/polls/{poll.pk}")
        self.assertIsNone(seen["results"])
        self.assertTrue(all(p["choice"] is None for p in seen["people"]))
        self.assertEqual(sum(p["finished"] for p in seen["people"]), 1)
        self.assertIn(1, [p["choice"] for p in self.read(self.owner, f"reports/polls/{poll.pk}")["people"]])

    def test_anonymous_polls_never_reveal_a_choice_or_a_time(self):
        poll = Poll.objects.get(mode="anonymous")
        poll.audience.set([*self.people.values(), User.objects.get(username="student")])
        voters = list(self.people.values())
        for index, user in enumerate(voters[: poll.threshold - 1]):
            polls.vote(user, poll, index % 2)
        report = self.read(self.owner, f"reports/polls/{poll.pk}")
        self.assertEqual((report["results"]["suppressed"], report["results"]["counts"]), (True, []))
        polls.vote(voters[-1], poll, 2)
        # Reading before and after one vote must not tell what that person chose.
        report = self.read(self.owner, f"reports/polls/{poll.pk}")
        self.assertEqual((report["results"]["suppressed"], report["results"]["counts"]), (True, []))
        poll.deadline = timezone.now()
        poll.save()
        report = self.read(self.owner, f"reports/polls/{poll.pk}")
        self.assertEqual(sum(report["results"]["counts"]), poll.threshold)
        allowed = {"user_id", "name", "username", "registration", "batch_id", "batch", "finished", "choice"}
        self.assertTrue(all(set(p) == allowed and p["choice"] is None for p in report["people"]))
        answers = {str(pk) for pk in AnonymousAnswer.objects.filter(poll=poll).values_list("pk", flat=True)}
        self.assertFalse(any(pk in str(report) for pk in answers))
        for row in self.read(self.owner, f"reports/students/{voters[0].pk}")["forms"]:
            self.assertEqual(set(row), {"type", "id", "title", "deadline", "closed", "finished"})
        self.assertEqual(
            set(self.rows(self.owner, f"poll/{poll.pk}")[0]),
            {"Name", "Username", "Roll number", "Batch", "Participated"},
        )


@override_settings(DEBUG=True)
class ClassCardOpenTests(ReportData, TestCase):
    def test_seeing_the_class_card_opens_that_weeks_timetable_post_only(self):
        coverage = (
            TimetableCoverage.objects.filter(
                document__status="published", document__revisions__recipients__isnull=False
            )
            .order_by("-document__published_at", "-pk")
            .first()
        )
        notice = Recipient.objects.filter(revision__documents=coverage.document, batch=coverage.batch).first()
        Recipient.objects.update(opened_at=None)
        monday = documents.monday(max(coverage.starts, documents.today()))
        client = self.client_for(notice.user)

        def open_week(week):
            return client.post(
                "/api/my-schedule/open", {"week": week}, content_type="application/json"
            ).status_code

        self.assertEqual(open_week("2020-01-06"), 200)
        self.assertFalse(Recipient.objects.filter(opened_at__isnull=False).exists())
        self.assertEqual(open_week(monday.isoformat()), 200)
        opened = Recipient.objects.filter(opened_at__isnull=False)
        self.assertEqual([r.pk for r in opened], [notice.pk])
        first = opened.get().opened_at
        open_week(monday.isoformat())
        self.assertEqual(opened.get().opened_at, first)
        self.assertEqual(open_week("soon"), 400)
        staff = self.client_for(self.owner)
        week = {"week": monday.isoformat()}
        self.assertEqual(
            staff.post("/api/my-schedule/open", week, content_type="application/json").status_code, 200
        )
        self.assertEqual(self.client_for().post("/api/my-schedule/open", week).status_code, 403)


@override_settings(DEBUG=True)
class MovedStudentTests(ReportData, TestCase):
    def setUp(self):
        super().setUp()
        self.notice = (
            Revision.objects.filter(item__kind="timetable", state="published", recipients__isnull=False)
            .order_by("-published_at", "-pk")
            .first()
        )
        self.reader = self.notice.recipients.filter(batch=self.notice.item.area.scope.batch).first()
        self.notice.recipients.update(opened_at=None)
        batch = self.notice.item.area.scope.batch
        self.other = Batch.objects.filter(period=batch.period).exclude(pk=batch.pk).first()

    def move(self):
        Membership.objects.filter(student__user=self.reader.user_id, ends=None).update(batch=self.other)

    def row(self):
        rows = self.read(self.owner, f"reports/posts/{self.notice.item_id}")["recipients"]
        return next(r for r in rows if r["id"] == self.reader.pk)

    def test_nobody_is_reminded_of_the_timetable_of_a_batch_they_left(self):
        waiting = reminders.waiting(
            self.notice, timezone.now(), post_requests.Asks([self.notice], timezone.now())
        )
        self.assertIn(self.reader, waiting.all())
        self.move()
        self.assertNotIn(self.reader, waiting.all())
        self.assertEqual(self.row()["blocked"], "Is no longer in this batch")

    def test_a_student_is_named_by_the_batch_they_are_in(self):
        self.move()
        student = self.reader.user_id
        found = self.read(self.owner, "reports/students")
        self.assertEqual(next(r for r in found if r["user_id"] == student)["batch_id"], self.other.pk)
        self.assertEqual(
            self.read(self.owner, f"reports/students/{student}")["batch"], reports.batch_label(self.other)
        )


@override_settings(DEBUG=True)
class ReportQueryTests(ReportData, TestCase):
    def test_the_database_does_not_compile_queries_first(self):
        """Compiling made each report take 4 seconds instead of 0.06 on the small demo server."""
        with connection.cursor() as cursor:
            cursor.execute("SHOW jit")
            self.assertEqual(cursor.fetchone()[0], "off")

    def test_query_counts_do_not_grow_with_posts_or_students(self):
        mentor = self.staff("mentor", ["content.reports"], academic.batch_areas(self.a))
        post = self.publish("First")
        self.set(post, "a1", opened_at=self.now)
        version = FormVersion.objects.first()
        poll = Poll.objects.first()
        routes = [
            (user, route)
            for user in (self.owner, mentor)
            for route in (
                "reports/overview", "reports/posts", "reports/students", f"reports/posts/{post.item_id}",
                f"reports/students/{self.people['a1'].pk}",
            )
        ] + [(self.owner, f"reports/forms/{version.pk}"), (self.owner, f"reports/polls/{poll.pk}"), (self.owner, "reports/forms")]  # fmt: skip

        def measure():
            found = []
            for user, route in routes:
                client = self.client_for(user)
                with CaptureQueriesContext(connection) as queries:
                    self.assertEqual(client.get(f"/api/{route}").status_code, 200, route)
                found.append(len(queries))
            return found

        before = measure()
        extra = [self.add_student(f"x{i}", self.a if i % 2 else self.b) for i in range(8)]
        for user in extra:
            Recipient.objects.create(revision=post, user=user, batch=self.a)
        version.audience.add(*extra)
        poll.audience.add(*extra)
        for index in range(5):
            self.publish(f"More {index}", kind=["general", "exam"][index % 2], deadline=index - 2)
        self.assertEqual(dict(zip(map(str, routes), measure())), dict(zip(map(str, routes), before)))

"""The overview: what each person has to do, what happens today, and what they must not see."""

import datetime
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import documents, overview, publishing
from portal.models import (
    AcademicPeriod,
    Area,
    ClassSession,
    DocumentImport,
    FormVersion,
    Meeting,
    Membership,
    Outbox,
    Participation,
    Recipient,
    Scope,
    Seat,
    Upload,
)

from test_post_requests import RequestData

# A Monday far from the seeded dates, in the college's time.
MONDAY = datetime.date(2027, 2, 1)


def at(day, clock):
    return documents.at(day, clock)


class OverviewData(RequestData):
    def student(self, name="a1"):
        return self.read(self.people[name], "overview")["student"]

    def titles(self, name="a1"):
        return [t["title"] for t in self.student(name)["tasks"]]

    def for_staff(self, user):
        return self.read(user, "overview")["staff"]

    def waiting(self, user):
        return [(w["type"], w["title"], w["step"]) for w in self.for_staff(user)["waiting"] or []]

    def one_batch(self, name, permissions, batch=None):
        return self.staff(name, permissions, Scope.objects.get(batch=batch or self.a, offering=None))

    def timetable(self, batch, first=MONDAY, days=28, published=None):
        document = DocumentImport.objects.create(
            kind="timetable",
            title="Synthetic week",
            author=self.owner,
            status="published",
            published_at=published or timezone.now() + timedelta(days=1),
        )
        document.coverages.create(batch=batch, starts=first, ends=first + timedelta(days=days - 1))
        return document

    def add_class(self, document, batch, subject, day, start, end):
        session = ClassSession.objects.create(
            document=document,
            key=f"k{ClassSession.objects.count()}",
            starts=at(day, start),
            ends=at(day, end),
            subject_label=subject,
            kind="Lecture",
            rooms=["A1"],
        )
        session.batches.add(batch)
        return session

    def meeting(self, title="Mentoring", starts=None, people=()):
        meeting = Meeting.objects.create(
            title=title,
            area=Area.objects.get(category__name="General", scope=Scope.objects.get(pk=1)),
            organizer=self.owner,
            starts=starts or timezone.now(),
            audience_snapshotted=True,
        )
        meeting.audience.set(people)
        return meeting


@override_settings(DEBUG=True)
class StudentOverviewTests(OverviewData, TestCase):
    def test_what_is_overdue_leads_and_every_kind_is_listed(self):
        self.publish(title="Late", deadline=-1)
        self.publish(title="Someday")
        self.publish(title="Nothing asked", ack=False)
        self.publish(title="Next week", deadline=7)
        self.make_form("Bus form", days=2)
        self.make_poll(days=4)
        found = self.student("a1")
        seeded = {t["title"] for t in found["tasks"]} - {
            "Late", "Someday", "Next week", "Bus form", "Workload",
        }  # fmt: skip
        self.assertEqual(seeded, set())
        self.assertEqual(
            [(t["type"], t["title"], t["left"]) for t in found["tasks"]],
            [
                ("post", "Late", ["confirm"]),
                ("form", "Bus form", ["form"]),
                ("poll", "Workload", ["poll"]),
                ("post", "Next week", ["confirm"]),
                ("post", "Someday", ["confirm"]),
            ],
        )
        self.assertEqual(
            [t["icon"] for t in found["tasks"]],
            ["announcement", "form", "form", "announcement", "announcement"],
        )

    def test_each_day_shows_the_batch_the_student_is_in_on_that_day(self):
        today = documents.today()
        first = documents.monday(today) + timedelta(days=7)
        for batch, name in ((self.a, "OLD"), (self.b, "NEW")):
            timetable = self.timetable(batch, first, 14)
            for day in (0, 4):
                self.add_class(
                    timetable, batch, f"{name}{day}", first + timedelta(days=day), "09:00", "10:00"
                )
        user, moves = self.people["a1"], at(first + timedelta(days=2), "00:00")
        placed = Membership.objects.get(student__user=user, ends=None, cancelled_at=None)
        Membership.objects.filter(pk=placed.pk).update(ends=moves)
        Membership.objects.create(student=placed.student, batch=self.b, starts=moves)

        def subjects(week):
            return [s["subject"] for s in documents.my_sessions(user, week)["sessions"]]

        self.assertEqual(subjects(first), ["OLD0", "NEW4"])
        self.assertEqual(self.classes_at(first, "08:00")["sessions"][0]["subject"], "OLD0")
        # Before the move nothing else changes, and after it only the new batch counts.
        Membership.objects.filter(pk=placed.pk).update(ends=at(first, "00:00"))
        Membership.objects.filter(student=placed.student, batch=self.b).update(starts=at(first, "00:00"))
        self.assertEqual(subjects(first), ["NEW0", "NEW4"])

    def test_a_place_in_a_year_that_is_over_is_no_place_once_a_new_year_runs(self):
        self.assertTrue(self.student()["classes"]["placed"])
        today = documents.today()
        old = self.a.period
        AcademicPeriod.objects.filter(pk=old.pk).update(ends=today - timedelta(days=1))
        # Nobody has a new batch while the next year is not there, so the old one still counts.
        AcademicPeriod.objects.exclude(pk=old.pk).filter(starts__lte=today, ends__gte=today).delete()
        self.assertTrue(self.student()["classes"]["placed"])
        AcademicPeriod.objects.create(name="Next", starts=today, ends=today + timedelta(days=300))
        self.assertFalse(self.student()["classes"]["placed"])

    def test_a_form_or_poll_a_post_asks_for_is_listed_once(self):
        form, poll = self.make_form(), self.make_poll()
        self.ask(title="Asks form", form_id=form.form_id)
        asks_poll = self.ask(title="Asks poll", poll_id=poll.pk)
        self.assertCountEqual(self.titles(), ["Asks form", "Asks poll"])
        # Being excused from the post excuses the student from its poll here too.
        self.set(asks_poll, "a1", exempt_reason="On leave")
        self.assertEqual(self.titles(), ["Asks form"])
        self.submit(form, "a1")
        self.assertEqual(self.titles(), [])
        self.assertCountEqual(self.titles("a2"), ["Asks form", "Asks poll"])

    def test_finished_closed_and_replaced_work_is_gone(self):
        done, excused = self.publish(title="Done"), self.publish(title="Excused")
        self.set(done, "a1", acknowledged_at=self.now)
        self.set(excused, "a1", exempt_reason="On leave")
        withdrawn = self.publish(title="Withdrawn")
        withdrawn.item.withdrawn = True
        withdrawn.item.save()
        self.make_form("Closed", days=-1)
        old = self.make_form("Old version")
        self.version(old.form, 2)
        filled = self.make_form("Filled")
        self.submit(filled, "a1")
        self.make_form("Not for a1", audience=[self.people["b1"].pk])
        Participation.objects.create(poll=self.make_poll(), user=self.people["a1"])
        found = self.student()["tasks"]
        self.assertEqual([t["title"] for t in found], ["Old version"])
        self.assertNotEqual(found[0]["id"], old.pk)  # the newer version

    def test_all_that_is_left_to_do_is_sent_and_looking_opens_nothing(self):
        for n in range(7):
            self.publish(title=f"Post {n}", deadline=1)
        self.make_form(days=5)
        before = list(Recipient.objects.order_by("pk").values_list("pk", "opened_at", "read_at"))
        self.assertEqual(len(self.titles()), 8)
        after = list(Recipient.objects.order_by("pk").values_list("pk", "opened_at", "read_at"))
        self.assertEqual(after, before)

    def classes_at(self, day, clock, name="a1"):
        moment = at(day, clock)
        with patch("django.utils.timezone.now", return_value=moment):
            return overview.next_classes(self.people[name], moment)

    def no_classes(self, day, covered, placed=True):
        """What a phone keeps names its day, because it may be shown on a later one."""
        found = {"date": None, "sessions": [], "covered": covered, "holiday": None}
        return {**found, "today": day.isoformat(), "placed": placed}

    def test_classes_before_during_and_after_the_day(self):
        document = self.timetable(self.a)
        wednesday, far = MONDAY + timedelta(days=2), MONDAY + timedelta(days=9)
        self.add_class(document, self.a, "Maths", MONDAY, "09:00", "10:00")
        self.add_class(document, self.a, "Physics", MONDAY, "11:00", "12:00")
        self.add_class(document, self.a, "Chemistry", wednesday, "09:00", "10:00")
        self.add_class(document, self.a, "Biology", far, "09:00", "10:00")
        for clock in ("07:00", "09:30", "10:30", "11:59"):
            found = self.classes_at(MONDAY, clock)
            self.assertEqual(found["date"], MONDAY.isoformat(), clock)
            self.assertEqual([s["subject"] for s in found["sessions"]], ["Maths", "Physics"])
        found = self.classes_at(MONDAY, "12:00")
        self.assertEqual((found["date"], len(found["sessions"])), (wednesday.isoformat(), 1))
        # The next class can be in a later week, and nothing is shown after the last one.
        self.assertEqual(self.classes_at(wednesday, "18:00")["date"], far.isoformat())
        self.assertEqual(self.classes_at(far, "18:00"), self.no_classes(far, covered=True))
        self.assertEqual(self.classes_at(MONDAY, "07:00", "y1"), self.no_classes(MONDAY, covered=False))
        # Somebody who finished has no batch that could get a timetable.
        Membership.objects.filter(student__user=self.people["a1"]).update(status="graduate")
        gone = self.no_classes(MONDAY, covered=False, placed=False)
        self.assertEqual(self.classes_at(MONDAY, "07:00"), gone)

    def test_a_class_more_than_two_weeks_away_is_not_shown(self):
        document = self.timetable(self.a)
        self.add_class(document, self.a, "Maths", MONDAY + timedelta(days=16), "09:00", "10:00")
        self.assertIsNone(self.classes_at(MONDAY + timedelta(days=1), "08:00")["date"])
        self.assertIsNotNone(self.classes_at(MONDAY + timedelta(days=2), "08:00")["date"])

    def test_the_calls_of_a_divided_meeting_have_a_length_and_belong_together(self):
        me, group = self.people["a1"], uuid.uuid4()
        for people in ([me], [self.people["b1"]]):
            call = self.meeting("Mentoring", people=people)
            Meeting.objects.filter(pk=call.pk).update(minutes=15, group=group)
        # A student has one call, and is not told of others.
        [mine] = self.student()["meetings"]
        self.assertEqual((mine["minutes"], mine["group"]), (15, None))
        college = self.for_staff(self.owner)["today"]["meetings"]
        self.assertEqual([(m["minutes"], m["group"]) for m in college], [(15, str(group))] * 2)

    def test_exam_seats_and_meetings_of_today_and_later_are_sent(self):
        me, now = self.people["a1"], timezone.now()
        for days, room in ((0, "Today"), (1, "Tomorrow")):
            plan = DocumentImport.objects.create(
                kind="seating", title=room, author=self.owner, status="published", published_at=now
            )
            starts = at(documents.today() + timedelta(days=days), "09:00")
            Seat.objects.create(
                document=plan,
                student=me.student,
                room=room,
                position="A1",
                starts=starts,
                ends=starts + timedelta(hours=2),
            )
        self.meeting("Mine", people=[me])
        self.meeting("Tomorrow", now + timedelta(days=1), [me])
        self.meeting("Not mine", now + timedelta(days=1), [self.people["b1"]])
        self.meeting("Yesterday", now - timedelta(days=1), [me])
        self.meeting("Next month", now + timedelta(days=30), [me])
        found = self.student()
        self.assertEqual([s["room"] for s in found["seats"]], ["Today", "Tomorrow"])
        self.assertEqual([m["title"] for m in found["meetings"]], ["Mine", "Tomorrow"])
        self.assertEqual([m["minutes"] for m in found["meetings"]], [None, None])
        # The college's day has only the meetings of that day.
        college = self.for_staff(self.owner)["today"]["meetings"]
        self.assertEqual([m["title"] for m in college], ["Mine"])

    def test_queries_do_not_grow(self):
        def measure():
            with CaptureQueriesContext(connection) as queries:
                overview.read(User.objects.get(pk=self.people["a1"].pk))
            return len(queries)

        def fill(n):
            form, poll = self.make_form(f"Form {n}"), self.make_poll()
            self.ask(title=f"Asks {n}", form_id=form.form_id)
            self.ask(title=f"Polls {n}", poll_id=poll.pk)
            self.publish(title=f"Plain {n}")
            self.make_form(f"Alone {n}")
            self.meeting(f"Meeting {n}", people=[self.people["a1"]])

        fill(0)
        before = measure()
        for n in range(1, 4):
            fill(n)
        self.assertEqual(measure(), before)


@override_settings(DEBUG=True)
class StaffOverviewTests(OverviewData, TestCase):
    def write(self, author, title, kind="policy", state="draft", audience=("college",), **extra):
        revision = publishing.write_revision(
            author,
            {
                "audience": list(audience),
                "kind": kind,
                "title": title,
                "body": "Synthetic body.",
                "summary": "Synthetic",
                "effective_at": self.now,
                **extra,
            },
        )
        type(revision).objects.filter(pk=revision.pk).update(state=state)
        return revision

    def test_each_state_waits_for_the_person_who_can_act(self):
        policy = ["content.policy.write", "content.policy.review"]
        author = self.staff("author", policy)
        both = self.staff("both", [*policy, "content.policy.approve", "content.policy.publish"])
        approver = self.staff("approver", ["content.policy.approve"])
        releaser = self.staff("releaser", ["content.policy.publish"])
        everyone = (author, both, approver, releaser)

        def seen():
            return [[step for _, _, step in self.waiting(user)] for user in everyone]

        revision = self.write(both, "Attendance")
        steps = {}
        for state in ("draft", "review", "approved", "published"):
            type(revision).objects.filter(pk=revision.pk).update(state=state)
            steps[state] = seen()
        self.assertEqual(steps["draft"], [[], ["finish"], [], []])
        # Its author is never told to approve it, even with the permission.
        self.assertEqual(steps["review"], [[], [], ["approve"], []])
        self.assertEqual(steps["approved"], [[], ["publish"], [], ["publish"]])
        self.assertEqual(steps["published"], [[], [], [], []])

    def test_a_listed_approval_and_publication_really_work(self):
        author = self.staff("author", ["content.policy.write", "content.policy.review"])
        approver = self.staff("approver", ["content.policy.approve", "content.policy.publish"])
        revision = self.write(author, "Attendance")
        publishing.transition(author, revision, "review")
        for step in ("approve", "publish"):
            self.assertEqual(self.waiting(approver), [("post", "Attendance", step)])
            publishing.transition(approver, revision, step)
        self.assertEqual(self.waiting(approver), [])

    def test_what_the_action_would_refuse_is_not_listed(self):
        approver = self.staff("approver", ["content.policy.approve", "content.policy.publish"])
        revision = self.write(self.publisher, "Attendance", state="review")
        file = Upload.objects.create(
            owner=self.publisher,
            filename="a.pdf",
            mime="application/pdf",
            size=1,
            digest="x",
            revision=revision,
        )
        self.assertEqual(self.waiting(approver), [])  # still being scanned
        Upload.objects.filter(pk=file.pk).update(scan="clean")
        self.assertEqual(self.waiting(approver), [("post", "Attendance", "approve")])
        # A required notification needs its own permission, unless the category always requires it.
        notice = self.write(self.publisher, "Required", kind="general", state="review")
        type(notice).objects.filter(pk=notice.pk).update(mandatory=True)
        for permissions, steps in (
            (["content.general.publish"], []),
            (["content.general.publish", "notification.mandatory"], [("post", "Required", "publish")]),
        ):
            self.assertEqual(self.waiting(self.staff(f"p{len(permissions)}", permissions)), steps)

    def test_drafts_and_approvals_stay_inside_their_batch(self):
        mine = self.one_batch("mine", ["content.general.write", "content.general.publish"])
        other = self.one_batch("other", ["content.general.write", "content.general.publish"], self.b)
        self.write(mine, "For A", kind="general", audience=[f"batch:{self.a.pk}"])
        self.assertEqual(self.waiting(mine), [("post", "For A", "finish")])
        self.assertEqual(self.waiting(other), [])
        self.assertEqual([w for w in self.waiting(self.owner) if w[1] == "For A"], [])

    def test_form_drafts_and_unfinished_imports(self):
        FormVersion.objects.create(
            form=self.make_form("Trip").form,
            number=2,
            title="Trip two",
            schema={"fields": []},
            deadline=self.now + timedelta(days=3),
        )
        forms = self.staff("forms", ["form.manage"])
        seating = self.staff("seating", ["documents.import"])
        writer = self.one_batch("writer", ["content.timetable.write"])
        for user in (seating, writer):
            for kind, status in (
                ("seating", "review"),
                ("timetable", "failed"),
                ("timetable", "discarded"),
                ("seating", "published"),
            ):
                DocumentImport.objects.create(
                    kind=kind, title=f"{kind} {status}", author=user, status=status, error="Unreadable"
                )
        self.assertEqual(self.waiting(forms), [("form", "Trip two", "open")])
        self.assertIn(("form", "Trip two", "finish"), self.waiting(self.publisher))
        self.assertEqual(self.waiting(seating), [("seating", "seating review", "check")])
        self.assertEqual(self.waiting(writer), [("timetable", "timetable failed", "fix")])

    def test_an_import_waits_until_its_files_are_scanned(self):
        seating = self.staff("seating", ["documents.import"])
        document = DocumentImport.objects.create(
            kind="seating", title="Midterm", author=seating, status="scanning"
        )
        file = Upload.objects.create(
            owner=seating, filename="a.pdf", mime="application/pdf", size=1, digest="x"
        )
        document.files.create(upload=file)
        self.assertEqual(self.waiting(seating), [])
        Upload.objects.filter(pk=file.pk).update(scan="clean")
        self.assertEqual(self.waiting(seating), [("seating", "Midterm", "check")])
        # A scan that did not work starts again only when its author says so.
        Upload.objects.filter(pk=file.pk).update(scan="error", scan_attempts=3)
        self.assertEqual(self.waiting(seating), [("seating", "Midterm", "fix")])
        other = self.staff("other", ["documents.import"])
        route = f"/api/files/{file.pk}/retry"
        with override_settings(UPLOAD_SCAN_COMMAND=["true"]):
            page = f"/api/documents/{document.pk}"
            self.assertTrue(self.client_for(seating).get(page).json()["files"][0]["can_retry"])
            self.assertFalse(self.client_for(other).get(page).json()["files"][0]["can_retry"])
            self.assertEqual(self.client_for(other).post(route).status_code, 403)
            self.assertEqual(self.client_for(seating).post(route).status_code, 200)
        file.refresh_from_db()
        self.assertEqual((file.scan, file.scan_attempts), ("quarantined", 0))
        self.assertEqual(self.waiting(seating), [])

    def test_failed_emails_are_one_line_and_follow_the_retry_rules(self):
        form = self.make_form()
        plain, asks = self.publish(title="Plain"), self.ask(title="Asks", form_id=form.form_id)
        Outbox.objects.filter(recipient__revision=plain).update(status="failed")
        Outbox.objects.create(
            recipient=Recipient.objects.get(revision=asks, user=self.people["a1"]),
            reason="reminder:1",
            status="failed",
        )
        failed = Outbox.objects.filter(recipient__revision=plain).count()
        retry = self.staff("retry", ["notification.retry"])
        found = self.for_staff(retry)["waiting"]
        # The reminder would tell who has not filled in a form this person may not see.
        self.assertEqual([(w["type"], w["count"]) for w in found], [("email", failed)])
        self.assertEqual(self.for_staff(self.owner)["waiting"][0]["count"], failed + 1)
        self.assertEqual(self.waiting(self.staff("writer", ["content.write"])), [])

    def test_students_missing_follow_the_report_rules(self):
        self.publish(title="Late", deadline=-1)
        self.publish(title="Only B", deadline=1, audience=[f"batch:{self.b.pk}"])
        everyone = self.for_staff(self.staff("reports", ["content.reports"]))
        self.assertEqual([p["title"] for p in everyone["missing"]][:2], ["Late", "Only B"])
        self.assertIsNone(everyone["waiting"])
        self.assertEqual(everyone["actions"], [])
        mine = self.for_staff(self.one_batch("one", ["content.reports"]))["missing"]
        batch = Recipient.objects.filter(revision__title="Late", batch=self.a).count()
        self.assertEqual((mine[0]["title"], mine[0]["sent"]), ("Late", batch))
        self.assertNotIn("Only B", [p["title"] for p in mine])

    def test_staff_without_a_role_see_only_the_college_day(self):
        self.publish(title="Late", deadline=-1)
        self.meeting("Private", people=[self.people["a1"]])
        found = self.for_staff(User.objects.create_user("norole"))
        self.assertEqual((found["waiting"], found["missing"], found["actions"]), (None, None, []))
        self.assertEqual(found["today"]["meetings"], [])
        self.assertEqual(len(self.for_staff(self.owner)["today"]["meetings"]), 1)

    def test_quick_actions_follow_the_role(self):
        for permissions, actions in (
            (["content.general.write"], ["announcement"]),
            (["content.policy.write"], []),
            (["form.manage", "meeting.create"], ["form", "meeting"]),
            (["content.timetable.write"], ["timetable"]),
            (["roster.manage"], ["batches"]),
        ):
            user = self.staff("s" + uuid.uuid4().hex[:8], permissions)
            self.assertEqual(self.for_staff(user)["actions"], actions, permissions)
        self.assertEqual(len(self.for_staff(self.owner)["actions"]), 5)

    def test_the_college_day_shows_classes_now_and_next(self):
        period = self.a.period
        type(period).objects.filter(pk=period.pk).update(ends=MONDAY + timedelta(days=60))
        document = self.timetable(self.a)
        for subject, start, end in (("Maths", "09:00", "10:00"), ("Physics", "11:00", "12:00")):
            self.add_class(document, self.a, subject, MONDAY, start, end)

        def seen(clock):
            with patch("django.utils.timezone.now", return_value=at(MONDAY, clock)):
                found = overview.read(self.owner)["staff"]["today"]
            mine = lambda key: [s["subject"] for s in found[key] if s["subject"] in ("Maths", "Physics")]  # noqa: E731
            return mine("now"), mine("next"), found

        self.assertEqual(seen("08:00")[:2], ([], ["Maths"]))
        now, following, found = seen("09:30")
        self.assertEqual(now, ["Maths"])
        self.assertIn(following, ([], ["Physics"]))  # a seeded class may start sooner
        self.assertNotIn(self.a.name, [n for g in found["missing"] if g["year"] == 2 for n in g["batches"]])
        self.assertIn(self.first.name, [n for g in found["missing"] if g["year"] == 1 for n in g["batches"]])
        self.assertEqual(seen("20:00")[:2], ([], []))

    def test_visitors_get_nothing_and_each_person_only_their_part(self):
        self.read(None, "overview", 403)
        self.assertIsNone(self.read(self.owner, "overview")["student"])
        self.assertIsNone(self.read(self.people["a1"], "overview")["staff"])

    def test_queries_do_not_grow(self):
        def measure():
            with CaptureQueriesContext(connection) as queries:
                overview.read(User.objects.get(pk=self.publisher.pk))
            return len(queries)

        def fill(n):
            self.write(self.publisher, f"Draft {n}")
            self.write(self.owner, f"Review {n}", state="review")
            form = self.make_form(f"Form {n}")
            FormVersion.objects.create(form=form.form, number=2, schema={"fields": []}, deadline=self.now)
            post = self.ask(title=f"Asks {n}", form_id=form.form_id, deadline=1)
            Outbox.objects.filter(recipient__revision=post).update(status="failed", reason="reminder:1")
            self.meeting(f"Meeting {n}")
            self.add_student(f"extra{n}", self.a)

        fill(0)
        before = measure()
        for n in range(1, 4):
            fill(n)
        self.assertEqual(measure(), before)

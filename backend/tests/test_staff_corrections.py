"""What staff can put right after the fact: meetings, polls, students, categories, year dates, holidays."""

import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import documents, meetings, onboarding, phones, polls, publishing
from portal.models import (
    AcademicPeriod,
    AnnouncementTopic,
    AnonymousAnswer,
    Area,
    Audit,
    Batch,
    DocumentImport,
    Holiday,
    MeetJob,
    Meeting,
    Membership,
    Offering,
    Outbox,
    Participation,
    Poll,
    Recipient,
    Revision,
    Scope,
    YearChange,
)

from test_overview import MONDAY, OverviewData

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
LINK = "https://meet.google.com/abc-defg-hij"
DAY = timedelta(days=1)


class CorrectionData(OverviewData):
    def send(self, user, route, data=None, status=200):
        response = self.client_for(user).post(
            f"/api/{route}", json.dumps(data or {}), content_type="application/json"
        )
        self.assertEqual(response.status_code, status, f"{route}: {response.content[:300]}")
        return response.json()

    def refused(self, user, route, data, words):
        answer = json.dumps(self.send(user, route, data, 400), ensure_ascii=False)
        self.assertIn(words, answer)


@override_settings(DEBUG=True, EMAIL_BACKEND=LOCMEM)
class MeetingTests(CorrectionData, TestCase):
    def setUp(self):
        Outbox.objects.all().delete()
        self.organizer = self.staff("organizer", ["meeting.create"])
        self.manager = self.staff("manager", ["meeting.manage"])
        self.starts = self.now + 3 * DAY

    def create(self, **extra):
        values = {
            "operation": str(uuid.uuid4()),
            "title": "Mentor meeting",
            "audience": [f"batch:{self.a.pk}"],
            "starts": self.starts.isoformat(),
            "mode": "link",
            "join_uri": LINK,
            **extra,
        }
        return Meeting.objects.get(pk=self.send(self.organizer, "meetings", values)["id"])

    def change(self, meeting, user=None, status=200, **extra):
        meeting.refresh_from_db()
        values = {"title": meeting.title, "starts": meeting.starts.isoformat(), **extra}
        return self.send(user or self.organizer, f"meetings/{meeting.pk}/change", values, status)

    def cancel(self, meeting, user=None, status=200, reason="The mentor is ill."):
        return self.send(user or self.organizer, f"meetings/{meeting.pk}/cancel", {"reason": reason}, status)

    def row(self, name, meeting):
        rows = self.read(self.people[name], "meetings")
        return next((r for r in rows if r["id"] == meeting.pk), None)

    def inbox(self, name):
        return [r for r in self.read(self.people[name], "inbox") if r["kind"] == "meeting"]

    def delivered(self, name="a1"):
        mail.outbox.clear()
        call_command("deliver_notifications", verbosity=0)
        return [m for m in mail.outbox if m.to == [f"{name}@example.invalid"]]

    def test_invited_people_hear_about_a_new_meeting_and_nobody_else_can_see_it(self):
        meeting = self.create()
        [message] = self.delivered()
        self.assertEqual(message.subject, "Mentor meeting")
        self.assertIn(f"/meetings?meeting={meeting.pk}", message.body)
        self.assertNotIn(LINK, message.body)
        [row] = self.inbox("a1")
        self.assertEqual((row["title"], row["summary"]), ("Mentor meeting", "New meeting"))
        self.assertEqual((row["meeting_id"], row["unread"]), (meeting.pk, True))
        self.assertEqual(self.inbox("b1"), [])
        # No page, list, report or count shows the message, not even to the owner.
        notice = meeting.notice
        revision = notice.revisions.get()
        for user in (None, self.people["a1"], self.people["b1"], self.owner):
            self.assertEqual(
                self.client_for(user).get(f"/api/public/posts/{notice.pk}").status_code, 404, user
            )
            self.assertNotIn("Mentor meeting", json.dumps(self.read(user, "public/posts")))
            self.assertNotIn("Mentor meeting", json.dumps(self.read(user, "public/announcements")))
        self.assertNotIn("Mentor meeting", json.dumps(self.read(self.owner, "workspace")))
        self.assertNotIn("Mentor meeting", json.dumps(self.read(self.owner, "reports/posts?since=all")))
        self.read(self.owner, f"reports/posts/{notice.pk}", 403)
        self.assertEqual(
            self.client_for().post(f"/api/public/revisions/{revision.pk}/view", {}).status_code, 404
        )
        self.send(self.owner, f"posts/{notice.pk}/take-down", {"reason": "x"}, 403)
        self.send(
            self.owner,
            "posts",
            {"kind": "general", "item_id": notice.pk, "title": "T", "body": "B", "summary": "S"},
            400,
        )

    def test_a_meeting_that_starts_now_is_announced_and_a_past_one_refused(self):
        for before in (timedelta(minutes=11), DAY, 365 * DAY):
            with self.assertRaisesRegex(AssertionError, "in the future"):
                self.create(starts=(timezone.now() - before).isoformat())
        self.assertFalse(Meeting.objects.exists())
        # The time field has no seconds, so "now" is always a moment ago.
        meeting = self.create(starts=timezone.now().replace(second=0, microsecond=0).isoformat())
        told = Recipient.objects.filter(revision__item=meeting.notice)
        self.assertEqual(told.count(), meeting.audience.filter(is_active=True).count())
        self.assertTrue(told.exists())

    def test_a_repeated_request_sends_nothing(self):
        operation = str(uuid.uuid4())
        self.create(operation=operation)
        count = Outbox.objects.count()
        self.create(operation=operation)
        self.assertEqual(Outbox.objects.count(), count)

    def test_only_a_new_time_sends_a_message_and_takes_the_place_of_the_old_one(self):
        meeting = self.create()
        self.change(meeting, title="Mentor meeting for A", join_uri="https://meet.google.com/xyz-abcd-efg")
        meeting.refresh_from_db()
        self.assertEqual(meeting.join_uri, "https://meet.google.com/xyz-abcd-efg")
        self.assertEqual(meeting.notice.revisions.count(), 1)
        self.assertEqual(self.inbox("a1")[0]["title"], "Mentor meeting for A")
        # Moved before the first email went out: only the new time is sent.
        self.change(meeting, starts=(self.starts + DAY).isoformat())
        [message] = self.delivered()
        self.assertEqual(message.subject, "New time: Mentor meeting for A")
        self.assertIn("New time: ", message.body)
        [row] = self.inbox("a1")
        self.assertEqual((row["summary"], row["unread"]), ("New meeting time", True))
        self.send(self.people["a1"], "inbox/read", {"revisions": [row["revision_id"]]})
        self.assertFalse(self.inbox("a1")[0]["unread"])
        self.change(meeting, starts=(self.starts + 2 * DAY).isoformat())
        self.assertTrue(self.inbox("a1")[0]["unread"])
        self.assertEqual(len(self.delivered()), 1)

    def test_stopping_old_messages_touches_only_this_meeting_and_never_searches_every_message(self):
        """Joining the outbox to every post once took more than 20 minutes on a full demo."""
        other = self.create(title="Another meeting")
        with CaptureQueriesContext(connection) as asked:
            meeting = self.create()
        self.assertFalse([q["sql"] for q in asked if q["sql"].startswith('UPDATE "portal_outbox"')])
        with CaptureQueriesContext(connection) as asked:
            self.change(meeting, starts=(self.starts + DAY).isoformat())
        [update] = [q["sql"] for q in asked if q["sql"].startswith('UPDATE "portal_outbox"')]
        self.assertNotIn("JOIN", update)
        waiting = Outbox.objects.filter(status="queued")
        self.assertTrue(waiting.filter(recipient__revision__item=other.notice).exists())
        self.assertFalse(waiting.filter(recipient__revision=meeting.notice.revisions.get(number=1)).exists())

    def test_a_cancelled_meeting_stays_with_its_reason_and_nobody_can_join(self):
        meeting = self.create()
        self.assertTrue(self.row("a1", meeting)["joinable"])
        self.assertEqual(self.student()["meetings"][0]["id"], meeting.pk)
        self.cancel(meeting)
        row = self.row("a1", meeting)
        self.assertEqual((row["cancelled"], row["cancel_reason"]), (True, "The mentor is ill."))
        self.assertEqual((row["joinable"], row["change"]), (False, None))
        self.assertNotIn(meeting.pk, [m["id"] for m in self.student()["meetings"]])
        for user in (self.people["a1"], self.organizer):
            self.refused(user, f"meetings/{meeting.pk}/join", {}, "cancelled")
        [message] = self.delivered()
        self.assertEqual(message.subject, "Cancelled: Mentor meeting")
        self.assertIn("The mentor is ill.", message.body)
        self.assertEqual(self.inbox("a1")[0]["summary"], "Meeting cancelled")
        self.assertIn("cancelled", json.dumps(self.cancel(meeting, status=400)))
        self.assertIn("cancelled", json.dumps(self.change(meeting, title="Again", status=400)))

    def test_the_organizer_and_managers_change_it_and_others_cannot(self):
        meeting = self.create()
        others = [
            self.people["a1"],
            self.people["b1"],
            self.staff("another", ["meeting.create"]),
            self.staff("elsewhere", ["meeting.manage"], Scope.objects.get(batch=self.b, offering=None)),
            self.staff("attendance", ["meeting.attendance.read", "meeting.attendance.import"]),
        ]
        for user in others:
            self.change(meeting, user, 403, title="Taken over")
            self.cancel(meeting, user, 403)
            rows = [r for r in self.read(user, "meetings") if r["id"] == meeting.pk]
            self.assertTrue(all(r["change"] is None for r in rows))
        self.assertEqual(self.client_for().post(f"/api/meetings/{meeting.pk}/cancel").status_code, 403)
        for user in (self.organizer, self.manager):
            [row] = [r for r in self.read(user, "meetings") if r["id"] == meeting.pk]
            self.assertEqual(row["change"]["join_uri"], LINK)
            self.assertGreaterEqual(row["invited"], 5)
        self.change(meeting, self.manager, title="Renamed by a manager")
        # An organizer who lost the permission can no longer change it.
        self.organizer.assignment_set.update(revoked_at=timezone.now())
        self.change(meeting, self.organizer, 403, title="Too late")

    def test_wrong_times_links_and_meetings_that_are_over_are_refused(self):
        meeting = self.create()
        self.assertIn(
            "future", json.dumps(self.change(meeting, starts=(self.now - DAY).isoformat(), status=400))
        )
        self.change(meeting, join_uri="https://example.com/abc", status=400)
        self.cancel(meeting, reason="  ", status=400)
        Meeting.objects.filter(pk=meeting.pk).update(space="spaces/one")
        other = LINK.replace("abc", "xyz")
        self.assertIn("Google made", json.dumps(self.change(meeting, join_uri=other, status=400)))
        Meeting.objects.filter(pk=meeting.pk).update(starts=self.now - 2 * DAY)
        self.assertIn("over", json.dumps(self.change(meeting, title="Late", status=400)))
        self.assertIn("over", json.dumps(self.cancel(meeting, status=400)))
        # One that began today is not over: it can still move or be called off.
        with patch("django.utils.timezone.now", return_value=documents.at(MONDAY, "12:00")):
            Meeting.objects.filter(pk=meeting.pk).update(starts=documents.at(MONDAY, "11:00"))
            meeting.refresh_from_db()
            self.assertFalse(meetings.over(meeting))
            meetings.change(
                self.manager, meeting, {"title": "Later today", "starts": documents.at(MONDAY, "15:00")}
            )

    def test_cancelling_stops_waiting_google_requests_and_students_who_left(self):
        meeting = self.create()
        job = MeetJob.objects.create(id=uuid.uuid4(), meeting=meeting, actor=self.organizer, kind="create")
        self.people["a2"].is_active = False
        self.people["a2"].save()
        self.cancel(meeting)
        job.refresh_from_db()
        self.assertEqual((job.status, job.error), ("failed", "The meeting was cancelled."))
        told = Recipient.objects.filter(revision__item=meeting.notice, revision__number=2)
        self.assertTrue(told.filter(user=self.people["a1"]).exists())
        self.assertFalse(told.filter(user=self.people["a2"]).exists())

    def test_a_phone_says_what_happened_and_opens_the_meeting(self):
        meeting = self.create()
        row = Outbox.objects.filter(recipient__user=self.people["a1"]).first()
        self.assertEqual(
            phones.notice(row, False),
            {
                "title": "Mentor meeting",
                "body": "New meeting",
                "url": f"/meetings?meeting={meeting.pk}",
                "tag": f"post-{meeting.notice_id}",
            },
        )

    def test_students_who_turned_general_messages_off_are_left_alone(self):
        area = Area.objects.get(scope__batch=self.a, category__name="General")
        self.people["a1"].preference_set.create(category=area.category, inbox=False, email=False)
        self.create()
        self.assertEqual(self.inbox("a1"), [])
        self.assertEqual(self.delivered(), [])
        self.assertEqual(len(self.inbox("a2")), 1)


@override_settings(DEBUG=True)
class PollTests(CorrectionData, TestCase):
    def words(self, **extra):
        return {
            "title": "Workload this week",
            "options": ["Fine", "Too much", "Too little"],
            "mode": "anonymous",
            "deadline": (self.now + 5 * DAY).isoformat(),
            **extra,
        }

    def shown(self, user, poll):
        return next((p for p in self.read(user, "polls") if p["id"] == poll.pk), None)

    def test_everything_can_change_before_the_first_vote(self):
        poll = self.make_poll("identified")
        self.assertEqual(self.shown(self.owner, poll)["change"], "all")
        self.assertIsNone(self.shown(self.people["a1"], poll)["change"])
        self.send(self.owner, f"polls/{poll.pk}/change", self.words())
        poll.refresh_from_db()
        self.assertEqual((poll.title, poll.mode, len(poll.options)), ("Workload this week", "anonymous", 3))
        for wrong in (
            {"options": ["One"]},
            {"options": ["Same", "Same "]},
            {"mode": "secret"},
            {"title": " "},
            {"deadline": self.now.isoformat()},
        ):
            self.send(self.owner, f"polls/{poll.pk}/change", self.words(**wrong), 400)

    def test_after_a_vote_only_the_deadline_changes(self):
        poll = self.make_poll()
        polls.vote(self.people["a1"], poll, 0)
        self.assertEqual(self.shown(self.owner, poll)["change"], "deadline")
        self.refused(self.owner, f"polls/{poll.pk}/change", self.words(), "only the deadline")
        later = self.now + 9 * DAY
        self.send(self.owner, f"polls/{poll.pk}/change", {"deadline": later.isoformat()})
        poll.refresh_from_db()
        self.assertEqual((poll.title, poll.deadline), ("Workload", later))
        # The activity log names the poll and its dates, and nothing about who voted or what.
        entry = Audit.objects.get(action="poll.change")
        self.assertEqual(set(entry.details["before"]), {"deadline"})

    def test_closing_is_final_and_shows_the_result(self):
        poll = self.make_poll("identified")
        polls.vote(self.people["a1"], poll, 1)
        self.assertIsNone(self.shown(self.people["a2"], poll)["results"])
        self.send(self.owner, f"polls/{poll.pk}/close")
        row = self.shown(self.people["a2"], poll)
        self.assertEqual(row["results"]["counts"], [0, 1])
        self.assertIsNone(self.shown(self.owner, poll)["change"])
        self.refused(self.owner, f"polls/{poll.pk}/close", {}, "stays closed")
        self.refused(self.owner, f"polls/{poll.pk}/change", self.words(), "stays closed")
        self.send(self.people["a2"], f"polls/{poll.pk}/vote", {"choice": 0, "version": row["version"]}, 400)

    def test_only_staff_who_manage_polls_there_change_or_close_one(self):
        poll = self.make_poll()
        for user in (
            self.people["a1"],
            self.staff("answers", ["poll.answers", "poll.participation", "poll.export"]),
            self.staff("batch", ["poll.manage"], Scope.objects.get(batch=self.a, offering=None)),
        ):
            self.send(user, f"polls/{poll.pk}/change", self.words(), 403)
            self.send(user, f"polls/{poll.pk}/close", {}, 403)
        self.send(self.staff("polls", ["poll.manage"]), f"polls/{poll.pk}/close")

    def test_a_vote_counts_only_for_the_poll_that_was_on_the_screen(self):
        poll, voter = self.make_poll("anonymous"), self.people["a1"]
        seen = self.shown(voter, poll)["version"]
        self.send(self.owner, f"polls/{poll.pk}/change", self.words(mode="identified"))
        self.refused(voter, f"polls/{poll.pk}/vote", {"choice": 0, "version": seen}, "corrected")
        self.send(voter, f"polls/{poll.pk}/vote", {"choice": 0}, 400)
        self.assertFalse(Participation.objects.filter(poll=poll).exists())
        # A new deadline is no reason to vote again.
        seen = self.shown(voter, poll)["version"]
        self.send(self.owner, f"polls/{poll.pk}/change", {"deadline": (self.now + 9 * DAY).isoformat()})
        self.send(voter, f"polls/{poll.pk}/vote", {"choice": 0, "version": seen})

    def test_votes_use_the_poll_as_it_is_now(self):
        old = self.make_poll("identified")
        Poll.objects.filter(pk=old.pk).update(mode="anonymous")
        polls.vote(self.people["a1"], old, 0)
        self.assertEqual(AnonymousAnswer.objects.filter(poll=old).count(), 1)


@override_settings(DEBUG=True)
class StudentAndCategoryTests(CorrectionData, TestCase):
    def edit(self, user, name, status=200, **extra):
        student = self.people[name].student
        return self.send(
            user,
            "academic/student-edit",
            {
                "student": student.pk,
                "first_name": "Asha",
                "last_name": "Rao",
                "registration": f"NEW-{name.upper()}",
                "reason": "Typing mistake",
                **extra,
            },
            status,
        )

    def test_a_student_gets_the_right_name_and_roll_number(self):
        user = self.people["a1"]
        user.username = onboarding.student_username("ROLL-A1")
        user.save()
        self.edit(self.owner, "a1")
        user.refresh_from_db()
        self.assertEqual((user.get_full_name(), user.student.registration), ("Asha Rao", "NEW-A1"))
        self.assertEqual(user.username, onboarding.student_username("NEW-A1"))  # so ROLL-A1 is free again
        [row] = [s for s in self.read(self.owner, "academic")["students"] if s["user_id"] == user.pk]
        self.assertEqual((row["name"], row["registration"]), ("Asha Rao", "NEW-A1"))
        entry = Audit.objects.get(action="student.edit")
        self.assertEqual(entry.reason, "Typing mistake")
        self.assertEqual(entry.details, {"before": ["Syn", "A1", "ROLL-A1"]})

    def test_wrong_student_details_are_refused(self):
        answer = self.edit(self.owner, "a1", 400, registration="roll-a2")
        self.assertIn("Another student", json.dumps(answer))
        for wrong in ({"first_name": ""}, {"registration": ""}, {"reason": " "}, {"email": "x@y.z"}):
            self.edit(self.owner, "a1", 400, **wrong)
        self.edit(self.staff("roster", ["roster.manage", "academic.manage"]), "a1", 403)
        self.edit(self.people["a2"], "a1", 403)
        self.edit(self.staff("accounts", ["accounts.provision"]), "a1", last_name="")

    def approved_policy(self, topics):
        policy = publishing.write_revision(
            self.publisher,
            {
                "audience": ["college"],
                "kind": "policy",
                "title": "Attendance rules",
                "body": "Body",
                "summary": "First",
                "topics": topics,
            },
        )
        publishing.transition(self.publisher, policy, "review")
        publishing.transition(self.owner, policy, "approve")
        policy.refresh_from_db()
        return policy

    def test_a_renamed_category_keeps_its_posts(self):
        post = self.publish("Club fair", topics=["clubs"])
        self.send(self.owner, "announcement-topics/clubs", {"label": "Clubs and societies", "usage": "both"})
        body = self.read(None, f"public/posts/{post.item_id}")
        self.assertEqual(body["topics"], [{"id": "clubs", "label": "Clubs and societies", "usage": "both"}])
        self.refused(
            self.owner,
            "announcement-topics/clubs",
            {"label": "ACTIVITIES", "usage": "both"},
            "already exists",
        )
        self.refused(self.owner, "announcement-topics/clubs", {"label": "!!", "usage": "both"}, "letters")
        # The old name is free, and a new category with it does not take the old posts.
        made = self.send(self.owner, "announcement-topics", {"label": "Clubs", "usage": "both"}, 201)
        listed = [topic["id"] for post in self.read(None, "public/posts") for topic in post["topics"]]
        self.assertNotIn(made["id"], listed)

    def test_a_deleted_category_leaves_posts_and_approvals_alone(self):
        post = self.publish("Club fair", topics=["clubs", "activities"])
        policy = self.approved_policy(["clubs"])
        counts = {t["id"]: t["posts"] for t in self.read(self.owner, "announcement-topics")}
        self.assertEqual((counts["clubs"], counts["activities"]), (2, 1))
        self.send(self.owner, "announcement-topics/clubs/delete")
        self.assertFalse(AnnouncementTopic.objects.filter(slug="clubs").exists())
        topics = self.read(None, f"public/posts/{post.item_id}")["topics"]
        self.assertEqual([t["id"] for t in topics], ["activities"])
        publishing.transition(self.publisher, policy, "publish")
        self.assertEqual(self.read(None, f"public/posts/{policy.item_id}")["topics"], [])
        made = self.send(self.owner, "announcement-topics", {"label": "Clubs", "usage": "both"}, 201)
        self.assertEqual(made["id"], "clubs-2")

    def test_only_category_managers_rename_delete_and_count(self):
        writer = self.staff("writer", ["content.general.write", "content.general.publish"])
        self.read(writer, "announcement-topics", 403)
        self.send(writer, "announcement-topics/clubs", {"label": "Mine", "usage": "both"}, 403)
        self.send(writer, "announcement-topics/clubs/delete", {}, 403)
        self.send(self.owner, "announcement-topics/clubs/other", {}, 404)
        self.send(self.owner, "announcement-topics/missing/delete", {}, 404)


@override_settings(DEBUG=True)
class YearDateTests(CorrectionData, TestCase):
    def setUp(self):
        DocumentImport.objects.filter(kind="timetable").update(status="withdrawn")
        self.period = self.a.period
        self.today = documents.today()

    def change(self, user=None, status=200, period=None, **extra):
        period = period or self.period
        values = {
            "period": period.pk,
            "name": period.name,
            "starts": period.starts.isoformat(),
            "ends": period.ends.isoformat(),
            **{k: str(v) for k, v in extra.items()},
        }
        return json.dumps(
            self.send(user or self.owner, "academic/period-change", values, status), ensure_ascii=False
        )

    def test_a_new_name_and_new_dates_reach_everything_named_after_the_year(self):
        starts = self.period.starts - DAY
        Scope.objects.create(name=self.period.name, period=self.period)
        self.change(name="Session 26", starts=starts)
        self.period.refresh_from_db()
        self.assertEqual((self.period.name, self.period.starts), ("Session 26", starts))
        self.assertTrue(Scope.objects.filter(period=self.period, name="Session 26").exists())
        names = Scope.objects.filter(batch__period=self.period).values_list("name", flat=True)
        self.assertTrue(names and all(name.startswith("Session 26 · ") for name in names))
        for offering in Offering.objects.filter(period=self.period):
            scope = Scope.objects.filter(offering=offering).first()
            self.assertTrue(scope is None or "Session 26" in scope.name)
        self.change(self.staff("roster", ["roster.manage"]), 403, name="No")
        self.change(self.people["a1"], 403, name="No")

    def test_dates_that_would_break_something_are_refused(self):
        later = AcademicPeriod.objects.create(
            name="Next year",
            starts=self.period.ends + 10 * DAY,
            ends=self.period.ends + 300 * DAY,
        )
        self.assertIn("overlap Next year", self.change(status=400, ends=self.period.ends + 10 * DAY))
        self.assertIn("include today", self.change(status=400, starts=self.today + DAY))
        self.assertIn("include today", self.change(status=400, ends=self.today - DAY))
        self.assertIn("end after", self.change(status=400, ends=self.period.starts))
        self.assertIn("unique", self.change(status=400, name="Next year").replace("already exists", "unique"))
        # Nobody is planned into next year yet, so it can still move.
        self.change(period=later, starts=later.starts + DAY)
        batch = Batch.objects.create(name="Next", year=self.a.year, period=later)
        later.refresh_from_db()
        Membership.objects.create(
            student=self.people["a1"].student, batch=batch, starts=documents.at(later.starts, "00:00")
        )
        self.assertIn(
            "Students already join", self.change(status=400, period=later, starts=later.starts - DAY)
        )
        self.change(period=later, ends=later.ends + DAY)

    def test_classes_that_students_see_stay_inside_the_year(self):
        last = self.period.ends
        document = self.timetable(self.a, last - 20 * DAY, 21)
        answer = self.change(status=400, ends=last - DAY)
        self.assertIn(documents.batch_name(self.a), answer)
        self.assertIn("Take it down", answer)
        document.status = "withdrawn"
        document.save()
        self.change(ends=last - DAY)

    def test_a_planned_move_stays_inside_the_year(self):
        starts = documents.at(self.period.ends - 5 * DAY, "00:00")
        old = Membership.objects.get(student=self.people["a1"].student)
        old.ends = starts
        old.save()
        move = Membership.objects.create(student=old.student, batch=self.b, starts=starts)
        answer = self.change(status=400, ends=self.period.ends - 6 * DAY)
        self.assertIn(f"Syn A1 is planned to join Year 2 · Batch {self.b.name}", answer)
        self.change(ends=self.period.ends - 5 * DAY)
        move.cancelled_at = timezone.now()
        move.save()
        self.change(ends=self.period.ends - 6 * DAY)

    def test_an_open_year_change_does_not_put_the_old_dates_back(self):
        later = AcademicPeriod.objects.create(
            name="Next year", starts=self.period.ends + DAY, ends=self.period.ends + 300 * DAY
        )
        draft = YearChange.objects.create(
            author=self.owner,
            source=self.period,
            target=later,
            name=later.name,
            starts=later.starts,
            ends=later.ends,
        )
        self.change(period=later, name="Year to come", starts=later.starts + 5 * DAY)
        draft.refresh_from_db()
        self.assertEqual((draft.name, draft.starts), ("Year to come", later.starts + 5 * DAY))


@override_settings(DEBUG=True)
class HolidayTests(CorrectionData, TestCase):
    def setUp(self):
        DocumentImport.objects.filter(kind="timetable").update(status="withdrawn")
        document = self.timetable(self.a)
        self.tuesday = MONDAY + DAY
        for subject, day in (("Maths", MONDAY), ("Physics", self.tuesday), ("Biology", self.tuesday)):
            self.add_class(document, self.a, subject, day, "10:00", "11:00")

    def save(self, user=None, status=200, **extra):
        values = {"name": "Holi", "starts": str(self.tuesday), "ends": str(self.tuesday), **extra}
        return self.send(user or self.owner, "academic/holidays", values, status)

    def card(self):
        found = self.read(self.people["a1"], f"my-schedule?week={MONDAY}")["classes"]
        return [s["subject"] for s in found["sessions"]], found["holidays"]

    def test_classes_go_everywhere_on_a_holiday_and_come_back(self):
        holiday = [{"date": str(self.tuesday), "name": "Holi"}]
        self.assertEqual(self.card(), (["Maths", "Physics", "Biology"], []))
        count = self.read(self.owner, f"academic/holiday-classes?starts={self.tuesday}&ends={self.tuesday}")
        self.assertEqual(count, {"classes": 2})
        pk = self.save()["id"]
        self.assertEqual(self.card(), (["Maths"], holiday))
        week = self.read(self.publisher, f"timetables/batch/{self.a.pk}?week={MONDAY}")
        self.assertEqual(([s["subject"] for s in week["sessions"]], week["holidays"]), (["Maths"], holiday))
        day = self.read(self.publisher, f"timetables/day?date={self.tuesday}")
        self.assertEqual((day["sessions"], day["holiday"]), ([], "Holi"))
        self.assertIsNone(self.read(self.publisher, f"timetables/day?date={MONDAY}")["holiday"])
        with patch("django.utils.timezone.now", return_value=documents.at(self.tuesday, "08:00")):
            classes = self.student()["classes"]
            self.assertEqual((classes["holiday"], classes["sessions"]), ("Holi", []))
            staff = self.for_staff(self.owner)["today"]
            self.assertEqual((staff["holiday"], staff["classes"]), ("Holi", 0))
        # Moved to Monday, then removed.
        self.save(holiday=pk, starts=str(MONDAY), ends=str(MONDAY))
        self.assertEqual(self.card()[0], ["Physics", "Biology"])
        removed = self.send(self.owner, "academic/holiday-remove", {"holiday": pk})
        self.assertEqual(removed, {"id": pk})
        self.assertEqual(self.card(), (["Maths", "Physics", "Biology"], []))
        self.assertEqual(
            list(
                Audit.objects.filter(action__startswith="academic.holiday")
                .order_by("pk")
                .values_list("action", flat=True)
            ),
            ["academic.holiday.create", "academic.holiday.change", "academic.holiday.remove"],
        )

    def test_exams_and_meetings_stay_on_a_holiday(self):
        self.save()
        self.create_meeting = Meeting.objects.create(
            title="Holiday call",
            area=Area.objects.get(scope__batch=self.a, category__name="General"),
            organizer=self.owner,
            audience_keys=[f"batch:{self.a.pk}"],
            starts=documents.at(self.tuesday, "17:00"),
        )
        with patch("django.utils.timezone.now", return_value=documents.at(self.tuesday, "08:00")):
            self.assertEqual([m["title"] for m in self.student()["meetings"]], ["Holiday call"])

    def test_students_are_told_only_when_staff_choose_it_and_may_publish(self):
        self.save()
        self.assertFalse(Revision.objects.filter(title__startswith="Holiday:").exists())
        self.save(name="Break", starts=str(MONDAY + 7 * DAY), ends=str(MONDAY + 9 * DAY), tell=True)
        post = Revision.objects.get(title="Holiday: Break")
        self.assertEqual((post.state, post.icon, post.item.kind), ("published", "holiday", "general"))
        self.assertEqual(
            post.body, "There are no classes from Monday 8 February 2027 to Wednesday 10 February 2027."
        )
        self.assertTrue(post.recipients.filter(user=self.people["y1"]).exists())
        setup = self.staff("setup", ["academic.manage"])
        self.assertFalse(self.read(setup, "academic")["can_announce"])
        self.assertTrue(self.read(self.owner, "academic")["can_announce"])
        self.save(setup, 403, name="Extra", starts="2027-03-01", ends="2027-03-01", tell=True)
        self.assertFalse(Holiday.objects.filter(name="Extra").exists())
        self.save(setup, name="Extra", starts="2027-03-01", ends="2027-03-01")

    def test_the_announcement_follows_the_holiday(self):
        first, moved = MONDAY + 7 * DAY, MONDAY + 8 * DAY
        pk = self.save(name="Break", starts=str(first), ends=str(first), tell=True)["id"]
        item = Holiday.objects.get(pk=pk).post
        told = Revision.objects.get(item=item)
        self.assertEqual([h["told"] for h in self.read(self.owner, "academic")["holidays"]], [True])
        # Staff added a line of their own, which stays.
        extra = publishing.new_version(
            self.owner,
            {"title": told.title, "body": f"{told.body}\n\nThe library is open.", "summary": told.summary},
            item,
        )
        publishing.transition(self.owner, extra, "publish")
        self.save(holiday=pk, name="Break", starts=str(first), ends=str(first))
        self.assertEqual(item.revisions.count(), 2)  # Nothing changed, so nobody hears about it.
        self.save(holiday=pk, name="Spring break", starts=str(moved), ends=str(moved))
        post = self.read(None, f"public/posts/{item.pk}")
        line = "There are no classes on Tuesday 9 February 2027."
        self.assertEqual(
            (post["title"], post["body"]), ("Holiday: Spring break", f"{line}\n\nThe library is open.")
        )
        current = publishing.operative(item)
        self.assertEqual(current.summary, f"The dates changed. {line}")
        self.assertEqual(
            set(current.recipients.values_list("user", flat=True)),
            set(told.recipients.values_list("user", flat=True)),
        )
        # Whoever may not publish it cannot leave the announcement behind with the wrong days.
        setup = self.staff("setup", ["academic.manage"])
        self.save(setup, 403, holiday=pk, name="Other")
        self.send(setup, "academic/holiday-remove", {"holiday": pk}, 403)
        self.send(self.owner, "academic/holiday-remove", {"holiday": pk})
        self.assertEqual(self.client_for().get(f"/api/public/posts/{item.pk}").status_code, 404)
        # Two people pressed Remove: the second changes nothing.
        with patch(
            "rest_framework.serializers.PrimaryKeyRelatedField.to_internal_value", return_value=Holiday(pk=pk)
        ):
            self.send(self.owner, "academic/holiday-remove", {"holiday": pk})
            self.save(status=400, holiday=pk)
        self.assertEqual(Audit.objects.filter(action="academic.holiday.remove").count(), 1)

    def test_an_announcement_that_no_longer_fits_its_holiday_is_not_put_back(self):
        day = lambda number: str(MONDAY + number * DAY)  # noqa: E731
        pk = self.save(name="Break", starts=day(7), ends=day(7), tell=True)["id"]
        item = Holiday.objects.get(pk=pk).post
        # Staff wrote it in their own words, which does not matter.
        own = {"title": "Rest", "body": "Enjoy the free day.", "summary": "A free day"}
        extra = publishing.new_version(self.owner, own, item)
        publishing.transition(self.owner, extra, "publish")
        down, back = f"posts/{item.pk}/take-down", f"posts/{item.pk}/put-back"
        self.send(self.owner, down, {"reason": "Wrong"})
        for name, number in (("Break", 8), ("Spring", 7)):
            self.save(holiday=pk, name=name, starts=day(number), ends=day(number))
            self.refused(self.owner, back, {}, "another name or other days")
        # It fits again, and then follows the next change.
        self.save(holiday=pk, name="Break", starts=day(7), ends=day(7))
        self.send(self.owner, back)
        self.save(holiday=pk, name="Break", starts=day(9), ends=day(9))
        self.send(self.owner, down, {"reason": "Wrong"})
        self.send(self.owner, back)
        self.send(self.owner, "academic/holiday-remove", {"holiday": pk})
        self.refused(self.owner, back, {}, "was removed")
        self.assertEqual(self.client_for().get(f"/api/public/posts/{item.pk}").status_code, 404)

    def test_a_changed_holiday_keeps_what_its_announcement_asks(self):
        day = lambda number: str(MONDAY + number * DAY)  # noqa: E731
        pk = self.save(name="Break", starts=day(7), ends=day(7), tell=True)["id"]
        item = Holiday.objects.get(pk=pk).post
        topic, moved = (publishing.create_announcement_topic(self.owner, name) for name in ("Fun", "Rules"))
        poll = Poll.objects.create(
            title="Trip?",
            options=["Yes", "No"],
            area=item.area,
            author=self.owner,
            deadline=timezone.now() + DAY,
        )
        told = publishing.operative(item)
        asks = {"question": "Do you stay?", "options": ["Yes", "No"], "acknowledgement": True}
        extra = publishing.new_version(
            self.owner,
            {
                "title": told.title,
                "body": told.body,
                "summary": told.summary,
                "topics": [topic.slug, moved.slug],
                "deadline": timezone.now() + 2 * DAY,
                "mandatory": True,
                "mandatory_reason": "Hostel",
                **asks,
            },
            item,
        )
        publishing.transition(self.owner, extra, "publish")
        # A poll that is open, and a category that moved to policies.
        Revision.objects.filter(pk=extra.pk).update(poll=poll)
        self.send(self.owner, f"announcement-topics/{moved.slug}", {"label": "Rules", "usage": "policies"})
        chief = self.staff(
            "no.mandatory", ["academic.manage", "content.general.write", "content.general.publish"]
        )
        for user, number, later, kept in (
            (self.owner, 8, 0.01, (True, extra.deadline, poll.pk)),
            (chief, 9, 1.5, (False, extra.deadline, None)),
            (self.owner, 10, 3, (False, None, None)),
        ):
            with patch("django.utils.timezone.now", return_value=timezone.now() + later * DAY):
                self.save(user, holiday=pk, name="Break", starts=day(number), ends=day(number))
                now = publishing.operative(item)
            self.assertEqual((now.mandatory, now.deadline, now.poll_id), kept)
            self.assertEqual({name: getattr(now, name) for name in asks}, asks)
            self.assertEqual(now.topics, [topic.slug])
        # The category is gone altogether.
        AnnouncementTopic.objects.filter(slug=topic.slug).delete()
        self.save(holiday=pk, name="Long break", starts=day(10), ends=day(10))
        self.assertEqual(publishing.operative(item).topics, [])

    def test_a_text_planned_for_later_does_not_bring_the_old_days_back(self):
        first, moved = MONDAY + 7 * DAY, MONDAY + 8 * DAY
        pk = self.save(name="Break", starts=str(first), ends=str(first), tell=True)["id"]
        item = Holiday.objects.get(pk=pk).post
        told = publishing.operative(item)
        planned = publishing.new_version(
            self.owner,
            {
                "title": told.title,
                "body": f"{told.body}\n\nThe library is open.",
                "summary": told.summary,
                "effective_at": timezone.now() + DAY,
            },
            item,
        )
        publishing.transition(self.owner, planned, "publish")
        self.save(holiday=pk, name="Break", starts=str(moved), ends=str(moved))
        for at in (timezone.now(), timezone.now() + 2 * DAY):
            self.assertEqual(
                publishing.operative(item, at).body,
                "There are no classes on Tuesday 9 February 2027.\n\nThe library is open.",
            )
        self.assertFalse(planned.recipients.exists())

    def test_a_holiday_that_is_over_is_not_announced(self):
        past = documents.today() - 3 * DAY
        self.assertIn(
            "is over", json.dumps(self.save(status=400, starts=str(past), ends=str(past), tell=True))
        )
        ahead = documents.today() + 3 * DAY
        pk = self.save(starts=str(ahead), ends=str(ahead), tell=True)["id"]
        item = Holiday.objects.get(pk=pk).post
        with patch("portal.academic.today", return_value=ahead + DAY):
            self.save(holiday=pk, name="Festival", starts=str(ahead), ends=str(ahead))
        item.refresh_from_db()
        self.assertEqual((item.revisions.count(), item.withdrawn), (1, False))
        self.save(holiday=pk, starts=str(past), ends=str(past))
        item.refresh_from_db()
        self.assertEqual((item.revisions.count(), item.withdrawn), (1, True))
        # The announcement is down already, so the holiday can go without it.
        self.send(self.staff("setup", ["academic.manage"]), "academic/holiday-remove", {"holiday": pk})

    def test_wrong_holidays_and_people_without_permission_are_refused(self):
        self.save(status=400, ends=str(MONDAY))
        self.save(status=400, ends=str(MONDAY + 200 * DAY))
        self.save(status=400, name="")
        pk = self.save()["id"]
        self.assertIn("Holi is already", json.dumps(self.save(status=400, name="Again")))
        for user in (self.people["a1"], self.publisher):
            self.save(user, 403, name="Mine", starts="2027-04-01", ends="2027-04-01")
            self.send(user, "academic/holiday-remove", {"holiday": pk}, 403)
            self.read(user, "academic/holiday-classes?starts=2027-04-01&ends=2027-04-01", 403)

    def test_a_new_timetable_is_compared_with_the_classes_a_holiday_hides(self):
        """Publishing the same classes again tells nobody, also while one of them is on a holiday."""
        self.save()
        found = documents.classes(MONDAY, 7, [self.a.pk], [], on_holidays=True)
        self.assertEqual(len(found), 3)
        self.assertEqual(len(documents.classes(MONDAY, 7, [self.a.pk], [])), 1)

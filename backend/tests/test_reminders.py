"""Reminders: the right students, once a day, on schedule, and only while they are still needed."""

import threading
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.db import connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from portal import academic, access, emails, post_requests, publishing, reminders, reports
from portal.models import (
    ContentItem,
    Membership,
    Outbox,
    Preference,
    Recipient,
    Reminder,
    Revision,
)

from test_reports import ReportData


@override_settings(DEBUG=True)
class ReminderTests(ReportData, TestCase):
    def setUp(self):
        Revision.objects.filter(acknowledgement=True).update(acknowledgement=False)
        # Midday in the college's timezone, so a few hours either way stay on the same day.
        noon = datetime.now(reports.zone()).replace(hour=12, minute=0, second=0, microsecond=0)
        self.now = noon

    def at(self, days=0, hours=0):
        """Run something as if it were another moment."""
        return patch("django.utils.timezone.now", return_value=self.now + timedelta(days=days, hours=hours))

    def ids(self, post, *names):
        return list(
            Recipient.objects.filter(revision=post, user__in=[self.people[n] for n in names]).values_list(
                "pk", flat=True
            )
        )

    def remind(self, user, post, ids, note="", status=200):
        response = self.client_for(user).post(
            "/api/reports/remind",
            {"revision_id": post.pk, "recipient_ids": ids, "note": note},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def run_daily(self, days=0, hours=0):
        with self.at(days, hours):
            return reminders.queue_automatic()

    def test_a_post_with_a_problem_does_not_stop_the_reminders_of_the_others(self):
        broken, fine = self.publish("Broken", deadline=1), self.publish("Fine", deadline=1)
        Revision.objects.filter(pk=broken.pk).update(deadline=datetime(9999, 12, 31, 23, tzinfo=UTC))
        with self.assertLogs("portal.reminders") as log:
            self.run_daily()
        self.assertEqual(
            log.output, [f"ERROR:portal.reminders:Reminders for version {broken.pk} failed: OverflowError"]
        )
        self.assertTrue(Reminder.objects.filter(revision=fine).exists())
        self.assertFalse(Reminder.objects.filter(revision=broken).exists())

    def test_what_changes_while_the_round_waits_for_its_turn_counts(self):
        post = self.publish(deadline=1)
        withdrawn, fixed = self.publish("Withdrawn", deadline=1), self.publish("Fixed", deadline=1)
        lock, waited, clock = access.lock_portal, [], timezone.now

        def changed():
            """Others had the portal until now."""
            if not waited:
                waited.append(True)
                post_requests.stamp(self.people["a1"], post, "confirm")
                ContentItem.objects.filter(pk=withdrawn.item_id).update(withdrawn=True)
                # The clock of the round stands before these posts and roles were saved.
                with patch.object(timezone, "now", clock):
                    draft = publishing.write_revision(
                        self.publisher,
                        {
                            "title": "Fixed",
                            "body": "New.",
                            "summary": "New.",
                            "acknowledgement": True,
                            "deadline": fixed.deadline,
                        },
                        fixed.item,
                    )
                    publishing.transition(self.publisher, draft, "publish", tell=False)
            return lock()

        with patch.object(access, "lock_portal", changed):
            self.run_daily()
        self.assertTrue(waited)
        first, second = Reminder.objects.order_by("pk")
        self.assertEqual((first.revision_id, second.revision.item_id), (post.pk, fixed.item_id))
        self.assertGreater(second.revision.number, fixed.number)
        names = set(first.recipients.values_list("user__username", flat=True))
        self.assertTrue("syn.a2" in names and "syn.a1" not in names)
        self.assertEqual(self.run_daily(hours=1), 0)

    def test_staff_remind_only_students_who_still_miss_it(self):
        post = self.publish()
        self.set(post, "a1", opened_at=self.now, acknowledged_at=self.now)
        self.set(post, "a2", exempt_reason="On leave")
        self.set(post, "a3", opened_at=self.now)
        User.objects.filter(pk=self.people["a4"].pk).update(is_active=False)
        result = self.remind(
            self.publisher, post, self.ids(post, "a1", "a2", "a3", "a4", "a5"), "Closing tomorrow"
        )
        self.assertEqual(result, {"reminded": 2, "left_out": 3})
        reminder = Reminder.objects.get()
        self.assertEqual({r.user for r in reminder.recipients.all()}, {self.people["a3"], self.people["a5"]})
        self.assertEqual(Outbox.objects.filter(reason=f"reminder:{reminder.pk}").count(), 2)
        self.assertEqual((reminder.kind, reminder.sent_by), ("staff", self.publisher))

    def test_once_a_day_across_staff_and_automatic_reminders(self):
        post = self.publish(deadline=1)
        one = self.ids(post, "a5")
        self.remind(self.publisher, post, one)
        self.remind(self.owner, post, one, status=400)
        rows = self.read(self.owner, f"reports/posts/{post.item_id}")["recipients"]
        row = next(r for r in rows if r["id"] == one[0])
        self.assertEqual((row["can_remind"], row["blocked"]), (False, "Already reminded today"))
        self.run_daily()
        self.assertEqual(Reminder.objects.filter(recipients__in=one).count(), 1)
        with self.at(days=1):
            self.remind(self.owner, post, one)

    def test_reminding_needs_report_and_publish_rights_for_every_student(self):
        post = self.publish()
        scope = academic.batch_areas(self.a)
        both = self.staff("both", ["content.reports", "content.publish"], scope)
        reader = self.staff("reader", ["content.reports"], scope)
        sender = self.staff("sender", ["content.publish"])
        self.remind(both, post, self.ids(post, "a1", "b1"), status=403)
        self.assertFalse(Reminder.objects.exists())
        for user in (reader, sender, self.people["a1"], None):
            self.remind(user, post, self.ids(post, "a1"), status=403)
        self.remind(both, post, self.ids(post, "a1"))
        other = self.publish("Other")
        self.remind(self.owner, post, self.ids(other, "a2"), status=403)
        report = self.read(reader, f"reports/posts/{post.item_id}")
        self.assertFalse(report["can_remind"] or any(r["can_remind"] for r in report["recipients"]))

    def test_bad_requests_are_refused(self):
        post = self.publish()
        ids = self.ids(post, "a1")
        for bad in ([], "all", [True], ["1"], [1.5]):
            self.remind(self.owner, post, bad, status=400)
        self.remind(self.owner, post, ids, note="x" * 301, status=400)
        self.remind(self.owner, post, ids, note=["x"], status=400)
        self.assertFalse(Reminder.objects.exists())

    def test_replaced_and_withdrawn_posts_are_never_reminded(self):
        old = self.publish("Versioned", days=20, deadline=1)
        new = publishing.write_revision(
            self.publisher,
            {
                "title": "Versioned",
                "body": "New",
                "summary": "New",
                "effective_at": self.now - timedelta(days=3),
            },
            old.item,
        )
        publishing.transition(self.publisher, new, "publish")
        self.remind(self.owner, old, self.ids(old, "a1"), status=400)
        self.assertEqual(self.run_daily(), 0)
        ContentItem.objects.filter(pk=old.item_id).update(withdrawn=True)
        self.remind(self.owner, new, self.ids(new, "a1"), status=400)

    def test_students_who_are_away_or_gone_hear_nothing_until_they_are_back(self):
        post = self.publish(days=8)
        for name, status in (("a1", "withdraw"), ("a2", "graduate"), ("a3", "leave"), ("a4", "repeat")):
            Membership.objects.filter(student__user=self.people[name]).update(status=status)
        rows = self.read(self.owner, f"reports/posts/{post.item_id}")["recipients"]
        blocked = {r["name"]: r["blocked"] for r in rows if not r["can_remind"]}
        self.assertEqual(set(blocked), {"Syn A1", "Syn A2", "Syn A3"})
        self.assertEqual(set(blocked.values()), {"Is not studying at the moment"})
        self.remind(self.owner, post, self.ids(post, "a1", "a2", "a3"), status=400)
        self.assertEqual(self.run_daily(), 7)
        # Whoever leaves before a waiting reminder goes out does not get it either.
        recipient = Recipient.objects.get(revision=post, user=self.people["a5"])
        with self.at():
            self.assertTrue(reminders.still_needed(recipient, self.now))
            Membership.objects.filter(student__user=recipient.user).update(ends=self.now)
            self.assertFalse(reminders.still_needed(recipient, self.now))
        Membership.objects.filter(student__user=self.people["a3"]).update(status="active")
        self.assertEqual(self.run_daily(1), 1)

    def test_turning_a_category_off_stops_its_reminders_except_for_mandatory_posts(self):
        post = self.publish(days=8)
        required = self.publish("Required", days=8, mandatory=True, mandatory_reason="Safety")
        me = self.people["a1"]
        choice = {"category_id": post.item.area.category_id, "inbox": False, "email": False}
        self.client_for(me).post("/api/preferences", choice, content_type="application/json")
        rows = self.read(self.owner, f"reports/posts/{post.item_id}")["recipients"]
        self.assertEqual(
            [r["blocked"] for r in rows if r["user_id"] == me.pk], ["Has turned off these notices"]
        )
        refused = self.remind(self.owner, post, self.ids(post, "a1"), status=400)
        self.assertIn("turned off these notices", refused["detail"][0])
        self.run_daily()
        self.assertEqual([r.revision for r in Reminder.objects.filter(recipients__user=me)], [required])

    def test_deadline_reminders_go_out_the_day_before_and_once_after(self):
        post = self.publish(days=5, deadline=3)
        self.set(post, "a1", opened_at=self.now, acknowledged_at=self.now)
        sent = [self.run_daily(day) for day in range(8)]
        # Day 3 is the deadline itself, day 4 the day after. Nobody hears twice from one kind.
        self.assertEqual(sent, [0, 0, 9, 0, 9, 0, 0, 0])
        self.assertEqual(
            list(Reminder.objects.order_by("at").values_list("kind", flat=True)), ["due", "late"]
        )
        self.assertEqual(self.run_daily(2, 3), 0)

    def test_a_missed_day_is_caught_up_and_a_new_post_is_left_alone(self):
        late = self.publish("Late", days=9, deadline=-3)
        fresh = self.publish("Fresh", days=0, deadline=1)
        self.assertEqual(self.run_daily(), 10)
        self.assertEqual(Reminder.objects.get().revision, late)
        self.assertFalse(fresh.reminders.exists())

    def test_posts_without_a_deadline_are_weekly(self):
        self.publish(days=0)
        sent = [day for day in range(16) if self.run_daily(day)]
        self.assertEqual(sent, [7, 14])

    def test_the_week_counts_in_days_when_the_job_starts_a_little_earlier(self):
        self.publish(days=0)
        sent = [day for day in range(16) if self.run_daily(day, hours=-2 if day % 2 else 0)]
        self.assertEqual(sent, [7, 14])

    def test_a_staff_reminder_restarts_the_week_and_plain_posts_are_never_automatic(self):
        post = self.publish(days=0)
        self.publish("Plain", ack=False, days=8)
        with self.at(days=5):
            self.remind(self.owner, post, self.ids(post, "a1"))
        self.run_daily(7)
        self.assertEqual(Reminder.objects.filter(kind="weekly").get().recipients.count(), 9)
        self.assertEqual(self.run_daily(12), 1)

    def test_email_choices_are_respected_unless_the_post_is_mandatory(self):
        post = self.publish()
        category = post.item.area.category
        Preference.objects.create(user=self.people["a1"], category=category, email=False)
        Preference.objects.create(user=self.people["a2"], category=category, email=False, inbox=False)
        self.set(post, "a2", inbox=False)
        result = self.remind(self.owner, post, self.ids(post, "a1", "a2", "a3"))
        self.assertEqual(result, {"reminded": 2, "left_out": 1})
        emailed = set(
            Outbox.objects.filter(reason__startswith="reminder:").values_list("recipient__user", flat=True)
        )
        self.assertEqual(emailed, {self.people["a3"].pk})
        required = self.publish("Required", mandatory=True, mandatory_reason="Safety")
        self.remind(self.owner, required, self.ids(required, "a1", "a2"))
        self.assertEqual(
            Outbox.objects.filter(recipient__revision=required, reason__startswith="reminder:").count(), 2
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_emails_carry_the_note_and_skip_students_who_finished(self):
        post = self.publish(deadline=2)
        self.remind(self.owner, post, self.ids(post, "a1", "a2"), "Bring your ID")
        self.set(post, "a2", acknowledged_at=self.now)
        Outbox.objects.filter(reason="publication").delete()
        call_command("deliver_notifications", verbosity=0)
        self.assertEqual([m.to for m in mail.outbox], [["a1@example.invalid"]])
        message = mail.outbox[0]
        self.assertEqual(message.subject, "Reminder: Notice")
        link = emails.address(f"/?post={post.item_id}")
        self.assertEqual(
            message.body, f"Bring your ID\n\nRead and confirm by {emails.when(post.deadline)}:\n{link}"
        )
        skipped = Outbox.objects.get(recipient__user=self.people["a2"], reason__startswith="reminder:")
        self.assertEqual((skipped.status, skipped.attempts), ("skipped", 0))

    def test_a_reminder_is_new_in_the_inbox_until_it_is_read(self):
        post = self.publish("Older", days=9)
        self.publish("Newer", ack=False, days=1)
        student = self.people["a1"]
        Recipient.objects.filter(user=student).update(read_at=timezone.now())
        rows = self.read(student, "inbox")
        self.assertEqual((rows[0]["title"], any(r["unread"] for r in rows)), ("Newer", False))
        self.remind(self.owner, post, self.ids(post, "a1"), "Please confirm")
        rows = self.read(student, "inbox")
        self.assertEqual((rows[0]["title"], rows[0]["reminder_note"]), ("Older", "Please confirm"))
        self.assertEqual([r["title"] for r in rows if r["unread"]], ["Older"])
        self.client_for(student).post(f"/api/revisions/{post.pk}/open", {}, content_type="application/json")
        rows = self.read(student, "inbox")
        self.assertEqual((rows[0]["title"], rows[0]["unread"]), ("Older", False))
        self.assertTrue(all("reminded_at" not in r for r in rows[1:]))
        self.assertNotIn("reminded_at", self.read(self.people["a2"], "inbox")[0])
        self.set(post, "a1", acknowledged_at=timezone.now())
        self.assertFalse(any("reminded_at" in r for r in self.read(student, "inbox")))

    def test_the_report_shows_what_happened_after_a_reminder(self):
        post = self.publish()
        self.remind(self.owner, post, self.ids(post, "a1", "a2", "b1"))
        reminder = Reminder.objects.get()
        self.set(post, "a1", opened_at=reminder.at + timedelta(minutes=5))
        self.set(
            post,
            "a2",
            opened_at=reminder.at - timedelta(minutes=5),
            acknowledged_at=reminder.at + timedelta(1),
        )
        entry = self.read(self.owner, f"reports/posts/{post.item_id}")["reminders"][0]
        self.assertEqual((entry["students"], entry["opened_after"], entry["done_after"]), (3, 1, 1))
        mentor = self.staff("mentor", ["content.reports"], academic.batch_areas(self.b))
        entry = self.read(mentor, f"reports/posts/{post.item_id}")["reminders"][0]
        self.assertEqual((entry["students"], entry["opened_after"]), (1, 0))


@override_settings(DEBUG=True)
class ReminderRaceTests(TransactionTestCase):
    def test_two_people_reminding_at_once_send_one_reminder(self):
        if connection.vendor != "postgresql":
            self.skipTest("Needs PostgreSQL row locks.")
        call_command("seed_demo", no_credentials=True, verbosity=0)
        revision = Revision.objects.filter(acknowledgement=True, recipients__isnull=False).first()
        ids = list(revision.recipients.values_list("pk", flat=True))
        users = [User.objects.get(username=name) for name in ("owner", "publisher")]
        gate, results = threading.Barrier(2), []

        def go(user):
            try:
                gate.wait()
                results.append(reminders.remind(user, revision.pk, ids, "")["reminded"])
            except Exception as error:
                results.append(type(error).__name__)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=go, args=(user,)) for user in users]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(map(str, results)), [str(len(ids)), "ValidationError"])
        self.assertEqual(Reminder.objects.count(), 1)

    def test_the_daily_round_never_holds_up_the_whole_portal(self):
        """Others save while the posts are looked through, and two rounds at once send one reminder each."""
        call_command("seed_demo", no_credentials=True, verbosity=0)
        publisher, now = User.objects.get(username="publisher"), timezone.now()
        for title in ("First", "Second"):
            fields = {"audience": ["college"], "kind": "general", "title": title, "body": "Text."}
            fields |= {"acknowledgement": True, "deadline": now + timedelta(hours=20)}
            post = publishing.write_revision(
                publisher, {**fields, "summary": "Text.", "effective_at": now - timedelta(days=3)}
            )
            publishing.transition(publisher, post, "publish")
            Revision.objects.filter(pk=post.pk).update(published_at=now - timedelta(days=3))
        look, looked, saved = reminders._due, [], []

        def save():
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '3s'")
                    access.lock_portal()
                    saved.append(True)
            finally:
                connections.close_all()

        def due(revision, *args):
            if not connection.in_atomic_block or revision.pk not in looked:
                looked.append(revision.pk)
                other = threading.Thread(target=save)
                other.start()
                other.join()
            return look(revision, *args)

        with patch.object(reminders, "_due", due):
            reminders.queue_automatic()
        self.assertEqual((len(saved), len(set(looked))), (len(looked), len(looked)))
        sent = Reminder.objects.filter(revision__title__in=["First", "Second"])
        self.assertEqual(sent.count(), 2)
        Reminder.objects.all().delete()
        gate = threading.Barrier(2)

        def round():
            try:
                gate.wait()
                reminders.queue_automatic()
            finally:
                connections.close_all()

        threads = [threading.Thread(target=round) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sent.count(), 2)

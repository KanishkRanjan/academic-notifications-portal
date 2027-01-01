"""The timer behind the background jobs."""

import os
import signal
from itertools import chain, repeat
from datetime import datetime, timezone
from unittest.mock import patch

from django.core.management import call_command
from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from portal import google_calendar, onboarding
from portal.management.commands import run_jobs
from portal.models import AccountMail, Batch, CalendarEvent, DeliveryAttempt, LabGroup, Outbox

from test_reports import ReportData

OFTEN = [name for name, _ in run_jobs.OFTEN]
DAILY = [name for name, _ in run_jobs.DAILY]


@override_settings(ACADEMIC_TIME_ZONE="Asia/Kolkata")
class JobTests(SimpleTestCase):
    def setUp(self):
        self.ran, self.hour = [], 6
        for target, stand_in in (
            ("call_command", lambda name, **options: self.job(name)),
            ("close_old_connections", lambda: None),
            ("timezone.now", lambda: datetime(2026, 12, 23, self.hour, tzinfo=timezone.utc)),
        ):
            patcher = patch(f"portal.management.commands.run_jobs.{target}", stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def job(self, name):
        self.ran.append(name)

    def test_reminders_wait_for_the_morning_at_the_college(self):
        self.hour = 1  # 06:30 in India
        call_command("run_jobs")
        self.assertEqual(self.ran, OFTEN)
        self.ran.clear()
        self.hour = 2  # 07:30
        call_command("run_jobs")
        self.assertEqual(self.ran, DAILY + OFTEN)

    def test_a_job_with_a_problem_does_not_hold_up_the_others(self):
        def job(name):
            self.ran.append(name)
            if name == "deliver_notifications":
                raise ValueError("a1@example.invalid")

        self.job = job
        with self.assertLogs("portal.management.commands.run_jobs") as log:
            call_command("run_jobs")
        self.assertEqual(self.ran, DAILY + OFTEN)
        self.assertEqual(len(log.output), 1)
        self.assertIn("deliver_notifications failed: ValueError", log.output[0])
        self.assertNotIn("a1@", log.output[0])

    def test_it_repeats_does_the_daily_jobs_once_and_stops_when_asked(self):
        def job(name):
            self.ran.append(name)
            if self.ran.count("process_meet_jobs") == 2:
                os.kill(os.getpid(), signal.SIGTERM)

        self.job = job
        before = signal.getsignal(signal.SIGTERM)
        with patch("portal.management.commands.run_jobs.time.sleep"):
            call_command("run_jobs", "--watch", "--interval", "1")
        self.assertEqual(self.ran, DAILY + OFTEN + OFTEN)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_a_daily_job_that_failed_is_tried_again_until_it_worked(self):
        away = [True, True]

        def job(name):
            self.ran.append(name)
            if name == "queue_reminders" and away:
                away.pop()
                raise ConnectionError
            if self.ran.count("process_meet_jobs") == 4:
                os.kill(os.getpid(), signal.SIGTERM)

        self.job = job
        with (
            patch("portal.management.commands.run_jobs.time.sleep"),
            self.assertLogs("portal.management.commands.run_jobs"),
        ):
            call_command("run_jobs", "--watch", "--interval", "1")
        self.assertEqual(self.ran.count("queue_reminders"), 3)
        self.assertEqual(self.ran.count("clearsessions"), 1)


@override_settings(DEBUG=True)
class LongRunTests(ReportData, TestCase):
    """What happens while many notices go out."""

    def setUp(self):
        Outbox.objects.all().delete()
        self.publish()
        self.waiting = Outbox.objects.filter(status="queued", channel="email")
        self.many = self.waiting.count()
        self.assertGreater(self.many, 5)
        self.sent, self.now = [], 1000.0

    def run_jobs(self, during, *options):
        def notice(*args, **kwargs):
            self.sent.append("notice")
            self.now += 10
            during()

        commands = "portal.management.commands"
        with (
            patch(f"{commands}.run_jobs.close_old_connections"),
            patch(f"{commands}.run_jobs.time.monotonic", lambda: self.now),
            patch(f"{commands}.run_jobs.time.sleep"),
            patch(f"{commands}.run_jobs.DAILY", ()),
            patch(f"{commands}.deliver_notifications.send_mail", notice),
            patch(
                f"{commands}.deliver_account_mail.send_mail", lambda *a, **k: self.sent.append("sign-in link")
            ),
        ):
            call_command("run_jobs", *options, verbosity=0)

    def test_a_sign_in_link_does_not_wait_for_the_end(self):
        def ask():
            if len(self.sent) == 1:
                AccountMail.objects.create(
                    user=self.publisher, purpose="reset", credential_stamp=onboarding.stamp(self.publisher)
                )

        self.run_jobs(ask)
        self.assertEqual(self.sent.index("sign-in link"), 2)
        self.assertEqual((len(self.sent), self.waiting.count()), (self.many + 1, 0))

    def test_a_stop_ends_after_the_email_that_is_under_way(self):
        def stop():
            if len(self.sent) == 3:
                os.kill(os.getpid(), signal.SIGTERM)

        self.run_jobs(stop, "--watch")
        self.assertEqual((len(self.sent), self.waiting.count()), (3, self.many - 3))
        self.run_jobs(lambda: None)
        self.assertEqual((len(self.sent), self.waiting.count()), (self.many, 0))

    def test_a_silent_mail_server_is_given_up(self):
        self.assertLessEqual(settings.EMAIL_TIMEOUT, 30)


@override_settings(DEBUG=True)
class NextJobTests(ReportData, TestCase):
    """The next message or event is found without a look at all that were done in earlier years."""

    def plans(self, table, work):
        """How PostgreSQL finds the row that this work takes."""
        # Every table: otherwise the plan also depends on when PostgreSQL last counted the others by itself.
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE")
        with CaptureQueriesContext(connection) as queries:
            work()
        sql = next(q["sql"] for q in queries if f'FROM "{table}"' in q["sql"] and "FOR UPDATE" in q["sql"])
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN " + sql)
            return "\n".join(line for [line] in cursor.fetchall())

    def test_the_next_message(self):
        recipient = self.publish().recipients.first()
        for waiting in (3, 3000):
            with self.subTest(waiting):
                DeliveryAttempt.objects.all().delete()
                Outbox.objects.all().delete()
                for status, count in (("sent", 6000), ("queued", waiting)):
                    Outbox.objects.bulk_create(
                        Outbox(recipient=recipient, reason=f"{status} {n}", status=status)
                        for n in range(count)
                    )
                plan = self.plans(
                    "portal_outbox",
                    lambda: call_command(
                        "deliver_notifications", go_on=chain([True], repeat(False)).__next__, verbosity=0
                    ),
                )
                self.assertIn("next_delivery", plan)
                self.assertNotIn("Sort", plan)

    def test_the_next_calendar_event(self):
        lab = LabGroup.objects.create(batch=Batch.objects.first(), name="Plan")
        for status, count in (("synced", 6000), ("queued", 50)):
            CalendarEvent.objects.bulk_create(
                CalendarEvent(calendar="group", lab_group=lab, status=status) for _ in range(count)
            )
        plan = self.plans("portal_calendarevent", lambda: google_calendar._claim(CalendarEvent))
        self.assertIn("next_event", plan)

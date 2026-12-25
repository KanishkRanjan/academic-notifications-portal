"""The timer behind the background jobs."""

import os
import signal
from datetime import datetime, timezone
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

from portal.management.commands import run_jobs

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

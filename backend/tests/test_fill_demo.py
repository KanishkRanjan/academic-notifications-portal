"""The larger demo: one student who signs in finds something on every page, and nobody gets email."""

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from portal import overview
from portal.management.commands import seed_demo
from portal.models import AcademicPeriod, Form, Meeting, Membership, Outbox, Poll, Revision, Seat, Submission


@override_settings(DEBUG=True)
class FillDemoTests(TestCase):
    def test_the_named_student_has_something_everywhere(self):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        failed = Outbox.objects.first()
        Outbox.objects.filter(pk=failed.pk).update(status="failed")
        call_command("fill_demo", student="Guest@adypu.edu.in", name="Guest Person", verbosity=0)
        guest = User.objects.get(email="guest@adypu.edu.in")
        placed = Membership.objects.get(student__user=guest)
        self.assertEqual((placed.batch.name, placed.batch.year.number), ("Hopper 2024", 3))
        seen = overview.read(guest)["student"]
        self.assertEqual({t["type"] for t in seen["tasks"]}, {"post", "form", "poll"})
        self.assertTrue(seen["classes"]["covered"] and seen["meetings"])
        # One talk was divided by batch, and a student is told about their own call only.
        calls = Meeting.objects.exclude(group=None)
        self.assertEqual((calls.count(), calls.values("group").distinct().count()), (2, 1))
        self.assertEqual(calls.filter(audience=guest).count(), 1)
        self.assertEqual(Seat.objects.filter(student__user=guest).count(), 2)
        # Nothing waits for an invented address. One failed email stays, so that staff can see one.
        self.assertEqual(Outbox.objects.get(), failed)
        # Only the invented students answered.
        self.assertFalse(Poll.objects.filter(participation__user=guest).exists())
        with self.assertRaisesMessage(CommandError, "full already"):
            call_command("fill_demo", verbosity=0)

    def test_the_demo_shows_a_post_that_is_overdue(self):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        users = {name: User.objects.get(username=name) for name in ("owner", "publisher", "student")}
        command = seed_demo.Command()
        command.activity(users)
        command.unfinished(users, Form.objects.get(title="Project checkpoint registration"))
        late = Revision.objects.get(title="Confirm your exam registration details")
        self.assertLess(late.deadline, timezone.now())
        self.assertGreater(late.deadline, late.published_at)

    def test_the_demo_can_be_built_on_any_day(self):
        zone = timezone.get_default_timezone()
        for day in ((2027, 5, 31), (2027, 6, 1), (2027, 6, 28), (2027, 7, 2), (2028, 2, 29)):
            with self.subTest(day), transaction.atomic():
                now = datetime(*day, 12, tzinfo=zone)
                with patch("django.utils.timezone.now", return_value=now):
                    call_command("seed_demo", no_credentials=True, verbosity=0)
                    call_command("fill_demo", verbosity=0)
                year = AcademicPeriod.objects.get()
                self.assertTrue(year.starts <= now.date() <= year.ends)
                transaction.set_rollback(True)

    def test_the_demo_is_full_right_after_midnight_of_the_first_day(self):
        now = datetime(2027, 7, 1, 0, 5, tzinfo=ZoneInfo(settings.ACADEMIC_TIME_ZONE))
        with patch("django.utils.timezone.now", return_value=now):
            call_command("seed_demo", no_credentials=True, verbosity=0)
            call_command("fill_demo", verbosity=0)
        self.assertFalse(Membership.objects.filter(starts__gt=now).exists())
        self.assertTrue(Submission.objects.filter(user__username__startswith="student-").exists())

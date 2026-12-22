import importlib
import uuid
from datetime import timedelta
from unittest.mock import patch
from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from portal import publishing, roster
from portal.models import (
    Area,
    Audit,
    Batch,
    Enrolment,
    Membership,
    Offering,
    Recipient,
    RosterCorrection,
    Scope,
    Subject,
)


@override_settings(DEBUG=True)
class RosterCorrectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = User.objects.get(username="owner")
        self.student = User.objects.get(username="student").student
        self.original = Membership.objects.get(student=self.student)
        self.batch = self.original.batch
        self.target = (
            Batch.objects.filter(period=self.batch.period, year=self.batch.year)
            .exclude(pk=self.batch.pk)
            .first()
        )
        self.at = timezone.now() + timedelta(days=2)
        self.client = Client()
        self.client.force_login(self.owner)

    def offering(self, batch, code):
        subject = Subject.objects.create(name=code, code=code)
        offering = Offering.objects.create(subject=subject, period=batch.period)
        offering.batches.add(batch)
        return offering

    def schedule(self, at=None, target=None):
        operation = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": self.student.pk, "batch_id": (target or self.target).pk, "status": "active"}],
            at or self.at,
        )
        roster.confirm(self.owner, operation)
        return Membership.objects.get(roster_operation=operation), operation

    def correction(self, membership, action="cancel", **updates):
        data = {
            "membership_id": membership.pk,
            "action": action,
            "reason": "Correct the synthetic progression plan.",
            **updates,
        }
        return roster.correct_schedule(self.owner, uuid.uuid4(), data)

    def test_cancel_restores_membership_and_subjects_without_changing_recipients(self):
        old_offering = self.offering(self.batch, "OLD")
        new_offering = self.offering(self.target, "NEW")
        Enrolment.objects.create(student=self.student, offering=old_offering, starts=self.original.starts)
        area = Area.objects.get(name="General", scope_id=1)
        notice = publishing.write_revision(
            self.owner,
            {
                "area": area,
                "kind": "general",
                "title": "Before transfer",
                "body": "A persistent notice",
                "summary": "First notice",
            },
        )
        publishing.transition(self.owner, notice, "publish")
        recipients = list(Recipient.objects.filter(revision=notice).values_list("pk", "user_id", "batch_id"))
        scheduled, operation = self.schedule()
        correction = self.correction(scheduled)
        scheduled.refresh_from_db()
        self.original.refresh_from_db()
        self.assertIsNotNone(scheduled.cancelled_at)
        self.assertIsNone(self.original.ends)
        self.assertIsNone(correction.replacement_operation)
        self.assertEqual(roster.current_membership(self.student, self.at).pk, self.original.pk)
        scope = Scope.objects.create(offering=old_offering)
        self.assertIn(self.student.user_id, publishing.audience(scope, self.at))
        scope = Scope.objects.create(offering=new_offering)
        self.assertNotIn(self.student.user_id, publishing.audience(scope, self.at))
        self.assertTrue(
            Enrolment.objects.filter(
                student=self.student, offering=new_offering, cancelled_at__isnull=False
            ).exists()
        )
        self.assertEqual(
            recipients,
            list(Recipient.objects.filter(revision=notice).values_list("pk", "user_id", "batch_id")),
        )
        roster.confirm(self.owner, operation)
        self.assertEqual(roster.current_membership(self.student, self.at).pk, self.original.pk)
        self.assertFalse(roster.scheduled(self.owner))
        target_scope = Scope.objects.create(batch=self.target)
        self.assertNotIn(self.student.user_id, publishing.audience(target_scope, self.at))
        history = self.client.get("/api/academic").json()["students"]
        record = next(s for s in history if s["id"] == self.student.pk)
        original_plan = next(m for m in record["history"] if m["id"] == scheduled.pk)
        self.assertIsNotNone(original_plan["cancelled_at"])
        self.assertEqual(original_plan["correction_reason"], correction.request["reason"])

    def test_replace_retains_original_schedule_and_takes_effect_at_same_time(self):
        scheduled, _ = self.schedule()
        result = self.correction(scheduled, "replace", batch_id=self.batch.pk, status="repeat")
        replacement = Membership.objects.get(roster_operation=result.replacement_operation)
        self.assertEqual(replacement.starts, scheduled.starts)
        self.assertEqual(replacement.status, "repeat")
        self.assertEqual(replacement.batch_id, self.batch.pk)
        self.assertEqual(
            roster.current_membership(self.student, self.at - timedelta(microseconds=1)).pk, self.original.pk
        )
        self.assertEqual(roster.current_membership(self.student, self.at).pk, replacement.pk)
        self.assertEqual(len(roster.scheduled(self.owner)), 1)
        self.assertTrue(
            Audit.objects.filter(action="roster.schedule.replace", reason=result.request["reason"]).exists()
        )

    def test_invalid_replacement_rolls_back_cancellation_and_enrolment_changes(self):
        offering = self.offering(self.batch, "STABLE")
        Enrolment.objects.create(student=self.student, offering=offering, starts=self.original.starts)
        scheduled, _ = self.schedule()
        count = Enrolment.objects.count()
        with self.assertRaises(Batch.DoesNotExist):
            self.correction(scheduled, "replace", batch_id=999999, status="repeat")
        scheduled.refresh_from_db()
        self.original.refresh_from_db()
        self.assertIsNone(scheduled.cancelled_at)
        self.assertEqual(self.original.ends, self.at)
        self.assertEqual(Enrolment.objects.count(), count)
        self.assertEqual(RosterCorrection.objects.count(), 0)

    def test_only_pending_changes_can_be_corrected_and_old_preview_expires(self):
        scheduled, _ = self.schedule()
        with patch("django.utils.timezone.now", return_value=self.at):
            with self.assertRaisesMessage(ValidationError, "Only a pending"):
                self.correction(scheduled)
        other = User.objects.get(username="student2").student
        operation = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": other.pk, "batch_id": self.target.pk, "status": "active"}],
            self.at,
        )
        with patch("django.utils.timezone.now", return_value=self.at + timedelta(minutes=6)):
            with self.assertRaisesMessage(ValidationError, "expired"):
                roster.confirm(self.owner, operation)
        self.assertFalse(Membership.objects.filter(roster_operation=operation).exists())

    def test_later_dependent_schedule_must_be_corrected_first(self):
        first, _ = self.schedule()
        second, _ = self.schedule(self.at + timedelta(days=1), self.batch)
        with self.assertRaisesMessage(ValidationError, "later scheduled"):
            self.correction(first)
        self.correction(second)
        self.correction(first)
        self.assertEqual(
            roster.current_membership(self.student, self.at + timedelta(days=2)).pk, self.original.pk
        )

    def test_retry_is_idempotent_and_conflicting_or_stale_requests_fail(self):
        scheduled, _ = self.schedule()
        operation_id = uuid.uuid4()
        payload = {"membership_id": scheduled.pk, "action": "cancel", "reason": "Duplicate delivery test"}
        first = roster.correct_schedule(self.owner, operation_id, payload)
        second = roster.correct_schedule(self.owner, operation_id, payload)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(RosterCorrection.objects.count(), 1)
        with self.assertRaisesMessage(ValidationError, "already used"):
            roster.correct_schedule(self.owner, operation_id, {**payload, "reason": "Different request"})
        with self.assertRaisesMessage(ValidationError, "Only a pending"):
            self.correction(scheduled)

    def test_permission_and_http_boundary_reject_invalid_requests(self):
        scheduled, _ = self.schedule()
        self.client.force_login(User.objects.get(username="publisher"))
        self.assertEqual(self.client.get("/api/roster/scheduled").status_code, 403)
        response = self.client.post("/api/roster/correct", {}, content_type="application/json")
        self.assertEqual(response.status_code, 403)
        with self.assertRaises(PermissionDenied):
            roster.correct_schedule(User.objects.get(username="student"), uuid.uuid4(), {})
        self.client.force_login(self.owner)
        payload = {
            "operation_id": str(uuid.uuid4()),
            "membership_id": scheduled.pk,
            "action": "replace",
            "reason": "",
        }
        self.assertEqual(
            self.client.post("/api/roster/correct", payload, content_type="application/json").status_code, 400
        )
        payload.update(action="cancel", reason="Cancelled after review")
        self.assertEqual(
            self.client.post("/api/roster/correct", payload, content_type="application/json").status_code, 200
        )
        self.assertEqual(
            self.client.post("/api/roster/correct", payload, content_type="application/json").status_code, 200
        )

    def test_correcting_a_schedule_invalidates_an_unconfirmed_dependent_preview(self):
        scheduled, _ = self.schedule()
        preview = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": self.student.pk, "batch_id": self.batch.pk, "status": "active"}],
            self.at + timedelta(days=1),
        )
        self.correction(scheduled)
        with self.assertRaisesMessage(ValidationError, "Roster changed after preview"):
            roster.confirm(self.owner, preview)
        self.assertFalse(Membership.objects.filter(roster_operation=preview).exists())

    def test_upgrade_links_a_confirmed_legacy_membership_to_its_operation(self):
        scheduled, operation = self.schedule()
        Membership.objects.filter(pk=scheduled.pk).update(roster_operation=None)
        migration = importlib.import_module("portal.migrations.0007_scheduled_corrections")
        migration.link_existing_schedules(apps, connection.schema_editor())
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.roster_operation_id, operation.pk)
        self.correction(scheduled)

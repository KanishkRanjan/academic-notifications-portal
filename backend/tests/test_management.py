import tempfile
from datetime import timedelta
from smtplib import SMTPServerDisconnected
from unittest.mock import patch
from pathlib import Path
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from portal.models import (
    Area,
    Assignment,
    Role,
    Scope,
    Recipient,
    Outbox,
    Poll,
    Overwrite,
    Revision,
    DeliveryAttempt,
)
from portal import access, polls


@override_settings(DEBUG=True)
class ManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = User.objects.get(username="owner")
        self.student = User.objects.get(username="student")
        self.client = Client()
        self.client.force_login(self.owner)
        self.recipient = Recipient.objects.filter(revision__acknowledgement=True, user=self.student).first()
        self.area = self.recipient.revision.item.area

    def post(self, route, data):
        return self.client.post("/api/" + route, data, content_type="application/json")

    def delegate(self, permissions, area=None):
        user = User.objects.create_user(username="limited.manager")
        role = Role.objects.create(name="Limited manager", rank=1, capabilities=permissions)
        Assignment.objects.create(
            user=user,
            role=role,
            scope=(area.scope if area else Scope.objects.get(pk=1)),
            assigned_by=self.owner,
            reason="Synthetic reporting scope",
        )
        return user

    def test_management_denies_guests_and_students(self):
        for user in [None, self.student]:
            self.client.logout()
            if user:
                self.client.force_login(user)
            for route in [
                "management",
                f"management/areas?scope={self.area.scope_id}&section={self.area.category.name}",
                "reports/students/" + str(self.student.pk),
            ]:
                self.assertEqual(self.client.get("/api/" + route).status_code, 403)

    def test_scoped_type_reporting_does_not_grant_exports_rules_or_other_reports(self):
        user = self.delegate(["content.policy.reports"], self.area)
        self.client.force_login(user)
        self.assertEqual(self.client.get("/api/management").status_code, 403)
        rows = self.client.get("/api/reports/posts").json()
        self.assertTrue(rows)
        self.assertTrue(all(Revision.objects.get(pk=r["revision_id"]).item.kind == "policy" for r in rows))
        report = self.client.get("/api/reports/posts/" + str(self.recipient.revision.item_id))
        self.assertEqual(report.status_code, 200)
        self.assertFalse(report.json()["can_export"])
        self.assertEqual(
            self.client.get("/api/export/content/" + str(self.recipient.revision_id)).status_code, 403
        )
        self.assertEqual(
            self.client.get(
                f"/api/management/areas?scope={self.area.scope_id}&section={self.area.category.name}"
            ).status_code,
            403,
        )
        personal = self.client.get("/api/reports/students/" + str(self.student.pk)).json()["posts"]
        self.assertEqual({r["title"] for r in personal}, {r["title"] for r in rows})

    def test_invalid_reasons_do_not_partially_mutate_rules_exemptions_or_retries(self):
        category = self.area.category
        row = Outbox.objects.filter(recipient=self.recipient).first()
        row.status = "failed"
        row.save()
        before_rule = category.notification_rule
        for route, data in [
            ("notification-rules", {"category_id": category.pk, "rule": "optional"}),
            ("recipient-exemption", {"recipient_id": self.recipient.pk}),
            ("notification-retry", {"outbox_id": row.pk}),
        ]:
            self.assertEqual(self.post(route, {**data, "reason": " "}).status_code, 400)
        category.refresh_from_db()
        row.refresh_from_db()
        self.recipient.refresh_from_db()
        self.assertEqual(category.notification_rule, before_rule)
        self.assertEqual(row.status, "failed")
        self.assertEqual(self.recipient.exempt_reason, "")

    def test_exemption_and_restore_keep_acknowledgements_and_snapshot(self):
        previous = (self.recipient.user_id, self.recipient.batch_id, self.recipient.acknowledged_at)
        for enabled in [True, False]:
            self.assertEqual(
                self.post(
                    "recipient-exemption",
                    {
                        "recipient_id": self.recipient.pk,
                        "exempt": enabled,
                        "reason": "Reviewed synthetic requirement",
                    },
                ).status_code,
                200,
            )
            self.recipient.refresh_from_db()
            self.assertEqual(bool(self.recipient.exempt_reason), enabled)
            self.assertEqual(
                (self.recipient.user_id, self.recipient.batch_id, self.recipient.acknowledged_at), previous
            )

    def test_failed_email_can_be_retried_through_real_file_transport(self):
        row = Outbox.objects.filter(recipient=self.recipient).first()
        row.attempts = 4
        row.save()
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
            EMAIL_HOST="127.0.0.1",
            EMAIL_PORT=9,
            EMAIL_TIMEOUT=1,
        ):
            # A server that is down is no try. One that ends the connection is.
            call_command("deliver_notifications", verbosity=0)
            row.refresh_from_db()
            self.assertEqual((row.status, row.attempts), ("queued", 4))
            with patch("smtplib.SMTP", side_effect=SMTPServerDisconnected):
                call_command("deliver_notifications", verbosity=0)
        row.refresh_from_db()
        self.assertEqual(row.status, "failed")
        result = self.post(
            "notification-retry", {"outbox_id": row.pk, "reason": "Controlled local transport recovered"}
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            self.post("notification-retry", {"outbox_id": row.pk, "reason": "Duplicate retry"}).status_code,
            400,
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            override_settings(
                EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend", EMAIL_FILE_PATH=directory
            ),
        ):
            call_command("deliver_notifications", verbosity=0)
            self.assertTrue(list(Path(directory).glob("*.log")))
        row.refresh_from_db()
        self.assertEqual(row.status, "sent")
        self.assertTrue(DeliveryAttempt.objects.filter(outbox=row, outcome="failed").exists())
        self.assertTrue(DeliveryAttempt.objects.filter(outbox=row, outcome="sent").exists())

    def test_exemption_stops_a_previously_queued_reminder(self):
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=8)):
            call_command("queue_reminders", verbosity=0)
        reminder = Outbox.objects.get(recipient=self.recipient, reason__startswith="reminder:")
        self.assertEqual(
            self.post(
                "recipient-exemption",
                {"recipient_id": self.recipient.pk, "reason": "Equivalent requirement met"},
            ).status_code,
            200,
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            override_settings(
                EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend", EMAIL_FILE_PATH=directory
            ),
        ):
            call_command("deliver_notifications", verbosity=0)
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, "skipped")
        self.assertEqual(reminder.attempts, 0)
        self.assertTrue(DeliveryAttempt.objects.filter(outbox=reminder, outcome="skipped").exists())

    def test_anonymous_report_contains_participation_but_no_answer_join(self):
        poll = Poll.objects.get(mode="anonymous")
        if not poll.participation_set.filter(user=self.student).exists():
            polls.vote(self.student, poll, 0)
        report = self.client.get("/api/reports/polls/" + str(poll.pk)).json()
        self.assertIn("people", report)
        self.assertNotIn("answers", report)
        self.assertTrue(report["results"]["suppressed"])
        self.assertEqual(report["results"]["counts"], [])
        self.assertTrue(all(p["choice"] is None for p in report["people"]))
        identified = Poll.objects.get(mode="identified")
        polls.vote(self.student, identified, 0)
        report = self.client.get("/api/reports/polls/" + str(identified.pk)).json()
        self.assertEqual([p["choice"] for p in report["people"] if p["finished"]], [0])

    def test_permission_editor_shows_scope_and_sync_preserves_restrictions(self):
        access.set_overwrite(
            self.owner,
            self.area,
            {"allows": [], "denies": ["content.policy.write"], "reason": "Source restriction"},
        )
        data = self.client.get(
            f"/api/management/areas?scope={self.area.scope_id}&section={self.area.category.name}"
        ).json()
        self.assertTrue(data["can_sync"])
        self.assertTrue(data["can_baseline"])
        self.assertNotIn("administrator", data["capabilities"])
        self.assertTrue(data["overwrites"])
        self.assertEqual(
            self.post(
                "area-sync", {"area_id": self.area.pk, "synced": False, "reason": "Independent test area"}
            ).status_code,
            200,
        )
        self.assertTrue(Overwrite.objects.filter(area=self.area, denies=["content.policy.write"]).exists())
        self.assertEqual(
            self.post(
                "overwrites",
                {"area_id": self.area.pk, "allows": [], "denies": [], "reason": "Restore inherited effect"},
            ).status_code,
            200,
        )
        self.assertFalse(Overwrite.objects.filter(area=self.area, role=None, member=None).exists())
        self.assertEqual(
            self.post(
                "area-sync",
                {"area_id": self.area.pk, "synced": True, "reason": "Return to category restrictions"},
            ).status_code,
            200,
        )
        self.area.refresh_from_db()
        self.assertNotIn(
            "content.policy.write",
            access.resolve(User.objects.get(username="publisher"), self.area)["permissions"],
        )

    def test_overrides_offer_only_manageable_sections_and_keep_wide_timetable_rules(self):
        def picked(tree):
            found = {}
            for node in tree:
                if node["id"]:
                    found[node["id"]] = node["sections"]
                found.update(picked(node["children"]))
            return found

        batch = Area.objects.filter(scope__batch__isnull=False, category__name="Examinations").first().scope
        user = self.delegate(["overwrites.manage"], batch.area_set.first())
        self.client.force_login(user)
        tree = picked(self.client.get("/api/management").json()["scope_tree"])
        self.assertEqual(set(tree), {batch.pk})
        self.assertIn("Examinations", tree[batch.pk])
        route = "/api/management/areas?scope={}&section={}"
        self.assertEqual(self.client.get(route.format(batch.pk, "Examinations")).status_code, 200)
        self.assertEqual(self.client.get(route.format(1, "Examinations")).status_code, 403)
        # A Timetable override on a year or the college still covers every batch inside it.
        self.client.force_login(self.owner)
        self.assertIn("Timetable", picked(self.client.get("/api/management").json()["scope_tree"])[1])
        self.assertEqual(self.client.get(route.format(1, "Timetable")).json()["scope"], "College-wide")

    def test_participation_only_manager_cannot_read_identified_answers(self):
        user = self.delegate(["poll.participation"])
        self.client.force_login(user)
        found = self.client.get("/api/reports/forms").json()["polls"]
        self.assertTrue(found)
        for p in found:
            report = self.client.get("/api/reports/polls/" + str(p["id"])).json()
            self.assertIsNone(report["results"])
            self.assertTrue(all(person["choice"] is None for person in report["people"]))

import base64
import io
import uuid
from datetime import date, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from openpyxl import Workbook

from portal.models import (
    AcademicPeriod,
    Batch,
    LabGroup,
    Membership,
    Minor,
    MinorGroup,
    MinorPlacement,
    Student,
)
from portal.roster import current_membership


@override_settings(DEBUG=True)
class StudentGroupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = Client()
        self.owner.force_login(User.objects.get(username="owner"))
        self.student = Student.objects.get(user__username="student")
        self.period = AcademicPeriod.objects.get(starts__year=2026)

    def post(self, action, data, client=None):
        return (client or self.owner).post("/api/" + action, data, content_type="application/json")

    def group(self, **updates):
        return {
            "cohort": self.student.admission_cohort_id,
            "period": self.period.pk,
            "year": 2,
            "strategy": "balanced",
            "batches": [
                {"name": name, "labs": [name + " One", name + " Two"]}
                for name in ["Ramanujan", "Hopper", "Turing"]
            ],
            **updates,
        }

    def test_retired_roster_and_cohort_endpoints_are_unavailable(self):
        for endpoint in [
            "onboarding/preview",
            "onboarding/roster-preview",
            "onboarding/confirm",
            "academic/cohorts",
        ]:
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self.post(endpoint, {}).status_code, 404)

    def test_balances_csv_once_without_changing_existing_students(self):
        old = current_membership(self.student, timezone.now())
        csv = "Name,Email,Roll No.,Batch,Lab group\n"
        csv += "".join(
            f"Student {i},balanced{i}@example.invalid,Demo-{i},Ignored,Ignored\n" for i in range(8)
        )
        draft = self.post("student-groups/preview", self.group(file=csv)).json()
        self.assertEqual(draft["errors"], [])
        self.assertEqual(sorted(group["count"] for group in draft["batches"]), [2, 3, 3])
        self.assertTrue(
            all(abs(group["labs"][0]["count"] - group["labs"][1]["count"]) <= 1 for group in draft["batches"])
        )
        self.assertFalse(Batch.objects.filter(name="Ramanujan").exists())
        confirmation = {"operation_id": draft["id"], "reason": "Verified roster"}
        self.assertEqual(self.post("student-groups/confirm", confirmation).json()["count"], 8)
        self.assertEqual(self.post("student-groups/confirm", confirmation).json()["count"], 8)
        for row in draft["rows"]:
            student = Student.objects.get(registration=row["registration"])
            placement = current_membership(student, timezone.now())
            self.assertFalse(student.user.has_usable_password())
            self.assertEqual((placement.batch.name, placement.lab_group.name), (row["batch"], row["lab"]))
        self.assertEqual(current_membership(self.student, timezone.now()), old)

    def test_imports_excel_with_optional_minor_group_and_leading_zero(self):
        minor = Minor.objects.create(name="Entrepreneurship")
        group = MinorGroup.objects.create(minor=minor, name="E2")
        book = Workbook()
        sheet = book.active
        sheet.append(["Name", "Email", "Roll No.", "Batch", "Lab group", "Minor", "Minor group"])
        sheet.append(
            ["Example", "excel@example.invalid", 247, "Hopper", "Hopper Two", minor.name, group.name]
        )
        sheet["C2"].number_format = "000000"
        file = io.BytesIO()
        book.save(file)
        params = self.group(
            strategy="file", file_type="xlsx", file=base64.b64encode(file.getvalue()).decode()
        )
        denied = self.post("student-groups/preview", {**params, "year": 1}).json()
        self.assertIn("begin in Year 2", denied["errors"][0]["message"])
        draft = self.post("student-groups/preview", params).json()
        self.assertEqual(draft["rows"][0]["registration"], "000247")
        self.assertEqual(
            self.post(
                "student-groups/confirm", {"operation_id": draft["id"], "reason": "Verified Excel roster"}
            ).status_code,
            200,
        )
        student = Student.objects.get(registration="000247")
        self.assertEqual(MinorPlacement.objects.get(student=student).group, group)
        self.assertEqual(Membership.objects.get(student=student).lab_group.name, "Hopper Two")

    def test_redistribution_preserves_old_placement_and_minor(self):
        old = current_membership(self.student, timezone.now())
        minor = Minor.objects.create(name="Number Theory")
        MinorPlacement.objects.create(student=self.student, minor=minor, starts=old.starts)
        draft = self.post(
            "student-groups/preview", self.group(students=[self.student.pk], change_placements=True)
        ).json()
        result = self.post(
            "student-groups/confirm", {"operation_id": draft["id"], "reason": "Selected transfer"}
        )
        self.assertEqual(result.status_code, 200, result.json())
        old.refresh_from_db()
        updated = current_membership(self.student, timezone.now())
        self.assertEqual(old.ends, updated.starts)
        self.assertNotEqual(old.batch_id, updated.batch_id)
        self.assertIsNotNone(updated.lab_group_id)
        self.assertEqual(MinorPlacement.objects.get(student=self.student).minor, minor)

    def test_preview_conflict_and_year_two_eligibility(self):
        minor = Minor.objects.create(name="Number Theory")
        first_year = self.student
        current = current_membership(first_year, timezone.now())
        current.batch = Batch.objects.filter(period=self.period, year__number=1).first()
        current.save(update_fields=["batch"])
        assignment = {"students": [first_year.pk], "minor": minor.pk, "reason": "Reviewed assignment"}
        self.assertEqual(self.post("student-groups/assign-minor", assignment).status_code, 400)
        current.batch = Batch.objects.filter(period=self.period, year__number=2).first()
        current.save(update_fields=["batch"])
        self.assertEqual(self.post("student-groups/assign-minor", assignment).json()["count"], 1)

        draft = self.post(
            "student-groups/preview",
            self.group(file="Name,Email,Roll No.\nDraft,conflict@example.invalid,CASE\n"),
        ).json()
        User.objects.create_user("conflict-staff", email="conflict@example.invalid")
        response = self.post(
            "student-groups/confirm", {"operation_id": draft["id"], "reason": "Test conflict"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(LabGroup.objects.filter(name="Hopper One").exists())

    def test_add_groups_to_existing_minor_and_complete_pending_allocation(self):
        minor = Minor.objects.create(name="Entrepreneurship")
        other = Minor.objects.create(name="Number Theory")
        wrong_group = MinorGroup.objects.create(minor=other, name="Group A")
        request = {"students": [self.student.pk], "minor": minor.pk, "reason": "Confirmed"}
        self.assertEqual(self.post("student-groups/assign-minor", request).status_code, 200)

        def student_entry():
            return next(
                row
                for row in self.owner.get("/api/student-groups").json()["students"]
                if row["id"] == self.student.pk
            )

        self.assertFalse(student_entry()["minor_group_pending"])
        self.assertEqual(
            self.post(
                "student-groups/add-minor-groups",
                {
                    "minor": minor.pk,
                    "groups": ["Group A", "Group B"],
                },
            ).status_code,
            200,
        )
        self.assertTrue(student_entry()["minor_group_pending"])
        duplicate = self.post(
            "student-groups/add-minor-groups",
            {
                "minor": minor.pk,
                "groups": ["Group C", "group a"],
            },
        )
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(minor.groups.count(), 2)
        pending = {**request, "complete_groups": True}
        self.assertEqual(
            self.post(
                "student-groups/assign-minor",
                {
                    **pending,
                    "group": wrong_group.pk,
                },
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                "student-groups/assign-minor",
                {
                    **pending,
                    "minor": other.pk,
                    "group": wrong_group.pk,
                },
            ).status_code,
            400,
        )
        group = minor.groups.get(name="Group A")
        self.assertEqual(
            self.post(
                "student-groups/assign-minor",
                {
                    **pending,
                    "group": group.pk,
                },
            ).status_code,
            200,
        )
        self.assertEqual(student_entry()["minor_group_id"], group.pk)
        self.assertFalse(student_entry()["minor_group_pending"])

    def test_backdated_import_creates_initial_membership_without_rewriting_existing_history(self):
        earlier = (self.period.starts - timedelta(days=30)).isoformat()
        draft = self.post(
            "student-groups/preview",
            self.group(
                starts=earlier, file="Name,Email,Roll No.\nNew Student,backdated@example.invalid,BACK-001\n"
            ),
        ).json()
        self.assertEqual(draft["errors"], [])
        confirmed = self.post(
            "student-groups/confirm", {"operation_id": draft["id"], "reason": "Initial roster"}
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.json())
        membership = Membership.objects.get(student__registration="BACK-001")
        self.assertEqual(membership.starts, datetime.fromisoformat(draft["at"]))
        self.assertTrue(draft["at"].startswith(earlier))
        existing = self.post(
            "student-groups/preview", self.group(starts=earlier, students=[self.student.pk])
        ).json()
        self.assertIsNone(existing["id"])
        self.assertIn("existing batch placement", str(existing["errors"]))

    def test_rollover_uses_common_date_or_selected_later_date(self):
        batch = current_membership(self.student, timezone.now()).batch
        target = AcademicPeriod.objects.create(
            name="2027–28", starts=date(2027, 7, 1), ends=date(2028, 6, 30)
        )
        destination = Batch.objects.create(name=batch.name, year_id=batch.year_id + 1, period=target)
        request = {
            "source": self.period.pk,
            "target": target.pk,
            "cohort": self.student.admission_cohort_id,
            "source_batches": [batch.pk],
        }
        common = self.post("roster/rollover-plan", request).json()
        override = self.post("roster/rollover-plan", {**request, "starts": "2027-08-12"}).json()
        self.assertTrue(common["at"].startswith("2027-07-01"))
        self.assertTrue(override["at"].startswith("2027-08-12"))
        self.assertEqual(len(override["rows"]), 1)
        self.assertEqual(override["rows"][0]["batch_id"], destination.pk)
        result = self.post(
            "roster/preview",
            {
                "at": override["at"],
                "operation_id": str(uuid.uuid4()),
                "moves": [{"student_id": self.student.pk, "batch_id": destination.pk, "status": "active"}],
            },
        ).json()
        self.assertTrue(self.post("roster/confirm", {"operation_id": result["id"]}).json()["confirmed"])
        boundary = timezone.datetime.fromisoformat(override["at"])
        self.assertEqual(current_membership(self.student, boundary - timedelta(seconds=1)).batch, batch)
        self.assertEqual(current_membership(self.student, boundary).batch, destination)

    def test_new_admission_can_have_later_placement(self):
        start = (timezone.now() + timedelta(days=2)).date().isoformat()
        with patch("portal.student_groups.timezone.now", return_value=timezone.now()):
            data = self.group(
                file="Name,Email,Roll No.\nLate,late@example.invalid,NEW-FIRST\n",
                year=1,
                starts=start,
            )
            data.pop("cohort")
            data["admission_year"] = 2026
            draft = self.post("student-groups/preview", data).json()
            self.assertEqual(draft["errors"], [])
            response = self.post(
                "student-groups/confirm", {"operation_id": draft["id"], "reason": "Delayed start"}
            )
            self.assertEqual(response.status_code, 200, response.content)
            student = Student.objects.get(registration="NEW-FIRST")
            self.assertEqual(student.admission_cohort.name, "2026–2030")
            placement = Membership.objects.get(student=student)
            self.assertIsNone(current_membership(student, placement.starts - timedelta(seconds=1)))
            self.assertEqual(current_membership(student, placement.starts), placement)

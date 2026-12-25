import stat
import uuid
from unittest.mock import patch
import tempfile
from datetime import timedelta
from pathlib import Path
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from portal import academic, access, publishing, roster
from portal.models import (
    AccountSecurity,
    AcademicPeriod,
    AdmissionCohort,
    Area,
    Assignment,
    Batch,
    ContentItem,
    Enrolment,
    LabGroup,
    Membership,
    Offering,
    Recipient,
    Role,
    Scope,
    Student,
    Subject,
    StudyYear,
)


def audience(area_id):
    """The audience keys of an area's scope, as the publishing API now expects."""
    from portal.audiences import key_for_scope
    from portal.models import Area

    return [key_for_scope(Area.objects.get(pk=area_id).scope)]


@override_settings(DEBUG=True)
class AcademicAdministrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = User.objects.get(username="owner")
        self.publisher = User.objects.get(username="publisher")
        self.student = User.objects.get(username="student")
        self.student2 = User.objects.get(username="student2")
        self.client = Client()
        self.client.force_login(self.owner)
        self.batch = Membership.objects.get(student__user=self.student).batch
        self.period = self.batch.period

    def post(self, action, data):
        return self.client.post("/api/academic/" + action, data, content_type="application/json")

    def account(self, **updates):
        return {
            "email": "onboard@example.invalid",
            "first_name": "Mira",
            "last_name": "Shah",
            "registration": "CSIM-NEW-01",
            "batch": self.batch.pk,
            "admission_cohort": self.student.student.admission_cohort_id,
            **updates,
        }

    def next_year(self):
        start = self.period.ends + timedelta(days=1)
        return AcademicPeriod.objects.create(
            name="Next academic year", starts=start, ends=start + timedelta(days=364)
        )

    def test_academic_permissions_are_not_given_to_demo_publishers(self):
        for user in [None, self.student, self.publisher]:
            client = Client()
            if user:
                client.force_login(user)
            self.assertEqual(client.get("/api/academic").status_code, 403)
            self.assertEqual(
                client.post(
                    "/api/academic/periods",
                    {"name": "No", "starts": "2027-01-01", "ends": "2027-06-01"},
                    content_type="application/json",
                ).status_code,
                403,
            )
        self.assertEqual(self.client.get("/api/academic").status_code, 200)

    def test_college_calendar_resolves_the_current_period_at_its_boundaries(self):
        next_period = self.next_year()
        for day, expected in (
            (self.period.starts - timedelta(days=1), None),
            (self.period.starts, self.period.pk),
            (self.period.ends, self.period.pk),
            (next_period.starts, next_period.pk),
        ):
            with self.subTest(day=day), patch("portal.academic_api.timezone.localdate", return_value=day):
                body = self.client.get("/api/academic").json()
                self.assertEqual(body["calendar_date"], day.isoformat())
                self.assertEqual(body["current_period_id"], expected)
                self.assertEqual(
                    {period["id"] for period in body["periods"]}, {self.period.pk, next_period.pk}
                )

    def test_college_calendar_rejects_an_overlapping_period(self):
        start = self.period.ends
        payload = {
            "name": "Upcoming",
            "starts": start.isoformat(),
            "ends": (start + timedelta(days=365)).isoformat(),
        }
        response = self.post("periods", payload)
        self.assertEqual(response.status_code, 400)
        self.assertIn("overlap", str(response.json()))
        self.assertFalse(AcademicPeriod.objects.filter(name="Upcoming").exists())
        payload["starts"] = (start + timedelta(days=1)).isoformat()
        self.assertEqual(self.post("periods", payload).status_code, 201)

    def test_invalid_dates_and_years_do_not_create_partial_setup(self):
        before = Scope.objects.count()
        response = self.post("periods", {"name": "Bad period", "starts": "2027-07-01", "ends": "2027-06-01"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AcademicPeriod.objects.filter(name="Bad period").exists())
        self.assertEqual(Scope.objects.count(), before)
        self.assertEqual(self.post("years", {"number": 5}).status_code, 400)

    def test_new_batch_has_year_and_batch_publishing_areas(self):
        new = {"name": "D", "year": self.batch.year.number, "period": self.period.pk}
        response = self.client.post("/api/roster/batch/add", new, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        batch = Batch.objects.get(pk=response.json()["id"])
        self.assertEqual(Area.objects.filter(scope__batch=batch).count(), 5)
        self.assertEqual(Area.objects.filter(scope__year=batch.year, scope__batch=None).count(), 5)
        self.assertEqual(self.post("batch-areas", {"batch": batch.pk}).status_code, 200)
        self.assertEqual(Area.objects.filter(scope__batch=batch).count(), 5)
        again = self.client.post("/api/roster/batch/add", new, content_type="application/json")
        self.assertEqual(again.status_code, 400)

    def make_offering(self, batches=None):
        subject = self.post("subjects", {"name": "Data structures", "code": "CS201"})
        self.assertEqual(subject.status_code, 201)
        result = self.post(
            "offerings",
            {
                "subject": subject.json()["id"],
                "period": self.period.pk,
                "batches": batches or [self.batch.pk],
            },
        )
        self.assertEqual(result.status_code, 201)
        return Offering.objects.get(pk=result.json()["id"])

    def test_offering_enrolments_targeting_and_transfers_keep_old_snapshot(self):
        offering = self.make_offering()
        self.assertTrue(Enrolment.objects.filter(offering=offering, student__user=self.student).exists())
        scope = Scope.objects.get(offering=offering)
        self.assertEqual(set(publishing.audience(scope)), {self.student.pk})
        area = Area.objects.get(scope=scope)
        first = publishing.write_revision(
            self.owner,
            {
                "area": area,
                "kind": "subject",
                "title": "Checkpoint",
                "body": "Bring your prototype.",
                "summary": "Checkpoint notice",
            },
        )
        publishing.transition(self.owner, first, "publish")
        move = roster.prepare(
            self.owner,
            __import__("uuid").uuid4(),
            [{"student_id": self.student2.student.pk, "batch_id": self.batch.pk, "status": "active"}],
            timezone.now(),
        )
        roster.confirm(self.owner, move)
        self.assertEqual(set(publishing.audience(scope)), {self.student.pk, self.student2.pk})
        self.assertEqual(
            set(Recipient.objects.filter(revision=first).values_list("user_id", flat=True)), {self.student.pk}
        )
        target = Batch.objects.exclude(pk=self.batch.pk).filter(period=self.period).first()
        leave = roster.prepare(
            self.owner,
            __import__("uuid").uuid4(),
            [{"student_id": self.student.student.pk, "batch_id": target.pk, "status": "active"}],
            timezone.now(),
        )
        roster.confirm(self.owner, leave)
        self.assertEqual(set(publishing.audience(scope)), {self.student2.pk})
        self.assertIsNotNone(Enrolment.objects.get(student=self.student.student, offering=offering).ends)
        self.assertEqual(Recipient.objects.filter(revision=first, user=self.student).count(), 1)

    def test_lab_offering_tracks_lab_moves_and_preserves_published_recipients(self):
        lambda_lab = LabGroup.objects.create(batch=self.batch, name="Lambda")
        enigma = LabGroup.objects.create(batch=self.batch, name="Enigma")
        first = self.student.student
        second = self.student2.student
        Membership.objects.filter(student=first).update(lab_group=lambda_lab)
        Membership.objects.filter(student=second).update(batch=self.batch, lab_group=enigma)
        subject = Subject.objects.create(name="Networks lab", code="CS221")
        response = self.post(
            "offerings", {"subject": subject.pk, "period": self.period.pk, "labs": [lambda_lab.pk]}
        )
        self.assertEqual(response.status_code, 201, response.json())
        scope = Scope.objects.get(offering_id=response.json()["id"])
        self.assertEqual(set(publishing.audience(scope)), {self.student.pk})
        revision = publishing.write_revision(
            self.owner,
            {
                "area": Area.objects.get(scope=scope),
                "kind": "subject",
                "title": "Lab checkpoint",
                "body": "Bring your prototype.",
                "summary": "Lab reminder",
            },
        )
        publishing.transition(self.owner, revision, "publish")
        for student, lab in ((first, enigma), (second, lambda_lab)):
            move = roster.prepare(
                self.owner,
                uuid.uuid4(),
                [
                    {
                        "student_id": student.pk,
                        "batch_id": self.batch.pk,
                        "lab_group_id": lab.pk,
                        "status": "active",
                    }
                ],
                timezone.now(),
            )
            roster.confirm(self.owner, move)
        self.assertEqual(set(publishing.audience(scope)), {self.student2.pk})
        self.assertEqual(
            set(Recipient.objects.filter(revision=revision).values_list("user_id", flat=True)),
            {self.student.pk},
        )

    def test_whole_year_offering_includes_a_batch_created_afterward(self):
        subject = Subject.objects.create(name="Core Networks", code="CS222")
        response = self.post(
            "offerings",
            {
                "subject": subject.pk,
                "period": self.period.pk,
                "years": [self.batch.year_id],
                "batches": [self.batch.pk],
            },
        )
        self.assertEqual(response.status_code, 201, response.json())
        offering = Offering.objects.get(pk=response.json()["id"])
        self.assertFalse(offering.batches.exists())
        scope = Scope.objects.get(offering=offering)
        self.assertFalse(access.contains(Scope.objects.get(batch=self.batch), scope))
        year_scope = Scope(year=self.batch.year)
        self.assertTrue(access.contains(year_scope, scope))
        later_batch = Batch.objects.create(name="Later batch", year=self.batch.year, period=self.period)
        move = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": self.student2.student.pk, "batch_id": later_batch.pk, "status": "active"}],
            timezone.now(),
        )
        roster.confirm(self.owner, move)
        self.assertEqual(publishing.audience(scope)[self.student2.pk], later_batch.pk)

    def test_subject_offering_rejects_mixed_period_and_duplicate_batches(self):
        subject = Subject.objects.create(name="Networks", code="CS202")
        other = AcademicPeriod.objects.create(name="Other", starts=self.period.starts, ends=self.period.ends)
        payload = {"subject": subject.pk, "period": other.pk, "batches": [self.batch.pk]}
        self.assertEqual(self.post("offerings", payload).status_code, 400)
        self.assertEqual(
            self.post(
                "offerings", {**payload, "period": self.period.pk, "batches": [self.batch.pk, self.batch.pk]}
            ).status_code,
            400,
        )
        self.assertFalse(Offering.objects.exists())

    def test_a_batch_or_lab_removed_a_moment_ago_gets_nobody(self):
        """The page sent it while it was there. It went before this change had its turn."""
        lab = LabGroup.objects.create(batch=self.batch, name="Lambda")
        empty = Batch.objects.create(name="Empty", year=self.batch.year, period=self.period)
        account = self.account(starts=timezone.now())
        account["admission_cohort"] = Student.objects.first().admission_cohort
        subject = Subject.objects.create(code="LATE", name="Late")
        for row in (lab, empty):
            type(row).objects.filter(pk=row.pk).update(archived_at=timezone.now())
        before = Student.objects.count(), Offering.objects.count()
        for work, values in (
            (academic.create_student, {**account, "batch": empty}),
            (academic.create_offering, {"subject": subject, "period": self.period, "batches": [empty]}),
            (academic.create_offering, {"subject": subject, "period": self.period, "labs": [lab]}),
            (academic.enable_batch_areas, {"batch": empty}),
        ):
            with self.subTest(work.__name__), self.assertRaisesMessage(ValidationError, "a moment ago"):
                work(self.owner, values)
        self.assertEqual((Student.objects.count(), Offering.objects.count()), before)
        self.assertFalse(Scope.objects.filter(batch=empty).exists())

    def test_scheduled_membership_gets_subject_enrolment(self):
        student = self.student.student
        Membership.objects.filter(student=student).update(starts=timezone.now() + timedelta(days=1))
        offering = self.make_offering()
        enrolment = Enrolment.objects.get(student=student, offering=offering)
        self.assertGreater(enrolment.starts, timezone.now())
        self.assertNotIn(self.student.pk, publishing.audience(Scope.objects.get(offering=offering)))

    def test_batch_authority_covers_only_offerings_within_its_batches(self):
        offering = self.make_offering()
        inner = Scope.objects.get(offering=offering)
        batch_scope = Scope.objects.get(batch=self.batch)
        self.assertTrue(access.contains(batch_scope, inner))
        offering.batches.add(Batch.objects.exclude(pk=self.batch.pk).first())
        self.assertFalse(access.contains(batch_scope, inner))

    def test_student_accounts_use_google_without_an_initial_password(self):
        payload = self.account()
        response = self.post("students", payload)
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(email=payload["email"])
        self.assertTrue(user.username.startswith("student-"))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(AccountSecurity.objects.get(user=user).must_change_password)
        client = Client()
        self.assertFalse(client.login(username=user.username, password="Temporary-Campus#8472"))
        client.force_login(user)
        self.assertEqual(client.get("/api/session").json()["user"]["category"], "student")
        self.assertEqual(client.get("/api/inbox").status_code, 200)
        self.assertEqual(client.get("/api/academic").status_code, 403)
        self.assertEqual(
            client.post(
                "/api/password",
                {"current_password": "Temporary-Campus#8472", "new_password": "Different-Galaxy#9217"},
                content_type="application/json",
            ).status_code,
            403,
        )

    def test_account_creation_rejects_elevation_duplicates_and_disallowed_domains(self):
        for data in [
            self.account(is_staff=True),
            self.account(username="management-name"),
            self.account(initial_password="Temporary-Campus#8472"),
            self.account(email="student@unapproved.invalid"),
            self.account(email=self.student.email),
            self.account(registration=self.student.student.registration),
        ]:
            response = self.post("students", data)
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("Temporary-Campus#8472", str(response.json()))
        self.assertFalse(User.objects.filter(email=self.account()["email"]).exists())
        self.assertEqual(self.post("students", self.account()).status_code, 201)
        self.assertEqual(
            self.post(
                "students",
                self.account(
                    email="different@example.invalid", registration=self.account()["registration"].lower()
                ),
            ).status_code,
            400,
        )

    def test_manual_placement_defaults_to_the_admission_year_and_requires_explicit_exceptions(self):
        metadata = self.client.get("/api/academic").json()
        admission = next(
            row
            for row in metadata["admission_years"]
            if row["year"] == self.student.student.admission_cohort.admission_year
        )
        self.assertEqual(admission["study_year"], 2)

        year_one_batch = Batch.objects.filter(period=self.period, year__number=1).first()
        wrong_batch = self.account(batch=year_one_batch.pk)
        rejected = self.post("students", wrong_batch)
        self.assertEqual(rejected.status_code, 400)
        self.assertIn("different placement", str(rejected.json()))
        self.assertFalse(Student.objects.filter(registration=wrong_batch["registration"]).exists())

        accepted = self.post("students", {**wrong_batch, "placement_exception": True})
        self.assertEqual(accepted.status_code, 201, accepted.json())
        student = Student.objects.get(pk=accepted.json()["id"])
        self.assertEqual(student.admission_cohort.admission_year, admission["year"])
        self.assertEqual(student.membership_set.get().batch_id, year_one_batch.pk)

    def test_the_first_student_of_an_admission_year_can_be_added_alone(self):
        year = self.period.starts.year
        self.assertFalse(AdmissionCohort.objects.filter(admission_year=year).exists())
        offered = self.client.get("/api/academic").json()["admission_years"]
        self.assertEqual(offered[0], {"year": year, "name": f"{year}–{year + 4}", "study_year": 1})
        self.assertEqual([row["study_year"] for row in offered], [1, 2, 3, 4])
        batch = Batch.objects.filter(year__number=1).first()
        account = self.account(admission_year=year, batch=batch.pk)
        self.assertEqual(self.post("students", account).status_code, 400)  # Two ways to say one thing.
        del account["admission_cohort"]
        refused = self.post("students", {**account, "email": "someone@example.com"})
        self.assertEqual(refused.status_code, 400)
        self.assertFalse(AdmissionCohort.objects.filter(admission_year=year).exists())
        for number, email in enumerate(("first@example.invalid", "second@example.invalid")):
            made = self.post("students", {**account, "email": email, "registration": f"NEW-{number}"})
            self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual(Student.objects.filter(admission_cohort__admission_year=year).count(), 2)
        del account["admission_year"]
        self.assertIn("admission year", str(self.post("students", account).json()))

    def test_subject_codes_are_explained_and_differ_in_more_than_capitals(self):
        self.assertIn(
            "no spaces, such as", str(self.post("subjects", {"name": "Maths", "code": "MA 201"}).json())
        )
        self.assertEqual(self.post("subjects", {"name": "Maths", "code": "MA201"}).status_code, 201)
        again = self.post("subjects", {"name": "Maths", "code": "ma201"})
        self.assertEqual((again.status_code, Subject.objects.count()), (400, 1))

    def test_a_subject_lists_active_students_and_goes_with_its_last_batch(self):
        subject = Subject.objects.create(name="Maths", code="MA201")
        self.assertEqual(
            self.post(
                "offerings", {"subject": subject.pk, "period": self.period.pk, "batches": [self.batch.pk]}
            ).status_code,
            201,
        )

        def enrolled():
            return [row["enrolled"] for row in self.client.get("/api/academic").json()["offerings"]]

        self.assertEqual(enrolled(), [1])
        self.post("student-status", {"student": self.student.student.pk, "active": False, "reason": "Left"})
        self.assertEqual(enrolled(), [0])
        Batch.objects.filter(pk=self.batch.pk).update(archived_at=timezone.now())
        self.assertEqual(enrolled(), [])

    def test_deactivation_preserves_membership_and_obligations(self):
        memberships = Membership.objects.filter(student__user=self.student).count()
        recipients = Recipient.objects.filter(user=self.student).count()
        response = self.post(
            "student-status",
            {"student": self.student.student.pk, "active": False, "reason": "Left the college"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.student.pk, publishing.audience(Scope.objects.get(pk=1)))
        # A subject that starts while the account is off includes the student once it is on again.
        batch = roster.current_membership(self.student.student, timezone.now()).batch
        offering = academic.create_offering(
            self.owner,
            {
                "subject": Subject.objects.create(code="MEANWHILE", name="Meanwhile"),
                "period": batch.period,
                "batches": [batch],
            },
        )
        self.assertEqual(Membership.objects.filter(student__user=self.student).count(), memberships)
        self.assertEqual(Recipient.objects.filter(user=self.student).count(), recipients)
        self.assertEqual(
            self.post(
                "student-status", {"student": self.student.student.pk, "active": True, "reason": "Rejoined"}
            ).status_code,
            200,
        )
        self.assertIn(self.student.pk, publishing.audience(Scope.objects.get(pk=1)))
        self.assertIn(self.student.pk, publishing.audience(Scope.objects.get(offering=offering)))

    def test_provisioning_permission_does_not_grant_academic_or_role_management(self):
        staff = User.objects.create_user(username="roster-provisioner")
        role = Role.objects.create(name="Account provisioning", capabilities=["accounts.provision"])
        Assignment.objects.create(
            user=staff, role=role, scope=Scope.objects.get(pk=1), assigned_by=self.owner, reason="Test"
        )
        client = Client()
        client.force_login(staff)
        self.assertEqual(client.get("/api/academic").status_code, 200)
        self.assertEqual(
            client.post(
                "/api/academic/subjects", {"name": "Blocked", "code": "X"}, content_type="application/json"
            ).status_code,
            403,
        )
        self.assertEqual(client.get("/api/roles").status_code, 403)
        client.force_login(self.student)
        self.assertEqual(
            client.post(
                "/api/academic/student-status",
                {"student": self.student.student.pk, "active": False, "reason": "Self change"},
                content_type="application/json",
            ).status_code,
            403,
        )

    def test_policy_revision_uses_current_text_and_locks_type_and_audience(self):
        item = ContentItem.objects.get(kind="policy")
        current = publishing.operative(item)
        workspace = self.client.get("/api/workspace").json()
        original = next(p for p in workspace["published"] if p["id"] == item.pk)
        self.assertEqual(original["body"], current.body)
        self.assertEqual(original["author_id"], current.author_id)
        data = {
            "item_id": item.pk,
            "title": original["title"],
            "body": "A revised policy.",
            "summary": "Clarify contribution records",
            "kind": "policy",
            "audience": audience(item.area_id),
            "links": original["links"],
        }
        response = self.client.post("/api/posts", data, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], item.pk)
        self.assertEqual(publishing.operative(item).pk, current.pk)
        self.assertEqual(
            self.client.post(
                "/api/posts", {**data, "kind": "general"}, content_type="application/json"
            ).status_code,
            400,
        )
        other = Area.objects.exclude(scope=item.area.scope).exclude(scope__period__isnull=False).first()
        self.assertEqual(
            self.client.post(
                "/api/posts", {**data, "audience": audience(other.pk)}, content_type="application/json"
            ).status_code,
            400,
        )
        self.assertEqual(item.revisions.count(), 3)

    def test_review_only_permission_can_inspect_and_approve_but_not_write(self):
        item = ContentItem.objects.get(kind="policy")
        revision = publishing.write_revision(
            self.owner,
            {
                "kind": "policy",
                "title": "Reviewed policy",
                "body": "The complete revision text.",
                "summary": "Clarify policy",
            },
            item,
        )
        publishing.transition(self.owner, revision, "review")
        reviewer = User.objects.create_user(username="policy-reviewer")
        role = Role.objects.create(name="Policy approver", capabilities=["content.policy.approve"])
        Assignment.objects.create(
            user=reviewer,
            role=role,
            scope=Scope.objects.get(pk=1),
            assigned_by=self.owner,
            reason="Independent policy reviewer",
        )
        client = Client()
        client.force_login(reviewer)
        workspace = client.get("/api/workspace").json()
        self.assertEqual(workspace["published"], [])
        self.assertTrue(
            any(r["revision_id"] == revision.pk and r["body"] == revision.body for r in workspace["drafts"])
        )
        self.assertEqual(
            client.post(
                f"/api/revisions/{revision.pk}/approve", {}, content_type="application/json"
            ).status_code,
            200,
        )
        self.assertEqual(
            client.post(
                "/api/posts",
                {
                    "kind": "policy",
                    "title": "Blocked",
                    "body": "Blocked",
                    "summary": "Blocked",
                    "audience": audience(item.area_id),
                },
                content_type="application/json",
            ).status_code,
            403,
        )

    def test_transfer_rejects_subject_enrolment_added_after_preview(self):
        import uuid

        target = Batch.objects.filter(period=self.period).exclude(pk=self.batch.pk).first()
        plan = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": self.student.student.pk, "batch_id": target.pk, "status": "active"}],
            timezone.now(),
        )
        offering = self.make_offering()
        with self.assertRaises(ValidationError):
            roster.confirm(self.owner, plan)
        self.assertEqual(Membership.objects.filter(student__user=self.student).count(), 1)
        self.assertIsNone(Membership.objects.get(student__user=self.student).ends)
        self.assertIsNone(Enrolment.objects.get(student__user=self.student, offering=offering).ends)
        retry = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": self.student.student.pk, "batch_id": target.pk, "status": "active"}],
            timezone.now(),
        )
        roster.confirm(self.owner, retry)
        self.assertIsNotNone(Enrolment.objects.get(student__user=self.student, offering=offering).ends)

    def test_forced_notification_does_not_change_approved_policy_fingerprint(self):
        from portal.models import Preference

        item = ContentItem.objects.get(kind="policy")
        Preference.objects.create(user=self.student, category=item.area.category, inbox=False, email=False)
        revision = publishing.write_revision(
            self.owner,
            {
                "kind": "policy",
                "title": "Required policy",
                "body": "Independently approved text.",
                "summary": "New policy",
                "mandatory": False,
            },
            item,
        )
        publishing.transition(self.owner, revision, "review")
        publishing.transition(self.publisher, revision, "approve")
        approved = revision.approval_set.get().fingerprint
        publishing.transition(self.publisher, revision, "publish")
        revision.refresh_from_db()
        self.assertEqual(publishing.fingerprint(revision), approved)
        self.assertTrue(Recipient.objects.get(user=self.student, revision=revision).inbox)
        self.assertTrue(self.client.get(f"/api/public/posts/{item.pk}").json()["mandatory"])


@override_settings(DEBUG=False)
class CollegeBootstrapTests(TestCase):
    def test_empty_database_bootstrap_without_demo_data_or_public_credentials(self):
        with tempfile.TemporaryDirectory() as temp, override_settings(BASE_DIR=Path(temp) / "backend"):
            call_command(
                "bootstrap_college",
                owner_username="college.owner",
                owner_email="owner@example.invalid",
                verbosity=0,
            )
            owner = User.objects.get(username="college.owner")
            self.assertTrue(owner.is_staff)
            self.assertFalse(owner.is_superuser)
            self.assertFalse(Student.objects.exists())
            self.assertFalse(ContentItem.objects.exists())
            path = Path(temp) / ".runtime/owner-credentials.txt"
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            password = path.read_text().split("Initial password: ")[1].splitlines()[0]
            self.assertTrue(owner.check_password(password))
            with self.assertRaises(CommandError):
                call_command(
                    "bootstrap_college",
                    owner_username="second.owner",
                    owner_email="other@example.invalid",
                    verbosity=0,
                )
            client = Client()
            client.force_login(owner)
            self.assertEqual(client.get("/admin/").status_code, 302)
            changed = client.post(
                "/api/password",
                {"current_password": password, "new_password": "Different-Galaxy#9217"},
                content_type="application/json",
            )
            self.assertEqual(changed.status_code, 200)
            self.assertEqual(client.get("/admin/").status_code, 200)

    def test_existing_credential_file_is_preserved_and_setup_rolls_back(self):
        with tempfile.TemporaryDirectory() as temp, override_settings(BASE_DIR=Path(temp) / "backend"):
            path = Path(temp) / ".runtime/owner-credentials.txt"
            path.parent.mkdir(parents=True)
            path.write_text("An existing private credential file.")
            with self.assertRaises(CommandError):
                call_command(
                    "bootstrap_college",
                    owner_username="college.owner",
                    owner_email="owner@example.invalid",
                    verbosity=0,
                )
            self.assertEqual(path.read_text(), "An existing private credential file.")
            self.assertFalse(User.objects.exists())
            self.assertFalse(Scope.objects.exists())


@override_settings(DEBUG=True)
class InitialPasswordFileTests(TestCase):
    def test_initial_password_cannot_access_private_response_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from portal.files import store
        from portal.models import FormVersion

        call_command("seed_demo", no_credentials=True, verbosity=0)
        student = User.objects.get(username="student")
        from s3_test_support import mock_upload_bucket

        with mock_upload_bucket():
            upload = store(
                student,
                SimpleUploadedFile("response.pdf", b"%PDF-1.4 test"),
                form_version=FormVersion.objects.first(),
            )
            upload.scan = "clean"
            upload.save()
            AccountSecurity.objects.create(user=student, must_change_password=True)
            client = Client()
            client.force_login(student)
            self.assertEqual(client.get(f"/api/files/{upload.pk}").status_code, 403)
            self.assertEqual(client.get("/api/public/posts").status_code, 200)


class AcademicCalendarTests(TestCase):
    @override_settings(ACADEMIC_TIME_ZONE="Asia/Kolkata")
    def test_membership_date_uses_college_timezone_at_midnight(self):
        from datetime import datetime, date, timezone as dt_timezone
        from zoneinfo import ZoneInfo
        from django.core.exceptions import ValidationError
        from portal.academic import validate_membership_date

        period = AcademicPeriod.objects.create(
            name="2027-28", starts=date(2027, 7, 1), ends=date(2028, 6, 30)
        )
        year = StudyYear.objects.create(number=1)
        batch = Batch.objects.create(name="A", period=period, year=year)
        midnight = datetime(2027, 7, 1, tzinfo=ZoneInfo("Asia/Kolkata"))
        validate_membership_date(batch, midnight.astimezone(dt_timezone.utc))
        with self.assertRaises(ValidationError):
            validate_membership_date(batch, (midnight - timedelta(minutes=1)).astimezone(dt_timezone.utc))

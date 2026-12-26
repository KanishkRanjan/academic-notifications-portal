"""Starting a new academic year: the draft, its exceptions, confirmation, and changing or undoing it."""

import uuid
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection, transaction
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import academic, audiences, batches, roster, year_change
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Audit,
    Batch,
    Enrolment,
    LabGroup,
    Membership,
    Offering,
    Recipient,
    Scope,
    Student,
    StudyYear,
    Subject,
    YearChange,
)


@override_settings(DEBUG=True)
class YearChangeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.period = AcademicPeriod.objects.get()
        cls.batches = {(b.year.number, b.name): b for b in Batch.objects.select_related("year")}
        for key in ((1, "A"), (2, "A")):
            for name in ("Enigma", "Lambda"):
                LabGroup.objects.create(batch=cls.batches[key], name=name)
        cls.batches[2, "A"].capacity = 60
        cls.batches[2, "A"].save()
        cls.cohort = AdmissionCohort.objects.first()
        cls.count = 0
        cls.one = cls.add(1, "A", "Enigma")
        cls.two = cls.add(2, "A", "Lambda")
        cls.other = cls.add(2, "A", "Enigma")
        cls.four = cls.add(4, "B")
        cls.away = cls.add(2, "B", status="leave")
        cls.offer("YEAR2", years=[StudyYear.objects.get(number=2)])
        cls.offer("YEAR3", batches=[cls.batches[3, "A"]])
        cls.offer("LAB2", labs=[cls.batches[2, "A"].lab_groups.get(name="Lambda")])

    @classmethod
    def add(cls, year, name, lab=None, status="active"):
        cls.count += 1
        batch = cls.batches[year, name]
        user = User.objects.create_user(
            username=f"year{cls.count}",
            first_name="Pupil",
            last_name=str(cls.count),
            email=f"y{cls.count}@x.invalid",
        )
        student = Student.objects.create(
            user=user, registration=f"Y-{cls.count}", admission_cohort=cls.cohort
        )
        Membership.objects.create(
            student=student,
            batch=batch,
            lab_group=batch.lab_groups.get(name=lab) if lab else None,
            status=status,
            starts=timezone.now() - timedelta(days=30),
        )
        return student

    @classmethod
    def offer(cls, code, **audience):
        subject = Subject.objects.create(code=code, name=code)
        return academic.create_offering(cls.owner, {"subject": subject, "period": cls.period, **audience})

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.owner)

    def post(self, action, data=None):
        return self.client.post(f"/api/roster/year/{action}", data or {}, content_type="application/json")

    def draft(self):
        return year_change.start(self.owner)

    def key(self, draft, year, name):
        return next(e["key"] for e in draft.batches if (e["year"], e["name"]) == (year, name))

    def choose(self, *students, status="active", batch=None, lab=None):
        data = {"students": [s.pk for s in students], "status": status, "batch": batch, "lab": lab}
        return year_change.save_students(self.owner, data)

    def confirm(self, draft, reason="Results approved"):
        draft.refresh_from_db()
        return year_change.confirm(self.owner, draft.pk, year_change.Plan(draft).fingerprints(), reason)

    def place(self, student, at):
        m = roster.current_membership(student, at)
        return (
            m.batch.period.name,
            m.batch.year.number,
            m.batch.name,
            m.lab_group and m.lab_group.name,
            m.status,
        )

    def subjects(self, student, at):
        return set(
            Enrolment.objects.filter(student=student, starts__lte=at, cancelled_at=None)
            .exclude(ends__lte=at)
            .values_list("offering__subject__code", flat=True)
        )

    # The draft -----------------------------------------------------------------------------------

    def test_draft_copies_batches_labs_and_subjects(self):
        draft = self.draft()
        self.assertEqual(
            (draft.name, draft.starts, draft.ends), ("2027–28", date(2027, 7, 1), date(2028, 6, 30))
        )
        found = {(e["year"], e["name"]): e for e in draft.batches}
        self.assertEqual(len(found), 12)
        # Labs and capacity follow the students: next year's Year 2 A is this year's Year 1 A.
        self.assertEqual(found[2, "A"]["labs"], ["Enigma", "Lambda"])
        self.assertEqual((found[3, "A"]["labs"], found[3, "A"]["capacity"]), (["Enigma", "Lambda"], 60))
        self.assertEqual(found[1, "A"]["labs"], ["Enigma", "Lambda"])
        self.assertEqual(found[4, "A"]["labs"], [])
        subjects = {s["label"].split(" ")[0]: s for s in year_change.detail(self.owner)["subjects"]}
        self.assertTrue(all(subjects[code]["copy"] for code in ("YEAR2", "YEAR3", "LAB2")))
        # Opening it again continues the same draft, for anyone with the permission.
        self.assertEqual(self.draft().pk, draft.pk)

    def test_subject_without_a_match_is_listed_not_copied(self):
        draft = self.draft()
        body = year_change.detail(self.owner)
        batches = [
            {
                **{k: b[k] for k in ("key", "year", "name")},
                "labs": [] if (b["year"], b["name"]) == (2, "A") else b["labs"],
            }
            for b in body["batches"]
        ]
        response = self.post(
            "setup",
            {
                "name": "2027–28",
                "starts": "2027-07-05",
                "ends": "2028-06-30",
                "batches": batches,
                "skipped": [],
                "reviewed": body["reviewed"]["setup"],
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        lab = next(s for s in response.json()["draft"]["subjects"] if s["label"].startswith("LAB2"))
        self.assertFalse(lab["copy"])
        self.assertIn("Next year has no Year 2 · Batch A · Lambda", lab["problem"])
        self.confirm(draft)
        self.assertEqual(
            set(Offering.objects.exclude(period=self.period).values_list("subject__code", flat=True)),
            {"YEAR2", "YEAR3"},
        )

    def test_a_subject_of_a_removed_batch_is_named_and_holds_nothing_up(self):
        gone = self.batches[3, "B"]
        self.offer("GONE", batches=[gone])
        self.offer("TWICE", batches=[self.batches[3, "A"]])
        academic.create_offering(
            self.owner,
            {
                "subject": Subject.objects.get(code="TWICE"),
                "period": self.period,
                "batches": [self.batches[3, "A"], gone],
            },
        )
        batches.remove(self.owner, gone, "Joined with A")
        draft = self.draft()
        row = next(s for s in year_change.detail(self.owner)["subjects"] if s["label"].startswith("GONE"))
        self.assertFalse(row["copy"])
        self.assertIn("gone", row["problem"])
        self.confirm(draft)
        copied = Offering.objects.filter(period=AcademicPeriod.objects.get(name="2027–28"))
        self.assertFalse(copied.filter(subject__code="GONE").exists())
        self.assertEqual(copied.filter(subject__code="TWICE").count(), 1)

    def test_a_year_added_by_hand_is_taken_over_by_the_open_draft(self):
        draft = self.draft()
        self.choose(self.two, status="repeat")
        period = academic.create_period(
            self.owner, {"name": "Next year", "starts": date(2027, 7, 5), "ends": date(2028, 6, 20)}
        )
        draft.refresh_from_db()
        self.assertEqual((draft.target, draft.name, draft.starts), (period, "Next year", date(2027, 7, 5)))
        draft.name = "Third year of the college"
        draft.save()
        self.confirm(draft)
        self.assertEqual(self.place(self.two, timezone.now() + timedelta(days=700))[4], "repeat")
        self.assertEqual(AcademicPeriod.objects.count(), 2)
        self.assertEqual(Scope.objects.get(period=period).name, "Third year of the college")

    def test_existing_period_batches_and_labs_are_reused(self):
        target = academic.create_period(
            self.owner, {"name": "Planned year", "starts": date(2027, 7, 10), "ends": date(2028, 6, 1)}
        )
        ready = academic.create_batch(
            self.owner, {"name": "a", "year": StudyYear.objects.get(number=3), "period": target}
        )
        LabGroup.objects.create(batch=ready, name="Lambda")
        draft = self.draft()
        self.assertEqual((draft.name, draft.starts), ("Planned year", date(2027, 7, 10)))
        self.confirm(draft)
        self.assertEqual(AcademicPeriod.objects.count(), 2)
        self.assertEqual(Batch.objects.filter(period=target).count(), 12)
        self.assertEqual(sorted(ready.lab_groups.values_list("name", flat=True)), ["Enigma", "Lambda"])

    def test_setup_rejects_impossible_values(self):
        self.draft()
        body = year_change.detail(self.owner)
        rows = [{k: b[k] for k in ("key", "year", "name", "labs")} for b in body["batches"]]
        good = {
            "name": "Next",
            "starts": "2027-07-01",
            "ends": "2028-06-30",
            "batches": rows,
            "skipped": [],
            "reviewed": body["reviewed"]["setup"],
        }
        twice = [*rows, {"key": "new", "year": 2, "name": " a ", "labs": []}]
        moved = [{**rows[0], "year": 4}, *rows[1:]]
        for changes in (
            {"starts": "2027-06-01"},
            {"ends": "2027-07-01"},
            {"batches": twice},
            {"batches": moved},
            {"batches": [{**rows[0], "labs": ["X", "x "]}, *rows[1:]]},
            {"batches": []},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.post("setup", {**good, **changes}).status_code, 400)
        self.assertEqual(self.post("setup", good).status_code, 200)

    def setup_data(self, **changes):
        body = year_change.detail(self.owner)
        return {
            **{k: body[k] for k in ("name", "starts", "ends")},
            "batches": [
                {k: b[k] for k in ("key", "year", "name", "labs", "capacity")} for b in body["batches"]
            ],
            "skipped": [],
            "reviewed": body["reviewed"]["setup"],
            **changes,
        }

    def test_two_people_never_overwrite_each_others_setup(self):
        self.draft()
        first, second = self.setup_data(name="Mine"), self.setup_data(name="Theirs")
        self.assertEqual(self.post("setup", first).status_code, 200)
        refused = self.post("setup", second)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("The set-up changed since you opened it", refused.content.decode())
        self.assertEqual(YearChange.objects.get().name, "Mine")
        # The same request again, after a lost reply, is not somebody else's change.
        self.assertEqual(self.post("setup", first).status_code, 200)

    def test_batches_and_subjects_added_after_the_draft_come_along(self):
        draft = self.draft()
        skipped = [Offering.objects.get(subject__code="YEAR3").pk]
        self.assertEqual(self.post("setup", self.setup_data(skipped=skipped)).status_code, 200)
        second = StudyYear.objects.get(number=2)
        self.offer("LATE", years=[second])
        late = academic.create_batch(self.owner, {"name": "D", "year": second, "period": self.period})
        Membership.objects.filter(student=self.other).update(batch=late, lab_group=None)

        def group():
            return next(g for g in year_change.detail(self.owner)["groups"] if g["batch"] == late.pk)

        copied = {s["label"].split(" ")[0]: s["copy"] for s in year_change.detail(self.owner)["subjects"]}
        self.assertEqual((copied["LATE"], copied["YEAR2"], copied["YEAR3"]), (True, True, False))
        self.assertEqual((group()["to"], group()["problems"]), (None, 1))
        with self.assertRaisesMessage(ValidationError, "1 student still needs a decision"):
            self.confirm(draft)
        data = self.setup_data(skipped=skipped)
        data["batches"].append({"key": "new", "year": 3, "name": "d", "labs": [], "capacity": None})
        self.assertEqual(self.post("setup", data).status_code, 200)
        self.assertEqual((group()["to"], group()["problems"]), ("Year 3 · Batch d", 0))
        done = self.confirm(draft)
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        self.assertEqual(self.place(self.other, at)[:3], ("2027–28", 3, "d"))

    def test_what_next_year_already_has_is_named_and_stays(self):
        target = academic.create_period(
            self.owner, {"name": "Planned", "starts": date(2027, 7, 1), "ends": date(2028, 6, 30)}
        )
        third = StudyYear.objects.get(number=3)
        ready = academic.create_batch(self.owner, {"name": "A", "year": third, "period": target})
        LabGroup.objects.create(batch=ready, name="Prepared")
        academic.create_batch(self.owner, {"name": "Z", "year": third, "period": target})
        academic.create_offering(
            self.owner,
            {"subject": Subject.objects.get(code="YEAR3"), "period": target, "batches": [ready]},
        )
        draft = self.draft()
        self.assertEqual(year_change.detail(self.owner)["kept"], [])
        data = self.setup_data()
        data["batches"] = [b for b in data["batches"] if b["name"] != "Z"]
        next(b for b in data["batches"] if (b["year"], b["name"]) == (3, "A"))["labs"].remove("Prepared")
        body = self.post("setup", data).json()["draft"]
        self.assertEqual(body["kept"], ["Year 3 · Batch A · Prepared", "Year 3 · Batch Z"])
        row = next(s for s in body["subjects"] if s["label"].startswith("YEAR3"))
        self.assertEqual((row["ready"], row["copy"]), (True, False))
        self.confirm(draft)
        self.assertEqual(Offering.objects.filter(period=target, subject__code="YEAR3").count(), 1)
        self.assertTrue(Batch.objects.open().filter(period=target, name="Z").exists())

    # Reviewing -----------------------------------------------------------------------------------

    def test_review_groups_students_and_names_those_away(self):
        self.draft()
        body = self.client.get("/api/roster/year").json()["draft"]
        groups = {g["label"]: g for g in body["groups"]}
        self.assertEqual(groups["Year 2 · Batch A"]["to"], "Year 3 · Batch A")
        self.assertEqual(groups["Year 4 · Batch B"]["to"], "Graduates")
        self.assertEqual([a["name"] for a in body["away"]], ["Pupil 5"])
        self.assertEqual((body["totals"]["up"], body["totals"]["graduate"]), (5, 1))
        rows = self.client.get(f"/api/roster/year/students?batch={self.batches[2, 'A'].pk}").json()
        row = next(r for r in rows if r["id"] == self.two.pk)
        self.assertEqual((row["to"], row["exception"]), ("Year 3 · Batch A · Lambda", False))

    def test_exceptions_are_saved_checked_and_reset(self):
        draft = self.draft()
        with self.assertRaisesMessage(ValidationError, "would not move up"):
            self.choose(self.two, batch=self.key(draft, 2, "B"))
        with self.assertRaisesMessage(ValidationError, "would skip Year 3"):
            self.choose(self.two, batch=self.key(draft, 4, "B"))
        with self.assertRaisesMessage(ValidationError, "Choose a lab group in that batch"):
            self.choose(self.two, batch=self.key(draft, 3, "B"), lab="Enigma")
        with self.assertRaisesMessage(ValidationError, "no longer in this year's batches"):
            self.choose(Student(pk=999999))
        self.assertEqual(YearChange.objects.get().exceptions, {})
        self.choose(self.two, self.other, batch=self.key(draft, 3, "B"))
        self.choose(self.one, status="repeat")
        totals = year_change.detail(self.owner)["totals"]
        self.assertEqual((totals["up"], totals["repeat"], totals["problems"]), (4, 1, 0))
        self.choose(self.two, status="default")
        rows = {r["id"]: r for r in year_change.students(self.owner, self.batches[2, "A"].pk)}
        self.assertEqual(rows[self.two.pk]["to"], "Year 3 · Batch A · Lambda")
        self.assertEqual(rows[self.other.pk]["to"], "Year 3 · Batch B")

    def test_removed_batch_blocks_confirmation(self):
        draft = self.draft()
        draft.batches = [e for e in draft.batches if (e["year"], e["name"]) != (3, "A")]
        draft.save()
        self.assertEqual(year_change.detail(self.owner)["totals"]["problems"], 3)
        with self.assertRaisesMessage(ValidationError, "3 students still need a decision"):
            self.confirm(draft)
        self.assertEqual(AcademicPeriod.objects.count(), 1)

    # Confirming ----------------------------------------------------------------------------------

    def test_confirm_places_everyone_at_the_start_date(self):
        recipients = list(Recipient.objects.order_by("pk").values_list("pk", "user_id", "batch_id"))
        self.assertTrue(recipients)
        draft = self.draft()
        self.choose(self.other, status="repeat")
        self.choose(self.away, batch=self.key(draft, 3, "B"))
        done = self.confirm(draft)
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        self.assertEqual(timezone.localtime(at, year_change.zone()).isoformat()[:16], "2027-07-01T00:00")
        before, after = at - timedelta(seconds=1), at + timedelta(days=1)
        self.assertEqual(self.place(self.two, before), ("2026–27", 2, "A", "Lambda", "active"))
        expected = {
            self.one: ("2027–28", 2, "A", "Enigma", "active"),
            self.two: ("2027–28", 3, "A", "Lambda", "active"),
            self.other: ("2027–28", 2, "A", "Enigma", "repeat"),
            self.four: ("2026–27", 4, "B", None, "graduate"),
            self.away: ("2027–28", 3, "B", None, "active"),
        }
        for student, place in expected.items():
            self.assertEqual(self.place(student, after), place)
        self.assertEqual(self.subjects(self.two, before), {"YEAR2", "LAB2"})
        self.assertEqual(self.subjects(self.two, after), {"YEAR3"})
        self.assertEqual(self.subjects(self.other, after), {"YEAR2"})
        self.assertEqual(self.subjects(self.four, after), set())
        self.assertEqual(
            list(Recipient.objects.order_by("pk").values_list("pk", "user_id", "batch_id")), recipients
        )
        self.assertEqual(Audit.objects.get(action="roster.year.confirm").reason, "Results approved")
        # Confirming again changes nothing.
        self.assertEqual(
            year_change.confirm(self.owner, draft.pk, {}, "Again").operation_id, done.operation_id
        )
        self.assertEqual(Membership.objects.filter(student=self.two).count(), 2)
        with patch("django.utils.timezone.now", return_value=after):
            third = Batch.objects.get(period=done.target, year__number=3, name="A")
            self.assertIn(self.two.user_id, audiences.recipients([f"batch:{third.pk}"]))

    def test_stale_review_is_refused_and_says_what_changed(self):
        draft = self.draft()
        reviewed = year_change.Plan(draft).fingerprints()
        data = {
            "students": [self.two.pk],
            "status": "active",
            "batch": self.batches[2, "C"],
            "reason": "Swap",
        }
        roster.move(self.owner, uuid.uuid4(), data)
        with self.assertRaisesMessage(ValidationError, "Changed since you reviewed it: Year 2 · Batch A"):
            year_change.confirm(self.owner, draft.pk, reviewed, "Go")
        draft.name = "Renamed"
        draft.save()
        with self.assertRaisesMessage(ValidationError, "the set-up"):
            year_change.confirm(self.owner, draft.pk, reviewed, "Go")
        self.assertEqual(AcademicPeriod.objects.count(), 1)

    def test_permissions_reason_and_discard(self):
        draft = self.draft()
        with self.assertRaises(ValidationError):
            self.confirm(draft, reason=" ")
        publisher = User.objects.get(username="publisher")
        for call in (
            lambda: year_change.start(publisher),
            lambda: year_change.detail(publisher),
            lambda: year_change.confirm(publisher, draft.pk, {}, "No"),
            lambda: year_change.discard(publisher),
        ):
            with self.assertRaises(PermissionDenied):
                call()
        self.client.force_login(publisher)
        self.assertEqual(self.client.get("/api/roster/year").status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.post("discard").json(), {"draft": None})
        with self.assertRaisesMessage(ValidationError, "was discarded"):
            self.confirm(draft)
        self.assertNotEqual(self.draft().pk, draft.pk)

    def test_moving_students_only_does_not_allow_confirming(self):
        from portal.models import Assignment, Role, Scope

        mover = User.objects.create_user(username="mover", email="mover@example.invalid")
        role = Role.objects.create(name="Mover", rank=1, capabilities=["roster.manage"])
        Assignment.objects.create(
            user=mover, role=role, scope=Scope.objects.get(pk=1), assigned_by=self.owner, reason="Synthetic"
        )
        draft = year_change.start(mover)
        self.assertFalse(year_change.detail(mover)["can_confirm"])
        self.assertTrue(year_change.detail(self.owner)["can_confirm"])
        with self.assertRaises(PermissionDenied):
            year_change.confirm(mover, draft.pk, year_change.Plan(draft).fingerprints(), "Go")

    def test_starting_late_moves_students_from_now(self):
        late = timezone.make_aware(timezone.datetime(2027, 7, 20, 9), year_change.zone())
        with patch("django.utils.timezone.now", return_value=late):
            self.client.force_login(self.owner)
            page = self.client.get("/api/roster/batches").json()
            self.assertEqual((page["period"], page["batches"]), (None, []))
            self.confirm(self.draft())
            self.assertEqual(self.place(self.two, late)[:3], ("2027–28", 3, "A"))

    def test_a_year_added_by_hand_that_has_begun_is_still_the_one_to_move_into(self):
        target = academic.create_period(
            self.owner, {"name": "By hand", "starts": date(2027, 7, 1), "ends": date(2028, 6, 30)}
        )
        moved = academic.create_batch(
            self.owner, {"name": "A", "year": StudyYear.objects.get(number=3), "period": target}
        )
        late = timezone.make_aware(timezone.datetime(2027, 7, 20, 9), year_change.zone())
        with patch("django.utils.timezone.now", return_value=late):
            Membership.objects.filter(student=self.other).update(ends=late)
            Membership.objects.create(student=self.other, batch=moved, starts=late)
            draft = self.draft()
            self.assertEqual((draft.source, draft.target), (self.period, target))
            self.confirm(draft)
            self.assertEqual(self.place(self.two, late)[:4], ("By hand", 3, "A", "Lambda"))
            self.assertEqual(self.place(self.other, late)[:3], ("By hand", 3, "A"))
            self.assertEqual(self.subjects(self.two, late), {"YEAR3"})

    # After confirming ----------------------------------------------------------------------------

    def test_a_confirmed_year_is_not_prepared_twice(self):
        done = self.confirm(self.draft())
        with self.assertRaisesMessage(ValidationError, "2027–28 is already confirmed"):
            self.draft()
        self.assertEqual(self.post("start").status_code, 400)
        roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Wrong dates")
        self.assertEqual(self.draft().target, done.target)

    def test_a_student_can_leave_after_the_year_change_and_undo_brings_the_plan_back(self):
        done = self.confirm(self.draft())
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        data = {"students": [self.two.pk], "status": "withdraw", "reason": "Left", "acknowledged": True}
        warnings = roster.check_move(self.owner, data)["changes"][0]["warnings"]
        self.assertIn("The planned move to Year 3 · Batch A · Lambda is cancelled too.", warnings)
        left = roster.move(self.owner, uuid.uuid4(), data)
        for when in (timezone.now(), at):
            self.assertEqual(self.place(self.two, when)[1:], (2, "A", "Lambda", "withdraw"))
            self.assertEqual(self.subjects(self.two, when), set())
        roster.undo(self.owner, uuid.uuid4(), left.pk, "Stays after all")
        self.assertEqual(self.place(self.two, timezone.now())[4], "active")
        self.assertEqual(self.place(self.two, at), ("2027–28", 3, "A", "Lambda", "active"))
        self.assertEqual(self.subjects(self.two, at), {"YEAR3"})
        result = roster.undo(self.owner, uuid.uuid4(), done.operation_id, "No")
        self.assertEqual(result.payload["skipped"], [])
        self.assertEqual(self.place(self.two, at)[:3], ("2026–27", 2, "A"))
        self.assertEqual(self.subjects(self.two, at), {"YEAR2", "LAB2"})

    def test_a_change_for_next_year_never_touches_an_earlier_plan(self):
        done = self.confirm(self.draft())
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        swap = {"students": [self.two.pk], "status": "active", "reason": "Swap"}
        soon = timezone.now() + timedelta(days=5)
        roster.move(self.owner, uuid.uuid4(), {**swap, "batch": self.batches[2, "C"], "starts": soon})
        third = Batch.objects.get(period=done.target, year__number=3, name="C")
        roster.move(self.owner, uuid.uuid4(), {**swap, "batch": third, "planned": True})
        self.assertEqual(self.place(self.two, soon + timedelta(days=1))[:3], ("2026–27", 2, "C"))
        self.assertEqual(self.place(self.two, at)[:3], ("2027–28", 3, "C"))

    def test_moves_still_work_after_the_year_change_is_undone(self):
        done = self.confirm(self.draft())
        roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Not yet")
        lab = self.batches[2, "A"].lab_groups.get(name="Enigma")
        data = {"students": [self.two.pk], "status": "active", "reason": "Swap"}
        roster.move(self.owner, uuid.uuid4(), {**data, "batch": self.batches[2, "A"], "lab": lab})
        for when in (timezone.now(), timezone.now() + timedelta(days=700)):
            self.assertEqual(self.subjects(self.two, when), {"YEAR2"})

    def test_banner_and_undo_before_the_start(self):
        done = self.confirm(self.draft())
        page = self.client.get("/api/roster/batches").json()
        self.assertEqual((page["year_change"]["state"], page["year_change"]["count"]), ("confirmed", 6))
        self.assertEqual(page["upcoming"]["name"], "2027–28")
        third = next(b for b in page["upcoming"]["batches"] if (b["year"], b["name"]) == (3, "A"))
        self.assertEqual(third["students"], 3)
        rows = self.client.get(f"/api/roster/students?batch={third['id']}").json()["students"]
        self.assertEqual(
            [(r["name"], r["lab"], r["planned"]) for r in rows if r["id"] == self.two.pk],
            [("Pupil 2", "Lambda", None)],
        )
        roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Wrong dates")
        after = timezone.now() + timedelta(days=300)
        self.assertEqual(self.place(self.two, after), ("2026–27", 2, "A", "Lambda", "active"))
        self.assertEqual(self.subjects(self.two, after), {"YEAR2", "LAB2"})
        self.assertIsNone(self.client.get("/api/roster/batches").json()["year_change"])
        # The year can be prepared again, reusing the period and batches it created.
        again = self.draft()
        self.assertEqual(again.target_id, done.target_id)
        # Nobody is planned into it, so the wrong dates can be put right.
        body = year_change.detail(self.owner)
        self.assertFalse(body["locked"])
        batches = [{k: b[k] for k in ("key", "year", "name", "labs")} for b in body["batches"]]
        setup = {
            "name": "2027–28",
            "starts": "2027-08-02",
            "ends": "2028-06-30",
            "batches": batches,
            "skipped": [],
            "reviewed": body["reviewed"]["setup"],
        }
        self.assertEqual(self.post("setup", setup).status_code, 200)
        fixed = self.confirm(again)
        self.assertEqual(AcademicPeriod.objects.get(pk=done.target_id).starts, date(2027, 8, 2))
        self.assertTrue(fixed.operation.payload["at"].startswith("2027-08-02"))
        self.assertEqual(Batch.objects.count(), 24)

    def test_undo_after_the_start_returns_everyone_so_the_year_can_be_started_again(self):
        done = self.confirm(self.draft())
        at = timezone.datetime.fromisoformat(done.operation.payload["at"]) + timedelta(days=10)
        with patch("django.utils.timezone.now", return_value=at):
            roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Started too early")
            self.assertEqual(self.place(self.two, at), ("2026–27", 2, "A", "Lambda", "active"))
            self.assertEqual(self.place(self.four, at), ("2026–27", 4, "B", None, "active"))
            self.assertEqual(self.subjects(self.two, at), {"YEAR2", "LAB2"})
        with patch("django.utils.timezone.now", return_value=at + timedelta(days=1)):
            again = self.draft()
            self.assertEqual((again.source, again.target), (self.period, done.target))
            self.confirm(again)
        later = at + timedelta(days=2)
        self.assertEqual(self.place(self.two, later), ("2027–28", 3, "A", "Lambda", "active"))
        self.assertEqual(self.place(self.four, later)[4], "graduate")
        self.assertEqual(self.subjects(self.two, later), {"YEAR3"})

    def test_undoing_a_changed_plan_never_brings_an_undone_year_change_back(self):
        for days in (-10, 5):  # before next year starts, and after
            with self.subTest(days=days), transaction.atomic():
                done = self.confirm(self.draft())
                at = timezone.datetime.fromisoformat(done.operation.payload["at"])
                batch = Batch.objects.get(period=done.target, year__number=3, name="C")
                data = {"students": [self.two.pk], "status": "active", "batch": batch, "planned": True}
                changed = roster.move(self.owner, uuid.uuid4(), {**data, "reason": "Asked"})
                with patch("django.utils.timezone.now", return_value=at + timedelta(days=days)):
                    result = roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Not yet")
                    self.assertEqual([s["name"] for s in result.payload["skipped"]], ["Pupil 2"])
                    roster.undo(self.owner, uuid.uuid4(), changed.pk, "Not that either")
                    after = at + timedelta(days=30)
                    self.assertEqual(self.place(self.two, after), ("2026–27", 2, "A", "Lambda", "active"))
                    self.assertEqual(self.subjects(self.two, after), {"YEAR2", "LAB2"})
                transaction.set_rollback(True)

    def test_a_planned_graduation_can_be_changed_to_repeating_the_year(self):
        done = self.confirm(self.draft())
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        page = self.client.get("/api/roster/batches").json()["upcoming"]
        self.assertEqual((page["leaving"], page["missing"]), (1, 0))
        [row] = self.client.get("/api/roster/students?next=leaving").json()["students"]
        self.assertEqual((row["id"], row["status"]), (self.four.pk, "graduate"))
        batch = Batch.objects.get(period=done.target, year__number=4, name="B")
        data = {"students": [self.four.pk], "status": "active", "batch": batch, "planned": True}
        self.assertEqual(
            roster.check_move(self.owner, data)["changes"][0]["warnings"], ["Stays in Year 4 next year."]
        )
        data |= {"status": "repeat", "reason": "Failed", "acknowledged": True}
        changed = roster.move(self.owner, uuid.uuid4(), data)
        self.assertEqual(self.place(self.four, timezone.now())[:3], ("2026–27", 4, "B"))
        self.assertEqual(self.place(self.four, at), ("2027–28", 4, "B", None, "repeat"))
        self.assertEqual(self.client.get("/api/roster/batches").json()["upcoming"]["leaving"], 0)
        roster.undo(self.owner, uuid.uuid4(), changed.pk, "Passed after all")
        self.assertEqual(self.place(self.four, at)[4], "graduate")

    def test_a_student_the_year_change_did_not_move_is_listed_and_can_be_placed(self):
        def missing():
            count = self.client.get("/api/roster/batches").json()["upcoming"]["missing"]
            rows = self.client.get("/api/roster/students?next=missing").json()["students"]
            self.assertEqual(len(rows), count)
            return [row["id"] for row in rows]

        done = self.confirm(self.draft())
        self.assertEqual(missing(), [])  # whoever is on leave stays away
        late = type(self).add(1, "A", "Lambda")
        self.assertEqual(missing(), [late.pk])
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        batch = Batch.objects.get(period=done.target, year__number=2, name="A")
        Batch.objects.filter(pk=batch.pk).update(capacity=1)
        data = {"students": [late.pk], "status": "active", "batch": batch, "starts": at, "reason": "Joined"}
        # The size counts those planned into next year's batch.
        self.assertEqual(roster.check_move(self.owner, data)["notes"], ["Batch A will have 2 of 1 students."])
        roster.move(self.owner, uuid.uuid4(), {**data, "acknowledged": True})
        self.assertEqual(missing(), [])
        self.assertEqual(self.place(late, at), ("2027–28", 2, "A", "Lambda", "active"))
        with self.assertRaisesMessage(ValidationError, "Change it under Next year"):
            roster.check_move(self.owner, data)

    def test_the_current_year_can_be_corrected_while_graduations_are_planned(self):
        self.confirm(self.draft())
        values = {"name": "2026–2027", "starts": date(2026, 6, 28), "ends": self.period.ends}
        academic.change_period(self.owner, {"period": self.period, **values})
        self.assertEqual(AcademicPeriod.objects.filter(**values).count(), 1)

    def test_a_move_before_the_start_keeps_the_plan_and_is_undone_with_it(self):
        done = self.confirm(self.draft())
        data = {
            "students": [self.two.pk],
            "status": "active",
            "batch": self.batches[2, "C"],
            "reason": "Swap",
        }
        roster.move(self.owner, uuid.uuid4(), data)
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        self.assertEqual(self.place(self.two, at)[:3], ("2027–28", 3, "A"))
        result = roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Not yet")
        self.assertEqual(result.payload["skipped"], [])
        self.assertEqual(self.place(self.two, at)[:3], ("2026–27", 2, "C"))

    def test_changing_one_planned_move_and_undoing_that_change(self):
        done = self.confirm(self.draft())
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        batch = Batch.objects.get(period=done.target, year__number=3, name="C")
        data = {
            "students": [self.two.pk],
            "status": "active",
            "batch": batch,
            "planned": True,
            "reason": "Asked",
        }
        check = roster.check_move(self.owner, data)
        self.assertEqual(
            (check["changes"][0]["before"], check["needs_confirmation"]), ("Year 3 · Batch A · Lambda", False)
        )
        changed = roster.move(self.owner, uuid.uuid4(), data)
        self.assertEqual(self.place(self.two, at)[:3], ("2027–28", 3, "C"))
        self.assertEqual(self.place(self.two, timezone.now())[:3], ("2026–27", 2, "A"))
        repeat = {
            **data,
            "status": "repeat",
            "batch": Batch.objects.get(period=done.target, year__number=2, name="A"),
        }
        with self.assertRaisesMessage(ValidationError, "Confirm that this is intended"):
            roster.move(self.owner, uuid.uuid4(), repeat)
        with self.assertRaisesMessage(ValidationError, "no planned move"):
            roster.check_move(self.owner, {**data, "students": [self.away.pk]})
        # Undoing the change brings the original plan back; undoing the year skips and names a changed one.
        roster.undo(self.owner, uuid.uuid4(), changed.pk, "Changed their mind")
        self.assertEqual(self.place(self.two, at), ("2027–28", 3, "A", "Lambda", "active"))
        roster.move(self.owner, uuid.uuid4(), data)
        result = roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Not yet")
        self.assertEqual([s["name"] for s in result.payload["skipped"]], ["Pupil 2"])
        self.assertEqual(self.place(self.other, at)[:3], ("2026–27", 2, "A"))
        self.assertEqual(self.place(self.two, at)[:3], ("2027–28", 3, "C"))

    def test_queries_do_not_grow_with_students(self):
        def measure():
            counts = []
            for call in (
                lambda: self.client.get("/api/roster/year"),
                lambda: self.client.get(f"/api/roster/year/students?batch={self.batches[2, 'A'].pk}"),
                lambda: self.confirm(YearChange.objects.get(state="draft")),
                lambda: self.client.get("/api/roster/batches"),
            ):
                with CaptureQueriesContext(connection) as queries:
                    call()
                counts.append(len(queries))
            operation = YearChange.objects.filter(state="confirmed").latest("pk").operation_id
            with CaptureQueriesContext(connection) as queries:
                roster.undo(self.owner, uuid.uuid4(), operation, "Again")
            return [*counts, len(queries)]

        self.confirm(self.draft())  # creates next year's batches, so both measurements reuse them
        roster.undo(self.owner, uuid.uuid4(), YearChange.objects.get().operation_id, "First")
        self.draft()
        before = measure()
        for _ in range(12):
            type(self).add(2, "A", "Lambda")
            type(self).add(1, "A", "Enigma")
        self.draft()
        self.assertEqual(measure(), before)

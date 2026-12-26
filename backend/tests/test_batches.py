"""The Batches page: moving students, asking twice for serious changes, and undoing."""

import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import academic, audiences, batches, roster
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Audit,
    Batch,
    Enrolment,
    LabGroup,
    Membership,
    Recipient,
    RosterOperation,
    Student,
    StudyYear,
    Subject,
)


@override_settings(DEBUG=True)
class BatchMoveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.period = AcademicPeriod.objects.get()
        cls.batches = {(b.year.number, b.name): b for b in Batch.objects.select_related("year")}
        cls.a, cls.b, cls.c = (cls.batches[2, name] for name in "ABC")
        cls.labs = {
            (batch.name, name): LabGroup.objects.create(batch=batch, name=name)
            for batch in (cls.a, cls.b)
            for name in ("Enigma", "Lambda")
        }
        cohort = AdmissionCohort.objects.first()
        cls.people = []
        for index in range(4):
            user = User.objects.create_user(
                username=f"mover{index}",
                first_name="Mover",
                last_name=str(index),
                email=f"m{index}@example.invalid",
            )
            student = Student.objects.create(user=user, registration=f"MOVE-{index}", admission_cohort=cohort)
            Membership.objects.create(
                student=student,
                batch=cls.a,
                lab_group=cls.labs["A", "Enigma"],
                starts=timezone.now() - timedelta(days=30),
            )
            cls.people.append(student)
        for code, batch in [("SUBA", cls.a), ("SUBB", cls.b), ("SUBY3", cls.batches[3, "A"])]:
            academic.create_offering(
                cls.owner,
                {
                    "subject": Subject.objects.create(code=code, name=code),
                    "period": cls.period,
                    "batches": [batch],
                },
            )

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.owner)
        self.student = self.people[0]

    def data(self, *students, **changes):
        return {
            "students": [s.pk for s in students or [self.student]],
            "status": "active",
            "batch": self.b,
            "lab": self.labs["B", "Lambda"],
            "starts": None,
            "reason": "Synthetic reason",
            **changes,
        }

    def move(self, *students, **changes):
        return roster.move(self.owner, uuid.uuid4(), self.data(*students, **changes))

    def undo(self, operation, reason="Synthetic mistake"):
        return roster.undo(self.owner, uuid.uuid4(), operation.pk, reason)

    def now(self, student=None):
        m = roster.current_membership(student or self.student, timezone.now())
        return (m.batch, m.lab_group.name if m.lab_group else None, m.status)

    def subjects(self, student=None, at=None):
        at = at or timezone.now()
        return set(
            Enrolment.objects.filter(student=student or self.student, starts__lte=at, cancelled_at=None)
            .exclude(ends__lte=at)
            .values_list("offering__subject__code", flat=True)
        )

    def post(self, route, data):
        return self.client.post(f"/api/roster/{route}", data, content_type="application/json")

    # Moving --------------------------------------------------------------------------------------

    def test_same_year_move_is_one_step_and_updates_lab_and_subjects(self):
        check = roster.check_move(self.owner, self.data(self.people[0], self.people[1]))
        self.assertFalse(check["needs_confirmation"])
        self.assertEqual(
            [(c["before"], c["after"]) for c in check["changes"]],
            [("Year 2 · Batch A · Enigma", "Year 2 · Batch B · Lambda")] * 2,
        )
        self.assertEqual(
            (check["changes"][0]["subjects_end"], check["changes"][0]["subjects_start"]), (["SUBA"], ["SUBB"])
        )
        operation = self.move(self.people[0], self.people[1])
        for student in self.people[:2]:
            self.assertEqual(self.now(student), (self.b, "Lambda", "active"))
            self.assertEqual(self.subjects(student), {"SUBB"})
        self.assertEqual(self.now(self.people[2])[0], self.a)
        self.assertEqual(
            Audit.objects.get(action="roster.confirm", target=str(operation.pk)).reason, "Synthetic reason"
        )

    def test_lab_is_kept_by_name_asked_for_or_changed_alone(self):
        self.move(lab=None)
        self.assertEqual(self.now(), (self.b, "Enigma", "active"))
        LabGroup.objects.create(batch=self.c, name="Other")
        with self.assertRaisesMessage(ValidationError, "Choose a lab group in Batch C."):
            self.move(batch=self.c, lab=None)
        with self.assertRaisesMessage(ValidationError, "Choose a lab group in the destination batch."):
            self.move(batch=self.c, lab=self.labs["A", "Enigma"])
        self.move(batch=self.b, lab=self.labs["B", "Lambda"])
        self.assertEqual(self.now(), (self.b, "Lambda", "active"))
        with self.assertRaisesMessage(ValidationError, "is already there"):
            self.move(batch=self.b, lab=self.labs["B", "Lambda"])

    def test_serious_changes_are_refused_until_acknowledged_one_student_at_a_time(self):
        fourth = self.batches[4, "A"]
        LabGroup.objects.create(batch=fourth, name="Enigma")
        cases = [
            ({"batch": fourth, "lab": None}, "Moves up from Year 2 to Year 4. Skips Year 3."),
            ({"batch": self.batches[1, "A"], "lab": None}, "Moves back from Year 2 to Year 1."),
            ({"batch": self.a, "lab": None, "status": "repeat"}, "Will be recorded as repeating Year 2."),
            ({"batch": None, "lab": None, "status": "leave"}, "Will be on leave"),
            ({"batch": None, "lab": None, "status": "defer"}, "Will be deferred"),
            ({"batch": None, "lab": None, "status": "withdraw"}, "Will be recorded as withdrawn"),
            ({"batch": None, "lab": None, "status": "graduate"}, "Will be recorded as graduated"),
        ]
        for changes, message in cases:
            with self.subTest(changes=changes):
                with self.assertRaisesMessage(ValidationError, message):
                    self.move(**changes)
                with self.assertRaisesMessage(ValidationError, "one student at a time"):
                    self.move(self.people[0], self.people[1], acknowledged=True, **changes)
        self.assertFalse(RosterOperation.objects.exists())
        self.move(batch=fourth, lab=None, acknowledged=True)
        self.assertEqual(self.now(), (fourth, "Enigma", "active"))  # the lab of the same name is kept

    def test_a_later_year_cannot_be_repeated(self):
        for batch in (self.a, self.batches[1, "A"]):
            check = roster.check_move(self.owner, self.data(batch=batch, lab=None, status="repeat"))
            self.assertIn(
                f"Will be recorded as repeating Year {batch.year.number}.", check["changes"][0]["warnings"]
            )
        with self.assertRaisesMessage(ValidationError, "is in Year 2 and cannot repeat Year 3."):
            self.move(batch=self.batches[3, "A"], lab=None, status="repeat", acknowledged=True)
        self.assertEqual(self.now(), (self.a, "Enigma", "active"))

    def test_leave_and_return_stop_and_restart_notices(self):
        self.move(batch=None, lab=None, status="leave", acknowledged=True)
        self.assertEqual(self.now(), (self.a, "Enigma", "leave"))
        self.assertEqual(self.subjects(), set())
        self.assertNotIn(self.student.user_id, audiences.recipients([f"batch:{self.a.pk}"]))
        back = self.data(batch=self.a, lab=None)
        self.assertIn(
            "Returns to study", " ".join(roster.check_move(self.owner, back)["changes"][0]["warnings"])
        )
        self.move(batch=self.a, lab=None, acknowledged=True)
        self.assertEqual(self.subjects(), {"SUBA"})
        self.assertIn(self.student.user_id, audiences.recipients([f"batch:{self.a.pk}"]))

    def test_reason_and_permission_are_required(self):
        for reason in ("", "   "):
            with self.assertRaises(ValidationError):
                self.move(reason=reason)
        operation = self.move()
        with self.assertRaises(ValidationError):
            self.undo(operation, " ")
        for name in ("publisher", "student"):
            user = User.objects.get(username=name)
            for call in (
                lambda: roster.move(user, uuid.uuid4(), self.data()),
                lambda: roster.undo(user, uuid.uuid4(), operation.pk, "No"),
                lambda: roster.batch_directory(user),
                lambda: roster.student_rows(user, term="mover"),
                lambda: roster.recent_moves(user),
            ):
                with self.assertRaises(PermissionDenied):
                    call()

    def test_repeating_a_request_moves_nobody_twice(self):
        key = uuid.uuid4()
        first = roster.move(self.owner, key, self.data())
        self.assertEqual(roster.move(self.owner, key, self.data()).pk, first.pk)
        self.assertEqual(Membership.objects.filter(student=self.student).count(), 2)
        with self.assertRaisesMessage(ValidationError, "already used"):
            roster.move(self.owner, key, self.data(reason="Something else"))

    def test_move_before_a_planned_placement_keeps_the_plan(self):
        planned = self.move(starts=timezone.now() + timedelta(days=20))
        check = roster.check_move(self.owner, self.data(batch=self.c, lab=None))
        self.assertEqual(check["changes"][0]["planned"]["label"], "Year 2 · Batch B · Lambda")
        self.move(batch=self.c, lab=None)
        later = timezone.now() + timedelta(days=21)
        self.assertEqual(self.now()[0], self.c)
        self.assertEqual(roster.current_membership(self.student, later).batch, self.b)
        self.assertEqual((self.subjects(), self.subjects(at=later)), (set(), {"SUBB"}))
        # Leaving cancels the plan too, and undoing that brings it back.
        left = self.move(batch=None, lab=None, status="withdraw", acknowledged=True)
        self.assertEqual(roster.current_membership(self.student, later).status, "withdraw")
        self.assertEqual(self.subjects(at=later), set())
        self.undo(left)
        self.assertEqual(roster.current_membership(self.student, later).batch, self.b)
        # Undoing the plan keeps the move made in between.
        self.undo(planned)
        self.assertEqual(roster.current_membership(self.student, later).batch, self.c)

    def next_year(self):
        """The next academic year with Year 3 · Batch A (Lambda) and B in it, and its first moment."""
        start = self.period.ends + timedelta(days=1)
        period = academic.create_period(
            self.owner, {"name": "Next", "starts": start, "ends": start + timedelta(days=364)}
        )
        found = [
            academic.create_batch(self.owner, {"name": name, "year": self.year(3), "period": period})
            for name in "AB"
        ]
        LabGroup.objects.create(batch=found[0], name="Lambda")
        midnight = timezone.datetime.combine(start, timezone.datetime.min.time())
        return *found, timezone.make_aware(midnight, timezone.get_fixed_timezone(330)) + timedelta(hours=1)

    @staticmethod
    def year(number):
        return StudyYear.objects.get(number=number)

    def test_the_check_and_the_move_refuse_the_same_dates(self):
        third, _, at = self.next_year()
        ended = Membership.objects.get(student=self.people[3])
        for changes, message in (
            ({"starts": timezone.now() - timedelta(days=1)}, "not in the past"),
            ({"starts": at}, "within the target batch’s academic period"),
            ({"batch": third, "lab": None, "status": "active"}, "within the target batch’s academic period"),
        ):
            for call in (roster.check_move, lambda who, data: roster.move(who, uuid.uuid4(), data)):
                with self.subTest(changes=str(changes)), self.assertRaisesMessage(ValidationError, message):
                    call(self.owner, self.data(**changes))
        with patch("django.utils.timezone.now", return_value=at):
            data = self.data(ended.student, batch=None, lab=None, status="leave")
            with self.assertRaisesMessage(ValidationError, "has no batch in this academic year"):
                roster.check_move(self.owner, data)
            check = roster.check_move(self.owner, {**data, "status": "withdraw"})
            self.assertTrue(check["needs_confirmation"])

    def test_staying_in_the_same_study_year_for_another_year_is_asked_twice(self):
        *_, at = self.next_year()
        again = academic.create_batch(
            self.owner, {"name": "A", "year": self.year(2), "period": AcademicPeriod.objects.get(name="Next")}
        )
        with patch("django.utils.timezone.now", return_value=at):
            check = roster.check_move(self.owner, self.data(batch=again, lab=None))
        self.assertEqual(check["changes"][0]["warnings"], ["Stays in Year 2 for another academic year."])

    def test_a_repeated_year_is_kept_for_each_student_moved_within_it(self):
        self.move(batch=self.a, lab=None, status="repeat", acknowledged=True)
        self.move(self.people[0], self.people[1])
        self.assertEqual(self.now(self.people[0]), (self.b, "Lambda", "repeat"))
        self.assertEqual(self.now(self.people[1]), (self.b, "Lambda", "active"))

    def test_only_what_was_shown_is_confirmed(self):
        third = self.data(batch=self.batches[3, "A"], lab=None, acknowledged=True)
        shown = roster.check_move(self.owner, third)["changes"][0]["warnings"]
        self.move(batch=self.batches[4, "A"], lab=None, acknowledged=True)
        with self.assertRaisesMessage(ValidationError, "changed since you looked"):
            roster.move(self.owner, uuid.uuid4(), {**third, "warnings": shown})
        shown = roster.check_move(self.owner, third)["changes"][0]["warnings"]
        roster.move(self.owner, uuid.uuid4(), {**third, "warnings": shown})
        self.assertEqual(self.now()[0], self.batches[3, "A"])

    def test_a_deactivated_student_is_listed_last_and_can_leave(self):
        User.objects.filter(pk=self.student.user_id).update(is_active=False)
        for query in (f"batch={self.a.pk}", "q=mover"):
            rows = self.client.get(f"/api/roster/students?{query}").json()["students"]
            self.assertEqual([(r["id"], r["active"]) for r in rows][-1], (self.student.pk, False))
        self.move(*Student.objects.filter(membership__batch=self.a, user__is_active=True))
        blocked = batches.check_removal(self.owner, self.a)
        self.assertEqual(blocked["students"], 1)
        self.assertEqual([(p["name"], p["active"]) for p in blocked["overlooked"]], [("Mover 0", False)])
        # Moving them does not count towards the size of the batch.
        here = Membership.objects.filter(batch=self.b, ends=None, student__user__is_active=True).count()
        Batch.objects.filter(pk=self.b.pk).update(capacity=here)
        self.assertEqual(roster.check_move(self.owner, self.data())["notes"], [])
        self.move()
        self.assertEqual(batches.check_removal(self.owner, self.a)["students"], 0)
        batches.remove(self.owner, self.a, "Empty")

    def test_a_batch_or_lab_removed_a_moment_ago_takes_nobody(self):
        """The request read these before the lock; somebody else removed them meanwhile."""
        for data in (self.data(), self.data(batch=self.c, lab=None)):
            stale = data["lab"] or data["batch"]
            type(stale).objects.filter(pk=stale.pk).update(archived_at=timezone.now())
            for call in (roster.check_move, lambda who, body: roster.move(who, uuid.uuid4(), body)):
                with (
                    self.subTest(stale=str(stale)),
                    self.assertRaisesMessage(ValidationError, "Somebody removed"),
                ):
                    call(self.owner, data)
        self.assertEqual(self.now(), (self.a, "Enigma", "active"))

    # Undo ----------------------------------------------------------------------------------------

    def test_undo_before_it_starts_restores_the_earlier_placement(self):
        original = Membership.objects.get(student=self.student)
        at = timezone.now() + timedelta(days=3)
        operation = self.move(starts=at)
        self.assertEqual(self.now()[0], self.a)
        self.undo(operation)
        original.refresh_from_db()
        self.assertIsNone(original.ends)
        after = at + timedelta(days=1)
        self.assertEqual(roster.current_membership(self.student, after).pk, original.pk)
        self.assertEqual(self.subjects(at=after), {"SUBA"})
        self.assertEqual(Membership.objects.filter(student=self.student, cancelled_at=None).count(), 1)
        with self.assertRaisesMessage(ValidationError, "already undone"):
            self.undo(operation)

    def test_undo_after_it_starts_adds_a_placement_and_keeps_history(self):
        operation = self.move()
        moved = Membership.objects.get(roster_operation=operation)
        key = uuid.uuid4()
        result = roster.undo(self.owner, key, operation.pk, "Wrong student")
        self.assertEqual(roster.undo(self.owner, key, operation.pk, "Wrong student").pk, result.pk)
        self.assertEqual(self.now(), (self.a, "Enigma", "active"))
        self.assertEqual(self.subjects(), {"SUBA"})
        moved.refresh_from_db()
        self.assertIsNone(moved.cancelled_at)
        self.assertIsNotNone(moved.ends)
        self.assertEqual(Membership.objects.filter(student=self.student).count(), 3)
        with self.assertRaisesMessage(ValidationError, "Nothing is left to undo"):
            self.undo(operation)
        with self.assertRaisesMessage(ValidationError, "Only a completed move"):
            self.undo(result)

    def test_undo_leaves_nobody_in_or_without_a_removed_lab(self):
        moved = self.move(batch=self.a, lab=self.labs["A", "Lambda"])
        elsewhere = self.move(self.people[1])
        LabGroup.objects.filter(batch=self.a, name="Enigma").update(archived_at=timezone.now())
        self.assertEqual([m["can_undo"] for m in roster.recent_moves(self.owner)], [True, False])
        with self.assertRaisesMessage(ValidationError, "Enigma was removed"):
            self.undo(moved)
        self.assertEqual(self.now(), (self.a, "Lambda", "active"))
        # Back in another batch, a student is better off without a lab than in the wrong batch.
        self.undo(elsewhere)
        self.assertEqual(self.now(self.people[1]), (self.a, None, "active"))

    def test_undoing_a_changed_plan_leaves_no_gap_and_no_removed_lab(self):
        third, other, at = self.next_year()
        self.move(batch=third, lab=third.lab_groups.get(), starts=at, acknowledged=True)
        last = self.move(batch=other, lab=None, starts=at + timedelta(days=20))
        changed = self.move(batch=other, lab=None, planned=True)
        self.undo(last)
        third.lab_groups.update(archived_at=timezone.now())
        self.undo(changed)
        for days in (0, 30, 300):
            m = roster.current_membership(self.student, at + timedelta(days=days))
            self.assertEqual((m.batch, m.lab_group), (third, None))

    def test_moves_that_can_be_undone_stay_in_the_list(self):
        planned = self.move(starts=timezone.now() + timedelta(days=20))
        now = planned.created
        RosterOperation.objects.bulk_create(
            RosterOperation(
                id=uuid.uuid4(),
                actor=self.owner,
                confirmed=True,
                created=now + timedelta(seconds=n + 1),
                payload={"at": now.isoformat(), "moves": []},
            )
            for n in range(25)
        )
        moves = roster.recent_moves(self.owner)
        self.assertEqual((len(moves), moves[-1]["id"], moves[-1]["can_undo"]), (21, str(planned.pk), True))
        self.undo(planned)
        self.assertNotIn(str(planned.pk), [m["id"] for m in roster.recent_moves(self.owner)])

    def test_undo_window_ends_after_fourteen_days(self):
        operation = self.move()
        at = timezone.datetime.fromisoformat(operation.payload["at"])
        with patch("django.utils.timezone.now", return_value=at + timedelta(days=14, seconds=1)):
            with self.assertRaisesMessage(ValidationError, "for 14 days"):
                self.undo(operation)
        with patch("django.utils.timezone.now", return_value=at + timedelta(days=14)):
            self.assertTrue(roster.recent_moves(self.owner)[0]["can_undo"])
            self.undo(operation)
            self.assertEqual(self.now()[0], self.a)

    def test_undo_skips_and_names_students_changed_since(self):
        operation = self.move(*self.people[:3])
        self.move(self.people[0], batch=self.c, lab=None)
        result = self.undo(operation)
        self.assertEqual(result.payload["skipped"], [{"name": "Mover 0", "why": "changed again since"}])
        self.assertEqual([self.now(s)[0] for s in self.people[:3]], [self.c, self.a, self.a])

    def test_undo_after_the_year_ends_returns_to_the_same_study_year(self):
        start = self.period.ends + timedelta(days=1)
        later = academic.create_period(
            self.owner, {"name": "Next", "starts": start, "ends": start + timedelta(days=364)}
        )
        third = academic.create_batch(
            self.owner, {"name": "A", "year": StudyYear.objects.get(number=3), "period": later}
        )
        at = timezone.make_aware(timezone.datetime.combine(start, timezone.datetime.min.time()))
        operation = self.move(batch=third, lab=None, starts=at + timedelta(hours=1), acknowledged=True)
        # The rest of the college has left the old year too.
        Membership.objects.exclude(student=self.student).update(ends=at)
        with patch("django.utils.timezone.now", return_value=at + timedelta(days=5)):
            with self.assertRaisesMessage(ValidationError, "no Year 2 · Batch A this year"):
                self.undo(operation)
            second = academic.create_batch(self.owner, {"name": "A", "year": self.a.year, "period": later})
            LabGroup.objects.create(batch=second, name="Enigma")
            self.undo(operation)
            self.assertEqual(self.now(), (second, "Enigma", "repeat"))

    def test_undo_returns_to_the_old_year_while_the_college_is_still_in_it(self):
        start = self.period.ends + timedelta(days=1)
        later = academic.create_period(
            self.owner, {"name": "Next", "starts": start, "ends": start + timedelta(days=364)}
        )
        third = academic.create_batch(
            self.owner, {"name": "A", "year": StudyYear.objects.get(number=3), "period": later}
        )
        at = timezone.make_aware(timezone.datetime.combine(start, timezone.datetime.min.time()))
        with patch("django.utils.timezone.now", return_value=at + timedelta(days=5)):
            operation = self.move(batch=third, lab=None, acknowledged=True)
        with patch("django.utils.timezone.now", return_value=at + timedelta(days=6)):
            self.undo(operation)
            self.assertEqual(self.now(), (self.a, "Enigma", "active"))

    def test_a_second_move_for_the_same_moment_is_refused_when_it_is_checked(self):
        at = timezone.now() + timedelta(days=3)
        self.move(starts=at)
        for change in (
            self.data(batch=self.c, lab=None, starts=at),
            self.data(batch=None, lab=None, status="withdraw", starts=at),
        ):
            for call in (
                lambda: roster.check_move(self.owner, change),
                lambda: roster.move(self.owner, uuid.uuid4(), {**change, "acknowledged": True}),
            ):
                with self.assertRaisesMessage(ValidationError, "already has a move at this moment. Undo it"):
                    call()

    def test_a_planned_withdrawal_is_shown_as_one(self):
        at = timezone.now() + timedelta(days=3)
        self.move(status="withdraw", batch=None, lab=None, starts=at, acknowledged=True)
        [row] = roster.student_rows(self.owner, term="mover 0")["students"]
        self.assertEqual((row["status"], row["planned"]["status"]), ("active", "withdraw"))
        swap = roster.check_move(self.owner, self.data())["changes"][0]
        self.assertEqual(swap["planned"]["status"], "withdraw")
        left = self.data(status="withdraw", batch=None, lab=None)
        self.assertIn(
            "The planned withdrawal is cancelled too.",
            roster.check_move(self.owner, left)["changes"][0]["warnings"],
        )

    def test_past_recipients_stay_unchanged(self):
        def snapshot():
            return list(
                Recipient.objects.order_by("pk").values_list("pk", "user_id", "batch_id", "acknowledged_at")
            )

        demo = User.objects.get(username="student").student
        before = snapshot()
        self.assertTrue(before)
        self.undo(self.move(demo))
        self.assertEqual(snapshot(), before)

    # Page and HTTP -------------------------------------------------------------------------------

    def test_directory_students_and_search(self):
        self.move(self.people[1])
        self.move(self.people[2], batch=None, lab=None, status="leave", acknowledged=True)
        new = User.objects.create_user(username="unplaced", first_name="Una", last_name="Placed")
        Student.objects.create(
            user=new, registration="NEW-1", admission_cohort=AdmissionCohort.objects.first()
        )
        page = self.client.get("/api/roster/batches").json()
        batches = {(b["year"], b["name"]): b for b in page["batches"]}
        self.assertEqual((batches[2, "A"]["students"], batches[2, "A"]["away"]), (3, 1))
        self.assertEqual(
            {lab["name"]: lab["students"] for lab in batches[2, "A"]["labs"]}, {"Enigma": 2, "Lambda": 0}
        )
        self.assertEqual(page["unplaced"], 1)
        rows = self.client.get(f"/api/roster/students?batch={self.a.pk}").json()["students"]
        self.assertEqual([r["name"] for r in rows if r["status"] == "leave"], ["Mover 2"])
        self.assertEqual(len(rows), 4)
        found = self.client.get("/api/roster/students?q=mover 1").json()
        self.assertEqual((found["total"], found["students"][0]["placement"]), (1, "Year 2 · Batch B"))
        self.assertEqual(
            self.client.get("/api/roster/students?q=move-3").json()["students"][0]["lab"], "Enigma"
        )
        self.assertEqual(self.client.get("/api/roster/students").json()["students"], [])
        unplaced = self.client.get("/api/roster/students?unplaced=1").json()["students"]
        self.assertEqual([(r["name"], r["placement"]) for r in unplaced], [("Una Placed", None)])

    def test_http_round_trip_and_recent_moves(self):
        body = {"students": [self.student.pk], "batch": self.b.pk, "lab": self.labs["B", "Lambda"].pk}
        self.assertEqual(
            self.post("move-check", body).json()["changes"][0]["after"], "Year 2 · Batch B · Lambda"
        )
        key = str(uuid.uuid4())
        self.assertEqual(self.post("move", {**body, "operation_id": key}).status_code, 400)
        self.assertEqual(
            self.post("move", {**body, "operation_id": key, "reason": "Asked"}).json()["count"], 1
        )
        row = self.client.get("/api/roster/moves").json()[0]
        self.assertEqual((row["names"], row["reason"], row["can_undo"]), (["Mover 0"], "Asked", True))
        self.assertEqual(row["to"], "Year 2 · Batch B · Lambda")
        undone = self.post("undo", {"operation_id": str(uuid.uuid4()), "undoes": key, "reason": "Oops"})
        self.assertEqual((undone.json()["count"], undone.json()["skipped"]), (1, []))
        rows = self.client.get("/api/roster/moves").json()
        self.assertEqual([(r["kind"], r["can_undo"]) for r in rows], [("undo", False), ("move", False)])
        self.client.force_login(User.objects.get(username="publisher"))
        for route in ("batches", "students?q=a", "moves"):
            self.assertEqual(self.client.get(f"/api/roster/{route}").status_code, 403)
        self.assertEqual(self.post("move", {}).status_code, 403)

    def test_page_queries_do_not_grow_with_students(self):
        self.move(self.people[0], self.people[1])
        self.move(self.people[2])
        nobody = User.objects.create_user(username="waiting", first_name="Mover", last_name="Waiting")
        Student.objects.create(
            user=nobody, registration="WAIT", admission_cohort=AdmissionCohort.objects.first()
        )
        routes = [
            "batches",
            f"students?batch={self.b.pk}",
            "students?q=mover",
            "students?unplaced=1",
            "moves",
        ]

        def measure():
            counts = []
            for route in routes:
                with CaptureQueriesContext(connection) as queries:
                    self.assertEqual(self.client.get(f"/api/roster/{route}").status_code, 200)
                counts.append(len(queries))
            return counts

        before = measure()
        cohort = AdmissionCohort.objects.first()
        more = []
        for index in range(10, 22):
            user = User.objects.create_user(
                username=f"mover{index}", first_name="Mover", last_name=str(index)
            )
            student = Student.objects.create(user=user, registration=f"MOVE-{index}", admission_cohort=cohort)
            if index % 4:
                Membership.objects.create(
                    student=student,
                    batch=self.a,
                    lab_group=self.labs["A", "Enigma"],
                    starts=timezone.now() - timedelta(days=9),
                )
                more.append(student)
        self.move(*more[:4])
        for student in more[4:]:
            self.move(student)
        self.assertEqual(measure(), before)

    def test_moving_many_costs_as_many_queries_as_moving_a_few(self):
        def measure(students):
            counts = []
            for call in (
                lambda: roster.check_move(self.owner, self.data(*students)),
                lambda: self.move(*students),
            ):
                with CaptureQueriesContext(connection) as queries:
                    call()
                counts.append(len(queries))
            return counts

        more = []
        for index in range(20):
            user = User.objects.create_user(username=f"many{index}", first_name="Many", last_name=str(index))
            student = Student.objects.create(
                user=user, registration=f"MANY-{index}", admission_cohort=AdmissionCohort.objects.first()
            )
            Membership.objects.create(
                student=student,
                batch=self.a,
                lab_group=self.labs["A", "Enigma"],
                starts=timezone.now() - timedelta(days=9),
            )
            more.append(student)
        measure(self.people[:1])  # The first call also looks up who this user is.
        for few, many in zip(measure(self.people[1:3]), measure(more), strict=True):
            self.assertLessEqual(many, few)

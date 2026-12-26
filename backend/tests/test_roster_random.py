"""Random moves, undos, lab changes and year changes, in an order nobody would think of.

After each step every student must have one placement at any time without a gap, in open batches and lab
groups, with exactly the subjects of that placement. A seed always gives the same steps.
"""

import random
import uuid
from collections import Counter
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from portal import academic, roster, year_change
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Batch,
    Enrolment,
    LabGroup,
    Membership,
    Offering,
    Student,
    StudyYear,
    Subject,
)

REAL = timezone.now


@override_settings(DEBUG=True)
class RandomRosterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        period = AcademicPeriod.objects.get()
        found = {(b.year.number, b.name): b for b in Batch.objects.select_related("year")}
        for key in ((1, "A"), (1, "B"), (2, "A"), (2, "B"), (3, "A")):
            for name in ("L1", "L2"):
                LabGroup.objects.create(batch=found[key], name=name)
        cls.people = []
        for number, (year, name, lab) in enumerate(
            [
                (1, "A", "L1"),
                (1, "A", "L2"),
                (1, "B", "L1"),
                (2, "A", "L1"),
                (2, "A", "L2"),
                (2, "B", "L1"),
                (2, "C", None),
                (3, "A", "L1"),
                (4, "A", None),
            ]
        ):
            user = User.objects.create_user(username=f"r{number}", first_name="Random", last_name=str(number))
            student = Student.objects.create(
                user=user, registration=f"R{number}", admission_cohort=AdmissionCohort.objects.first()
            )
            batch = found[year, name]
            Membership.objects.create(
                student=student,
                batch=batch,
                lab_group=batch.lab_groups.filter(name=lab).first(),
                starts=REAL() - timedelta(days=60),
            )
            cls.people.append(student)
        a, b = found[2, "A"], found[2, "B"]
        for code, audience in (
            ("Y2", {"years": [StudyYear.objects.get(number=2)]}),
            ("B1A", {"batches": [found[1, "A"]]}),
            ("B2A", {"batches": [a]}),
            ("B2B", {"batches": [b]}),
            ("L2A1", {"labs": [a.lab_groups.get(name="L1")]}),
            ("B3A", {"batches": [found[3, "A"], found[3, "B"]]}),
        ):
            subject = Subject.objects.create(code=code, name=code)
            academic.create_offering(cls.owner, {"subject": subject, "period": period, **audience})

    # What must hold after each step --------------------------------------------------------------

    def timeline(self):
        """Where everyone is now and later: when a later placement starts, and what it is."""
        rows = {}
        for m in Membership.objects.filter(student__in=self.people, cancelled_at=None).order_by("starts"):
            if m.ends is None or m.ends > self.clock:
                rows.setdefault(m.student_id, []).append(
                    (m.starts if m.starts > self.clock else None, m.batch_id, m.lab_group_id, m.status)
                )
        return rows

    def check(self):
        for student in self.people:
            placements = list(
                Membership.objects.filter(student=student, cancelled_at=None)
                .select_related("batch__period", "batch__year", "lab_group", "roster_operation")
                .order_by("starts")
            )
            where = [
                (str(m.batch), str(m.lab_group), m.status, str(m.starts), str(m.ends)) for m in placements
            ]
            with self.subTest(student=str(student), where=where):
                self.assertEqual(
                    [m.ends for m in placements],
                    [m.starts for m in placements[1:]] + [None],
                    "gap or overlap",
                )
                for m in placements:
                    self.check_placement(m)

    def check_placement(self, m):
        day = timezone.localdate(m.starts, year_change.zone())
        # Only an undo puts somebody back into a year that has ended.
        returned = m.roster_operation_id and m.roster_operation.kind == "undo"
        if m.status not in roster.LEFT:
            self.assertTrue(
                m.batch.period.starts <= day and (returned or day <= m.batch.period.ends), "outside its year"
            )
        self.assertIn(m.lab_group and m.lab_group.batch_id, (None, m.batch_id))
        if m.ends and m.ends <= self.clock:
            return
        if m.status not in roster.LEFT:
            self.assertIsNone(m.batch.archived_at)
            self.assertIsNone(m.lab_group and m.lab_group.archived_at)
        enrolments = Enrolment.objects.filter(student=m.student_id, cancelled_at=None)
        first = max(m.starts, self.clock)
        changes = {first} | {
            at
            for pair in enrolments.values_list("starts", "ends")
            for at in pair
            if at and at > first and (m.ends is None or at < m.ends)
        }
        taught = Offering.for_membership(m).values_list("pk", flat=True)
        expected = sorted(taught) if m.status in roster.STUDYING else []
        for at in changes:
            now = enrolments.filter(starts__lte=at).exclude(ends__lte=at)
            self.assertEqual(sorted(now.values_list("offering_id", flat=True)), expected, "subjects")

    # The steps -----------------------------------------------------------------------------------

    def post(self, route, data=None):
        with transaction.atomic():
            response = self.client.post(f"/api/{route}", data or {}, content_type="application/json")
        self.assertIn(response.status_code, (200, 400), response.content)
        self.done[route, response.status_code] += 1
        return response

    def undo(self, operation):
        data = {"operation_id": str(uuid.uuid4()), "undoes": operation, "reason": "Random"}
        return self.post("roster/undo", data)

    def open_batches(self):
        day = timezone.localdate(self.clock, year_change.zone())
        return list(Batch.objects.open().filter(period__ends__gte=day).select_related("year").order_by("pk"))

    def move(self, pick):
        people = pick.sample(self.people, pick.choice([1, 1, 1, 2, 3]))
        status = pick.choices(
            ["active", "repeat", "defer", "leave", "withdraw", "graduate"], [10, 2, 1, 2, 1, 1]
        )
        studying = status[0] in roster.STUDYING
        batch = pick.choice(self.open_batches() or [None]) if studying else None
        labs = list(batch.lab_groups.open().order_by("pk")) if batch else []
        planned = pick.random() < 0.3
        data = {
            "students": [s.pk for s in people],
            "status": status[0],
            "batch": batch and batch.pk,
            "lab": pick.choice(labs).pk if labs and pick.random() < 0.7 else None,
            "planned": planned,
            "starts": (self.clock + timedelta(days=pick.choice([1, 5, 20, 60, 200]))).isoformat()
            if not planned and pick.random() < 0.4
            else None,
        }
        before = self.timeline()
        check = self.post("roster/move-check", data)
        operation = str(uuid.uuid4())
        request = {**data, "operation_id": operation, "reason": "Random", "acknowledged": True}
        moved = self.post("roster/move", request)
        self.assertEqual(moved.status_code, check.status_code, (check.content, moved.content))
        if moved.status_code == 400:
            return
        self.assertEqual(self.post("roster/move", request).json(), moved.json())
        for change in check.json()["changes"]:
            m = Membership.objects.get(roster_operation=operation, student=change["student_id"])
            self.assertEqual(
                (m.batch_id, m.lab_group_id, m.status),
                (change["batch_id"], change["lab_group_id"], change["status"]),
            )
        # Undoing at once leads back to where everyone was, now and later.
        if pick.random() < 0.3 and all(len(rows) for rows in before.values()):
            self.clock += timedelta(seconds=1)
            undone = self.undo(operation)
            self.assertEqual(undone.status_code, 200, undone.content)
            if not self.year_ended(before):
                self.assertEqual(self.timeline(), before)

    def year_ended(self, timeline):
        """Undo then leads to the same batch of this year instead."""
        used = {batch for rows in timeline.values() for _, batch, _, _ in rows[:1]}
        day = timezone.localdate(self.clock, year_change.zone())
        return Batch.objects.filter(pk__in=used, period__ends__lt=day).exists()

    def undo_any(self, pick):
        moves = [m for m in roster.recent_moves(self.owner) if m["kind"] != "undo"]
        if moves:
            chosen = pick.choice(moves[:8])
            status = self.undo(chosen["id"]).status_code
            if not chosen["can_undo"]:
                self.assertEqual(status, 400)

    def labs(self, pick):
        batch = pick.choice(self.open_batches() or [None])
        if batch is None:
            return
        labs = list(batch.lab_groups.open().order_by("pk"))
        gone = [lab for lab in labs if pick.random() < 0.3]
        rows = [{"id": lab.pk, "name": lab.name} for lab in labs if lab not in gone]
        rows += [{"id": None, "name": f"L{pick.randint(1, 4)}"} for _ in range(pick.choice([0, 0, 1, 2]))]
        data = {
            "batch": batch.pk,
            "labs": rows,
            "removed": [
                {"id": lab.pk, "to": pick.choice([None, *(r["name"] for r in rows)])} for lab in gone
            ],
            "split": pick.choice(["everyone", "unassigned", "none"]),
        }
        check = self.post("roster/batch/labs-check", data)
        if check.status_code == 200:
            saved = self.post("roster/batch/labs", {**data, "reviewed": check.json()["reviewed"]})
            self.assertEqual(saved.status_code, 200, saved.content)

    def batch(self, pick):
        """Add a batch, or remove one that holds nobody."""
        batch = pick.choice(self.open_batches() or [None])
        if batch is None:
            return
        if pick.random() < 0.5:
            data = {"period": batch.period_id, "year": batch.year.number, "name": pick.choice("DEF")}
            self.post("roster/batch/add", {**data, "labs": pick.choice([[], ["L1"], ["L1", "L2"]])})
        else:
            blocked = self.post("roster/batch/removal", {"batch": batch.pk}).json()["students"]
            removed = self.post("roster/batch/remove", {"batch": batch.pk, "reason": "Random"})
            self.assertEqual(removed.status_code, 400 if blocked else 200, removed.content)

    def year(self, pick):
        started = self.post("roster/year/start")
        if started.status_code == 400:
            return
        draft = started.json()["draft"]
        keys = [b["key"] for b in draft["batches"]]
        for student in pick.sample(self.people, 3):
            status = pick.choice(["default", "active", "repeat", "leave", "withdraw"])
            data = {"students": [student.pk], "status": status, "batch": pick.choice([None, *keys[:6]])}
            self.post("roster/year/students", data)
        draft = self.client.get("/api/roster/year").json()["draft"]
        data = {"id": draft["id"], "reviewed": draft["reviewed"], "reason": "Random"}
        if self.post("roster/year/confirm", data).status_code == 400:
            self.post("roster/year/discard")

    def undo_year(self, pick):
        change = year_change.status(self.clock)
        if change and change["state"] == "confirmed":
            self.undo(change["operation"])

    def account(self, pick):
        """Deactivate somebody, or activate everyone again."""
        off = [s for s in self.people if not User.objects.get(pk=s.user_id).is_active]
        for student in off or [pick.choice(self.people)]:
            data = {"student": student.pk, "active": bool(off), "reason": "Random"}
            self.post("academic/student-status", data)

    def run_steps(self, seed, steps):
        pick, self.done, self.clock = random.Random(seed), Counter(), REAL()
        actions = [self.move, self.undo_any, self.labs, self.year, self.undo_year, self.batch, self.account]
        with patch("django.utils.timezone.now", lambda: self.clock):
            for step in range(steps):
                self.clock += timedelta(seconds=pick.randint(1, 5000))
                if pick.random() < 0.1:
                    self.clock += timedelta(days=pick.choice([1, 3, 10, 40, 100]))
                self.client = Client()
                self.client.force_login(self.owner)
                action = pick.choices(actions, [10, 6, 2, 2, 0.7, 1, 0.5])[0]
                with self.subTest(seed=seed, step=step, action=action.__name__):
                    action(pick)
                    self.check()

    def test_any_order_of_changes_keeps_placements_and_subjects_right(self):
        self.run_steps(seed=1, steps=45)
        for route in ("roster/move", "roster/undo", "roster/batch/labs", "roster/year/confirm"):
            self.assertTrue(self.done[route, 200], route)

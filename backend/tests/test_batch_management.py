"""Managing a batch: names, size, lab groups, adding and removing."""

import uuid
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import academic, academic_api, audiences, batches, documents, roster, student_groups, year_change
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Area,
    Assignment,
    Audit,
    Batch,
    ContentItem,
    Enrolment,
    Form,
    LabGroup,
    Meeting,
    Membership,
    Poll,
    Recipient,
    Role,
    RosterOperation,
    Scope,
    Student,
    Subject,
)


@override_settings(DEBUG=True)
class BatchManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.period = AcademicPeriod.objects.get()
        cls.found = {(b.year.number, b.name): b for b in Batch.objects.select_related("year", "period")}
        cls.batch, cls.other = cls.found[3, "A"], cls.found[3, "B"]
        cls.enigma = LabGroup.objects.create(batch=cls.batch, name="Enigma")
        cls.lambda_lab = LabGroup.objects.create(batch=cls.batch, name="Lambda")
        cls.cohort = AdmissionCohort.objects.first()
        cls.people = [cls.add(cls.batch, cls.enigma) for _ in range(3)]

    @classmethod
    def add(cls, batch, lab=None, status="active"):
        number = Student.objects.count()
        user = User.objects.create_user(username=f"bm{number}", first_name="Member", last_name=f"{number:03}")
        student = Student.objects.create(
            user=user, registration=f"BM{number:03}", admission_cohort=cls.cohort
        )
        Membership.objects.create(
            student=student,
            batch=batch,
            lab_group=lab,
            status=status,
            starts=timezone.now() - timedelta(days=9),
        )
        return student

    def person(self, *permissions):
        user = User.objects.create_user(username=f"staff{uuid.uuid4().hex[:6]}")
        role = Role.objects.create(name=user.username, rank=1, capabilities=list(permissions))
        Assignment.objects.create(
            user=user, role=role, scope=Scope.objects.get(pk=1), assigned_by=self.owner, reason="Synthetic"
        )
        return user

    def post(self, action, data, user=None):
        client = Client()
        client.force_login(user or self.owner)
        return client.post(f"/api/roster/batch/{action}", data, content_type="application/json")

    def rename(self, batch, name, capacity=None):
        return batches.update(self.owner, {"batch": batch, "name": name, "capacity": capacity})

    def labs(self, *names, batch=None, removed=(), split="none", keep=True, save=True, **changes):
        """Keep the batch's labs under their names, add these, and remove some."""
        batch = batch or self.batch
        gone = dict(removed)
        kept = [
            {"id": lab.pk, "name": lab.name}
            for lab in batch.lab_groups.open().order_by("name")
            if lab.pk not in gone
        ]
        data = {
            "batch": batch,
            "labs": [*(kept if keep else []), *({"id": None, "name": name} for name in names)],
            "removed": [{"id": pk, "to": to} for pk, to in gone.items()],
            "split": split,
            **changes,
        }
        preview = batches.check_labs(self.owner, data)
        if save:
            batches.save_labs(self.owner, {**data, "reviewed": preview["reviewed"]})
        return preview

    def lab_of(self, student):
        lab = roster.current_membership(student, timezone.now()).lab_group
        return lab.name if lab else None

    # Names and size ------------------------------------------------------------------------------

    def test_add_checks_names_and_creates_labs(self):
        data = {
            "period": self.period.pk,
            "year": 3,
            "name": " Gauss ",
            "capacity": 60,
            "labs": ["One", "Two"],
        }
        response = self.post("add", data)
        self.assertEqual(response.status_code, 200, response.content)
        batch = Batch.objects.get(pk=response.json()["id"])
        self.assertEqual((batch.name, batch.capacity, batch.lab_groups.count()), ("Gauss", 60, 2))
        self.assertEqual(Area.objects.filter(scope__batch=batch).count(), 5)
        for changes in ({"name": "gauss"}, {"name": "New", "labs": ["x", "X "]}, {"name": "  "}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post("add", {**data, **changes}).status_code, 400)
        old = AcademicPeriod.objects.create(name="Past", starts=date(2020, 7, 1), ends=date(2021, 6, 30))
        self.assertEqual(self.post("add", {**data, "period": old.pk}).status_code, 400)

    def test_a_batch_is_added_to_the_year_as_it_is_under_the_lock(self):
        stale = AcademicPeriod.objects.get()
        AcademicPeriod.objects.update(name="Renamed")
        data = {"period": stale, "year": 3, "name": "Late", "capacity": None, "labs": []}
        batch = batches.add(self.owner, data)
        self.assertEqual(Scope.objects.get(batch=batch).name, "Renamed · Year 3 · Batch Late")
        AcademicPeriod.objects.update(starts=date(2020, 7, 1), ends=date(2021, 6, 30))
        with self.assertRaisesMessage(ValidationError, "past academic year"):
            batches.add(self.owner, {**data, "name": "Later"})

    def test_rename_shows_everywhere_without_changing_who_received_it(self):
        area = Area.objects.get(scope__batch=self.batch, category__name="General")
        subject = Subject.objects.create(code="REN1", name="Renaming")
        offering = academic.create_offering(
            self.owner, {"subject": subject, "period": self.period, "batches": [self.batch]}
        )
        both = [f"batch:{self.batch.pk}", f"batch:{self.other.pk}"]
        narrow = [f"offering:{offering.pk}/lab:{self.enigma.pk}"]
        rows = [
            ContentItem.objects.create(title="a", kind="general", area=area, audience_keys=both),
            ContentItem.objects.create(title="b", kind="subject", area=area, audience_keys=narrow),
            Form.objects.create(
                title="c", area=area, author=self.owner, audience_keys=[f"lab:{self.enigma.pk}"]
            ),
            Poll.objects.create(
                title="d",
                area=area,
                author=self.owner,
                audience_keys=both[:1],
                options=["x"],
                deadline=timezone.now(),
            ),
            Meeting.objects.create(
                title="e", area=area, organizer=self.owner, audience_keys=both[:1], starts=timezone.now()
            ),
        ]
        names = audiences.Names()
        for row in rows:
            row.audience_label = names.label(row.audience_keys)
            row.save()
        custom = ContentItem.objects.create(
            title="f",
            kind="exam",
            area=area,
            audience_keys=both[:1],
            audience_label="Seated in Year 3 · Batch A",
        )
        self.assertEqual(rows[0].audience_label, "Year 3 · Batch A, Year 3 · Batch B")
        recipients = list(Recipient.objects.order_by("pk").values_list("pk", "user_id", "batch_id"))
        self.rename(self.batch, "Gauss")
        for row, label in zip(
            rows,
            [
                "Year 3 · Batch Gauss, Year 3 · Batch B",
                "REN1 · Year 3 · Batch Gauss · Enigma",
                "Year 3 · Batch Gauss · Enigma",
                "Year 3 · Batch Gauss",
                "Year 3 · Batch Gauss",
            ],
        ):
            keys = row.audience_keys
            row.refresh_from_db()
            self.assertEqual((row.audience_label, row.audience_keys), (label, keys))
        custom.refresh_from_db()
        self.assertEqual(custom.audience_label, "Seated in Year 3 · Batch A")
        self.assertEqual(
            list(Recipient.objects.order_by("pk").values_list("pk", "user_id", "batch_id")), recipients
        )
        self.assertEqual(Scope.objects.get(batch=self.batch).name, "2026–27 · Year 3 · Batch Gauss")
        self.assertIn("Year 3 · Gauss", Scope.objects.get(offering=offering).name)
        self.assertIn(
            "Year 3 · Gauss", Area.objects.get(scope__offering=offering, category__name="Academics").name
        )
        details = Audit.objects.get(action="academic.batch.update").details
        self.assertEqual((details["before"]["name"], details["after"]["name"]), ("A", "Gauss"))
        # The names built for current audiences and for any key agree.
        names = audiences.Names()
        for key, target in audiences.Catalogue().targets.items():
            self.assertEqual(names.name(key), target.summary)

    def test_names_stay_unique_ignoring_case(self):
        with self.assertRaisesMessage(ValidationError, "already has a batch called b"):
            self.rename(self.batch, "b")
        self.rename(self.batch, "a", 60)
        self.batch.refresh_from_db()
        self.assertEqual((self.batch.name, self.batch.capacity), ("a", 60))
        with self.assertRaisesMessage(ValidationError, "different name for each lab"):
            self.labs("enigma ")

    def test_open_year_change_follows_a_rename_unless_edited(self):
        draft = year_change.start(self.owner)
        third = next(e for e in draft.batches if e["from"] == self.found[2, "C"].pk)
        third["name"] = "Euler"
        draft.save()
        self.rename(self.batch, "Gauss")
        self.rename(self.found[2, "C"], "Noether")
        draft.refresh_from_db()
        entries = {e["from"]: e for e in draft.batches if e["from"]}
        self.assertEqual(entries[self.batch.pk]["name"], "Gauss")
        self.assertEqual(entries[self.found[2, "C"].pk]["name"], "Euler")
        kept = [{"id": self.enigma.pk, "name": "Turing"}, {"id": self.lambda_lab.pk, "name": "Lambda"}]
        self.labs(labs=kept)
        draft.refresh_from_db()
        labs = next(e for e in draft.batches if e["from"] == self.batch.pk)["labs"]
        self.assertEqual(sorted(labs), ["Lambda", "Turing"])

    # Lab groups ----------------------------------------------------------------------------------

    def test_split_everyone_is_even_in_roll_order_and_can_be_undone(self):
        subject = Subject.objects.create(code="LABS", name="Lab subject")
        academic.create_offering(
            self.owner, {"subject": subject, "period": self.period, "labs": [self.lambda_lab]}
        )
        self.people += [self.add(self.batch) for _ in range(4)]
        away = self.add(self.batch, self.enigma, status="leave")
        preview = self.labs("Sigma", split="everyone")
        self.assertEqual([lab["students"] for lab in preview["labs"]], [3, 2, 2])
        self.assertEqual(
            [self.lab_of(s) for s in self.people], ["Enigma"] * 3 + ["Lambda"] * 2 + ["Sigma"] * 2
        )
        first = preview["labs"][0]
        self.assertEqual(
            (first["first"], first["last"]), (self.people[0].registration, self.people[2].registration)
        )
        self.assertEqual((preview["moving"], self.lab_of(away)), (4, "Enigma"))
        self.assertTrue(
            Enrolment.objects.filter(student=self.people[3], ends=None, cancelled_at=None).exists()
        )
        operation = RosterOperation.objects.get()
        self.assertEqual(roster.recent_moves(self.owner)[0]["to"], "Year 3 · Batch A")
        roster.undo(self.owner, uuid.uuid4(), operation.pk, "Not yet")
        self.assertEqual([self.lab_of(s) for s in self.people], ["Enigma"] * 3 + [None] * 4)
        self.assertEqual(self.batch.lab_groups.open().count(), 3)

    def test_split_only_students_without_a_lab_evens_the_labs_out(self):
        new = [self.add(self.batch) for _ in range(4)]
        preview = self.labs(split="unassigned")
        self.assertEqual([(lab["students"], lab["added"]) for lab in preview["labs"]], [(4, 1), (3, 3)])
        self.assertEqual([self.lab_of(s) for s in self.people], ["Enigma"] * 3)
        self.assertEqual([self.lab_of(s) for s in new], ["Enigma"] + ["Lambda"] * 3)

    def test_split_counts_roll_numbers_as_people_do(self):
        for number, student in zip((10, 2, 1), self.people):
            Student.objects.filter(pk=student.pk).update(registration=f"cs{number}")
        self.labs("Sigma", split="everyone")
        self.assertEqual([self.lab_of(s) for s in self.people], ["Sigma", "Lambda", "Enigma"])

    def test_by_hand_and_rename_move_nobody(self):
        self.labs("Sigma")
        kept = [{"id": lab.pk, "name": f"{lab.name} 2"} for lab in self.batch.lab_groups.open()]
        self.labs(labs=kept)
        self.assertEqual({self.lab_of(s) for s in self.people}, {"Enigma 2"})
        self.assertFalse(RosterOperation.objects.exists())
        # Two labs can swap names in one save.
        swap = [{"id": self.enigma.pk, "name": "Lambda 2"}, {"id": self.lambda_lab.pk, "name": "Enigma 2"}]
        sigma = self.batch.lab_groups.get(name="Sigma 2")
        self.labs(labs=[*swap, {"id": sigma.pk, "name": "Sigma 2"}])
        self.assertEqual({self.lab_of(s) for s in self.people}, {"Lambda 2"})

    def test_removing_a_lab_sends_its_students_on(self):
        with self.assertRaisesMessage(ValidationError, "Choose a lab group that stays"):
            self.labs(removed=[(self.enigma.pk, "Missing")])
        with self.assertRaisesMessage(ValidationError, "The lab groups changed"):
            self.labs(labs=[])
        self.labs(removed=[(self.enigma.pk, "Lambda")])
        self.assertEqual({self.lab_of(s) for s in self.people}, {"Lambda"})
        self.enigma.refresh_from_db()  # It was used, so it is archived.
        self.assertIsNotNone(self.enigma.archived_at)
        # Its name can be used again, at once, and an unused lab is really deleted.
        self.labs("Enigma", removed=[(self.lambda_lab.pk, None)])
        self.assertEqual({self.lab_of(s) for s in self.people}, {None})
        fresh = self.batch.lab_groups.open().get()
        self.labs(removed=[(fresh.pk, None)])
        self.assertFalse(LabGroup.objects.filter(pk=fresh.pk).exists())

    def test_a_removed_lab_keeps_nobody_who_comes_later(self):
        coming, away = self.add(self.other), self.people[0]
        starts = timezone.now() + timedelta(days=5)
        move = {
            "student_id": coming.pk,
            "batch_id": self.batch.pk,
            "lab_group_id": self.enigma.pk,
            "status": "active",
        }
        roster.confirm(self.owner, roster.prepare(self.owner, uuid.uuid4(), [move], starts))
        User.objects.filter(pk=away.user_id).update(is_active=False)
        preview = self.labs(removed=[(self.enigma.pk, "Lambda")])
        self.assertEqual(preview["moving"], 4)
        self.assertEqual(preview["leaving"], [{"id": self.enigma.pk, "students": 4}])
        # The deactivated student is not counted as somebody who studies there.
        self.assertEqual([lab["students"] for lab in preview["labs"]], [2])
        self.assertEqual(self.lab_of(away), "Lambda")
        planned = Membership.objects.get(student=coming, starts=starts, cancelled_at=None)
        self.assertEqual(planned.lab_group, self.lambda_lab)
        self.assertIsNone(self.lab_of(coming))
        self.labs(removed=[(self.lambda_lab.pk, None)])
        planned.refresh_from_db()
        self.assertIsNone(planned.lab_group)

    def test_stale_split_is_refused(self):
        data = {
            "batch": self.batch,
            "labs": [{"id": self.enigma.pk, "name": "Enigma"}, {"id": self.lambda_lab.pk, "name": "Lambda"}],
            "removed": [],
            "split": "everyone",
        }
        reviewed = batches.check_labs(self.owner, data)["reviewed"]
        self.add(self.batch)
        with self.assertRaisesMessage(ValidationError, "students changed since you checked"):
            batches.save_labs(self.owner, {**data, "reviewed": reviewed})
        self.assertFalse(RosterOperation.objects.exists())

    def test_next_years_labs_change_the_plan_and_stay_undoable_with_it(self):
        draft = year_change.start(self.owner)
        done = year_change.confirm(self.owner, draft.pk, year_change.Plan(draft).fingerprints(), "Approved")
        fourth = Batch.objects.get(period=done.target, year__number=4, name="A")
        self.labs("Sigma", batch=fourth, split="everyone")
        at = timezone.datetime.fromisoformat(done.operation.payload["at"])
        planned = [roster.current_membership(s, at).lab_group.name for s in self.people]
        self.assertEqual(planned, ["Enigma", "Lambda", "Sigma"])
        self.assertEqual({self.lab_of(s) for s in self.people}, {"Enigma"})
        result = roster.undo(self.owner, uuid.uuid4(), done.operation_id, "Not yet")
        self.assertEqual(result.payload["skipped"], [])
        self.assertEqual({roster.current_membership(s, at).batch for s in self.people}, {self.batch})

    # Removing ------------------------------------------------------------------------------------

    def test_remove_is_refused_with_students_and_needs_a_reason(self):
        with self.assertRaisesMessage(ValidationError, "3 students are still in this batch"):
            batches.remove(self.owner, self.batch, "Merged")
        with self.assertRaises(ValidationError):
            batches.remove(self.owner, self.found[3, "C"], " ")
        year_change_target = self.found[1, "C"]
        mover = self.add(year_change_target)
        roster.move(
            self.owner,
            uuid.uuid4(),
            {
                "students": [mover.pk],
                "status": "active",
                "batch": self.found[1, "B"],
                "starts": timezone.now() + timedelta(days=4),
                "reason": "Later",
            },
        )
        for batch in (year_change_target, self.found[1, "B"]):
            with self.assertRaisesMessage(ValidationError, "1 student is still in this batch or planned"):
                batches.remove(self.owner, batch, "Merged")

    def test_unused_batch_is_deleted(self):
        batch = self.found[3, "C"]
        self.assertTrue(batches.remove(self.owner, batch, "Added by mistake"))
        self.assertFalse(Batch.objects.filter(pk=batch.pk).exists())
        self.assertFalse(Scope.objects.filter(batch=batch.pk).exists())
        audit = Audit.objects.get(action="academic.batch.delete")
        self.assertEqual((audit.reason, audit.details["batch"]), ("Added by mistake", "Year 3 · Batch C"))

    def test_used_batch_is_archived_out_of_every_list(self):
        subject = Subject.objects.create(code="ARCH", name="Archived")
        academic.create_offering(
            self.owner, {"subject": subject, "period": self.period, "batches": [self.batch, self.other]}
        )
        ContentItem.objects.create(
            title="Kept",
            kind="general",
            area=Area.objects.get(scope__batch=self.batch, category__name="General"),
            audience_keys=[f"batch:{self.batch.pk}"],
            audience_label="Year 3 · Batch A",
        )
        moved = roster.move(
            self.owner,
            uuid.uuid4(),
            {
                "students": [s.pk for s in self.people],
                "status": "active",
                "batch": self.other,
                "reason": "Merge",
            },
        )
        # A meeting and its notice are one thing.
        sent = {"audience_keys": [f"batch:{self.batch.pk}"], "area": Area.objects.first(), "title": "Talk"}
        notice = ContentItem.objects.create(kind="meeting", **sent)
        Meeting.objects.create(organizer=self.owner, starts=timezone.now(), notice=notice, **sent)
        affected = batches.check_removal(self.owner, self.batch)
        self.assertEqual((affected["students"], affected["posts"], affected["subjects"]), (0, 2, ["ARCH"]))
        self.assertFalse(batches.remove(self.owner, self.batch, "Merged into B"))
        gone = self.batch.pk
        self.assertTrue(Membership.objects.filter(batch=gone).exists())
        self.assertEqual(ContentItem.objects.get(title="Kept").audience_label, "Year 3 · Batch A")

        self.assertNotIn(gone, [b["id"] for b in roster.batch_directory(self.owner)["batches"]])
        self.assertFalse(
            [
                k
                for k in audiences.Catalogue().targets
                if k.endswith((f"batch:{gone}", f"lab:{self.enigma.pk}"))
            ]
        )
        scopes = str(
            audiences.scope_tree({pk: ["General"] for pk in Scope.objects.values_list("pk", flat=True)})
        )
        self.assertNotIn(f"'id': {Scope.objects.get(batch=gone).pk},", scopes)
        self.assertNotIn(gone, [b["id"] for b in academic_api.metadata(self.owner)["batches"]])
        self.assertNotIn(gone, [b["id"] for b in student_groups.directory(self.owner)["batches"]])
        self.assertNotIn(gone, [b.pk for b in documents.candidate_batches(documents.DocumentImport())])
        self.assertNotIn(gone, [e["from"] for e in year_change.start(self.owner).batches])
        check = {"batch": gone, "students": [self.people[0].pk]}
        client = Client()
        client.force_login(self.owner)
        response = client.post("/api/roster/move-check", check, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        # Undo never brings anyone back to it, and says so.
        with self.assertRaisesMessage(ValidationError, "Year 3 · Batch A was removed"):
            roster.undo(self.owner, uuid.uuid4(), moved.pk, "Changed our minds")
        self.assertEqual(
            self.post("add", {"period": self.period.pk, "year": 3, "name": "A"}).status_code, 200
        )

    # Size, permissions and cost ------------------------------------------------------------------

    def test_size_is_noted_but_never_blocks(self):
        self.rename(self.other, "B", 2)
        data = {
            "students": [s.pk for s in self.people],
            "status": "active",
            "batch": self.other,
            "reason": "More",
        }
        check = roster.check_move(self.owner, data)
        self.assertEqual(check["notes"], ["Batch B will have 3 of 2 students."])
        self.assertFalse(check["needs_confirmation"])
        self.assertEqual(
            roster.check_move(self.owner, {**data, "students": data["students"][:2]})["notes"], []
        )
        roster.move(self.owner, uuid.uuid4(), data)
        page = {b["id"]: b for b in roster.batch_directory(self.owner)["batches"]}
        self.assertEqual((page[self.other.pk]["students"], page[self.other.pk]["capacity"]), (3, 2))
        draft = year_change.start(self.owner)
        fourth = next(
            b for b in year_change.detail(self.owner)["batches"] if (b["year"], b["name"]) == (4, "B")
        )
        self.assertEqual((fourth["students"], fourth["capacity"]), (3, 2))
        self.assertTrue(
            year_change.confirm(self.owner, draft.pk, year_change.Plan(draft).fingerprints(), "Go")
        )

    def test_each_permission_opens_only_its_part(self):
        editor, mover = self.person("academic.manage"), self.person("roster.manage")
        nobody = User.objects.get(username="publisher")
        page = roster.batch_directory(editor)
        self.assertEqual((page["can_edit"], page["can_move"]), (True, False))
        page = roster.batch_directory(mover)
        self.assertEqual((page["can_edit"], page["can_move"]), (False, True))
        with self.assertRaises(PermissionDenied):
            roster.batch_directory(nobody)
        with self.assertRaises(PermissionDenied):
            roster.student_rows(editor, batch_id=self.batch.pk)
        body = {"batch": self.batch.pk, "name": "Gauss", "capacity": None}
        self.assertEqual(self.post("update", body, mover).status_code, 403)
        self.assertEqual(self.post("update", body, editor).status_code, 200)
        kept = [{"id": self.enigma.pk, "name": "Enigma"}, {"id": self.lambda_lab.pk, "name": "Lambda"}]
        labs = {"batch": self.batch.pk, "labs": kept, "removed": [], "split": "none"}
        self.assertEqual(self.post("labs", labs, editor).status_code, 200)
        split = {**labs, "split": "everyone"}
        split["reviewed"] = self.post("labs-check", split, editor).json()["reviewed"]
        self.assertEqual(self.post("labs", split, editor).status_code, 403)
        self.assertEqual(self.post("labs", split).json(), {"moved": 1})
        for action in ("labs-check", "removal", "remove"):
            self.assertEqual(self.post(action, {**labs, "batch": self.batch.pk}, mover).status_code, 403)

    def test_past_batches_cannot_change(self):
        old = AcademicPeriod.objects.create(name="Past", starts=date(2020, 7, 1), ends=date(2021, 6, 30))
        batch = academic.create_batch(self.owner, {"name": "A", "year": self.batch.year, "period": old})
        for call in (
            lambda: self.rename(batch, "Z"),
            lambda: self.labs("New", batch=batch),
            lambda: batches.remove(self.owner, batch, "Old"),
        ):
            with self.assertRaisesMessage(ValidationError, "past academic year"):
                call()

    def test_queries_do_not_grow_with_students(self):
        def measure():
            counts = []
            for call in (
                lambda: roster.batch_directory(self.owner),
                lambda: self.labs(split="everyone", save=False),
                lambda: batches.check_removal(self.owner, self.batch),
            ):
                with CaptureQueriesContext(connection) as queries:
                    call()
                counts.append(len(queries))
            return counts

        measure()  # The first call also looks up who this user is.
        before = measure()
        for _ in range(15):
            self.add(self.batch)
        self.assertEqual(measure(), before)

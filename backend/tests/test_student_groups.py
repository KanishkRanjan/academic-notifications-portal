import base64
import io
import zipfile
from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import PatternFill

from portal.models import (
    AcademicPeriod,
    AccountMail,
    Assignment,
    Audit,
    Batch,
    GroupSetupPreview,
    LabGroup,
    Membership,
    Minor,
    MinorGroup,
    MinorPlacement,
    Role,
    Scope,
    Student,
    StudyYear,
)
from portal.roster import current_membership, placement_label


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

    def test_queries_do_not_grow_with_students(self):
        minor = Minor.objects.create(name="Entrepreneurship")

        def count(action, data):
            with CaptureQueriesContext(connection) as queries:
                response = self.post(f"student-groups/{action}", data)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertFalse(response.json().get("errors") if action == "preview" else None)
            return len(queries), response.json()

        def measure(people, labs):
            groups = self.group(batches=[{"name": "Hopper", "labs": labs}, {"name": "Turing", "labs": labs}])
            rows = "".join(f"S {n},{n}@example.invalid,{n},{minor.name}\n" for n in people)
            added, draft = count(
                "preview", {**groups, "file": "Name,Email,Roll No.,Minor\n" + rows, "send_welcome": True}
            )
            counts = [added, count("confirm", {"operation_id": draft["id"], "reason": "New"})[0]]
            students = list(
                Student.objects.filter(registration__in=people).values_list("pk", flat=True).order_by("pk")
            )
            self.assertEqual(Membership.objects.filter(student__in=students).count(), len(people))
            self.assertEqual(MinorPlacement.objects.filter(student__in=students).count(), len(people))
            self.assertEqual(AccountMail.objects.filter(user__student__in=students).count(), len(people))
            more = [{**group, "labs": [*labs, f"More {people[0]}"]} for group in groups["batches"]]
            moving = {**groups, "batches": more, "students": students, "change_placements": True}
            again, draft = count("preview", moving)
            counts += [again, count("confirm", {"operation_id": draft["id"], "reason": "Split"})[0]]
            other = Minor.objects.create(name=f"Minor {people[0]}")
            data = {"students": students, "minor": other.pk, "reason": "Asked"}
            return [*counts, count("assign-minor", data)[0]]

        measure(["w1", "w2", "w3", "w4"], ["One"])  # creates the batches
        few = measure(["a1", "a2", "a3", "a4"], ["One", "More w1"])
        many = measure([f"b{n}" for n in range(40)], ["One", "More w1", "More a1"])
        for before, after in zip(few, many):
            self.assertLess(after, before + 12, (few, many))  # one more lab group, 36 more students

    def test_students_are_found_whatever_the_capitals(self):
        self.student.user.email, self.student.registration = "Mixed@Example.invalid", "Ab-1"
        self.student.user.save()
        self.student.save()
        for email, roll, problem in (
            ("mixed@example.invalid", "aB-1", ""),
            ("MIXED@example.invalid", "Other", "must identify the same student"),
            ("other@example.invalid", "AB-1", "must identify the same student"),
        ):
            params = self.group(
                file=f"Name,Email,Roll No.\nSomebody,{email},{roll}\n", change_placements=True
            )
            draft = self.post("student-groups/preview", params).json()
            if problem:
                self.assertIn(problem, draft["errors"][0]["message"])
            else:
                self.assertEqual([row["student"] for row in draft["rows"]], [self.student.pk], draft)

    def test_old_previews_are_deleted_with_the_names_in_them(self):
        data = self.group(file="Name,Email,Roll No.\nStudent,preview@example.invalid,Demo-1\n")
        old, new = (self.post("student-groups/preview", data).json()["id"] for _ in range(2))
        GroupSetupPreview.objects.filter(pk=old).update(created=timezone.now() - timedelta(hours=25))
        call_command("prune_previews", verbosity=0, stdout=io.StringIO())
        self.assertEqual([str(p.pk) for p in GroupSetupPreview.objects.all()], [new])
        late = self.post("student-groups/confirm", {"operation_id": old, "reason": "Too late"})
        self.assertEqual(late.status_code, 400)
        self.assertIn("preview expired", str(late.json()))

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
        [move] = [m for m in self.owner.get("/api/roster/moves").json() if m["kind"] == "move"]
        self.assertEqual(move["to"], placement_label(updated.batch, updated.lab_group))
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

    def test_a_batch_may_have_any_number_of_labs(self):
        study_year = StudyYear.objects.get(number=2)
        for name, labs in (("Three", ["L1", "L2", "L3"]), ("One", ["Only"]), ("None", [])):
            with self.subTest(name):
                batch = Batch.objects.create(name=name, period=self.period, year=study_year)
                for lab in labs:
                    LabGroup.objects.create(batch=batch, name=lab)
                rows = "".join(f"New {i},{name}{i}@example.invalid,{name}-{i}\n" for i in range(3))
                draft = self.post(
                    "student-groups/preview",
                    self.group(file="Name,Email,Roll No.\n" + rows, batches=[{"name": name, "labs": labs}]),
                ).json()
                self.assertEqual(draft["errors"], [])
                done = self.post("student-groups/confirm", {"operation_id": draft["id"], "reason": "New"})
                self.assertEqual(done.status_code, 200, done.content)
                placed = Membership.objects.filter(batch=batch)
                self.assertEqual(placed.count(), 3)
                self.assertEqual({m.lab_group and m.lab_group.name for m in placed}, set(labs) or {None})
        same = self.post("student-groups/preview", self.group(batches=[{"name": "Four", "labs": ["A", "a"]}]))
        self.assertEqual(same.status_code, 400)

    def test_a_planned_move_stays_planned(self):
        at = timezone.now() + timedelta(days=200)
        old = current_membership(self.student, timezone.now())
        old.ends = at
        old.save()
        later = Membership.objects.create(
            student=self.student, batch=Batch.objects.get(year__number=3, name="A"), starts=at
        )
        draft = self.post(
            "student-groups/preview", self.group(students=[self.student.pk], change_placements=True)
        ).json()
        self.assertEqual(draft["errors"], [])
        done = self.post("student-groups/confirm", {"operation_id": draft["id"], "reason": "New batch"})
        self.assertEqual(done.status_code, 200, done.content)
        now = current_membership(self.student, timezone.now())
        self.assertEqual((now.batch.name, now.ends), (draft["rows"][0]["batch"], at))
        self.assertEqual(current_membership(self.student, at), later)

    def workbook(self, change, replace=()):
        book = Workbook()
        sheet = book.active
        sheet.append(["Name", "Email", "Roll No."])
        sheet.append(["Example", "xl@example.invalid", "XL-1"])
        change(sheet)
        file = io.BytesIO()
        book.save(file)
        if not replace:
            return file.getvalue()
        changed = io.BytesIO()
        with zipfile.ZipFile(file) as old, zipfile.ZipFile(changed, "w") as new:
            for name in old.namelist():
                text = old.read(name)
                for before, after in replace.items():
                    text = text.replace(before.encode(), after.encode())
                new.writestr(name, text)
        return changed.getvalue()

    def excel(self, change, replace=()):
        file = self.workbook(change, replace)
        return self.post(
            "student-groups/preview",
            self.group(file_type="xlsx", file=base64.b64encode(file).decode()),
        )

    def confirm(self, draft, minutes=0, **more):
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=minutes)):
            return self.post(
                "student-groups/confirm", {"operation_id": draft["id"], "reason": "Reviewed", **more}
            )

    def own_batch(self, **updates):
        """Set up the batch the student is in, with its labs."""
        batch = current_membership(self.student, timezone.now()).batch
        spec = {"name": batch.name, "labs": list(batch.lab_groups.values_list("name", flat=True))}
        return batch, self.group(batches=[{**spec, **updates}])

    def test_a_preview_can_be_confirmed_for_half_an_hour(self):
        old = current_membership(self.student, timezone.now())
        data = self.group(students=[self.student.pk], change_placements=True)
        draft = self.post("student-groups/preview", data).json()
        self.assertIsNone(draft["at"])
        self.assertEqual(self.confirm(draft, minutes=31).status_code, 400)
        done = self.confirm(draft, minutes=25)
        self.assertEqual(done.status_code, 200, done.content)
        old.refresh_from_db()
        self.assertGreater(old.ends, timezone.now() + timedelta(minutes=24))
        # A move that somebody made in between is still noticed.
        draft = self.post("student-groups/preview", data).json()
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=26)):
            now = current_membership(self.student, timezone.now())
            now.ends = timezone.now()
            now.save()
            Membership.objects.create(student=self.student, batch=old.batch, starts=now.ends)
        self.assertIn("changed", str(self.confirm(draft, minutes=27).json()))

    def test_a_first_placement_may_begin_on_an_earlier_day(self):
        Membership.objects.filter(student=self.student).update(cancelled_at=timezone.now())
        earlier = timezone.now().date() - timedelta(days=20)
        draft = self.post(
            "student-groups/preview", self.group(students=[self.student.pk], starts=earlier.isoformat())
        ).json()
        self.assertEqual(draft["errors"], [])
        done = self.confirm(draft)
        self.assertEqual(done.status_code, 200, done.content)
        placed = current_membership(self.student, timezone.now())
        self.assertEqual(placed.starts, datetime.fromisoformat(draft["at"]))

    def test_the_file_says_only_what_it_says(self):
        """What the file leaves out stays: the lab, the minor's group and the name."""
        batch, data = self.own_batch(labs=["L1", "L2"])
        labs = {name: LabGroup.objects.create(batch=batch, name=name) for name in ("L1", "L2")}
        placement = current_membership(self.student, timezone.now())
        placement.lab_group = labs["L2"]
        placement.save()
        minor = Minor.objects.create(name="Economics")
        group = MinorGroup.objects.create(minor=minor, name="E1")
        MinorPlacement.objects.create(student=self.student, minor=minor, group=group, starts=placement.starts)
        file = (
            "Name,Email,Roll No.,Batch,Minor\n"
            f"Other Name,{self.student.user.email},{self.student.registration},{batch.name},economics\n"
            f"New One,new1@example.invalid,NEW-1,{batch.name},\n"
        )
        draft = self.post(
            "student-groups/preview", {**data, "strategy": "file", "change_placements": True, "file": file}
        ).json()
        self.assertEqual(draft["errors"], [])
        row = draft["rows"][0]
        self.assertEqual((row["lab"], row["placement_changed"]), ("L2", False))
        self.assertEqual((row["minor_name"], row["minor_group_name"]), ("Economics", "E1"))
        self.assertEqual((row["name"], row["file_name"]), (self.student.user.get_full_name(), "Other Name"))
        self.assertIsNone(draft["rows"][1]["file_name"])
        self.assertEqual(self.confirm(draft).status_code, 200)
        self.assertEqual(MinorPlacement.objects.get(student=self.student).group, group)

    def test_the_size_of_a_batch_can_change_only_with_the_right_permission(self):
        batch, data = self.own_batch()
        Batch.objects.filter(pk=batch.pk).update(capacity=1)
        file = "Name,Email,Roll No.\nNew One,new1@example.invalid,NEW-1\n"
        full = self.post("student-groups/preview", {**data, "file": file})
        self.assertIn("capacity", str(full.json()))  # Left out, so the size stays.
        staff = User.objects.create_user("provisioner")
        role = Role.objects.create(name="Provisioner", rank=1, capabilities=["accounts.provision"])
        Assignment.objects.create(
            user=staff,
            role=role,
            scope=Scope.objects.get(pk=1),
            assigned_by=User.objects.get(username="owner"),
            reason="Test",
        )
        client = Client()
        client.force_login(staff)
        _, data = self.own_batch(capacity=None)
        data["file"] = file
        self.assertEqual(self.post("student-groups/preview", data, client).status_code, 403)
        draft = self.post("student-groups/preview", data).json()
        self.assertEqual(self.confirm(draft).status_code, 200)
        batch.refresh_from_db()
        self.assertIsNone(batch.capacity)
        details = Audit.objects.get(action="onboarding.groups.confirm").details
        self.assertEqual((details["new_students"], details["moved_students"]), (1, 0))
        self.assertEqual(details["capacity"], {batch.name: [1, None]})
        self.assertEqual(details["batches"], {batch.name: 2})
        # The preview with the names in it goes, so the log has none.
        self.assertNotIn("New One", str(details))

    def test_only_students_who_can_be_placed_are_offered_and_errors_name_them(self):
        def offered():
            rows = self.owner.get("/api/student-groups").json()["students"]
            return next((row for row in rows if row["id"] == self.student.pk), None)

        self.assertEqual(offered()["period"], self.period.pk)
        name = self.student.user.get_full_name()
        old = current_membership(self.student, timezone.now())
        for status in ("leave", "defer", "withdraw", "graduate"):
            Membership.objects.filter(pk=old.pk).update(status=status)
            self.assertIsNone(offered(), status)
        data = self.group(students=[self.student.pk])
        [error] = self.post("student-groups/preview", data).json()["errors"]
        self.assertTrue(error["message"].startswith(f"{name}: This student is on leave"), error)
        first_year = Batch.objects.filter(period=self.period, year__number=1).first()
        Membership.objects.filter(pk=old.pk).update(status="active", batch=first_year)
        [error] = self.post("student-groups/preview", data).json()["errors"]
        self.assertIn("Batches page", error["message"])

    def test_a_minor_planned_for_later_is_shown_and_named(self):
        minor = Minor.objects.create(name="Economics")
        starts = datetime(2099, 1, 5, 12, tzinfo=timezone.get_current_timezone())
        MinorPlacement.objects.create(student=self.student, minor=minor, starts=starts)
        row = next(
            row
            for row in self.owner.get("/api/student-groups").json()["students"]
            if row["id"] == self.student.pk
        )
        self.assertEqual(row["minor_planned"]["name"], "Economics")
        refused = self.post(
            "student-groups/assign-minor",
            {"students": [self.student.pk], "minor": minor.pk, "reason": "Now"},
        )
        self.assertIn(
            f"{self.student.user.get_full_name()} already has a minor from 5 January 2099",
            str(refused.json()),
        )

    def test_sheets_from_other_programs(self):
        def rolls(result):
            self.assertEqual(result.status_code, 200, result.content)
            return [(row["name"], row["registration"]) for row in result.json()["rows"]]

        one = [("Example", "247")]
        for file in (
            "Name,Email,Roll No,,\nExample,x@example.invalid,247,,\n,,,,\n",
            "name;Email; Roll  Number \n" + "Example;x@example.invalid;247\n",
            "Name\tEmail\tRoll No.\rExample\tx@example.invalid\t247\r",
            "Name,Email,Roll No.\r\nExample,x@example.invalid,247\r\n",
        ):
            with self.subTest(file):
                self.assertEqual(rolls(self.post("student-groups/preview", self.group(file=file))), one)
        for header in ("Name,Email", "Name,Email,Roll No,Roll Number", "Name,Email,,Roll No."):
            with self.subTest(header):
                refused = self.post("student-groups/preview", self.group(file=f"{header}\na,b,c,d\n"))
                self.assertIn("“Roll No.”", str(refused.json()))

        def stored(value, form="General"):
            """The number as other programs write it into the file, which openpyxl never does."""

            def change(sheet):
                sheet["C2"] = 111
                sheet["C2"].number_format = form

            return self.excel(change, {"<v>111</v>": f"<v>{value}</v>"})

        self.assertEqual(rolls(stored("2024001.0"))[0][1], "2024001")
        self.assertEqual(rolls(stored("2.02400100001E+12"))[0][1], "2024001000010")
        self.assertEqual(rolls(stored("247.0", "000000"))[0][1], "000247")
        self.assertIn("Row 2 has a date", str(stored("45000", "yyyy-mm-dd").json()))

    def test_a_damaged_workbook_is_refused_in_words(self):
        whole = self.workbook(lambda sheet: None)
        for at in range(0, len(whole), 97):
            for file in (whole[:at], whole[:at] + b"\xff\x00\x13" + whole[at + 3 :]):
                result = self.post(
                    "student-groups/preview",
                    self.group(file_type="xlsx", file=base64.b64encode(file).decode() or "AA=="),
                )
                self.assertIn(result.status_code, (200, 400), at)

    def test_colours_outside_the_table_are_looked_past_but_text_is_not(self):
        def colour(cell):
            return lambda sheet: setattr(sheet[cell], "fill", PatternFill("solid", fgColor="FFFF00"))

        for cell in ("H1", "Z2", "A2500"):
            with self.subTest(cell):
                self.assertEqual(self.excel(colour(cell)).status_code, 200)
        for cell in ("H1", "K2"):
            with self.subTest(cell):
                result = self.excel(lambda sheet: sheet.__setitem__(cell, "note"))
                self.assertEqual(result.status_code, 400)
        self.assertIn("far below", str(self.excel(colour("A60000")).json()))
        rows = "".join(f"S{i},s{i}@example.invalid,S-{i}\n\n" for i in range(2001))
        self.assertIn(
            "2,000",
            str(self.post("student-groups/preview", self.group(file="Name,Email,Roll No.\n" + rows)).json()),
        )

    def test_letters_that_the_browser_could_not_read_are_refused(self):
        text = "Name,Email,Roll No.\nJosé,jose@example.invalid,J-1\n".encode("cp1252")
        result = self.post("student-groups/preview", self.group(file=text.decode(errors="replace")))
        self.assertEqual(result.status_code, 400)
        self.assertIn("Row 2", str(result.json()))
        self.assertIn("CSV UTF-8", str(result.json()))

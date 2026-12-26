"""Class timetables: typing one in, its dates, which one counts, who may do it, and what staff see."""

import datetime
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from document_samples import Sheet, timetable_sheet
from portal import academic, batches, documents, emails, overview, publishing
from portal.models import (
    AcademicPeriod,
    AccountSecurity,
    Assignment,
    Audit,
    Batch,
    ClassSession,
    ContentItem,
    DocumentImport,
    LabelAlias,
    LabGroup,
    Membership,
    Outbox,
    Recipient,
    Role,
    Scope,
    StudyYear,
    Subject,
    Upload,
)
from s3_test_support import mock_upload_bucket

MONDAY = datetime.date(2026, 11, 2)


@override_settings(DEBUG=True)
class TimetableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.publisher = User.objects.get(username="publisher")
        cls.student = User.objects.get(username="student")
        cls.teacher = User.objects.create_user(
            username="teacher", first_name="No", last_name="Roles", email="teacher@example.invalid"
        )
        year = StudyYear.objects.get(number=2)
        cls.period = Batch.objects.filter(year=year).first().period
        cls.gauss, cls.noether = (
            Batch.objects.create(name=name, year=year, period=cls.period) for name in ("Gauss", "Noether")
        )
        for batch in (cls.gauss, cls.noether):
            academic.batch_areas(batch)
        cls.prime = LabGroup.objects.create(batch=cls.gauss, name="Prime")
        cls.square = LabGroup.objects.create(batch=cls.gauss, name="Square")
        cls.ring = LabGroup.objects.create(batch=cls.noether, name="Ring")
        cls.document = cls.timetable()

    @classmethod
    def timetable(cls, batches=None, first=MONDAY - datetime.timedelta(days=7), days=28):
        document = DocumentImport.objects.create(
            kind="timetable",
            title="Synthetic week",
            author=cls.owner,
            status="published",
            published_at=timezone.now(),
        )
        for batch in batches or [cls.gauss, cls.noether]:
            document.coverages.create(
                batch=batch, starts=first, ends=first + datetime.timedelta(days=days - 1)
            )
        return document

    def add(self, subject, start, end, rooms=(), batches=(), labs=(), day=MONDAY, document=None):
        document = document or self.document
        at = lambda clock: datetime.datetime.combine(  # noqa: E731
            day, datetime.time.fromisoformat(clock), tzinfo=documents.zone()
        )
        session = ClassSession.objects.create(
            document=document,
            key=f"k{ClassSession.objects.count()}",
            starts=at(start),
            ends=at(end),
            subject_label=subject,
            kind="Lecture",
            rooms=list(rooms),
        )
        session.batches.set(batches)
        session.lab_groups.set(labs)
        return session

    def client_for(self, user=None):
        client = Client()
        if user:
            client.force_login(user)
        return client

    def read(self, route, user=None, status=200):
        response = self.client_for(user or self.teacher).get(f"/api/{route}")
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def week(self, batch, monday=MONDAY):
        return self.read(f"timetables/batch/{batch.pk}?week={monday}")["sessions"]

    def day(self, date=MONDAY):
        return self.read(f"timetables/day?date={date}")

    # access -------------------------------------------------------------------------------------

    def test_only_active_staff_see_the_timetables(self):
        routes = ["timetables", f"timetables/batch/{self.gauss.pk}", "timetables/day"]
        waiting = User.objects.create_user(username="waiting", email="waiting@example.invalid")
        AccountSecurity.objects.update_or_create(user=waiting, defaults={"must_change_password": True})
        left = User.objects.create_user(username="left", email="left@example.invalid", is_active=False)
        for route in routes:
            for user in (self.teacher, self.publisher, self.owner):
                with self.subTest(route=route, user=user.username):
                    self.read(route, user)
            for user in (self.student, waiting, left):
                with self.subTest(route=route, user=user.username):
                    self.read(route, user, 403)
            self.assertEqual(self.client_for().get(f"/api/{route}").status_code, 403)

    def test_staff_without_a_role_read_timetable_notices_and_notes(self):
        document = DocumentImport.objects.get(author=self.publisher, kind="timetable")
        item = document.revisions.first().item
        batch = item.area.scope.batch_id
        self.assertIn("Data Structures Lecture", self.read(f"public/posts/{item.pk}")["body"])
        week = self.read(f"timetables/batch/{batch}")
        self.assertIn("Labs start", week["note"]["text"])
        self.assertEqual((week["covered"], week["can_write"]), (True, False))
        self.assertEqual(week["timetable"]["id"], str(document.pk))
        self.assertTrue(self.read(f"timetables/batch/{batch}", self.publisher)["can_write"])
        self.assertEqual(self.client_for().get(f"/api/public/posts/{item.pk}").status_code, 404)
        for route in ("documents?kind=timetable", f"documents/{document.pk}"):
            self.read(route, status=403)
            self.read(route, self.student, 403)
        self.read("documents", self.publisher, 403)  # seating plans keep their own permission

    # one batch ----------------------------------------------------------------------------------

    def test_a_week_names_the_lab_of_a_class_that_is_not_for_everyone(self):
        self.add("ALG", "09:00", "10:00", ["601"], batches=[self.gauss, self.noether])
        self.add("Stats", "10:30", "12:00", ["605"], labs=[self.prime])
        self.add("Number Theory", "12:00", "14:00", ["601"], labs=[self.square, self.ring])
        self.add("Later", "09:00", "10:00", batches=[self.gauss], day=MONDAY + datetime.timedelta(days=7))
        self.assertEqual(
            [(s["subject"], s["labs"]) for s in self.week(self.gauss)],
            [("ALG", []), ("Stats", ["Prime"]), ("Number Theory", ["Square"])],
        )
        self.assertEqual(
            [(s["subject"], s["labs"]) for s in self.week(self.noether)],
            [("ALG", []), ("Number Theory", [])],  # Ring is Noether's only lab group
        )
        self.add("Physics", "15:00", "16:00", labs=[self.prime, self.square])  # every lab: the whole batch
        self.assertEqual(self.week(self.gauss)[-1]["labs"], [])

    def test_days_and_weeks_start_at_midnight_in_the_college(self):
        sunday = MONDAY - datetime.timedelta(days=1)
        self.add("Late Sunday", "23:30", "23:59", batches=[self.gauss], day=sunday)
        self.add("Early Monday", "00:00", "01:00", batches=[self.gauss])
        self.assertEqual([s["subject"] for s in self.week(self.gauss)], ["Early Monday"])
        self.assertEqual([s["subject"] for s in self.day()["sessions"]], ["Early Monday"])
        self.assertEqual([s["subject"] for s in self.day(sunday)["sessions"]], ["Late Sunday"])

    def test_replaced_timetables_removed_batches_and_wrong_dates(self):
        self.add("Old", "09:00", "10:00", ["601"], batches=[self.gauss])
        newer = self.timetable([self.gauss])
        self.add("New", "09:00", "10:00", ["602"], batches=[self.gauss], document=newer)
        self.assertEqual([s["subject"] for s in self.week(self.gauss)], ["New"])
        self.assertEqual([s["subject"] for s in self.day()["sessions"]], ["New"])
        self.assertEqual(self.day()["rooms"], ["602"])
        Batch.objects.filter(pk=self.gauss.pk).update(archived_at=timezone.now())
        self.assertEqual(self.day()["sessions"], [])
        self.assertNotIn(self.gauss.pk, [b["id"] for b in self.read("timetables")["batches"]])
        self.read(f"timetables/batch/{self.gauss.pk}", status=404)
        for route in ("timetables/batch/0", "timetables/batch/x", "timetables/other"):
            self.read(route, status=404)
        for route in (
            "timetables/day?date=soon",
            f"timetables/batch/{self.noether.pk}?week=soon",
            f"timetables/batch/{self.noether.pk}?week=2026-11-03",
        ):
            self.read(route, status=400)

    # the whole college --------------------------------------------------------------------------

    def test_a_day_lists_shared_classes_once_and_marks_rooms_used_twice(self):
        shared = self.add("ALG", "09:00", "10:00", ["Lab 10"], batches=[self.gauss, self.noether])
        LabGroup.objects.create(batch=self.noether, name="Field")
        early = self.add("GEO", "09:30", "11:00", ["lab 10", "9"], labs=[self.ring])
        self.add("Stats", "11:00", "12:00", ["Lab 10"], labs=[self.prime])  # back to back with GEO
        self.add("Contest", "09:00", "14:00", batches=[self.gauss])
        self.add("Other day", "09:00", "10:00", ["101"], batches=[self.gauss], day=datetime.date(2026, 11, 4))
        found = self.day()
        rows = {s["subject"]: s for s in found["sessions"]}
        self.assertEqual(len(found["sessions"]), 4)
        self.assertEqual(rows["ALG"]["audience"], ["Year 2 · Batch Gauss", "Year 2 · Batch Noether"])
        self.assertEqual(rows["GEO"]["audience"], ["Year 2 · Batch Noether (Ring)"])
        self.assertEqual(rows["ALG"]["overlaps"], [{"room": "Lab 10", "session": early.pk}])
        self.assertEqual(rows["GEO"]["overlaps"], [{"room": "Lab 10", "session": shared.pk}])
        self.assertEqual((rows["Stats"]["overlaps"], rows["Contest"]["overlaps"]), ([], []))
        again = self.timetable([self.noether], MONDAY, 1)  # the same class, listed for one batch alone
        self.add("alg", "09:00", "10:00", ["LAB 10"], batches=[self.noether], document=again)
        twice = [s for s in self.day()["sessions"] if s["subject"].upper() == "ALG"]
        self.assertEqual([(len(s["audience"]), s["overlaps"]) for s in twice], [(1, []), (1, [])])
        self.assertEqual(rows["GEO"]["rooms"], ["9", "Lab 10"])
        self.assertEqual(found["rooms"], ["9", "101", "Lab 10"])

    def test_a_day_names_batches_without_a_timetable(self):
        self.document.coverages.all().delete()
        self.timetable([self.gauss], MONDAY, 7)

        def missing(date):
            return next(row["batches"] for row in self.day(date)["missing"] if row["year"] == 2)

        self.assertNotIn("Gauss", missing(MONDAY))
        self.assertIn("Noether", missing(MONDAY))
        self.assertIn("Gauss", missing(MONDAY + datetime.timedelta(days=7)))

    def test_answers_name_no_student_and_queries_do_not_grow(self):
        Membership.objects.filter(student__user=self.student).update(batch=self.gauss, lab_group=self.prime)
        routes = [
            "timetables",
            f"timetables/batch/{self.gauss.pk}?week={MONDAY}",
            f"timetables/day?date={MONDAY}",
        ]
        client = self.client_for(self.teacher)

        def measure():
            counts = []
            for route in routes:
                with CaptureQueriesContext(connection) as queries:
                    response = client.get(f"/api/{route}")
                self.assertEqual(response.status_code, 200)
                for hidden in (self.student.username, self.student.last_name, self.student.email, "students"):
                    self.assertNotIn(hidden, response.content.decode())
                counts.append(len(queries))
            return counts

        self.add("ALG", "09:00", "10:00", ["601"], batches=[self.gauss], labs=[self.ring])
        measure()
        before = measure()
        for n in range(6):
            lab = LabGroup.objects.create(batch=self.gauss, name=f"Extra {n}")
            self.add(f"More {n}", "09:00", "10:00", ["601", f"7{n}"], batches=[self.noether], labs=[lab])
        self.assertEqual(measure(), before)


@override_settings(DEBUG=True)
class TypedTimetableTests(TestCase):
    """The whole way a timetable is added, checked, published, changed and taken down, over HTTP."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.publisher = User.objects.get(username="publisher")
        year = StudyYear.objects.get(number=2)
        cls.period = Batch.objects.filter(year=year).first().period
        cls.gauss, cls.noether = (
            Batch.objects.create(name=name, year=year, period=cls.period) for name in ("Gauss", "Noether")
        )
        for batch in (cls.gauss, cls.noether):
            academic.batch_areas(batch)
        cls.prime = LabGroup.objects.create(batch=cls.gauss, name="Prime")
        cls.square = LabGroup.objects.create(batch=cls.gauss, name="Square")
        cls.student = User.objects.get(username="student")
        cls.other = User.objects.get(username="student2")
        for user, batch, lab in ((cls.student, cls.gauss, cls.prime), (cls.other, cls.noether, None)):
            Membership.objects.filter(student__user=user).update(batch=batch, lab_group=lab)
        cls.tutor = cls.staff("tutor", cls.gauss, "write", "publish")
        cls.drafter = cls.staff("drafter", cls.gauss, "write")

    def setUp(self):
        # The dates below are not over yet, whenever the tests run.
        self.enterContext(patch("portal.documents.today", return_value=MONDAY))

    @classmethod
    def staff(cls, name, batch, *actions):
        user = User.objects.create_user(username=name, email=f"{name}@example.invalid")
        Assignment.objects.create(
            user=user,
            role=Role.objects.create(name=name, capabilities=[f"content.timetable.{a}" for a in actions]),
            scope=Scope.objects.get(batch=batch),
            assigned_by=cls.owner,
            reason="Synthetic",
        )
        return user

    def call(self, user, method, route, data=None, status=200):
        client = Client()
        client.force_login(user)
        send = {"content_type": "application/json"} if method == "post" else {}
        response = getattr(client, method)(f"/api/{route}", data if data is not None else {}, **send)
        self.assertEqual(response.status_code, status, response.content[:400])
        return response.json()

    def draft(self, user, batches, first="2026-11-02", last="2026-11-29", status=201, **extra):
        values = {"batches": [b.pk for b in batches], "starts_on": first, "ends_on": last, **extra}
        return self.call(user, "post", "documents", {"kind": "timetable", **values}, status)

    def type(self, user, found, subject, day=0, start="09:00", end="10:00", groups=None, status=200, **extra):
        values = {
            "day": day,
            "start": start,
            "end": end,
            "subject": subject,
            "kind": "Lecture",
            "rooms": ["601"],
            "groups": groups or [{"batch_id": self.gauss.pk, "lab_id": None}],
            **extra,
        }
        return self.call(
            user, "post", f"documents/{found['id']}/rows", {"key": "new", "values": values}, status
        )

    def publish(self, user, found, status=200):
        state = self.call(user, "get", f"documents/{found['id']}")
        body = {"fingerprint": state["fingerprint"]}
        return self.call(user, "post", f"documents/{found['id']}/publish", body, status)

    def ready(self, user, batches, subject, *dates, **extra):
        found = self.draft(user, batches, *dates, **extra)
        groups = [{"batch_id": b.pk, "lab_id": None} for b in batches]
        self.type(user, found, subject, groups=groups)
        return found

    def seen(self, user, monday="2026-11-02"):
        found = self.call(user, "get", f"my-schedule?week={monday}")["classes"]
        return [s["subject"] for s in found["sessions"]]

    # typing -------------------------------------------------------------------------------------

    def test_a_typed_timetable_repeats_between_its_dates_without_days_off(self):
        found = self.draft(self.publisher, [self.gauss, self.noether], days_off=["2026-11-09"])
        self.assertEqual(found["title"], "Year 2 · Batch Gauss, Year 2 · Batch Noether")
        route = f"documents/{found['id']}"
        whole = [{"batch_id": b.pk, "lab_id": None} for b in (self.gauss, self.noether)]
        lab = [{"batch_id": self.gauss.pk, "lab_id": self.prime.pk}]
        self.type(self.publisher, found, "Algebra", groups=whole)
        self.type(self.publisher, found, "Stats", day=2, groups=lab)
        clash = self.type(self.publisher, found, "Clash", start="09:30", end="10:30", groups=lab)
        self.assertEqual(clash["open_blocking"], 1)  # the whole batch already has Algebra then
        self.assertIn("double_booked", [i["code"] for i in clash["issues"]])
        last = clash["rows"][-1]["key"]
        self.call(self.publisher, "post", f"{route}/exclude", {"key": last, "reason": ""})
        moved = {"key": "m2", "values": {"start": "11:00", "end": "12:00"}}
        self.call(self.publisher, "post", f"{route}/rows", moved)
        self.call(
            self.publisher, "post", f"{route}/details", {"note": "Bring laptops.\nRoom 601 is upstairs."}
        )
        plan = self.call(self.publisher, "get", f"{route}/plan")["plan"]
        self.assertEqual((plan["classes"], plan["notify"], plan["replaces"]), (2, 2, []))
        self.assertEqual([b["students"] for b in plan["batches"]], [1, 1])
        self.publish(self.publisher, found)
        weeks = ["2026-10-26", "2026-11-02", "2026-11-09", "2026-11-23", "2026-11-30"]
        self.assertEqual(
            [self.seen(self.student, w) for w in weeks],
            [[], ["Algebra", "Stats"], ["Stats"], ["Algebra", "Stats"], []],
        )
        self.assertEqual(self.seen(self.other), ["Algebra"])
        off = self.call(self.student, "get", "my-schedule?week=2026-11-02")["classes"]
        self.assertEqual(
            (off["covered"], off["note"]["text"]), (True, "Bring laptops.\nRoom 601 is upstairs.")
        )
        notice = Recipient.objects.get(user=self.student, revision__documents=found["id"]).revision
        self.assertTrue(notice.body.startswith("Bring laptops."))
        self.assertIn("Wed 11:00–12:00 · Stats Lecture · 601 · Prime", notice.body)
        self.assertIn("No classes on 9 Nov.", notice.body)
        lines = documents.personal_lines(notice, self.student)
        self.assertTrue(any("11:00–12:00 · Stats Lecture" in line for line in lines), lines)
        self.assertEqual(Audit.objects.filter(action="document.publish", target=found["id"]).count(), 1)

    def test_a_draft_says_what_is_missing_and_refuses_wrong_details(self):
        found = self.draft(self.publisher, [self.gauss, self.noether], "2027-06-01", "2027-07-04")
        route = f"documents/{found['id']}"
        self.publish(self.publisher, found, 400)
        state = self.type(self.publisher, found, "Algebra")
        self.assertEqual(
            {i["code"] for i in state["issues"] if i["level"] != "note"},
            {"outside_year", f"no_classes_{self.noether.pk}"},
        )
        outside = next(i for i in state["issues"] if i["code"] == "outside_year")
        self.assertIn("30 Jun 2027", outside["message"])
        resolve = {"issue": outside["id"], "reason": "It is fine"}
        self.call(self.publisher, "post", f"{route}/resolve", resolve, 400)
        self.publish(self.publisher, found, 400)
        for details in (
            {"ends_on": "2027-05-01"},
            {"days_off": ["2027-08-01"]},
            {"batches": []},
            {"batches": [0]},
            {"left_out": []},
            {"note": "x" * 1001},
            {"unknown": 1},
        ):
            with self.subTest(details=details):
                self.call(self.publisher, "post", f"{route}/details", details, 400)
        for wrong in (
            {"groups": [{"batch_id": self.gauss.pk, "lab_id": 0}]},
            {"groups": [{"batch": "Gauss", "group": ""}]},
            {"kind": "x" * 21},
            {"subject": ""},
            {"day": 7},
            {"start": "9"},
        ):
            with self.subTest(wrong=wrong):
                self.type(self.publisher, found, **{"subject": "Bad", **wrong}, status=400)
        self.type(self.publisher, found, "Backwards", start="11:00", end="10:00")
        state = self.call(self.publisher, "get", route)
        self.assertIn("bad_time", [i["code"] for i in state["issues"]])

        # A Tuesday to Thursday timetable never holds a Monday class.
        dates = {"starts_on": "2026-11-03", "ends_on": "2026-11-05"}
        state = self.call(self.publisher, "post", f"{route}/details", dates)
        self.assertIn("never_held", [i["code"] for i in state["issues"]])

        # Leaving a batch out removes its classes; removing a lab group flags the class it had.
        noether = [{"batch_id": self.noether.pk, "lab_id": None}]
        self.type(self.publisher, found, "Noether only", day=3, groups=noether)
        lab = [{"batch_id": self.gauss.pk, "lab_id": self.prime.pk}]
        self.type(self.publisher, found, "Lab", day=2, groups=lab)
        state = self.call(self.publisher, "post", f"{route}/details", {"batches": [self.gauss.pk]})
        self.assertNotIn("Noether only", [r["subject"] for r in state["rows"]])
        self.assertEqual(state["title"], "Year 2 · Batch Gauss")
        LabGroup.objects.filter(pk=self.prime.pk).update(archived_at=timezone.now())
        state = self.call(self.publisher, "get", route)
        self.assertIn("class_gone", [i["code"] for i in state["issues"]])

    # which one counts ---------------------------------------------------------------------------

    def test_the_newest_timetable_wins_for_its_batches_and_dates_only(self):
        term = self.ready(self.publisher, [self.gauss, self.noether], "Term")
        self.publish(self.publisher, term)
        special = self.ready(self.tutor, [self.gauss], "Special", "2026-11-09", "2026-11-15")
        plan = self.call(self.tutor, "get", f"documents/{special['id']}/plan")["plan"]
        self.assertEqual(plan["replaces"][0]["batches"], ["Year 2 · Batch Gauss"])
        self.assertEqual(plan["replaces"][0]["starts_on"], "2026-11-02")
        sent = Recipient.objects.count()
        self.publish(self.tutor, special)
        self.assertEqual(Recipient.objects.count(), sent + 1)
        weeks = ["2026-11-02", "2026-11-09", "2026-11-16"]
        self.assertEqual([self.seen(self.student, w) for w in weeks], [["Term"], ["Special"], ["Term"]])
        self.assertEqual([self.seen(self.other, w) for w in weeks], [["Term"]] * 3)
        day = self.call(self.tutor, "get", "timetables/day?date=2026-11-09")
        self.assertEqual(
            {s["subject"]: s["audience"] for s in day["sessions"]},
            {"Term": ["Year 2 · Batch Noether"], "Special": ["Year 2 · Batch Gauss"]},
        )
        self.assertEqual(len(day["sessions"][0]["overlaps"]), 1)  # both are in room 601

        self.call(self.tutor, "post", f"documents/{special['id']}/withdraw", {"reason": ""}, 400)
        self.call(self.tutor, "post", f"documents/{term['id']}/withdraw", {"reason": "Not mine"}, 403)
        self.call(self.tutor, "post", f"documents/{special['id']}/withdraw", {"reason": "Cancelled"})
        self.assertEqual(self.seen(self.student, "2026-11-09"), ["Term"])
        self.assertEqual(Recipient.objects.count(), sent + 1)
        inbox = [p["title"] for p in self.call(self.student, "get", "inbox") if p["kind"] == "timetable"]
        self.assertIn("Timetable · 2 Nov – 29 Nov 2026", inbox)
        self.assertNotIn("Timetable · 9 Nov – 15 Nov 2026", inbox)
        letter = Recipient.objects.filter(revision__documents=term["id"]).first()
        self.assertEqual(
            emails.post(letter)[1],
            f"Your timetable is ready.\n\nSee your classes:\n{emails.address('/class-card')}",
        )
        call_command("deliver_notifications", verbosity=0)
        waiting = Outbox.objects.filter(recipient__revision__documents=special["id"])
        self.assertEqual(set(waiting.values_list("status", flat=True)), {"queued"})
        self.call(self.tutor, "post", f"documents/{special['id']}/withdraw", {"reason": "Again"}, 400)

    def test_changing_a_timetable_copies_it_and_tells_only_changed_batches(self):
        term = self.draft(self.publisher, [self.gauss, self.noether], "2026-11-02", "2027-06-30")
        whole = [{"batch_id": b.pk, "lab_id": None} for b in (self.gauss, self.noether)]
        lab = [{"batch_id": self.gauss.pk, "lab_id": self.prime.pk}]
        self.type(self.publisher, term, "Shared", groups=whole)
        self.type(self.publisher, term, "Stats", day=2, groups=lab)
        self.publish(self.publisher, term)
        with patch("portal.documents.today", return_value=datetime.date(2026, 11, 18)):
            copy = self.call(self.publisher, "post", f"documents/{term['id']}/copy")
            again = self.call(self.publisher, "post", f"documents/{term['id']}/copy")
            self.assertEqual((copy["id"], copy["status"]), (again["id"], "review"))
            self.assertEqual((copy["starts_on"], copy["ends_on"]), ("2026-11-18", "2027-06-30"))
            self.assertEqual([r["subject"] for r in copy["rows"]], ["Shared", "Stats"])
            plan = self.call(self.publisher, "get", f"documents/{copy['id']}/plan")["plan"]
            self.assertEqual(plan["notify"], 0)  # nothing is different yet
            self.assertEqual(self.seen(self.student, "2026-11-23"), ["Shared", "Stats"])
            change = {"key": "m2", "values": {"subject": "Statistics"}}
            self.call(self.publisher, "post", f"documents/{copy['id']}/rows", change)
            self.publish(self.publisher, copy)
            state = {
                d["id"]: d["state"] for d in self.call(self.publisher, "get", "documents?kind=timetable")
            }
            self.assertEqual((state[term["id"]], state[copy["id"]]), ("replaced", "now"))
        self.assertEqual(self.seen(self.student, "2026-11-23"), ["Shared", "Statistics"])
        self.assertEqual(self.seen(self.student, "2026-11-16"), ["Shared", "Statistics"])
        self.assertEqual(self.seen(self.student, "2026-11-09"), ["Shared", "Stats"])  # before the change
        told = Recipient.objects.filter(revision__documents=copy["id"])
        self.assertEqual([r.user for r in told], [self.student])
        self.assertEqual(told[0].revision.number, 2)  # a new version of the same notice

        # Somebody with one batch changes only that batch's copy.
        own = self.call(self.tutor, "post", f"documents/{copy['id']}/copy")
        self.assertEqual(own["batches"], ["Year 2 · Batch Gauss"])
        self.assertEqual({g["batch_id"] for r in own["rows"] for g in r["groups"]}, {self.gauss.pk})

    def test_seeing_a_week_opens_the_notices_of_both_its_timetables(self):
        plans = []
        for starts, subject in (("2026-11-02", "Algebra"), ("2026-11-18", "Rings")):  # from a Wednesday
            plan = self.draft(self.publisher, [self.gauss], starts, "2027-06-30")
            self.type(self.publisher, plan, subject)
            self.publish(self.publisher, plan)
            plans.append(plan["id"])
        notices = Recipient.objects.filter(user=self.student, revision__documents__in=plans)
        self.assertEqual(notices.count(), 2)
        notices.update(opened_at=None)
        self.call(self.student, "post", "my-schedule/open", {"week": "2026-11-23"})
        self.assertEqual(notices.filter(opened_at=None).count(), 1)
        self.call(self.student, "post", "my-schedule/open", {"week": "2026-11-16"})
        self.assertEqual(notices.filter(opened_at=None).count(), 0)

    def test_a_batch_keeps_one_notice_when_a_version_between_did_not_change_it(self):
        term = self.draft(self.publisher, [self.gauss, self.noether], "2026-11-02", "2027-06-30")
        self.type(self.publisher, term, "Algebra")
        noether = [{"batch_id": self.noether.pk, "lab_id": None}]
        self.type(self.publisher, term, "Rings", groups=noether, rooms=["602"])
        self.publish(self.publisher, term)
        with patch("portal.documents.today", return_value=datetime.date(2026, 11, 18)):
            for subject, start in (("Algebra", "11:00"), ("Rings", "14:00")):  # one batch at a time
                term = self.call(self.publisher, "post", f"documents/{term['id']}/copy")
                key = next(r["key"] for r in term["rows"] if r["subject"] == subject)
                change = {"key": key, "values": {"start": start, "end": f"{int(start[:2]) + 1}:00"}}
                self.call(self.publisher, "post", f"documents/{term['id']}/rows", change)
                self.publish(self.publisher, term)
        for batch, start in ((self.gauss, "11:00"), (self.noether, "14:00")):
            with self.subTest(batch.name):
                notice = ContentItem.objects.get(kind="timetable", area__scope__batch=batch)
                self.assertIn(start, publishing.operative(notice).body)

    def test_a_copy_says_when_a_newer_timetable_came_out_and_would_be_undone(self):
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 4)))
        term = self.draft(self.publisher, [self.gauss, self.noether], "2026-11-02", "2027-06-30")
        whole = [{"batch_id": b.pk, "lab_id": None} for b in (self.gauss, self.noether)]
        self.type(self.publisher, term, "Shared", groups=whole)
        self.publish(self.publisher, term)
        copy = self.call(self.publisher, "post", f"documents/{term['id']}/copy")
        early = self.call(self.owner, "post", f"documents/{term['id']}/copy")
        self.assertNotIn("newer_timetable", {i["code"] for i in copy["issues"]})
        # Somebody with one batch changes it while the copy of both is still open.
        newer = self.ready(self.tutor, [self.gauss], "Newer", "2026-11-09", "2026-12-20")
        self.publish(self.tutor, newer)
        found = self.call(self.publisher, "get", f"documents/{copy['id']}")
        issue = next(i for i in found["issues"] if i["code"] == "newer_timetable")
        self.assertEqual((issue["level"], issue["row"]), ("warning", None))
        self.assertIn(newer["title"], issue["message"])
        self.assertIn("Gauss", issue["message"])
        self.assertNotIn("Noether", issue["message"].split("takes its classes")[1])
        self.publish(self.publisher, copy, 400)
        self.assertEqual(self.seen(self.student, "2026-11-09"), ["Newer"])
        answer = {"issue": issue["id"], "reason": "The older plan counts again"}
        self.call(self.publisher, "post", f"documents/{copy['id']}/resolve", answer)
        self.publish(self.publisher, copy)
        self.assertEqual(self.seen(self.student, "2026-11-09"), ["Shared"])
        # A copy of the newest one has nothing to undo; the other old copy now has.
        again = self.call(self.publisher, "post", f"documents/{copy['id']}/copy")
        self.assertNotIn("newer_timetable", {i["code"] for i in again["issues"]})
        early = self.call(self.owner, "get", f"documents/{early['id']}")
        self.assertIn("newer_timetable", {i["code"] for i in early["issues"]})

    def test_two_people_changing_different_batches_do_not_stop_each_other(self):
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 4)))
        term = self.draft(self.publisher, [self.gauss, self.noether], "2026-11-02", "2027-06-30")
        whole = [{"batch_id": b.pk, "lab_id": None} for b in (self.gauss, self.noether)]
        self.type(self.publisher, term, "Shared", groups=whole)
        self.publish(self.publisher, term)
        own = self.call(self.tutor, "post", f"documents/{term['id']}/copy")  # Gauss alone
        other = self.ready(self.publisher, [self.noether], "Rings", "2026-11-09", "2026-12-20")
        self.publish(self.publisher, other)
        own = self.call(self.tutor, "get", f"documents/{own['id']}")
        self.assertNotIn("newer_timetable", {i["code"] for i in own["issues"]})

    def test_next_years_batches_can_get_their_timetable_early(self):
        self.assertIsNone(self.call(self.tutor, "get", "timetables")["next"])
        starts = self.period.ends + datetime.timedelta(days=1)
        coming = AcademicPeriod.objects.create(
            name="Synthetic next year", starts=starts, ends=starts + datetime.timedelta(days=300)
        )
        self.assertIsNone(self.call(self.tutor, "get", "timetables")["next"])  # no batches yet
        batch = Batch.objects.create(name="Euler", year=self.gauss.year, period=coming)
        academic.batch_areas(batch)
        found = self.call(self.publisher, "get", "timetables")
        self.assertNotIn("Euler", [b["name"] for b in found["batches"]])
        self.assertEqual(found["next"]["period"]["starts"], str(starts))
        self.assertEqual([(b["id"], b["can_write"]) for b in found["next"]["batches"]], [(batch.pk, True)])
        self.assertFalse(self.call(self.tutor, "get", "timetables")["next"]["batches"][0]["can_write"])
        dates = str(starts), str(coming.ends)
        early = self.draft(self.publisher, [batch], *dates)
        self.type(self.publisher, early, "Early", groups=[{"batch_id": batch.pk, "lab_id": None}])
        self.publish(self.publisher, early)
        self.draft(self.publisher, [batch, self.gauss], *dates, status=400)  # one year at a time

    def test_classes_of_a_removed_lab_are_named_and_come_along_in_a_copy(self):
        term = self.draft(self.publisher, [self.gauss, self.noether], "2026-11-02", "2027-06-30")
        prime, square = ({"batch_id": self.gauss.pk, "lab_id": lab.pk} for lab in (self.prime, self.square))
        for subject, groups in (
            ("Chemistry", [prime]),
            ("Drawing", [prime, square]),
            ("Physics", [prime, {"batch_id": self.noether.pk, "lab_id": None}]),
            ("Algebra", None),
        ):
            day = len(self.call(self.publisher, "get", f"documents/{term['id']}")["rows"])
            self.type(self.publisher, term, subject, day=day, groups=groups)
        self.publish(self.publisher, term)
        plan = {
            "batch": self.gauss.pk,
            "labs": [{"id": self.square.pk, "name": "Square"}],
            "removed": [{"id": self.prime.pk, "to": "Square"}],
            "split": "none",
        }
        with patch("portal.documents.today", return_value=datetime.date(2026, 11, 18)):
            check = self.call(self.owner, "post", "roster/batch/labs-check", plan)
            # The other lab still has Drawing, and the whole batch has Algebra.
            lost = ["Chemistry Lecture, Mon 09:00–10:00", "Physics Lecture, Wed 09:00–10:00"]
            self.assertEqual(check["classes"], lost)
            keep = {**plan, "labs": [{"id": x.pk, "name": x.name} for x in (self.prime, self.square)]}
            kept = self.call(self.owner, "post", "roster/batch/labs-check", {**keep, "removed": []})
            self.assertEqual(kept["classes"], [])
            self.call(self.owner, "post", "roster/batch/labs", {**plan, "reviewed": check["reviewed"]})
            copy = self.call(self.publisher, "post", f"documents/{term['id']}/copy")
            subjects = {r["key"]: r["subject"] for r in copy["rows"]}
            self.assertEqual(list(subjects.values()), ["Chemistry", "Drawing", "Physics", "Algebra"])
            gone = [i for i in copy["issues"] if i["code"] == "class_gone"]
            self.assertEqual([subjects[i["row"]] for i in gone], ["Chemistry", "Physics"])
            self.assertTrue(all(i["must_fix"] for i in gone))
            self.publish(self.publisher, copy, 400)
            noether = {"batch_id": self.noether.pk, "lab_id": None}
            for issue, groups in zip(gone, ([square], [square, noether])):
                change = {"key": issue["row"], "values": {"groups": groups}}
                self.call(self.publisher, "post", f"documents/{copy['id']}/rows", change)
            self.publish(self.publisher, copy)
            self.assertEqual(
                self.seen(self.student, "2026-11-23"), ["Chemistry", "Drawing", "Physics", "Algebra"]
            )
        with patch("portal.documents.today", return_value=datetime.date(2027, 7, 1)):
            self.assertEqual(documents.classes_only_for(self.gauss, [self.prime.pk]), [])

    def test_two_people_publishing_the_same_draft_publish_it_once(self):
        found = self.ready(self.publisher, [self.gauss], "Algebra")
        document = DocumentImport.objects.get(pk=found["id"])
        fingerprint = self.call(self.owner, "get", f"documents/{found['id']}")["fingerprint"]
        documents.publish(self.publisher, document, fingerprint)
        with self.assertRaisesMessage(ValidationError, "Only a document under review"):
            documents.publish(self.owner, document, fingerprint)
        self.assertEqual(document.coverages.count(), 1)

        # A draft changed after somebody looked at it needs another look.
        found = self.ready(self.publisher, [self.gauss], "Algebra")
        self.type(self.publisher, found, "Late", day=4)
        stale = {"fingerprint": fingerprint}
        self.call(self.owner, "post", f"documents/{found['id']}/publish", stale, 400)

    # who may do it ------------------------------------------------------------------------------

    def test_each_person_works_only_on_batches_they_write_for(self):
        directory = self.call(self.tutor, "get", "timetables")
        writable = [b["name"] for b in directory["batches"] if b["can_write"]]
        self.assertEqual((writable, directory["period"]["ends"]), (["Gauss"], "2027-06-30"))
        self.draft(self.tutor, [self.noether], status=403)
        self.draft(self.tutor, [self.gauss, self.noether], status=403)
        self.draft(self.student, [self.gauss], status=403)
        self.assertEqual(
            Client()
            .post("/api/documents", {"kind": "timetable"}, content_type="application/json")
            .status_code,
            403,
        )
        own = self.ready(self.drafter, [self.gauss], "Drafted")
        self.publish(self.drafter, own, 403)
        self.assertFalse(self.call(self.drafter, "get", f"documents/{own['id']}")["can_publish"])
        batches = {"batches": [self.gauss.pk, self.noether.pk]}
        self.call(self.drafter, "post", f"documents/{own['id']}/details", batches, 403)
        self.publish(self.tutor, own)  # someone who may publish the batch finishes it

        both = self.ready(self.publisher, [self.gauss, self.noether], "Both")
        for method, action, data in (
            ("get", "", None),
            ("get", "/plan", None),
            ("post", "/details", {"note": "x"}),
            ("post", "/discard", {"reason": "x"}),
            ("post", "/publish", {"fingerprint": "x"}),
        ):
            self.call(self.tutor, method, f"documents/{both['id']}{action}", data, 403)
            self.call(self.student, method, f"documents/{both['id']}{action}", data, 403)
        listed = [d["id"] for d in self.call(self.tutor, "get", "documents?kind=timetable")]
        self.assertEqual(listed, [own["id"]])
        self.publish(self.publisher, both)
        self.assertIn(both["id"], [d["id"] for d in self.call(self.tutor, "get", "documents?kind=timetable")])
        self.call(self.drafter, "post", f"documents/{own['id']}/withdraw", {"reason": "No"}, 403)
        self.call(self.student, "get", "documents?kind=timetable", status=403)

    def test_a_sheet_naming_another_batch_must_leave_it_out(self):
        with mock_upload_bucket():
            sent = SimpleUploadedFile("Week 3.xlsx", timetable_sheet()[0].xlsx())
            document = documents.create(self.tutor, "timetable", "", [sent])
            Upload.objects.filter(document_file__document=document).update(scan="clean")
            for batch, names in ((self.noether, ["Ring", "Field"]),):
                for name in names:
                    LabGroup.objects.create(batch=batch, name=name)
            route = f"documents/{document.pk}"
            state = self.call(self.tutor, "get", route)
        self.assertEqual((state["title"], state["starts_on"]), ("Week 3", "2026-11-02"))
        refused = next(i for i in state["issues"] if i["code"].startswith("no_permission"))
        self.assertTrue(refused["must_fix"])
        self.assertEqual([b["label"] for b in state["options"]["batches"]], ["Year 2 · Batch Gauss"])
        reason = {"issue": refused["id"], "reason": "Let me"}
        self.call(self.tutor, "post", f"{route}/resolve", reason, 400)
        takes = {"kind": "batch", "label": "noether batch", "target": self.noether.pk}
        self.call(self.tutor, "post", f"{route}/map", takes, 403)
        state = self.call(self.tutor, "post", f"{route}/details", {"left_out": ["noether batch"]})
        self.assertEqual([b["key"] for b in state["left_out"]], ["noether batch"])
        self.assertNotIn("GEO", [r["subject"] for r in state["rows"]])
        choices = [(g["batch"], g["group"]) for g in state["timetable_rows"]]
        self.assertEqual(len(choices), len(set(choices)))  # the sheet repeats its labels for each day
        self.assertNotIn("Noether Batch", [batch for batch, _ in choices])
        for item in state["issues"]:
            if item["level"] == "warning":
                self.call(self.tutor, "post", f"{route}/resolve", {"issue": item["id"], "reason": ""})
        self.publish(self.tutor, state)
        self.assertEqual(self.seen(self.student), ["ALG", "Stats", "ALG", "Number Theory", "Contest"])
        self.assertEqual(self.seen(self.other), [])
        self.assertEqual(DocumentImport.objects.get(pk=document.pk).coverages.count(), 1)

    def test_a_class_type_is_not_repeated_and_a_draft_is_discarded_without_a_reason(self):
        titles = [documents.class_title(*pair) for pair in (("Maths", "Lab"), ("Systems Lab", "Lab"))]
        self.assertEqual(titles, ["Maths Lab", "Systems Lab"])
        found = self.draft(self.publisher, [self.gauss])
        route = f"documents/{found['id']}/discard"
        self.assertEqual(self.call(self.publisher, "post", route, {"reason": ""})["status"], "discarded")
        self.assertEqual(
            self.call(self.publisher, "get", "documents?kind=timetable")[0]["status"], "published"
        )

    def test_a_label_another_batch_uses_is_not_taken_over(self):
        alias = LabelAlias.objects.create(
            kind="batch", label="gauss batch", batch=self.noether, updated_by=self.owner
        )
        with mock_upload_bucket():
            sent = SimpleUploadedFile("tt.xlsx", timetable_sheet()[0].xlsx())
            document = documents.create(self.tutor, "timetable", "Mine", [sent])
            Upload.objects.filter(document_file__document=document).update(scan="clean")
            documents.refresh(document)
        document.refresh_from_db()
        documents.map_label(self.tutor, document, "batch", "gauss batch", self.gauss.pk)
        document.refresh_from_db()
        self.assertEqual(documents.resolve_labels(document)["batch"]["gauss batch"]["id"], self.gauss.pk)
        alias.refresh_from_db()
        self.assertEqual(alias.batch, self.noether)

    def test_queries_do_not_grow_with_classes_or_weeks(self):
        def measure(found):
            counts = []
            for user, route in (
                (self.student, "my-schedule?week=2026-11-02"),
                (self.tutor, f"timetables/batch/{self.gauss.pk}?week=2026-11-02"),
                (self.tutor, "timetables/day?date=2026-11-02"),
                (self.tutor, f"documents/{found['id']}"),
            ):
                client = Client()
                client.force_login(user)
                with CaptureQueriesContext(connection) as queries:
                    self.assertEqual(client.get(f"/api/{route}").status_code, 200)
                counts.append(len(queries))
            return counts

        def published(last, days):
            found = self.draft(self.tutor, [self.gauss], "2026-11-02", last)
            for day in range(days):
                lab = [{"batch_id": self.gauss.pk, "lab_id": self.prime.pk}]
                self.type(self.tutor, found, f"Class {day}", day=day, groups=lab)
            with CaptureQueriesContext(connection) as queries:
                self.publish(self.tutor, found)
            return found, len(queries)

        small, few = published("2026-11-08", 1)
        before = measure(small)
        large, many = published("2027-06-30", 6)
        self.assertEqual(measure(large), before)
        self.assertLessEqual(many - few, 4)  # classes are written in batches, not one by one

    # sheets -------------------------------------------------------------------------------------

    def upload(self, user, sheet=None, name="Week 3.xlsx", **details):
        """Upload a sheet as the page does, and read it. Batches and lab groups are matched by name."""
        for lab in ("Ring", "Field"):
            LabGroup.objects.get_or_create(batch=self.noether, name=lab)
        client = Client()
        client.force_login(user)
        with mock_upload_bucket():
            raw = (sheet or timetable_sheet()[0]).xlsx()
            data = {"kind": "timetable", "files": SimpleUploadedFile(name, raw), **details}
            made = client.post("/api/documents", data)
            self.assertEqual(made.status_code, 201, made.content[:300])
            Upload.objects.filter(document_file__document=made.json()["id"]).update(scan="clean")
            return self.call(user, "get", f"documents/{made.json()['id']}")

    def change(self, user, found, action, status=200, **data):
        return self.call(user, "post", f"documents/{found['id']}/{action}", data, status)

    def settle(self, user, found):
        found = self.call(user, "get", f"documents/{found['id']}")
        for item in found["issues"]:
            if item["level"] != "note" and not item["resolution"]:
                self.change(user, found, "resolve", issue=item["id"], reason="Checked")
        self.publish(user, found)

    def codes(self, found):
        return [i["code"] for i in found["issues"]]

    def small_sheet(self, *rows, slots=("09:00-10:00", "10:00-11:00", "11:00-12:00"), title="Weekly plan"):
        """A Monday with one row for each batch, its label first and then its classes by slot."""
        sheet = Sheet([36, 90, 60] + [90] * len(slots), [14] + [24] * len(rows), title=title)
        for column, text in enumerate(["Day", "Batch", "Sub Batch", *slots]):
            sheet.add(0, column, text)
        sheet.add(1, 0, "Mon", rows=len(rows))
        for number, (batch, *classes) in enumerate(rows, 1):
            sheet.add(number, 1, batch)
            for column, text in enumerate(classes, 3):
                if text:
                    sheet.add(number, column, text)
        return sheet

    def test_days_off_come_along_with_a_sheet(self):
        dates = {"starts_on": "2026-11-02", "ends_on": "2026-11-29"}
        found = self.upload(self.publisher, **dates, days_off="2026-11-04,2026-11-09")
        self.assertEqual(found["context"]["days_off"], ["2026-11-04", "2026-11-09"])

    def test_a_batch_without_a_class_in_the_sheet_is_covered_and_named(self):
        term = self.ready(self.publisher, [self.noether], "Term")
        self.publish(self.publisher, term)
        sheet = self.small_sheet(("Gauss", "ALG Lec (601)"), ("Noether",), title="Plan 2-6 November 2026")
        found = self.upload(self.publisher, sheet)
        self.assertIn(f"no_classes_{self.noether.pk}", self.codes(found))
        self.settle(self.publisher, found)
        self.assertEqual((self.seen(self.student), self.seen(self.other)), (["ALG"], []))

        # The same when somebody leaves out every class it has.
        found = self.upload(self.publisher)
        rows = [r["key"] for r in found["rows"] if "Noether Batch" in {g["batch"] for g in r["groups"]}]
        for key in [*rows, next(r["key"] for r in found["rows"] if r["subject"] == "Contest")]:
            found = self.change(self.publisher, found, "exclude", key=key, reason="Not now")
        self.assertIn(f"no_classes_{self.noether.pk}", self.codes(found))
        self.assertEqual(found["batches"], ["Year 2 · Batch Gauss", "Year 2 · Batch Noether"])

    def test_a_batch_put_back_keeps_a_class_that_was_edited_meanwhile(self):
        found = self.upload(self.publisher)
        shared = next(r for r in found["rows"] if r["subject"] == "ALG" and len(r["groups"]) == 4)
        self.change(self.publisher, found, "details", left_out=["noether batch"])
        groups = [{"batch": "Gauss Batch", "group": g} for g in ("Prime", "Square")]
        values = {"rooms": ["700"], "groups": groups}
        self.change(self.publisher, found, "rows", key=shared["key"], values=values, reason="Moved")
        found = self.change(self.publisher, found, "details", left_out=[])
        row = next(r for r in found["rows"] if r["key"] == shared["key"])
        self.assertEqual((row["rooms"], len(row["groups"])), (["700"], 4))

    def test_clashes_are_found_by_batch_and_not_by_its_name_in_the_sheet(self):
        sheet = self.small_sheet(
            ("Gauss", "ALG Lec (601)"), ("G", "GEO Lec (602)"), ("Noether", "Sets (603)")
        )
        found = self.upload(self.publisher, sheet)
        found = self.change(self.publisher, found, "map", kind="batch", label="g", target=self.gauss.pk)
        self.assertEqual(self.codes(found).count("double_booked"), 1)
        sheet = self.small_sheet(("Gauss", "ALG Lec (601)"), ("All Batches", "Contest (Hall 100)"))
        self.assertEqual(self.codes(self.upload(self.publisher, sheet)).count("double_booked"), 1)

    def test_a_time_that_goes_back_must_be_answered(self):
        slots = ("10:00-11:00", "11:00-12:00", "1:30-2:30", "2:30-3:30")
        sheet = self.small_sheet(("Gauss", "", "", "ALG Lec (601)"), slots=slots)
        found = self.upload(self.publisher, sheet)
        wrong = [i for i in found["issues"] if i["code"] == "slot_order"]
        self.assertEqual([i["level"] for i in wrong], ["blocking"])
        self.assertIn("1:30-2:30", wrong[0]["message"])
        fine = ("10:00-11:00", "11:00-12:00", "13:30-14:30", "14:30-15:30")
        found = self.upload(self.publisher, self.small_sheet(("Gauss", "ALG Lec (601)"), slots=fine))
        self.assertEqual([c for c in self.codes(found) if c.startswith("slot_")], ["slot_gap"])

    def test_a_long_subject_can_be_linked_but_is_not_remembered(self):
        subject = Subject.objects.create(code="LONG", name="Long")
        academic.create_offering(
            self.owner, {"subject": subject, "period": self.gauss.period, "batches": [self.gauss]}
        )
        long = "Topics " + "in applied mathematics " * 12
        found = self.upload(self.publisher, self.small_sheet(("Gauss", f"{long}(601)")))
        (label,) = found["mapping"]["subject"]
        self.assertGreater(len(label), 240)
        found = self.change(self.publisher, found, "map", kind="subject", label=label, target=subject.pk)
        self.assertEqual(found["mapping"]["subject"][label]["id"], subject.pk)
        self.assertFalse(LabelAlias.objects.filter(kind="subject").exists())

    def test_a_subject_can_have_no_link_although_its_name_is_known(self):
        subject = Subject.objects.create(code="ALG", name="Algebra")
        academic.create_offering(
            self.owner, {"subject": subject, "period": self.gauss.period, "batches": [self.gauss]}
        )
        found = self.upload(self.publisher, self.small_sheet(("Gauss", "ALG Lec (601)")))
        self.assertEqual(found["mapping"]["subject"]["alg"]["id"], subject.pk)
        # Not even through a name that a colleague saved, which stays for other sheets.
        LabelAlias.objects.create(kind="subject", label="alg", subject=subject, updated_by=self.tutor)
        for target in (None, subject.pk):
            found = self.change(self.publisher, found, "map", kind="subject", label="alg", target=target)
            self.assertEqual(found["mapping"]["subject"]["alg"]["id"], target)

    def test_a_sheet_without_dates_is_for_this_year_or_else_the_next(self):
        past, coming = (
            AcademicPeriod.objects.create(name=name, starts=start, ends=start + datetime.timedelta(days=300))
            for name, start in (
                ("Synthetic last year", self.period.starts - datetime.timedelta(days=365)),
                ("Synthetic next year", self.period.ends + datetime.timedelta(days=1)),
            )
        )
        for period in (past, coming):
            Batch.objects.create(name="Gauss", year=self.gauss.year, period=period)
        found = self.upload(self.publisher, self.small_sheet(("Gauss", "ALG Lec (601)")))
        self.assertIsNone(found["starts_on"])
        self.assertEqual(found["period"]["name"], self.period.name)
        self.assertEqual(found["mapping"]["batch"]["gauss"]["id"], self.gauss.pk)
        document = DocumentImport.objects.get(pk=found["id"])
        with patch("portal.documents.today", return_value=past.starts):
            self.assertEqual({b.period for b in documents.candidate_batches(document)}, {past})
        Batch.objects.exclude(period=coming).update(archived_at=timezone.now())
        self.assertEqual({b.period for b in documents.candidate_batches(document)}, {coming})

    def test_the_list_reads_each_kind_of_record_once(self):
        def queries():
            client = Client()
            client.force_login(self.publisher)
            with CaptureQueriesContext(connection) as found:
                self.assertEqual(client.get("/api/documents?kind=timetable").status_code, 200)
            return len(found)

        self.upload(self.publisher)
        self.draft(self.publisher, [self.gauss])
        queries()
        before = queries()
        for _ in range(3):
            self.upload(self.publisher)
            self.draft(self.publisher, [self.gauss])
        self.assertEqual(queries(), before)

    # problems and drafts --------------------------------------------------------------------------

    def test_three_classes_at_once_are_each_accepted(self):
        found = self.draft(self.publisher, [self.gauss])
        for subject in ("Art", "Music", "Drama"):
            found = self.type(self.publisher, found, subject, rooms=["Hall"])
        for code in ("double_booked", "room_clash"):
            clashes = [i for i in found["issues"] if i["code"] == code]
            self.assertEqual((len(clashes), len({i["id"] for i in clashes})), (3, 3))
            self.assertLessEqual({i["row"] for i in clashes}, {r["key"] for r in found["rows"]})
        self.settle(self.publisher, found)
        self.assertEqual(self.seen(self.student), ["Art", "Music", "Drama"])

    def test_names_that_differ_only_in_signs_or_script_are_different(self):
        same = [("C++", " c++ "), ("Room 601", "room-601"), ("A+B", "a b"), ("Room #601", "Room 601")]
        other = [("C", "C++"), ("C", "C#"), ("कक्ष १", "कक्ष २"), ("कि", "की"), ("कक्ष", "")]
        self.assertTrue(all(documents.normal(a) == documents.normal(b) for a, b in same))
        self.assertTrue(all(documents.normal(a) != documents.normal(b) for a, b in other))
        term = self.ready(self.publisher, [self.gauss], "C")
        self.publish(self.publisher, term)
        copy = self.change(self.publisher, term, "copy")
        self.change(self.publisher, copy, "rows", key="m1", values={"subject": "C++"})
        plan = self.call(self.publisher, "get", f"documents/{copy['id']}/plan")["plan"]
        self.assertEqual(plan["notify"], 1)

    def test_a_removed_batch_does_not_lock_its_draft(self):
        found = self.ready(self.publisher, [self.gauss, self.noether], "Shared")
        only = [{"batch_id": self.noether.pk, "lab_id": None}]
        self.type(self.publisher, found, "Rings", day=1, groups=only)
        Batch.objects.filter(pk=self.noether.pk).update(archived_at=timezone.now())
        both = [self.gauss.pk, self.noether.pk]
        state = self.change(self.publisher, found, "details", batches=both, ends_on="2026-11-22")
        self.assertEqual((state["ends_on"], state["context"]["batches"]), ("2026-11-22", [self.gauss.pk]))
        self.assertEqual([r["subject"] for r in state["rows"]], ["Shared", "Rings"])
        self.assertIn("class_gone", self.codes(state))  # somebody says who has them now
        self.change(self.publisher, found, "details", 400, batches=[self.noether.pk])

    def test_dates_that_are_over_are_pointed_out(self):
        term = self.ready(self.publisher, [self.gauss], "Term", "2026-11-02", "2027-06-30")
        self.publish(self.publisher, term)
        copy = self.change(self.publisher, term, "copy")
        self.assertNotIn("past_start", self.codes(copy))
        with patch("portal.documents.today", return_value=datetime.date(2026, 12, 21)):
            again = self.change(self.publisher, term, "copy")
            self.assertEqual(again["id"], copy["id"])
            self.assertIn("past_start", self.codes(again))
            later = self.change(self.publisher, copy, "details", starts_on="2026-12-21")
            self.assertNotIn("past_start", self.codes(later))
            over = self.ready(self.publisher, [self.gauss], "Old", "2026-11-02", "2026-12-20")
            self.publish(self.publisher, over, 400)
            self.assertIn(
                "dates_over", self.codes(self.call(self.publisher, "get", f"documents/{over['id']}"))
            )
            self.settle(self.publisher, over)

    def test_a_timetable_published_meanwhile_needs_another_look(self):
        found = self.ready(self.publisher, [self.gauss], "Mine")
        seen = self.call(self.publisher, "get", f"documents/{found['id']}")
        colleague = self.ready(self.tutor, [self.gauss], "Colleague")
        self.publish(self.tutor, colleague)
        self.change(self.publisher, found, "publish", 400, fingerprint=seen["fingerprint"])
        # Saving the note reads the draft again, so the page has to see what it would replace now.
        self.assertEqual(seen["covers"], [])
        noted = self.change(self.publisher, found, "details", note="Bring a laptop")
        self.assertEqual(noted["covers"], [[self.gauss.pk, colleague["id"]]])
        self.assertEqual(self.seen(self.student), ["Colleague"])
        self.publish(self.publisher, found)

    # who sees and hears what ----------------------------------------------------------------------

    def test_a_class_for_every_lab_group_is_for_the_whole_batch(self):
        labs = [{"batch_id": self.gauss.pk, "lab_id": lab.pk} for lab in (self.prime, self.square)]
        found = self.draft(self.publisher, [self.gauss])
        self.type(self.publisher, found, "Lecture", groups=labs)
        self.type(self.publisher, found, "Practice", day=1, groups=labs[:1])
        self.publish(self.publisher, found)
        placed = Membership.objects.filter(student__user=self.student)
        placed.update(lab_group=None)
        self.assertEqual(self.seen(self.student), ["Lecture"])
        placed.update(lab_group=LabGroup.objects.create(batch=self.gauss, name="Cube"))
        self.assertEqual(self.seen(self.student), ["Lecture"])

    def changed(self, found, **values):
        """Publish a copy in which the first class is different."""
        copy = self.change(self.publisher, found, "copy")
        self.change(self.publisher, copy, "rows", key="m1", values=values)
        self.publish(self.publisher, copy)
        return copy

    def notices(self, user):
        return [(p["title"], p["body"]) for p in self.call(user, "get", "inbox") if p["kind"] == "timetable"]

    def test_taking_down_a_replaced_timetable_leaves_the_notice_that_still_counts(self):
        term = self.draft(self.publisher, [self.gauss, self.noether])
        for batch, subject, room in ((self.gauss, "Algebra", "601"), (self.noether, "Rings", "602")):
            groups = [{"batch_id": batch.pk, "lab_id": None}]
            self.type(self.publisher, term, subject, groups=groups, rooms=[room])
        self.publish(self.publisher, term)
        newer = self.changed(term, start="11:00", end="12:00")
        self.change(self.publisher, term, "withdraw", reason="Tidy up")
        self.assertIn("Rings", self.notices(self.other)[0][1])
        self.assertIn("11:00", self.notices(self.student)[0][1])
        self.call(self.other, "post", "my-schedule/open", {"week": "2026-11-02"})
        self.assertFalse(
            Recipient.objects.filter(user=self.other, read_at=None, revision__documents=term["id"])
        )
        self.change(self.publisher, newer, "withdraw", reason="Wrong")
        self.assertEqual((self.notices(self.other), self.notices(self.student)), ([], []))

    def test_taking_down_the_newest_version_shows_the_notice_of_the_one_before(self):
        term = self.ready(self.publisher, [self.gauss], "Algebra")
        self.publish(self.publisher, term)
        call_command("deliver_notifications", verbosity=0)
        newer = self.changed(term, start="11:00", end="12:00")
        self.call(self.student, "post", "my-schedule/open", {"week": "2026-11-02"})
        sent = Recipient.objects.count()
        publish_only = self.staff("closer", self.gauss, "publish")
        self.change(publish_only, newer, "withdraw", reason="Wrong")
        self.assertEqual(self.seen(self.student), ["Algebra"])
        ((_, body),) = self.notices(self.student)
        self.assertIn("09:00–10:00", body)
        notice = ContentItem.objects.get(kind="timetable", area__scope__batch=self.gauss)
        now = publishing.operative(notice)
        self.assertEqual((now.number, now.fingerprint), (3, publishing.fingerprint(now)))
        self.assertIsNotNone(now.recipients.get(user=self.student).read_at)
        self.assertEqual(Recipient.objects.count(), sent)
        waiting = Outbox.objects.filter(recipient__revision=now)
        self.assertEqual(set(waiting.values_list("status", flat=True)), {"skipped"})
        self.change(self.publisher, term, "withdraw", reason="Wrong too")
        self.assertEqual(self.notices(self.student), [])

    def test_seeing_an_unchanged_version_opens_the_notice_it_goes_back_to(self):
        term = self.ready(self.publisher, [self.gauss], "Algebra")
        self.publish(self.publisher, term)
        self.publish(self.publisher, self.change(self.publisher, term, "copy"))
        mine = Recipient.objects.filter(user=self.student, revision__documents=term["id"])
        self.assertIsNone(mine.get().read_at)
        self.call(self.student, "post", "my-schedule/open", {"week": "2026-11-02"})
        self.assertIsNotNone(mine.get().read_at)

    def test_students_planned_into_next_years_batch_are_told(self):
        starts = self.period.ends + datetime.timedelta(days=1)
        coming = AcademicPeriod.objects.create(
            name="Synthetic next year", starts=starts, ends=starts + datetime.timedelta(days=300)
        )
        batch = Batch.objects.create(name="Euler", year=self.gauss.year, period=coming)
        academic.batch_areas(batch)
        begins = documents.at(starts, "00:00")
        placed = Membership.objects.filter(student__user=self.student)
        placed.update(ends=begins)
        plan = Membership.objects.create(student=placed.get().student, batch=batch, starts=begins)
        early = self.draft(self.publisher, [batch], str(starts), str(coming.ends))
        self.type(self.publisher, early, "Early", groups=[{"batch_id": batch.pk, "lab_id": None}])
        found = self.call(self.publisher, "get", f"documents/{early['id']}/plan")["plan"]
        self.assertEqual((found["notify"], found["batches"][0]["students"]), (1, 1))
        self.publish(self.publisher, early)
        counts = f"It counts from {documents.spoken(starts, True)}."
        ((_, body),) = self.notices(self.student)
        self.assertIn(counts, body)
        letter = Recipient.objects.get(user=self.student, revision__documents=early["id"])
        self.assertIn(counts, emails.post(letter)[1])
        self.assertTrue(
            any("Early" in line for line in documents.personal_lines(letter.revision, self.student))
        )
        self.call(self.student, "get", f"public/posts/{letter.revision.item_id}")
        self.call(self.other, "get", f"public/posts/{letter.revision.item_id}", status=404)
        call_command("deliver_notifications", verbosity=0)
        self.assertEqual(
            {o.status for o in Outbox.objects.filter(recipient=letter, channel="email")}, {"sent"}
        )
        # Next year's batch is not theirs yet, so the start page says that they are in none.
        placed.filter(ends=begins).update(ends=timezone.now())
        self.assertFalse(overview.next_classes(self.student, timezone.now())["placed"])
        plan.cancelled_at = timezone.now()
        plan.save()
        self.assertEqual(self.notices(self.student), [])

    def test_the_list_keeps_every_timetable_that_still_shows(self):
        mine = self.ready(self.publisher, [self.gauss], "Mine")
        self.publish(self.publisher, mine)
        DocumentImport.objects.filter(pk=mine["id"]).update(
            published_at=timezone.now() - datetime.timedelta(days=1)
        )
        first, last = datetime.date(2026, 11, 2), datetime.date(2026, 11, 8)
        for batch, count in ((self.noether, 201), (self.gauss, 0)):
            made = DocumentImport.objects.bulk_create(
                DocumentImport(
                    kind="timetable",
                    title=f"Other {n}",
                    author=self.owner,
                    status="published",
                    published_at=timezone.now(),
                    context={"starts_on": str(first), "ends_on": str(last)},
                )
                for n in range(count)
            )
            for document in made:
                document.coverages.create(batch=batch, starts=first, ends=last)
        for user in (self.tutor, self.publisher):
            listed = [d["id"] for d in self.call(user, "get", "documents?kind=timetable")]
            self.assertIn(mine["id"], listed)

    def test_a_timetable_named_after_its_batches_follows_a_new_name(self):
        whole = self.ready(self.publisher, [self.gauss, self.noether], "Algebra")
        self.publish(self.publisher, whole)
        drafted = self.draft(self.publisher, [self.gauss])
        own = self.draft(self.publisher, [self.gauss], title="Year 2 · Batch Gauss, spring")
        batches.update(self.owner, {"batch": self.gauss, "name": "Hilbert", "capacity": 60})
        self.assertEqual(
            [self.call(self.publisher, "get", f"documents/{d['id']}")["title"] for d in (whole, drafted)],
            ["Year 2 · Batch Hilbert, Year 2 · Batch Noether", "Year 2 · Batch Hilbert"],
        )
        self.assertEqual(DocumentImport.objects.get(pk=own["id"]).title, "Year 2 · Batch Gauss, spring")
        Batch.objects.filter(pk=self.noether.pk).update(archived_at=timezone.now())
        self.assertEqual(self.change(self.publisher, whole, "copy")["title"], "Year 2 · Batch Hilbert")

    def test_a_copy_says_whether_students_still_see_the_old_one(self):
        term = self.ready(self.publisher, [self.gauss], "Algebra")
        self.publish(self.publisher, term)
        copy = self.change(self.publisher, term, "copy")
        self.assertTrue(copy["replaces_shown"])
        self.change(self.publisher, term, "withdraw", reason="Wrong")
        self.assertFalse(self.call(self.publisher, "get", f"documents/{copy['id']}")["replaces_shown"])

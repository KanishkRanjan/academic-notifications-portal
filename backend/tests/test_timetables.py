"""Class timetables for staff: who may see them, one batch's week, and one day across the college."""

import datetime

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import academic, documents, files, publishing
from portal.models import (
    AccountSecurity,
    Batch,
    ClassSession,
    ContentItem,
    DocumentImport,
    LabGroup,
    Membership,
    StudyYear,
    Upload,
)
from s3_test_support import mock_upload_bucket

MONDAY = datetime.date(2026, 11, 2)
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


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
    def timetable(cls, **extra):
        return DocumentImport.objects.create(
            kind="timetable", title="Synthetic week", author=cls.owner, status="published", **extra
        )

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
        self.assertEqual(self.read("class-cards"), [])  # this list is a student's own batch

    def test_staff_without_a_role_read_published_cards_versions_and_files_but_not_drafts(self):
        item = ContentItem.objects.get(kind="timetable")
        old = publishing.operative(item)
        values = {
            "area": item.area,
            "kind": "timetable",
            "title": "Updated class card",
            "body": "Classes at 10 AM.",
            "summary": "Schedule change",
        }
        with mock_upload_bucket():
            new = publishing.write_revision(self.publisher, values, item)
            sent = SimpleUploadedFile("card.pdf", ContentFile(PDF).read(), content_type="application/pdf")
            upload = files.store(self.publisher, sent, revision=new)
            Upload.objects.filter(pk=upload.pk).update(scan="clean")
            teacher = self.client_for(self.teacher)
            self.assertEqual(teacher.get(f"/api/files/{upload.pk}").status_code, 403)
            publishing.transition(self.publisher, new, "publish")
            self.assertEqual(teacher.get(f"/api/files/{upload.pk}").status_code, 200)
            outsider = User.objects.get(username="student2")
            self.assertEqual(self.client_for(outsider).get(f"/api/files/{upload.pk}").status_code, 403)
        self.assertEqual(self.read(f"public/posts/{item.pk}")["revision_id"], new.pk)
        self.assertTrue(self.read(f"public/posts/{item.pk}?revision={old.pk}")["historical"])
        cards = self.read(f"timetables/batch/{item.area.scope.batch_id}")["cards"]
        self.assertEqual([card["revision_id"] for card in cards], [new.pk])
        draft = publishing.write_revision(self.publisher, {**values, "title": "Not yet"}, item)
        self.read(f"public/posts/{item.pk}?revision={draft.pk}", status=404)
        self.assertEqual(self.read(f"timetables/batch/{item.area.scope.batch_id}")["cards"], cards)
        self.read(f"public/posts/{item.pk}", outsider, 404)
        self.assertEqual(self.client_for().get(f"/api/public/posts/{item.pk}").status_code, 404)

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
        newer = self.timetable(replaces=self.document)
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
        self.assertEqual(rows["GEO"]["rooms"], ["9", "Lab 10"])
        self.assertEqual(found["rooms"], ["9", "101", "Lab 10"])

    def test_a_day_names_batches_without_a_timetable_for_that_week(self):
        self.add("Stats", "09:00", "10:00", labs=[self.prime], day=MONDAY + datetime.timedelta(days=3))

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

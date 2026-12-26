"""Large meetings: one call for as many students as Google takes, and each student in exactly one."""

import json
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from portal import audiences, google_meet as google, meetings, reports
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Assignment,
    Batch,
    Category,
    Enrolment,
    LabGroup,
    MeetAccount,
    MeetJob,
    Meeting,
    Membership,
    Offering,
    Outbox,
    Overwrite,
    Recipient,
    Role,
    Scope,
    Student,
    StudyYear,
    Subject,
)

INDIA = ZoneInfo("Asia/Kolkata")


@override_settings(DEBUG=True)
class DividedMeetingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        today = audiences.today()
        cls.period = AcademicPeriod.objects.filter(starts__lte=today, ends__gte=today).first()
        cls.year = StudyYear.objects.create(number=9)
        Scope.objects.create(name="Year 9", year=cls.year)
        cls.cohort = AdmissionCohort.objects.first()
        cls.count = 0
        # 24 students. With a limit of 10 they do not fit in one call, but two batches do.
        cls.ada = cls.batch("Ada", 5)
        cls.bell = cls.batch("Bell", 5)
        cls.curie = cls.batch("Curie", 6)
        cls.darwin = cls.batch("Darwin", 8, labs=("D1", "D2"), without=2)

    @classmethod
    def batch(cls, name, size, labs=(), without=0):
        batch = Batch.objects.create(name=name, year=cls.year, period=cls.period)
        Scope.objects.create(name=name, batch=batch)
        groups = [LabGroup.objects.create(batch=batch, name=lab) for lab in labs]
        for number in range(size):
            cls.count += 1
            user = User.objects.create_user(username=f"n{cls.count}", email=f"n{cls.count}@example.invalid")
            student = Student.objects.create(
                user=user, registration=f"N{cls.count}", admission_cohort=cls.cohort
            )
            lab = groups[number % len(groups)] if groups and number >= without else None
            Membership.objects.create(
                student=student, batch=batch, lab_group=lab, starts=timezone.now() - timedelta(days=1)
            )
        return batch

    def setUp(self):
        Outbox.objects.all().delete()
        self.account = MeetAccount.objects.create(
            subject="1", email="host@example.net", capacity=10, current=True, connected_by=self.owner
        )
        for name, value in (("current", self.account),):
            patcher = patch.object(google, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.made = 0
        patcher = patch.object(google, "api", side_effect=self.google)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.starts = datetime.combine(audiences.today() + timedelta(days=3), datetime.min.time(), INDIA)
        self.starts += timedelta(hours=10)

    def google(self, account, method, resource, **kwargs):
        if resource != "spaces":
            return {}
        self.made += 1
        code = "".join("abcdefghij"[int(d)] for d in f"{self.made:03}")
        return {
            "name": f"spaces/s{self.made}",
            "meetingUri": f"https://meet.google.com/abc-defg-{code}",
            "config": kwargs["json"]["config"],
        }

    def client_for(self, user):
        client = Client()
        client.force_login(user)
        return client

    def send(self, route, data, user=None, status=200):
        response = self.client_for(user or self.owner).post(
            "/api/" + route, json.dumps(data), content_type="application/json"
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def values(self, **extra):
        return {"audience": [f"year:{self.year.pk}"], "starts": self.starts.isoformat(), **extra}

    def plan(self, user=None, status=200, **extra):
        return self.send("meetings/plan", self.values(**extra), user, status)

    def create(self, user=None, status=200, **extra):
        body = {"operation": str(uuid.uuid4()), "title": "Mentor meeting", "mode": "create"}
        return self.send("meetings", {**body, **self.values(**extra)}, user, status)

    def calls(self):
        return list(Meeting.objects.exclude(group=None).order_by("starts", "pk"))

    def sizes(self, **extra):
        return [
            (c["audience"].replace("Year 9 · Batch ", ""), c["students"]) for c in self.plan(**extra)["calls"]
        ]

    def test_every_way_to_divide(self):
        self.assertEqual(self.plan()["divide"], "fit")
        self.assertEqual(self.sizes(), [("Ada, Bell", 10), ("Curie", 6), ("Darwin", 8)])
        each = [("Ada", 5), ("Bell", 5), ("Curie", 6), ("Darwin", 8)]
        self.assertEqual(self.sizes(divide="batch"), each)
        # The two without a lab group are in the smaller one, and both are the same size here.
        labs = [("Darwin · D1", 5), ("Darwin · D2", 3)]
        self.assertEqual(self.sizes(divide="lab"), each[:3] + labs)
        self.assertEqual(self.sizes(divide="all"), [("Year 9 · All batches", 24)])
        MeetAccount.objects.update(capacity=24)
        self.assertEqual((self.plan()["divide"], len(self.plan()["calls"])), ("all", 1))
        MeetAccount.objects.update(capacity=23)
        self.assertEqual((self.plan()["divide"], len(self.plan()["calls"])), ("fit", 2))

    def test_a_batch_above_the_limit_is_divided_into_its_lab_groups(self):
        MeetAccount.objects.update(capacity=5)
        expected = [("Ada", 5), ("Bell", 5), ("Curie", 6), ("Darwin · D1", 5), ("Darwin · D2", 3)]
        self.assertEqual(self.sizes(), expected)  # Curie has no lab groups, so it stays too large
        self.assertEqual(self.sizes(divide="batch"), expected)

    def test_no_student_is_lost_or_invited_twice(self):
        subject = Subject.objects.create(name="Synthetic", code="SYN900")
        offering = Offering.objects.create(subject=subject, period=self.period)
        Scope.objects.create(name="SYN900", offering=offering)
        offering.years.add(self.year)
        for student in Student.objects.filter(membership__batch__in=[self.ada, self.darwin]):
            Enrolment.objects.create(
                student=student, offering=offering, starts=timezone.now() - timedelta(days=1)
            )
        lab = LabGroup.objects.get(name="D1", batch=self.darwin)
        for keys in (
            ["college"],
            [f"year:{self.year.pk}"],
            [f"offering:{offering.pk}"],
            [f"offering:{offering.pk}", f"batch:{self.bell.pk}", f"batch:{self.ada.pk}"],
            [f"lab:{lab.pk}", f"batch:{self.ada.pk}"],
        ):
            everyone = audiences.recipients(keys)
            for by in audiences.PART_SIZES:
                for limit in (3, 7, 10, 1000):
                    parts = audiences.split(keys, by, limit)
                    people = [user for part in parts for user in part.users]
                    self.assertCountEqual(people, everyone, (keys, by, limit))
                    if by in {"fit", "batch"} and limit == 10:
                        for batch in set(everyone.values()):
                            self.assertEqual(len([p for p in parts if batch in p.users.values()]), 1)

    def test_calls_follow_each_other_or_run_together(self):
        def times(**extra):
            rows = self.plan(**extra)["calls"]
            return [datetime.fromisoformat(r["starts"]).astimezone(INDIA).strftime("%H:%M") for r in rows]

        self.assertEqual(times(), ["10:00"] * 3)
        self.assertEqual(times(minutes=15, gap=5), ["10:00", "10:20", "10:40"])
        late = (self.starts + timedelta(hours=13)).isoformat()
        self.assertIn("one day", json.dumps(self.plan(starts=late, minutes=30, gap=5, status=400)))
        self.assertIn("one day", json.dumps(self.create(starts=late, minutes=30, gap=5, status=400)))
        self.assertFalse(Meeting.objects.filter(title="Mentor meeting").exists())

    def test_each_student_gets_one_message_and_sees_only_their_own_call(self):
        self.create(minutes=15, gap=5)
        calls = self.calls()
        self.assertEqual([(c.audience.count(), c.minutes, c.status) for c in calls], [
            (10, 15, "ready"), (6, 15, "ready"), (8, 15, "ready"),
        ])  # fmt: skip
        self.assertEqual(len({c.join_uri for c in calls}), 3)
        self.assertEqual(len({c.group for c in calls}), 1)
        for call in calls:
            student = call.audience.first()
            self.assertEqual(
                Recipient.objects.filter(user=student, revision__item__kind="meeting").count(), 1
            )
            rows = self.client_for(student).get("/api/meetings").json()
            self.assertEqual([(r["id"], r["group"], r["invited"]) for r in rows], [(call.pk, None, None)])
            for other in calls:
                expected = 200 if other == call else 403
                self.send(f"meetings/{other.pk}/join", {}, student, expected)
        rows = self.client_for(self.owner).get("/api/meetings").json()
        self.assertEqual([r["invited"] for r in rows if r["group"]], [10, 6, 8])

    def test_staff_see_and_join_every_call_of_their_area_only(self):
        self.create(minutes=15)

        def staff(name, scope):
            user = User.objects.create_user(username=name, email=f"{name}@example.org")
            role, _ = Role.objects.get_or_create(name="Joins", capabilities=["meeting.join"])
            Assignment.objects.create(user=user, role=role, scope=scope, assigned_by=self.owner, reason="T")
            return user

        year = staff("year.nine", Scope.objects.get(year=self.year))
        self.assertEqual(len(self.client_for(year).get("/api/meetings").json()), 3)
        for call in self.calls():
            self.send(f"meetings/{call.pk}/join", {}, year)
        curie = staff("curie.only", Scope.objects.get(batch=self.curie))
        [row] = self.client_for(curie).get("/api/meetings").json()
        self.assertEqual(row["audience"], "Year 9 · Batch Curie")

    def test_staff_can_move_single_calls_before_creating(self):
        rows = self.plan(minutes=15, gap=5)["calls"]
        times = [r["starts"] for r in rows]
        times[2] = (self.starts + timedelta(hours=3)).isoformat()
        self.assertEqual(self.plan(minutes=15, gap=5, times=times)["calls"][2]["starts"][11:16], "07:30")
        self.assertIn("changed", json.dumps(self.create(minutes=15, times=times[:2], status=400)))
        self.create(minutes=15, gap=5, times=times)
        self.assertEqual(self.calls()[-1].starts, self.starts + timedelta(hours=3))

    def test_calls_that_overlap_are_marked_and_none_starts_in_the_past(self):
        rows = self.plan(minutes=30, gap=0)["calls"]
        self.assertEqual([r["overlaps"] for r in rows], [False, False, False])
        times = [(self.starts + timedelta(minutes=m)).isoformat() for m in (30, 0, 45)]
        rows = self.plan(minutes=30, times=times)["calls"]
        self.assertEqual([r["overlaps"] for r in rows], [False, False, True])
        # At the same time is a choice of its own.
        self.assertEqual([r["overlaps"] for r in self.plan()["calls"]], [False, False, False])
        old = [(self.starts - timedelta(days=30)).isoformat(), *times[1:]]
        self.assertIn("future", json.dumps(self.create(minutes=None, times=[old[0]] * 3, status=400)))
        self.assertFalse(self.calls())

    def test_a_second_try_makes_nothing_twice_and_a_failure_leaves_nothing(self):
        body = {"operation": str(uuid.uuid4()), "minutes": 15}
        first = self.create(**body)
        self.assertEqual(self.create(**body), first)
        self.assertEqual(len(self.calls()), 3)
        self.assertIn("already used", json.dumps(self.create(**{**body, "minutes": 20}, status=400)))
        before = Meeting.objects.count()
        tell, seen = meetings._tell, []

        def breaks(*args):
            seen.append(args)
            if len(seen) == 3:
                raise RuntimeError
            return tell(*args)

        with patch("portal.meetings._tell", side_effect=breaks), self.assertRaises(RuntimeError):
            meetings.create(self.owner, {
                "operation": uuid.uuid4(), "title": "Broken", "mode": "create", "starts": self.starts,
                "audience": [f"year:{self.year.pk}"],
            })  # fmt: skip
        self.assertEqual(Meeting.objects.count(), before)

    def test_changing_and_cancelling_one_call_or_all(self):
        self.create(minutes=15, gap=5)
        first, second, third = self.calls()

        def change(call, **extra):
            call.refresh_from_db()
            body = {"title": call.title, "starts": call.starts.isoformat(), **extra}
            return self.send(f"meetings/{call.pk}/change", body)

        change(second, starts=(second.starts + timedelta(minutes=30)).isoformat())
        self.assertEqual([c.pk for c in self.calls()], [first.pk, third.pk, second.pk])
        self.assertEqual(first.notice.revisions.count(), 1)
        change(first, title="Talk", starts=(first.starts + timedelta(days=1)).isoformat(), all_calls=True)
        self.assertEqual({c.title for c in self.calls()}, {"Talk"})
        moved = [(c.starts - self.starts) for c in self.calls()]
        day = timedelta(days=1)
        self.assertEqual(moved, [day, day + timedelta(minutes=40), day + timedelta(minutes=50)])
        self.send(f"meetings/{second.pk}/cancel", {"reason": "Exam that day"})
        self.assertEqual(len([c for c in self.calls() if c.cancelled_at]), 1)
        self.send(f"meetings/{first.pk}/cancel", {"reason": "The guest is ill", "all_calls": True})
        self.assertEqual(
            {c.pk: c.cancel_reason for c in self.calls()},
            {first.pk: "The guest is ill", third.pk: "The guest is ill", second.pk: "Exam that day"},
        )

    def at(self, **later):
        """Go to a time after the start of the first call."""
        return patch("django.utils.timezone.now", return_value=self.starts + timedelta(**later))

    def test_all_calls_leaves_out_the_ones_that_took_place(self):
        self.create(minutes=15, gap=5)
        first, second, third = self.calls()
        by = timedelta(minutes=30)
        with self.at(minutes=17):
            body = {"starts": (first.starts + by).isoformat(), "all_calls": True}
            self.send(f"meetings/{first.pk}/change", body)
        now = {call.pk: call for call in self.calls()}
        self.assertEqual([now[c.pk].starts - c.starts for c in (first, second, third)], [timedelta(), by, by])
        self.assertEqual(first.notice.revisions.count(), 1)
        with self.at(minutes=66):  # the second goes on until 11:05
            self.send(f"meetings/{third.pk}/cancel", {"reason": "Fire drill", "all_calls": True})
            self.assertEqual([c.pk for c in self.calls() if c.cancelled_at], [third.pk])
            # The one that took place can still be corrected alone, but not as all of them.
            self.send(f"meetings/{first.pk}/change", {"title": "Talk"})
            error = self.send(f"meetings/{first.pk}/cancel", {"reason": "x", "all_calls": True}, status=400)
            self.assertIn("over", json.dumps(error))

    def test_only_what_somebody_changed_is_changed(self):
        self.create(minutes=15, gap=5)
        first, second, third = self.calls()
        moved = first.starts + timedelta(hours=2)
        self.send(f"meetings/{first.pk}/change", {"starts": moved.isoformat()})
        self.send(f"meetings/{first.pk}/change", {"title": "Talk"})
        self.send(f"meetings/{first.pk}/change", {"entry": "invited", "all_calls": True})
        for call, title, starts in ((first, "Talk", moved), (second, "Mentor meeting", second.starts)):
            call.refresh_from_db()
            self.assertEqual((call.title, call.starts, call.entry), (title, starts, "invited"))
        self.assertEqual(first.notice.revisions.count(), 2)

    def test_all_calls_means_the_ones_that_somebody_may_change(self):
        self.create(minutes=15, gap=5)
        user = User.objects.create_user(username="part", email="part@example.org")
        role = Role.objects.create(name="Part", capabilities=["meeting.manage"])
        for batch in (self.curie, self.darwin):
            scope = Scope.objects.get(batch=batch)
            Assignment.objects.create(user=user, role=role, scope=scope, assigned_by=self.owner, reason="T")
        first, second, third = self.calls()
        self.send(f"meetings/{second.pk}/change", {"title": "Talk", "all_calls": True}, user)
        self.assertEqual([c.title for c in self.calls()], ["Mentor meeting", "Talk", "Talk"])
        self.send(f"meetings/{first.pk}/change", {"title": "Talk", "all_calls": True}, user, 403)
        self.send(f"meetings/{third.pk}/cancel", {"reason": "Ill", "all_calls": True}, user)
        self.assertEqual([bool(c.cancelled_at) for c in self.calls()], [False, True, True])

    def test_calls_move_together_but_not_past_midnight(self):
        self.create(minutes=60)
        first, second, third = self.calls()

        def move(status=200, **by):
            first.refresh_from_db()
            body = {"starts": (first.starts + timedelta(**by)).isoformat(), "all_calls": True}
            return self.send(f"meetings/{first.pk}/change", body, status=status)

        self.assertIn("midnight", json.dumps(move(400, hours=11, minutes=1)))
        move(hours=11)  # the last one ends at midnight
        move(hours=-1)
        # Once a call was moved to another day, the others can still move with it.
        tomorrow = (third.starts + timedelta(days=1)).isoformat()
        self.send(f"meetings/{third.pk}/change", {"starts": tomorrow})
        move(hours=-1)
        self.assertEqual([reports.local_day(c.starts).day for c in self.calls()].count(self.starts.day), 2)
        self.assertIn("midnight", json.dumps(move(400, hours=4)))

    def test_the_window_shows_only_calls_that_can_be_created(self):
        user = User.objects.create_user(username="yr", email="yr@example.org")
        role = Role.objects.create(name="Yr", capabilities=["meeting.create"])
        year = Scope.objects.get(year=self.year)
        Assignment.objects.create(user=user, role=role, scope=year, assigned_by=self.owner, reason="T")
        self.assertEqual(len(self.plan(user)["calls"]), 3)
        Overwrite.objects.create(
            category=Category.objects.get(name="General"),
            member=user,
            scope=Scope.objects.get(batch=self.curie),
            denies=["meeting.create"],
        )
        for refused in (self.plan(user, 403), self.create(user, 403)):
            self.assertIn("Batch Curie", json.dumps(refused))
        # Times that belong to other calls are dropped, so that the window can go on.
        times = [(self.starts + timedelta(hours=h)).isoformat() for h in (3, 5)]
        rows = self.plan(times=times, minutes=15, gap=5)["calls"]
        self.assertEqual(
            [r["starts"] for r in rows], [r["starts"] for r in self.plan(minutes=15, gap=5)["calls"]]
        )
        # The last call may end at midnight, and not later.
        late = self.starts + timedelta(hours=11)
        self.assertEqual(len(self.plan(starts=late.isoformat(), minutes=60)["calls"]), 3)
        self.plan(starts=(late + timedelta(minutes=1)).isoformat(), minutes=60, status=400)
        # A time has the same limits as the start.
        for route in (self.plan, self.create):
            self.assertIn("2099", json.dumps(route(times=["9999-12-31T23:59:59Z"], status=400)))

    def test_many_links_are_made_a_few_each_minute(self):
        MeetAccount.objects.update(capacity=2)
        for number in range(10):
            self.batch(f"X{number}", 2)
        self.create()
        self.assertEqual(len(self.calls()), 15)
        self.assertEqual(self.made, meetings.LINKS_A_MINUTE)
        self.assertFalse(meetings.process_one())
        MeetJob.objects.exclude(started=None).update(started=timezone.now() - timedelta(seconds=61))
        while meetings.process_one():
            pass
        self.assertEqual({c.status for c in self.calls()}, {"ready"})

    def test_who_may_divide_and_what_is_refused(self):
        student = User.objects.get(username="student")
        self.plan(student, 403)
        self.create(student, 403)
        for wrong in ({"divide": "half"}, {"minutes": 0}, {"minutes": 9999}, {"gap": -1}, {"audience": []}):
            self.plan(status=400, **wrong)
        with patch.object(google, "current", return_value=None):
            self.assertIn("not connected", json.dumps(self.create(status=400)))
            # One typed link is one call for everyone.
            link = "https://meet.google.com/abc-defg-hij"
            made = self.create(mode="link", join_uri=link, entry="invited")
        meeting = Meeting.objects.get(pk=made["id"])
        self.assertEqual((meeting.audience.count(), meeting.group, meeting.entry), (24, None, "open"))

    def test_somebody_whose_account_was_off_hears_what_happened_meanwhile(self):
        self.batch("Alpha", 2)
        self.create()
        meeting = Meeting.objects.latest("pk")
        user = meeting.audience.first()
        student = user.student.pk

        def active(value):
            self.send("academic/student-status", {"student": student, "active": value, "reason": "Synthetic"})

        def news():
            return list(
                Recipient.objects.filter(revision__item=meeting.notice, user=user)
                .order_by("pk")
                .values_list("revision__number", flat=True)
            )

        self.assertEqual(news(), [1])
        active(False)
        self.send(f"meetings/{meeting.pk}/cancel", {"reason": "Synthetic"})
        self.assertEqual(news(), [1])
        active(True)
        self.assertEqual(news(), [1, 2])
        active(False)
        active(True)
        self.assertEqual(news(), [1, 2])

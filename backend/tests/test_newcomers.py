"""Students who join after a policy was published are asked for it too, and never start out late."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from portal import academic, newcomers, post_requests, publishing, reminders
from portal.models import Audit, Membership, Outbox, Preference, Recipient, Reminder, Revision, Student

from test_post_requests import RequestData


@override_settings(DEBUG=True)
class NewcomerTests(RequestData, TestCase):
    def setUp(self):
        # Only the policies written here count.
        Revision.objects.filter(acknowledgement=True).update(acknowledgement=False)

    def policy(self, title="Hostel rules", days=5, deadline=None, item=None, **extra):
        due = self.now + timedelta(days=deadline) if deadline is not None else None
        revision = publishing.write_revision(
            self.publisher,
            {
                "audience": extra.pop("audience", ["college"]),
                "kind": "policy",
                "title": title,
                "body": "Synthetic body.",
                "summary": "Synthetic",
                "acknowledgement": extra.pop("ack", True),
                "effective_at": self.now - timedelta(days=days),
                "deadline": due if due and due > self.now else None,
                **extra,
            },
            item,
        )
        publishing.transition(self.publisher, revision, "review")
        publishing.transition(self.owner, revision, "approve")
        publishing.transition(self.publisher, revision, "publish")
        # A deadline that is over was still to come when the policy went out.
        Revision.objects.filter(pk=revision.pk).update(published_at=revision.effective_at, deadline=due)
        revision.refresh_from_db()
        return revision

    def join(self, name="new", batch=None):
        self.people = {**self.people, name: self.add_student(name, batch or self.a)}
        return self.people[name]

    def todo(self, name):
        return {p["title"]: p for p in self.read(self.people[name], "inbox") if p["todo"]}

    def test_a_late_joiner_is_asked_for_the_current_policies_meant_for_them(self):
        old = self.policy("Library", days=9)
        self.policy("Library", days=6, item=old.item)
        self.policy("Batch A", audience=[f"batch:{self.a.pk}"])
        self.policy("Batch B", audience=[f"batch:{self.b.pk}"])
        self.policy("Just to read", ack=False)
        self.publish("Announcement")
        withdrawn = self.policy("Withdrawn")
        withdrawn.item.withdrawn = True
        withdrawn.item.save()
        user, sent = self.join(), Outbox.objects.count()
        self.assertEqual(self.todo("new"), {})

        self.assertEqual(newcomers.ask(user), 2)
        self.assertEqual(set(self.todo("new")), {"Library", "Batch A"})
        self.assertFalse(Recipient.objects.filter(user=user, revision=old).exists())
        self.assertEqual(Outbox.objects.count(), sent)
        self.assertEqual(newcomers.ask(user), 0)
        # Everyone else already has them, or was never meant to.
        self.assertEqual(newcomers.ask(), 0)

    def test_moving_batch_is_not_joining(self):
        self.policy("Batch B", audience=[f"batch:{self.b.pk}"])
        user = self.people["a1"]
        User.objects.filter(pk=user.pk).update(date_joined=self.now - timedelta(days=90))
        moved = timezone.now()
        Membership.objects.filter(student__user=user).update(ends=moved)
        Membership.objects.create(student=user.student, batch=self.b, starts=moved)
        self.assertEqual(newcomers.ask(user), 0)

    def test_a_student_who_comes_back_is_asked_for_what_was_published_meanwhile(self):
        before = self.policy("Before", days=20)
        off, leave = self.people["a1"], self.people["a2"]
        User.objects.filter(pk__in=[off.pk, leave.pk]).update(date_joined=self.now - timedelta(days=90))
        for active, days in ((False, 10), (True, 1)):
            academic.set_student_active(
                self.owner, {"student": off.student, "active": active, "reason": "Synthetic"}
            )
            Audit.objects.filter(pk=Audit.objects.latest("pk").pk).update(at=self.now - timedelta(days=days))
        placed = Membership.objects.get(student__user=leave)
        for status, starts, ends in (("leave", 10, 1), ("active", 1, None)):
            Membership.objects.create(
                student=leave.student,
                batch=placed.batch,
                status=status,
                starts=self.now - timedelta(days=starts),
                ends=ends and self.now - timedelta(days=ends),
            )
        Membership.objects.filter(pk=placed.pk).update(ends=self.now - timedelta(days=10))
        meanwhile = self.policy("Meanwhile", days=5)
        # Publication sent it to the students of that moment.
        Outbox.objects.filter(recipient__revision=meanwhile, recipient__user__in=[off, leave]).delete()
        Recipient.objects.filter(revision=meanwhile, user__in=[off, leave]).delete()
        # Whoever was here and still did not get a policy was not meant to.
        Outbox.objects.filter(recipient__revision=before, recipient__user__in=[off, leave]).delete()
        Recipient.objects.filter(revision=before, user__in=[off, leave]).delete()

        for user, name in ((off, "a1"), (leave, "a2")):
            self.assertEqual(newcomers.ask(user), 1)
            self.assertEqual(set(self.todo(name)), {"Meanwhile"})
        self.assertFalse(Recipient.objects.filter(revision=before, user__in=[off, leave]).exists())

    def test_two_people_deactivating_the_same_student_count_once(self):
        user = self.people["a1"]
        User.objects.filter(pk=user.pk).update(date_joined=self.now - timedelta(days=90))

        def switch(active):
            # Everyone has the page open from before, so each has the student as they were then.
            student = Student.objects.select_related("user").get(pk=user.student.pk)
            student.user.is_active = not active
            academic.set_student_active(self.owner, {"student": student, "active": active, "reason": "Test"})

        switch(False)
        policy = self.policy("Published in between", days=0)
        Revision.objects.filter(pk=policy.pk).update(published_at=timezone.now())
        switch(False)
        switch(True)
        switch(True)
        log = Audit.objects.filter(action__startswith="student.", target=str(user.student.pk))
        self.assertEqual(
            list(log.order_by("pk").values_list("action", flat=True)),
            ["student.deactivate", "student.activate"],
        )
        self.assertTrue(newcomers.ask(User.objects.get(pk=user.pk)))
        self.assertTrue(Recipient.objects.filter(user=user, revision=policy).exists())

    def test_someone_added_early_joins_when_their_first_batch_starts(self):
        self.policy()
        user = self.join()
        User.objects.filter(pk=user.pk).update(date_joined=self.now - timedelta(days=30))
        Membership.objects.filter(student__user=user).update(starts=timezone.now() + timedelta(days=2))
        self.assertEqual(newcomers.ask(user), 0)
        Membership.objects.filter(student__user=user).update(starts=timezone.now() - timedelta(minutes=1))
        self.assertEqual(newcomers.ask(user), 1)

    def test_a_deadline_before_they_joined_never_counts_against_them(self):
        passed = self.policy("Passed", deadline=-1, question="Which hostel?")
        ahead = self.policy("Ahead", deadline=3)
        newcomers.ask(self.join())
        waiting = self.todo("new")
        self.assertIsNone(waiting["Passed"]["due"])
        self.assertIsNone(waiting["Passed"]["deadline"])
        self.assertEqual(waiting["Ahead"]["due"], ahead.deadline.isoformat())

        groups, report = self.groups(passed), self.report(passed)
        self.assertIn("missing", groups["new"])
        self.assertNotIn("late", groups["new"])
        self.assertIn("late", groups["a1"])
        # The totals in SQL and the lists in Python agree.
        late = {r["id"] for r in report["recipients"] if "late" in r["groups"]}
        annotated = post_requests.Asks([passed], timezone.now()).annotate(passed.recipients.all())
        self.assertEqual(late, set(annotated.filter(left_late=True).values_list("pk", flat=True)))
        self.assertEqual(report["totals"]["late"], len(late))

        self.do("new", passed, "confirm")
        self.do("new", passed, "reply", {"text": "North"})
        self.do("new", passed, "reply", {"text": "South"})
        self.assertEqual(self.groups(passed)["new"], ["done"])
        self.assertEqual(set(self.todo("new")), {"Ahead"})

    def test_reminders_are_weekly_when_the_deadline_was_before_they_joined(self):
        post = self.policy(deadline=-3)
        newcomers.ask(self.join())
        mine = Recipient.objects.get(user=self.people["new"], revision=post)

        def kinds(days):
            with patch("django.utils.timezone.now", return_value=self.now + timedelta(days=days)):
                reminders.queue_automatic()
            return list(Reminder.objects.filter(recipients=mine).values_list("kind", flat=True))

        self.assertEqual(kinds(1), [])
        self.assertTrue(Reminder.objects.filter(kind="late", revision=post).exists())
        self.assertEqual(kinds(8), ["weekly"])

    def test_the_daily_job_asks_everyone_and_respects_who_hid_policies(self):
        post = self.policy()
        user = self.join()
        Preference.objects.create(user=user, category=post.item.area.category, inbox=False)
        self.join("other", self.b)
        # Policies are required by default, and a required one cannot be hidden.
        needed = self.policy("Required")
        Revision.objects.filter(pk=post.pk).update(resolved_rule="optional", mandatory=False)
        call_command("queue_reminders", verbosity=0)
        self.assertTrue(Recipient.objects.get(user=user, revision=needed).inbox)
        found = dict(
            Recipient.objects.filter(revision=post, added_at__isnull=False).values_list("user", "inbox")
        )
        self.assertEqual(found, {user.pk: False, self.people["other"].pk: True})

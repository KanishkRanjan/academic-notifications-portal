"""The lists that everybody reads are made once, and nobody gets a part that belongs to somebody else."""

from datetime import timedelta
from threading import Thread
from unittest.mock import patch

from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import publishing, shared
from portal.models import Recipient, Revision

from test_post_requests import RequestData

LISTS = ("public/posts", "public/announcements", "public/audiences", "inbox")


class SharedData(RequestData):
    def setUp(self):
        super().setUp()
        for name, make in (("_posts", shared.Posts), ("_audiences", shared.audiences.reading_tree)):
            kept = patch.object(shared, name, shared.Kept(make))
            kept.start()
            self.addCleanup(kept.stop)
        on = override_settings(SHARED_SECONDS=15)
        on.enable()
        self.addCleanup(on.disable)

    def titles(self, user=None, path="public/posts"):
        return [post["title"] for post in self.read(user, path)]


@override_settings(DEBUG=True)
class SharedListTests(SharedData, TestCase):
    def test_everybody_reads_the_same_as_without_it(self):
        form = self.make_form()
        post = self.publish("Lab rules", ack=True, question="Which day?", options=["Monday", "Tuesday"])
        asked = self.publish("Fill in the form")
        Revision.objects.filter(pk=asked.pk).update(form=form.form, announce=False)
        names = list(self.people)
        self.do(names[0], post, "confirm")
        self.do(names[0], post, "reply", {"choice": 1})
        Recipient.objects.filter(revision=post, user=self.people[names[1]]).update(
            exempt_reason="Ill", added_at=timezone.now()
        )
        readers = [None, self.owner, self.publisher, *self.people.values()]

        def everything():
            return [[self.read(u, p) for p in LISTS[: 4 if u else 3]] for u in readers]

        now = timezone.now()
        with patch("django.utils.timezone.now", lambda: now):
            kept = [everything(), everything()]  # the second time from memory
            with override_settings(SHARED_SECONDS=0):
                fresh = everything()
        self.assertEqual(kept, [fresh, fresh])
        self.assertTrue(any(row["eligible"] for reader in fresh[3:] for row in reader[0]))

    def test_one_students_part_never_reaches_another_reader(self):
        post = self.publish("Lab rules", ack=True, question="Which day?", options=["Monday", "Tuesday"])
        one, other = list(self.people.values())[:2]
        self.do(list(self.people)[0], post, "reply", {"choice": 1})

        def answer(user):
            row = next(p for p in self.read(user, "public/posts") if p["revision_id"] == post.pk)
            return row["eligible"], [r["reply"] for r in row["requests"] if r["kind"] == "reply"]

        for _ in range(2):
            self.assertEqual(answer(one), (True, [{"choice": 1, "text": ""}]))
            self.assertEqual(answer(other), (True, [None]))
            self.assertEqual(answer(None), (False, [None]))

    def test_a_change_shows_at_once(self):
        post = self.publish("Wrong room")
        self.assertIn("Wrong room", self.titles())
        publishing.take_down(self.owner, post.item, "Mistake")
        self.assertNotIn("Wrong room", self.titles())
        student = next(iter(self.people.values()))
        self.assertNotIn("Wrong room", self.titles(student, "inbox"))
        post.item.refresh_from_db()
        publishing.put_back(self.owner, post.item)
        self.assertIn("Wrong room", self.titles())

    def test_a_planned_post_appears_by_itself(self):
        post = self.publish("Tomorrow")
        later = timezone.now() + timedelta(hours=1)
        Revision.objects.filter(pk=post.pk).update(effective_at=later)
        self.assertNotIn("Tomorrow", self.titles())
        with patch("django.utils.timezone.now", lambda: later + timedelta(seconds=1)):
            self.assertIn("Tomorrow", self.titles())

    def test_a_change_outside_the_portal_shows_after_a_while(self):
        post = self.publish("Old title")
        self.titles()
        Revision.objects.filter(pk=post.pk).update(title="New title")
        self.assertIn("Old title", self.titles())
        later = shared.time.monotonic() + 16
        with patch.object(shared.time, "monotonic", lambda: later):
            self.assertIn("New title", self.titles())

    def test_reading_again_asks_the_database_only_what_is_new(self):
        for number in range(5):
            self.publish(f"Post {number}")
        self.titles()
        with CaptureQueriesContext(connection) as queries:
            self.titles()
        self.assertEqual(len(queries), 1, [q["sql"][:80] for q in queries])

    def test_the_version_that_counts_is_the_one_the_database_names(self):
        first = self.publish("First")
        self.publish("Second")
        for number, hours in ((2, -1), (3, -1), (4, 5)):
            Revision.objects.create(
                item=first.item,
                number=number,
                title=f"Version {number}",
                body="Body",
                author=self.publisher,
                state="published",
                effective_at=timezone.now() + timedelta(hours=hours),
            )
        now = timezone.now()
        found = shared.posts().current(now)
        expected = publishing.operative_revisions(list(found), now)
        self.assertEqual({k: r.pk for k, r in found.items()}, {k: r.pk for k, r in expected.items()})


class KeptTests(SimpleTestCase):
    def test_many_readers_at_once_make_it_once(self):
        made = []

        def make():
            made.append(1)
            shared.time.sleep(0.05)
            return "value"

        kept, found = shared.Kept(make), []
        with override_settings(SHARED_SECONDS=15), patch.object(shared, "Audit") as audit:
            audit.objects.order_by().values_list().first.return_value = 7
            threads = [Thread(target=lambda: found.append(kept.read())) for _ in range(10)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual((found, len(made)), (["value"] * 10, 1))

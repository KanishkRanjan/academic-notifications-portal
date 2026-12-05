from concurrent.futures import ThreadPoolExecutor
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from portal.models import Poll, Participation, AnonymousAnswer, Revision, Recipient, Outbox, Area
from portal import polls, publishing


@override_settings(DEBUG=True)
class PostgreSQLConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def worker(self, work):
        close_old_connections()
        try:
            return work()
        finally:
            close_old_connections()

    def test_simultaneous_duplicate_votes_record_once(self):
        def cast():
            try:
                polls.vote(User.objects.get(username="student"), Poll.objects.get(mode="anonymous"), 1)
                return "recorded"
            except ValidationError:
                return "duplicate"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [cast, cast]))
        self.assertCountEqual(results, ["recorded", "duplicate"])
        self.assertEqual(Participation.objects.count(), 1)
        self.assertEqual(AnonymousAnswer.objects.count(), 1)

    def test_simultaneous_publication_retry_has_unique_obligations(self):
        publishing.write_revision(
            User.objects.get(username="publisher"),
            {
                "area": Area.objects.get(name="General"),
                "kind": "general",
                "title": "Concurrent publication",
                "body": "Concurrent body",
                "summary": "Concurrency test",
            },
        )

        def publish():
            user = User.objects.get(username="publisher")
            revision = Revision.objects.get(title="Concurrent publication")
            publishing.transition(user, revision, "publish")
            return revision.pk

        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(self.worker, [publish, publish]))
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(Recipient.objects.filter(revision_id=ids[0]).count(), 2)
        self.assertEqual(Outbox.objects.filter(recipient__revision_id=ids[0]).count(), 2)

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from portal.models import ContentItem, Revision


@override_settings(DEBUG=True)
class OfflinePolicyTests(TestCase):
    url = "/api/public/offline-policies"

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def test_catalogue_is_account_independent_and_excludes_non_policy_and_private_fields(self):
        visitor = Client()
        student = Client()
        student.force_login(User.objects.get(username="student"))

        response = visitor.get(self.url)
        self.assertEqual(response.content, student.get(self.url).content)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(
            set(response.json()[0]), {"id", "revision", "version", "title", "body", "summary", "effective_at"}
        )
        unchanged = visitor.get(self.url, headers={"If-None-Match": response["ETag"]})
        self.assertEqual(unchanged.status_code, 304)
        self.assertEqual(unchanged["ETag"], response["ETag"])
        self.assertLess(response["X-Policies-Checked-At"], unchanged["X-Policies-Checked-At"])

    def test_catalogue_updates_when_scheduled_version_becomes_operative_then_withdrawn(self):
        client = Client()
        item = ContentItem.objects.get(kind="policy")
        now = timezone.now()
        future = Revision.objects.create(
            item=item,
            number=100,
            title="Future policy",
            body="Changes take effect tomorrow.",
            state="published",
            published_at=now,
            effective_at=now + timedelta(days=1),
            author=User.objects.get(username="owner"),
        )
        first = client.get(self.url)
        self.assertNotEqual(first.json()[0]["revision"], future.pk)
        with patch("portal.offline_policies.timezone.now", return_value=future.effective_at):
            updated = client.get(self.url, headers={"If-None-Match": first["ETag"]})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()[0]["revision"], future.pk)
        item.withdrawn = True
        item.save(update_fields=["withdrawn"])
        withdrawn = client.get(self.url, headers={"If-None-Match": updated["ETag"]})
        self.assertEqual(withdrawn.status_code, 200)
        self.assertEqual(withdrawn.json(), [])

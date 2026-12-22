from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from django.contrib.auth.models import AnonymousUser, User
from django.core.management import call_command
from django.test import Client, RequestFactory, TestCase, override_settings
from portal import view_analytics
from portal.models import Assignment, GuestViewDaily, Revision, Role


@override_settings(DEBUG=True)
class GuestViewAnalyticsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.revision = (
            Revision.objects.filter(state="published", item__kind="policy").order_by("-number").first()
        )
        self.owner = User.objects.get(username="owner")
        self.path = f"/api/public/revisions/{self.revision.pk}/view"
        self.client = Client()

    def post(self, client=None, **headers):
        return (client or self.client).post(self.path, {}, content_type="application/json", **headers)

    def test_explicit_guest_event_counts_but_gets_do_not(self):
        self.client.get("/api/public/posts")
        self.client.get("/api/public/posts/" + str(self.revision.item_id))
        self.assertEqual(GuestViewDaily.objects.count(), 0)
        response = self.post()
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(response["Cache-Control"], "no-store")
        self.post()
        self.assertEqual(GuestViewDaily.objects.get().views, 2)
        self.assertEqual({f.name for f in GuestViewDaily._meta.fields}, {"id", "revision", "day", "views"})
        self.assertNotIn("sessionid", self.client.cookies)

    def test_signed_in_privacy_preferences_and_disabled_collection_do_not_count(self):
        self.client.force_login(User.objects.get(username="student"))
        self.assertEqual(self.post().status_code, 200)
        self.client.logout()
        self.post(HTTP_DNT="1")
        self.post(HTTP_SEC_GPC="1")
        with override_settings(ANONYMOUS_VIEWS_ENABLED=False):
            self.post()
        self.assertFalse(GuestViewDaily.objects.exists())

    def test_csrf_required_and_personal_data_rejected(self):
        protected = Client(enforce_csrf_checks=True)
        self.assertEqual(self.post(protected).status_code, 403)
        csrf = protected.get("/api/session").json()["csrf"]
        self.assertEqual(self.post(protected, HTTP_X_CSRFTOKEN=csrf).status_code, 200)
        self.assertEqual(
            self.client.post(
                self.path, {"visitor": "not accepted"}, content_type="application/json"
            ).status_code,
            400,
        )
        self.assertEqual(GuestViewDaily.objects.get().views, 1)

    def test_draft_future_and_withdrawn_versions_cannot_be_counted(self):
        for changes in [{"state": "draft"}, {"effective_at": datetime(2099, 1, 1, tzinfo=UTC)}]:
            prior_state = self.revision.state
            prior_effective = self.revision.effective_at
            Revision.objects.filter(pk=self.revision.pk).update(**changes)
            self.assertEqual(self.post().status_code, 404)
            Revision.objects.filter(pk=self.revision.pk).update(
                state=prior_state, effective_at=prior_effective
            )
        self.revision.item.withdrawn = True
        self.revision.item.save()
        self.assertEqual(self.post().status_code, 404)
        self.assertFalse(GuestViewDaily.objects.exists())

    def test_history_is_counted_per_exact_version_and_not_added_to_recipients(self):
        count = self.revision.recipients.count()
        historical = (
            Revision.objects.filter(item=self.revision.item, state="published")
            .exclude(pk=self.revision.pk)
            .first()
        )
        self.assertIsNotNone(historical)
        self.post()
        self.client.post(f"/api/public/revisions/{historical.pk}/view", {}, content_type="application/json")
        self.assertEqual(GuestViewDaily.objects.filter(revision=self.revision).get().views, 1)
        self.assertEqual(GuestViewDaily.objects.filter(revision=historical).get().views, 1)
        self.assertEqual(self.revision.recipients.count(), count)
        self.assertFalse(self.revision.recipients.exclude(opened_at=None).exists())
        public = self.client.get("/api/public/posts/" + str(self.revision.item_id)).json()
        self.assertNotIn("guest_views", public)

    def test_reports_are_private_and_export_permission_is_independent(self):
        self.post()
        self.assertEqual(self.client.get(f"/api/reports/posts/{self.revision.item_id}").status_code, 403)
        user = User.objects.create_user(username="policy.viewer")
        role = Role.objects.create(name="Policy reports only", capabilities=["content.policy.reports"])
        Assignment.objects.create(
            user=user,
            role=role,
            scope=self.revision.item.area.scope,
            assigned_by=self.owner,
            reason="Reporting test",
        )
        self.client.force_login(user)
        report = self.client.get(f"/api/reports/posts/{self.revision.item_id}").json()["guest_views"]
        self.assertEqual(report["total"], 1)
        self.assertEqual(len(report["daily"]), 30)
        self.assertEqual(sum(r["views"] for r in report["daily"]), 1)
        self.assertEqual(self.client.get(f"/api/export/views/{self.revision.pk}").status_code, 403)
        self.client.force_login(self.owner)
        csv = self.client.get(f"/api/export/views/{self.revision.pk}")
        self.assertEqual(csv.status_code, 200)
        self.assertIn("Signed-out detail views", csv.content.decode())
        self.assertNotIn(user.username, csv.content.decode())

    def test_utc_boundary_and_zero_filled_window_retain_older_totals(self):
        request = RequestFactory().post(self.path)
        request.user = AnonymousUser()
        first = datetime(2099, 1, 1, 23, 59, tzinfo=UTC)
        with patch("portal.view_analytics.timezone.now", return_value=first):
            view_analytics.record_guest_view(request, self.revision.pk)
        with patch("portal.view_analytics.timezone.now", return_value=first + timedelta(minutes=2)):
            view_analytics.record_guest_view(request, self.revision.pk)
            GuestViewDaily.objects.create(
                revision=self.revision, day=(first - timedelta(days=40)).date(), views=5
            )
            report = view_analytics.report(self.revision)
            self.assertEqual(report["timezone"], "UTC")
            self.assertEqual(report["total"], 7)
            self.assertEqual(sum(d["views"] for d in report["daily"]), 2)
            self.assertEqual(report["daily"][-1], {"day": "2099-01-02", "views": 1})
            self.assertEqual(report["daily"][-2], {"day": "2099-01-01", "views": 1})
            with override_settings(ANONYMOUS_VIEWS_ENABLED=False):
                self.assertFalse(view_analytics.report(self.revision)["enabled"])
                self.assertEqual(view_analytics.report(self.revision)["total"], 7)

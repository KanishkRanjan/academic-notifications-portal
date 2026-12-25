import uuid
import tempfile
from datetime import timedelta
from unittest.mock import patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, Client, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.contrib.auth.models import User
from portal.models import (
    AccountMail,
    AccountSecurity,
    AnnouncementTopic,
    AnonymousAnswer,
    Area,
    Assignment,
    Audit,
    Batch,
    Category,
    Conference,
    ContentItem,
    DeliveryAttempt,
    Form,
    FormVersion,
    IdentifiedAnswer,
    LabGroup,
    MeetJob,
    Meeting,
    Membership,
    Outbox,
    Overwrite,
    Participation,
    Poll,
    Preference,
    Recipient,
    Revision,
    Role,
    Scope,
    StudyYear,
    Subject,
    Submission,
    Upload,
)
from portal import academic, publishing, access, forms, polls, post_requests, roster
from s3_test_support import mock_upload_bucket


def audience(area_id):
    """The audience keys of an area's scope, as the publishing API now expects."""
    from portal.audiences import key_for_scope
    from portal.models import Area

    return [key_for_scope(Area.objects.get(pk=area_id).scope)]


@override_settings(DEBUG=True)
class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        self.enterContext(mock_upload_bucket())
        self.storage_override = override_settings(EMAIL_FILE_PATH=self.storage.name)
        self.storage_override.enable()
        self.addCleanup(self.storage_override.disable)
        self.owner = User.objects.get(username="owner")
        self.publisher = User.objects.get(username="publisher")
        self.student = User.objects.get(username="student")
        self.student2 = User.objects.get(username="student2")
        self.policy = ContentItem.objects.get(kind="policy")
        self.rev = publishing.operative(self.policy)
        self.area = Area.objects.get(name="General", scope_id=1)
        self.global_scope = Scope.objects.get(pk=1)

    def client_for(self, user=None):
        c = Client()
        if user:
            c.force_login(user)
        return c

    def create_revision(self, **overrides):
        return publishing.write_revision(
            self.publisher,
            {
                "area": self.area,
                "kind": "general",
                "title": "Test update",
                "body": "A real body.",
                "summary": "Test creation",
                **overrides,
            },
        )

    def test_public_read_is_current_only(self):
        c = Client()
        result = c.get("/api/public/posts").json()
        # The test fixture has no subject offerings, so it seeds no subject update.
        self.assertEqual(len(result), 3)
        policy = next(p for p in result if p["kind"] == "policy")
        self.assertEqual(policy["number"], 2)
        self.assertNotIn("recipients", policy)
        self.assertEqual(c.get("/api/roster/batches").status_code, 403)
        self.assertEqual(c.get("/api/forms").status_code, 403)

    def test_noticeboard_projects_published_exam_and_policy_without_duplicate_delivery(self):
        guest = self.client_for()
        writer = self.client_for(self.publisher)
        exam_area = Area.objects.get(name="Examinations", scope=self.global_scope)
        # Timetables are published from Workspace, never written as a post.
        try_create = {
            "kind": "timetable",
            "audience": audience(exam_area.pk),
            "title": "Wrong destination",
            "body": "Details",
            "summary": "Update",
        }
        self.assertEqual(
            writer.post("/api/posts", try_create, content_type="application/json").status_code, 400
        )
        exam = self.create_revision(
            area=exam_area,
            kind="exam",
            title="Exam moved",
            summary="Exam is now on Friday",
        )
        policy = publishing.write_revision(
            self.publisher,
            {
                "title": "Future policy",
                "body": "New policy contents",
                "summary": "New deadline applies",
                "effective_at": timezone.now() + timedelta(days=2),
            },
            self.policy,
        )
        initial_ids = {entry["revision_id"] for entry in guest.get("/api/public/announcements").json()}
        self.assertTrue({exam.pk, policy.pk}.isdisjoint(initial_ids))
        publishing.transition(self.publisher, policy, "review")
        publishing.transition(self.owner, policy, "approve")
        for revision in (exam, policy):
            publishing.transition(self.publisher, revision, "publish")
        deliveries = Outbox.objects.filter(recipient__revision__in=[exam, policy]).count()
        for revision in (exam, policy):
            publishing.transition(self.publisher, revision, "publish")
        self.assertEqual(Outbox.objects.filter(recipient__revision__in=[exam, policy]).count(), deliveries)
        self.assertGreater(deliveries, 0)
        entries = [
            entry
            for entry in guest.get("/api/public/announcements").json()
            if entry["announcement_notice"] and entry["revision_id"] not in initial_ids
        ]
        self.assertEqual({entry["revision_id"] for entry in entries}, {exam.pk, policy.pk})
        self.assertEqual(len(entries), 2)
        exam_notice = next(entry for entry in entries if entry["kind"] == "exam")
        self.assertEqual(exam_notice["body"], exam.summary)
        self.assertEqual(exam_notice["scope_id"], exam_area.scope_id)
        self.assertEqual(exam_notice["topics"], [])
        source = guest.get(f"/api/public/posts/{policy.item_id}?revision={policy.pk}&notice=1")
        self.assertTrue(source.json()["upcoming"])
        self.assertEqual(source.json()["title"], "Future policy")
        self.assertEqual(guest.get(f"/api/public/posts/{policy.item_id}").json()["revision_id"], self.rev.pk)
        self.assertEqual(
            guest.get(f"/api/public/posts/{policy.item_id}?revision={policy.pk}").status_code, 404
        )

    def test_announcement_actions_and_reminders_keep_the_original_audience(self):
        staff = self.client_for(self.publisher)
        original = self.create_revision(
            title="Apply for the committee",
            action_label="Open application form",
            action_url="https://example.com/application",
            deadline=timezone.now() + timedelta(days=1),
        )
        publishing.transition(self.publisher, original, "publish")
        payload = {
            "audience": audience(self.area.pk),
            "kind": "general",
            "title": "Applications close tomorrow",
            "body": "Read the guide.",
            "summary": "Last call",
            "action_label": original.action_label,
            "action_url": original.action_url,
            "reminder_of": original.item_id,
        }
        self.assertEqual(
            staff.post(
                "/api/posts",
                {**payload, "action_url": "javascript:alert(1)"},
                content_type="application/json",
            ).status_code,
            400,
        )
        batch = Batch.objects.get(period__name="2026–27", year__number=2, name="A")
        scoped = Area.objects.get(scope=Scope.objects.get(batch=batch), category=self.area.category)
        self.assertEqual(
            staff.post(
                "/api/posts", {**payload, "audience": audience(scoped.pk)}, content_type="application/json"
            ).status_code,
            400,
        )
        created = staff.post("/api/posts", payload, content_type="application/json")
        self.assertEqual(created.status_code, 201)
        revision_id = created.json()["revision_id"]
        self.assertEqual(
            staff.post(
                f"/api/revisions/{revision_id}/publish", {}, content_type="application/json"
            ).status_code,
            200,
        )
        entry = next(
            item
            for item in self.client_for().get("/api/public/posts").json()
            if item["revision_id"] == revision_id
        )
        self.assertEqual(entry["reminder_of"], original.item_id)
        self.assertEqual(entry["action_label"], original.action_label)
        self.assertEqual(entry["action_url"], original.action_url)

    def test_an_announcement_keeps_the_icon_staff_chose(self):
        staff = self.client_for(self.publisher)
        payload = {
            "audience": audience(self.area.pk),
            "kind": "general",
            "title": "Library hours",
            "body": "Open from 9 to 5.",
            "summary": "Break hours",
        }

        def save(**changes):
            return staff.post("/api/posts", {**payload, **changes}, content_type="application/json")

        for wrong in ["rocket", ["library"], {"library": 1}, 7]:
            self.assertEqual(save(icon=wrong).status_code, 400, wrong)
        self.assertEqual(save(kind="policy", icon="library").status_code, 400)
        notice = save(kind="exam", icon="library").json()
        self.assertEqual(Revision.objects.get(pk=notice["revision_id"]).icon, "library")
        self.assertEqual(save(kind="subject", icon="rocket").status_code, 400)

        chosen, plain = save(icon="library").json(), save().json()
        for saved in (chosen, plain):
            publish = f"/api/revisions/{saved['revision_id']}/publish"
            self.assertEqual(staff.post(publish, {}, content_type="application/json").status_code, 200)
        shown = {
            entry["revision_id"]: entry["icon"] for entry in self.client_for().get("/api/public/posts").json()
        }
        self.assertEqual(shown[chosen["revision_id"]], "library")
        self.assertEqual(shown[plain["revision_id"]], "announcement")
        # A post of another kind always uses the icon of its kind.
        self.assertEqual(
            self.client_for().get(f"/api/public/posts/{self.rev.item_id}").json()["icon"], "policy"
        )

    def test_a_subject_update_names_its_subject_and_keeps_its_icon(self):
        batch = Membership.objects.get(student__user=self.student).batch
        offering = academic.create_offering(
            self.owner,
            {
                "subject": Subject.objects.create(code="CS201", name="Data Structures"),
                "period": batch.period,
                "batches": [batch],
            },
        )
        keys = [f"offering:{offering.pk}", f"offering:{offering.pk}/batch:{batch.pk}"]
        for number, (audience_keys, icon) in enumerate([(keys[:1], "lab"), (keys[1:], "")]):
            revision = publishing.write_revision(
                self.owner,
                {
                    "audience": audience_keys,
                    "kind": "subject",
                    "title": f"Lab moved {number}",
                    "body": "Bring your laptop.",
                    "summary": "New room",
                    "icon": icon,
                },
            )
            publishing.transition(self.owner, revision, "publish")
            row = self.client_for().get(f"/api/public/posts/{revision.item_id}").json()
            self.assertEqual(row["subjects"], [{"code": "CS201", "name": "Data Structures"}])
            self.assertEqual(row["icon"], icon or "subject")
        # A post for the whole college is about no subject.
        self.assertEqual(
            self.client_for().get(f"/api/public/posts/{self.rev.item_id}").json()["subjects"], []
        )

    def test_a_policy_keeps_its_short_description(self):
        staff = self.client_for(self.publisher)
        payload = {
            "audience": audience(self.area.pk),
            "kind": "policy",
            "title": "Leave for family reasons",
            "body": "Tell your mentor before you leave.",
            "summary": "First version",
        }

        def save(**changes):
            return staff.post("/api/posts", {**payload, **changes}, content_type="application/json")

        for wrong in [["Time off"], {"text": "Time off"}, 7, "x" * 141]:
            self.assertEqual(save(description=wrong).status_code, 400, wrong)
        self.assertEqual(save(kind="general", description="Time off").status_code, 400)

        saved = save(description="  Time off for a wedding\nor an emergency.  ")
        self.assertEqual(saved.status_code, 201, saved.content)
        revision = Revision.objects.get(pk=saved.json()["revision_id"])
        self.assertEqual(revision.description, "Time off for a wedding or an emergency.")
        self.assertEqual(save().status_code, 201)
        # The approver approves the exact words, so changing them needs a new approval.
        approved = publishing.fingerprint(revision)
        revision.description = "Something else."
        self.assertNotEqual(publishing.fingerprint(revision), approved)

        Revision.objects.filter(pk=self.rev.pk).update(description="What honest work means.")
        listed = {p["id"]: p["description"] for p in self.client_for().get("/api/public/posts").json()}
        self.assertEqual(listed[self.rev.item_id], "What honest work means.")

    def test_year_and_batch_announcements_use_scoped_permissions_and_recipients(self):
        batch = Membership.objects.get(student__user=self.student).batch
        batch_scope = Scope.objects.get(batch=batch)
        year_scope = Scope.objects.get(year=batch.year, batch=None, period=None, offering=None)
        year_area = Area.objects.get(scope=year_scope, category=self.area.category)
        batch_area = Area.objects.get(scope=batch_scope, category=self.area.category)
        staff = User.objects.create_user(username="announcement-batch-writer")
        role = Role.objects.create(
            name="Batch announcement publisher",
            capabilities=["content.general.write", "content.general.publish"],
        )
        Assignment.objects.create(
            user=staff, role=role, scope=batch_scope, assigned_by=self.owner, reason="Test"
        )
        client = self.client_for(staff)
        payload = {"kind": "general", "title": "Year or batch notice", "body": "Details", "summary": "Update"}
        self.assertEqual(
            client.post(
                "/api/posts", {**payload, "audience": audience(year_area.pk)}, content_type="application/json"
            ).status_code,
            403,
        )
        response = client.post(
            "/api/posts", {**payload, "audience": audience(batch_area.pk)}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 201)
        batch_revision = Revision.objects.get(pk=response.json()["revision_id"])
        publishing.transition(staff, batch_revision, "publish")
        self.assertEqual(set(batch_revision.recipients.values_list("user_id", flat=True)), {self.student.pk})
        year_revision = self.create_revision(area=year_area)
        publishing.transition(self.publisher, year_revision, "publish")
        self.assertEqual(
            set(year_revision.recipients.values_list("user_id", flat=True)),
            {self.student.pk, self.student2.pk},
        )

    def test_duplicate_links_are_shown_once_without_reordering(self):
        first = "https://example.com"
        second = "https://example.com/guide"
        submitted = [first, second, first]
        draft = self.create_revision(links=submitted)
        self.assertEqual(draft.links, [first, second])

        Revision.objects.filter(pk=draft.pk).update(links=submitted)
        workspace = self.client_for(self.publisher).get("/api/workspace").json()
        preview = next(entry for entry in workspace["drafts"] if entry["revision_id"] == draft.pk)
        self.assertEqual(preview["links"], [first, second])

        publishing.transition(self.publisher, draft, "publish")
        post = self.client_for().get(f"/api/public/posts/{draft.item_id}").json()
        self.assertEqual(post["links"], [first, second])

    def test_announcement_topics_filter_only_the_current_published_revision(self):
        first = self.create_revision(title="Club internship workshop", topics=["clubs", "internships"])
        publishing.transition(self.publisher, first, "publish")
        draft = publishing.write_revision(
            self.publisher,
            {
                "area": self.area,
                "kind": "general",
                "title": "Club internship workshop",
                "body": "Updated workshop details.",
                "summary": "Update topic",
                "topics": ["activities"],
            },
            first.item,
        )
        guest = Client()
        current = guest.get("/api/public/posts?topic=clubs&topic=activities&q=workshop").json()
        self.assertEqual([entry["revision_id"] for entry in current], [first.pk])
        self.assertEqual({topic["id"] for topic in current[0]["topics"]}, {"clubs", "internships"})
        self.assertEqual(guest.get("/api/public/posts?topic=activities").json(), [])
        publishing.transition(self.publisher, draft, "publish")
        self.assertEqual(guest.get("/api/public/posts?topic=clubs").json(), [])
        current = guest.get("/api/public/posts?topic=activities").json()
        self.assertEqual([entry["revision_id"] for entry in current], [draft.pk])
        old = f"/api/public/posts/{first.item_id}?revision={first.pk}"
        self.assertEqual(guest.get(old).json()["revision_id"], draft.pk)
        previous = self.client_for(self.publisher).get(old).json()
        self.assertEqual({topic["id"] for topic in previous["topics"]}, {"clubs", "internships"})
        self.assertTrue(Recipient.objects.filter(revision=first, user=self.student).exists())
        self.assertTrue(Recipient.objects.filter(revision=draft, user=self.student).exists())

    def test_management_can_create_topics_for_published_announcements(self):
        payload = {"label": "Alumni events"}
        publisher = self.client_for(self.publisher)
        self.assertEqual(
            publisher.post("/api/announcement-topics", payload, content_type="application/json").status_code,
            403,
        )

        owner = self.client_for(self.owner)
        created = owner.post("/api/announcement-topics", payload, content_type="application/json")
        self.assertEqual(created.status_code, 201, created.json())
        self.assertEqual(created.json(), {"id": "alumni-events", "usage": "announcements", **payload})
        self.assertEqual(
            owner.post(
                "/api/announcement-topics", {"label": "ALUMNI EVENTS"}, content_type="application/json"
            ).status_code,
            400,
        )
        self.assertIn(created.json(), Client().get("/api/session").json()["announcement_topics"])
        self.assertFalse(Client().get("/api/session").json()["can_manage_announcement_topics"])

        revision = self.create_revision(topics=["alumni-events"])
        publishing.transition(self.publisher, revision, "publish")
        result = Client().get("/api/public/posts?topic=alumni-events").json()
        self.assertEqual([post["revision_id"] for post in result], [revision.pk])
        self.assertEqual(result[0]["topics"], [created.json()])

    def test_empty_policy_categories_are_public_and_usage_changes_require_permission(self):
        guest = self.client_for()
        catalogue = {
            topic["id"]: topic["usage"] for topic in guest.get("/api/session").json()["announcement_topics"]
        }
        self.assertEqual(catalogue["attendance"], "policies")
        self.assertEqual(catalogue["clubs"], "both")
        self.assertEqual(catalogue["internships"], "announcements")
        self.assertEqual(guest.get("/api/public/posts?kind=policy&topic=attendance").json(), [])
        path = "/api/announcement-topics/internships"
        writer = self.client_for(self.publisher)
        owner = self.client_for(self.owner)
        self.assertEqual(
            writer.post(
                path, {"label": "Internships", "usage": "both"}, content_type="application/json"
            ).status_code,
            403,
        )
        self.assertEqual(
            owner.post(
                path, {"label": "Internships", "usage": "exam"}, content_type="application/json"
            ).status_code,
            400,
        )
        self.assertEqual(
            owner.post(
                path, {"label": "Internships", "usage": "both"}, content_type="application/json"
            ).json()["usage"],
            "both",
        )
        changes = Audit.objects.filter(action="announcement.topic.change")
        self.assertEqual(
            changes.get().details,
            {"before": {"label": "Internships", "usage": "announcements"}, "usage": "both"},
        )
        owner.post(path, {"label": "Internships", "usage": "both"}, content_type="application/json")
        self.assertEqual(changes.count(), 1)
        self.assertEqual(
            owner.post(
                "/api/announcement-topics/missing",
                {"label": "Internships", "usage": "both"},
                content_type="application/json",
            ).status_code,
            404,
        )
        self.assertEqual(
            owner.post(
                "/api/announcement-topics",
                {"label": "Fees", "usage": "exam"},
                content_type="application/json",
            ).status_code,
            400,
        )
        fees = owner.post(
            "/api/announcement-topics",
            {"label": "Fees", "usage": "policies"},
            content_type="application/json",
        )
        self.assertEqual(fees.json(), {"id": "fees", "label": "Fees", "usage": "policies"})

    def test_narrowing_a_category_hides_it_without_changing_posts(self):
        clubs = AnnouncementTopic.objects.get(slug="clubs")
        notice = self.create_revision(title="Club fair", topics=["clubs", "activities"])
        publishing.transition(self.publisher, notice, "publish")
        guest = self.client_for()

        def shown():
            post = guest.get(f"/api/public/posts/{notice.item_id}").json()
            found = guest.get("/api/public/posts?topic=clubs").json()
            return [topic["id"] for topic in post["topics"]], [row["id"] for row in found]

        self.assertEqual(shown(), (["activities", "clubs"], [notice.item_id]))
        publishing.change_topic(self.owner, clubs, "Clubs", "policies")
        self.assertEqual(shown(), (["activities"], []))
        notice.refresh_from_db()
        self.assertCountEqual(notice.topics, ["clubs", "activities"])
        with self.assertRaises(ValidationError):
            self.create_revision(topics=["clubs"])
        publishing.change_topic(self.owner, clubs, "Clubs", "both")
        self.assertEqual(shown(), (["activities", "clubs"], [notice.item_id]))

    def test_category_selection_rejects_unknown_categories_and_unsupported_content(self):
        staff = self.client_for(self.owner)
        payload = {
            "audience": audience(self.area.pk),
            "kind": "general",
            "title": "Invalid topics",
            "body": "Body",
            "summary": "Test",
        }
        for topics in (["unknown"], ["attendance"], "clubs", [{"id": "clubs"}]):
            with self.subTest(topics=topics):
                self.assertEqual(
                    staff.post(
                        "/api/posts", {**payload, "topics": topics}, content_type="application/json"
                    ).status_code,
                    400,
                )
        self.assertEqual(
            staff.post(
                "/api/posts",
                {**payload, "kind": "exam", "topics": ["clubs"]},
                content_type="application/json",
            ).status_code,
            400,
        )
        self.assertFalse(ContentItem.objects.filter(title="Invalid topics").exists())

    def test_shared_categories_remain_optional_and_follow_policy_revisions(self):
        # The published version starts without a category.
        Revision.objects.filter(pk=self.rev.pk).update(topics=[])
        topic = publishing.create_announcement_topic(self.owner, "Course attendance", "both")
        notice = self.create_revision(title="Attendance reminder", topics=[topic.slug])
        publishing.transition(self.publisher, notice, "publish")
        policy = publishing.write_revision(
            self.publisher,
            {
                "title": "Attendance policy",
                "body": "The attendance requirements.",
                "summary": "Categorize policy",
                "topics": [topic.slug, "attendance"],
                "acknowledgement": True,
            },
            self.policy,
        )

        guest = Client()
        self.assertEqual(guest.get("/api/public/posts?kind=policy&topic=course-attendance").json(), [])
        self.assertEqual(guest.get(f"/api/public/posts/{self.policy.pk}").json()["topics"], [])

        publishing.transition(self.publisher, policy, "review")
        publishing.transition(self.owner, policy, "approve")
        Revision.objects.filter(pk=policy.pk).update(topics=["clubs"])
        with self.assertRaises(ValidationError):
            publishing.transition(self.publisher, policy, "publish")
        Revision.objects.filter(pk=policy.pk).update(topics=policy.topics)
        publishing.transition(self.publisher, policy, "publish")

        matches = guest.get("/api/public/posts?topic=course-attendance").json()
        self.assertEqual({post["revision_id"] for post in matches}, {notice.pk, policy.pk})
        matches = guest.get(
            "/api/public/posts?kind=policy&topic=clubs&topic=course-attendance&q=requirements"
        ).json()
        self.assertEqual([post["revision_id"] for post in matches], [policy.pk])
        self.assertEqual(
            {category["id"] for category in matches[0]["topics"]}, {"course-attendance", "attendance"}
        )
        public_notice = next(
            entry
            for entry in guest.get("/api/public/announcements").json()
            if entry["revision_id"] == policy.pk
        )
        self.assertEqual([category["id"] for category in public_notice["topics"]], [topic.slug])
        historical = guest.get(f"/api/public/posts/{self.policy.pk}?revision={self.rev.pk}").json()
        self.assertEqual(historical["topics"], [])
        self.assertIn(
            notice.pk, [post["revision_id"] for post in guest.get("/api/public/posts?kind=general").json()]
        )
        self.assertTrue(
            any(not post["topics"] for post in guest.get("/api/public/posts?kind=general").json())
        )
        self.assertTrue(Recipient.objects.filter(revision=policy, user=self.student).exists())
        self.assertTrue(Recipient.objects.filter(revision=self.rev, user=self.student).exists())

    def test_historical_warning_and_ack_denial(self):
        old = self.policy.revisions.get(number=1)
        result = Client().get(f"/api/public/posts/{self.policy.pk}?revision={old.pk}").json()
        self.assertTrue(result["historical"])
        self.assertEqual(result["current_revision"], self.rev.pk)
        with self.assertRaises(ValidationError):
            post_requests.stamp(self.student, old, "confirm")

    def test_future_policy_keeps_current(self):
        future = publishing.write_revision(
            self.publisher,
            {
                "kind": "policy",
                "title": "New policy",
                "body": "Future body",
                "summary": "Future version",
                "effective_at": timezone.now() + timedelta(days=2),
            },
            self.policy,
        )
        publishing.transition(self.publisher, future, "review")
        publishing.transition(self.owner, future, "approve")
        publishing.transition(self.publisher, future, "publish")
        self.assertEqual(publishing.operative(self.policy).pk, self.rev.pk)
        response = Client().get(f"/api/public/posts/{self.policy.pk}?revision={future.pk}")
        self.assertEqual(response.status_code, 404)

    def test_acknowledgement_idempotent(self):
        first = post_requests.stamp(self.student, self.rev, "confirm")
        second = post_requests.stamp(self.student, self.rev, "confirm")
        self.assertEqual(first.acknowledged_at, second.acknowledged_at)
        self.assertEqual(Recipient.objects.filter(revision=self.rev, user=self.student).count(), 1)

    def test_self_approval_denied_even_owner(self):
        revision = publishing.write_revision(
            self.owner,
            {"kind": "policy", "title": "Owner policy", "body": "Body", "summary": "New"},
            self.policy,
        )
        publishing.transition(self.owner, revision, "review")
        with self.assertRaises(ValidationError):
            publishing.transition(self.owner, revision, "approve")

    def test_approval_fingerprint_detects_change(self):
        revision = publishing.write_revision(
            self.publisher,
            {"kind": "policy", "title": "Policy next", "body": "Body", "summary": "Change"},
            self.policy,
        )
        publishing.transition(self.publisher, revision, "review")
        publishing.transition(self.owner, revision, "approve")
        Revision.objects.filter(pk=revision.pk).update(body="Tampered")
        with self.assertRaises(ValidationError):
            publishing.transition(self.publisher, revision, "publish")

    def test_student_cannot_write_direct_api_or_export(self):
        c = self.client_for(self.student)
        response = c.post(
            "/api/posts",
            {
                "audience": audience(self.area.pk),
                "title": "Bypass",
                "body": "No",
                "summary": "No",
                "kind": "general",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(c.get(f"/api/export/content/{self.rev.pk}").status_code, 403)
        self.assertEqual(c.get("/api/roles").status_code, 403)

    def test_mandatory_overrides_opt_out_publication_retry(self):
        Preference.objects.create(user=self.student, category=self.area.category, inbox=False, email=False)
        r = self.create_revision(mandatory=True, mandatory_reason="Time-sensitive safety update")
        publishing.transition(self.publisher, r, "publish")
        publishing.transition(self.publisher, r, "publish")
        recipient = Recipient.objects.get(revision=r, user=self.student)
        self.assertTrue(recipient.inbox)
        self.assertEqual(Outbox.objects.filter(recipient=recipient).count(), 1)

    def test_optional_respects_preferences(self):
        Preference.objects.create(user=self.student, category=self.area.category, inbox=False, email=False)
        r = self.create_revision()
        publishing.transition(self.publisher, r, "publish")
        recipient = Recipient.objects.get(revision=r, user=self.student)
        self.assertFalse(recipient.inbox)
        self.assertFalse(Outbox.objects.filter(recipient=recipient).exists())

    def test_always_sent_categories_cannot_be_turned_off(self):
        parent = self.area.category
        child = Category.objects.create(
            name="Synthetic inherited", parent=parent, notification_rule="inherit"
        )
        client = Client()
        client.force_login(self.student)

        def save(**changes):
            data = {"category_id": child.pk, "inbox": True, "email": True, **changes}
            return client.post("/api/preferences", data, content_type="application/json").status_code

        Category.objects.filter(pk=parent.pk).update(notification_rule="choice")
        self.assertEqual([save(email=False), save(inbox=False, email=False)], [200, 200])
        self.assertEqual(save(inbox=False), 400)
        Category.objects.filter(pk=parent.pk).update(notification_rule="forced")
        self.assertEqual([save(email=False), save(inbox=False), save()], [400, 400, 200])
        rules = {c["id"]: c["notification_rule"] for c in client.get("/api/session").json()["categories"]}
        self.assertEqual((rules[parent.pk], rules[child.pk]), ("forced", "forced"))

    def test_form_server_validation_receipt_duplicates(self):
        version = FormVersion.objects.first()
        with self.assertRaises(ValidationError):
            forms.submit(self.student, version, {"progress": "Research"})
        with self.assertRaises(ValidationError):
            forms.submit(
                self.student, version, {"project_name": "X", "progress": "Research", "injected": "x"}
            )
        response = forms.submit(self.student, version, {"project_name": "X", "progress": "Research"})
        self.assertIsInstance(response.pk, uuid.UUID)
        with self.assertRaises(ValidationError):
            forms.submit(self.student, version, {"project_name": "Y", "progress": "Research"})
        self.assertEqual(Submission.objects.count(), 1)

    def test_form_schema_rejects_executable_settings(self):
        with self.assertRaises(ValidationError):
            forms.validate_schema(
                {"fields": [{"id": "x", "type": "text", "label": "X", "expression": "fetch(secret)"}]}
            )

    def test_form_closed_or_outside_audience(self):
        version = FormVersion.objects.first()
        with self.assertRaises(ValidationError):
            forms.submit(self.owner, version, {"project_name": "X", "progress": "Research"})
        version.deadline = timezone.now() - timedelta(seconds=1)
        version.save()
        with self.assertRaises(ValidationError):
            forms.submit(self.student, version, {"project_name": "X", "progress": "Research"})

    def test_both_poll_modes_and_duplicate_guard(self):
        for mode in ["anonymous", "identified"]:
            poll = Poll.objects.get(mode=mode)
            polls.vote(self.student, poll, 1)
            with self.assertRaises(ValidationError):
                polls.vote(self.student, poll, 0)
        self.assertEqual(IdentifiedAnswer.objects.get().participation.user, self.student)
        anonymous = AnonymousAnswer.objects.get()
        self.assertEqual(set(f.name for f in AnonymousAnswer._meta.fields), {"id", "poll", "choice"})
        self.assertEqual(anonymous.choice, 1)
        self.assertTrue(polls.aggregate(Poll.objects.get(mode="anonymous"))["suppressed"])

    def test_poll_results_stay_hidden_until_a_student_voted_or_the_poll_closed(self):
        def listed(username, poll):
            self.client.force_login(User.objects.get(username=username))
            found = {p["id"]: p for p in self.client.get("/api/polls").json()}
            return found[poll.pk]

        identified = Poll.objects.get(mode="identified")
        anonymous = Poll.objects.get(mode="anonymous")
        before = listed("student", identified)
        self.assertEqual((before["eligible"], before["voted"], before["results"]), (True, False, None))
        polls.vote(self.student, identified, 1)
        after = listed("student", identified)
        self.assertEqual((after["voted"], after["results"]["counts"]), (True, [0, 1, 0]))
        polls.vote(self.student, anonymous, 1)
        few = listed("student", anonymous)["results"]
        self.assertEqual((few["suppressed"], few["counts"]), (True, []))
        # Another student sees them only when the poll is over.
        other = identified.audience.exclude(pk=self.student.pk).first().username
        self.assertIsNone(listed(other, identified)["results"])
        identified.deadline = timezone.now() - timedelta(minutes=1)
        identified.save()
        self.assertEqual(listed(other, identified)["results"]["total"], 1)

    def test_staff_who_manage_polls_need_the_answers_permission_for_results(self):
        poll = Poll.objects.get(mode="identified")
        polls.vote(self.student, poll, 1)
        self.client.force_login(self.owner)
        found = {p["id"]: p for p in self.client.get("/api/polls").json()}[poll.pk]
        self.assertEqual((found["eligible"], found["results"]["total"]), (False, 1))
        keeper = User.objects.create_user("poll.keeper")
        role = Role.objects.create(name="Poll keeper", rank=1, capabilities=["poll.manage"])
        Assignment.objects.create(
            user=keeper, role=role, scope=poll.area.scope, assigned_by=self.owner, reason="Synthetic"
        )
        self.client.force_login(keeper)
        found = {p["id"]: p for p in self.client.get("/api/polls").json()}[poll.pk]
        self.assertEqual((found["eligible"], found["results"]), (False, None))
        role.capabilities = ["poll.manage", "poll.answers"]
        role.save()
        found = {p["id"]: p for p in self.client.get("/api/polls").json()}[poll.pk]
        self.assertEqual(found["results"]["total"], 1)

    def test_poll_eligibility_and_invalid_choice(self):
        poll = Poll.objects.get(mode="anonymous")
        with self.assertRaises(ValidationError):
            polls.vote(self.owner, poll, 0)
        with self.assertRaises(ValidationError):
            polls.vote(self.student, poll, 99)
        self.assertEqual(Participation.objects.count(), 0)

    def test_roster_preserves_previous_recipient(self):
        student = self.student.student
        old = roster.current_membership(student, timezone.now())
        target = Batch.objects.filter(year__number=3).first()
        operation = roster.prepare(
            self.owner,
            uuid.uuid4(),
            [{"student_id": student.pk, "batch_id": target.pk, "status": "active"}],
            timezone.now(),
        )
        roster.confirm(self.owner, operation)
        roster.confirm(self.owner, operation)
        self.assertEqual(Membership.objects.filter(student=student).count(), 2)
        old.refresh_from_db()
        self.assertIsNotNone(old.ends)
        self.assertEqual(Recipient.objects.get(revision=self.rev, user=self.student).batch_id, old.batch_id)
        self.assertEqual(publishing.audience(Scope.objects.get(batch=target)), {self.student.pk: target.pk})

    def test_role_allow_wins_member_deny_last(self):
        staff = User.objects.create_user(username="scoped-staff")
        scope = self.global_scope
        r1 = Role.objects.create(name="Allows", rank=1, capabilities=["content.write"])
        r2 = Role.objects.create(name="Denies", rank=2, capabilities=[])
        for role in [r1, r2]:
            Assignment.objects.create(
                user=staff, role=role, scope=scope, assigned_by=self.owner, reason="Test"
            )
        Overwrite.objects.create(
            category=self.area.category, scope=scope, role=r1, allows=["content.publish"]
        )
        Overwrite.objects.create(
            category=self.area.category, scope=scope, role=r2, denies=["content.publish"]
        )
        self.assertIn("content.publish", access.resolve(staff, self.area)["permissions"])
        Overwrite.objects.create(
            category=self.area.category, scope=scope, member=staff, denies=["content.publish"]
        )
        self.assertNotIn("content.publish", access.resolve(staff, self.area)["permissions"])

    def test_expired_assignment_and_scoped_write(self):
        staff = User.objects.create_user(username="scoped-staff")
        batch = Batch.objects.first()
        scope = Scope.objects.get(batch=batch)
        area = Area.objects.create(name="Batch messages", category=self.area.category, scope=scope)
        role = Role.objects.create(name="Batch poster", capabilities=["content.write"])
        assignment = Assignment.objects.create(
            user=staff, role=role, scope=scope, assigned_by=self.owner, reason="Test"
        )
        self.assertIn("content.write", access.resolve(staff, area)["permissions"])
        self.assertNotIn("content.write", access.resolve(staff, self.area)["permissions"])
        assignment.ends = timezone.now() - timedelta(seconds=1)
        assignment.save()
        self.assertNotIn("content.write", access.resolve(staff, area)["permissions"])

    def test_login_requires_csrf(self):
        c = Client(enforce_csrf_checks=True)
        self.assertEqual(
            c.post(
                "/api/login", {"username": "student", "password": "anything"}, content_type="application/json"
            ).status_code,
            403,
        )
        c.get("/api/session")
        self.assertEqual(
            c.post(
                "/api/login",
                {"username": "student", "password": "anything"},
                content_type="application/json",
                HTTP_X_CSRFTOKEN=c.cookies["csrftoken"].value,
            ).status_code,
            400,
        )

    def test_private_cache_and_meet_link_not_public(self):
        self.assertIn("no-store", self.client_for(self.student).get("/api/inbox")["Cache-Control"])
        Meeting.objects.create(
            title="Private viva",
            area=self.area,
            audience_keys=["college"],
            organizer=self.owner,
            starts=timezone.now(),
            join_uri="https://meet.google.com/abc-defg-hij",
            status="linked",
        )
        self.assertEqual(Client().get("/api/meetings").status_code, 403)
        listing = self.client_for(self.student).get("/api/meetings").json()
        self.assertNotIn("join_uri", listing[0])

    def test_unscanned_file_is_private_and_blocks_publish(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from portal.files import store, download

        r = self.create_revision()
        upload = store(self.publisher, SimpleUploadedFile("guidance.pdf", b"%PDF-1.4 test"), revision=r)
        self.assertEqual(upload.scan, "quarantined")
        with self.assertRaises(ValidationError):
            publishing.transition(self.publisher, r, "publish")
        with self.assertRaises(PermissionDenied):
            download(self.student, upload)

    def test_email_test_transport_and_retry_idempotence(self):
        call_command("deliver_notifications", verbosity=0)
        count = DeliveryAttempt.objects.count()
        self.assertGreater(count, 0)
        call_command("deliver_notifications", verbosity=0)
        self.assertEqual(DeliveryAttempt.objects.count(), count)

    def test_non_owner_cannot_grant_admin_or_edit_own_role(self):
        role = Role.objects.get(name="Publishing team")
        role.capabilities = ["roles.manage", "roles.assign", "content.write"]
        role.save()
        with self.assertRaises(ValidationError):
            access.save_role(
                self.owner,
                {
                    "scope_id": 1,
                    "name": "Extra owner",
                    "rank": 1,
                    "capabilities": ["portal.owner"],
                    "reason": "Invalid capability",
                },
            )
        with self.assertRaises(PermissionDenied):
            access.save_role(
                self.publisher,
                {
                    "scope_id": 1,
                    "name": "Self-made administrator",
                    "rank": 1,
                    "capabilities": ["administrator"],
                    "reason": "Only the owner may grant Administrator",
                },
            )
        with self.assertRaises(PermissionDenied):
            access.save_role(
                self.publisher,
                {
                    "scope_id": 1,
                    "name": role.name,
                    "rank": 1,
                    "capabilities": ["content.write"],
                    "reason": "Edit own role",
                },
                role.pk,
            )
        with self.assertRaises(PermissionDenied):
            access.assign_role(
                self.publisher,
                {
                    "scope_id": 1,
                    "role_id": role.pk,
                    "user_id": self.publisher.pk,
                    "starts": timezone.now(),
                    "reason": "Self grant",
                },
            )

    def test_anonymous_report_never_returns_individual_answers(self):
        poll = Poll.objects.get(mode="anonymous")
        polls.vote(self.student, poll, 0)
        response = self.client_for(self.owner).get(f"/api/reports/polls/{poll.pk}").json()
        self.assertTrue(any(person["finished"] for person in response["people"]))
        self.assertNotIn("answers", response)
        self.assertTrue(response["results"]["suppressed"])

    def test_replaced_form_version_cannot_receive_new_answers(self):
        from portal.models import FormVersion

        old = FormVersion.objects.first()
        newer = FormVersion.objects.create(
            form=old.form, number=2, schema=old.schema, published=True, deadline=old.deadline
        )
        newer.audience.set(old.audience.all())
        with self.assertRaises(ValidationError):
            forms.submit(self.student, old, {"project_name": "Old version", "progress": "Research"})
        listing = self.client_for(self.student).get("/api/forms").json()
        self.assertEqual([f["version_id"] for f in listing], [newer.pk])

    def test_an_old_form_version_is_not_published_after_a_newer_one(self):
        from portal.models import FormVersion

        first = FormVersion.objects.first()
        same = {"form": first.form, "schema": first.schema, "deadline": first.deadline}
        old, new = (FormVersion.objects.create(**same, number=number) for number in (2, 3))

        def publish(version):
            route = f"/api/forms/{version.pk}/publish"
            return self.client_for(self.owner).post(route, {}, content_type="application/json")

        late = FormVersion.objects.create(**same, number=4)
        self.assertEqual(publish(new).status_code, 200)
        # The older draft could never be published any more, so it went. The later one stays.
        self.assertFalse(FormVersion.objects.filter(pk=old.pk).exists())
        self.assertTrue(FormVersion.objects.filter(pk=late.pk).exists())
        self.assertEqual(publish(old).status_code, 404)
        # One from before this rule.
        old = FormVersion.objects.create(**same, number=2)
        refused = publish(old)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("newer version of this form", refused.json()["detail"][0])
        self.assertEqual(publish(first).status_code, 200)  # published before: this changes nothing

    def test_a_form_draft_can_be_deleted_but_never_what_was_published(self):
        from portal.models import Form, FormVersion

        first = FormVersion.objects.first()
        same = {"schema": first.schema, "deadline": first.deadline}
        draft = FormVersion.objects.create(form=first.form, number=2, **same)
        alone = Form.objects.create(title="Alone", area=first.form.area, author=self.owner)
        only = FormVersion.objects.create(form=alone, number=1, title="Alone", **same)

        def delete(version, user=self.owner):
            route = f"/api/forms/{version.pk}/delete"
            return self.client_for(user).post(route, {}, content_type="application/json").status_code

        self.assertEqual(delete(draft, self.student), 403)
        self.assertEqual((delete(draft), delete(only), delete(first)), (200, 200, 400))
        self.assertEqual(list(first.form.versions.all()), [first])
        self.assertFalse(Form.objects.filter(pk=alone.pk).exists())
        self.assertEqual(Audit.objects.filter(action="form.delete", actor=self.owner).count(), 2)

    def test_the_same_choice_or_question_twice_is_refused(self):
        def field(number, label, options=None):
            kind = {"type": "radio", "options": options} if options else {"type": "text"}
            return {"id": f"q{number}", "label": label, **kind}

        for fields in (
            [field(1, "Coming?", ["Yes", "Yes "])],
            [field(1, "Coming?", ["Not  sure", "not sure"])],
            [field(1, "Your name"), field(2, "your name ")],
        ):
            with self.assertRaises(ValidationError):
                forms.validate_schema({"fields": fields})
        forms.validate_schema({"fields": [field(1, "Coming?", ["Yes", "No"]), field(2, "Why?")]})
        for options in (["Yes", "yes"], ["Yes", "YES ", "No"]):
            with self.assertRaises(ValidationError):
                polls.clean("Coming?", options, "identified")
        self.assertEqual(polls.clean("Coming?", ["Yes ", "No"], "identified")["options"], ["Yes", "No"])

    def test_form_list_marks_the_forms_a_person_is_asked_to_fill_in(self):
        version = FormVersion.objects.first()
        version.audience.set([self.student])
        for user, eligible in [(self.student, True), (self.owner, False)]:
            row = next(
                f for f in self.client_for(user).get("/api/forms").json() if f["version_id"] == version.pk
            )
            self.assertIs(row["eligible"], eligible)

    def test_a_form_says_what_it_is_for_and_when_it_was_posted(self):
        version = FormVersion.objects.first()
        c = self.client_for(self.owner)
        payload = {
            "form_id": version.form_id,
            "title": "Progress check",
            "description": " Tell us how far you are. ",
            "icon": "computer",
            "schema": version.schema,
            "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
        }

        def save(**change):
            return c.post("/api/forms", {**payload, **change}, content_type="application/json")

        for wrong in [{"icon": "rocket"}, {"description": "x" * 501}, {"description": 5}]:
            self.assertEqual(save(**wrong).status_code, 400)
        made = save().json()["version_id"]
        self.assertIsNone(FormVersion.objects.get(pk=made).published_at)
        before = timezone.now()
        c.post(f"/api/forms/{made}/publish", {}, content_type="application/json")
        posted = FormVersion.objects.get(pk=made).published_at
        self.assertGreaterEqual(posted, before)
        # Publishing again changes nothing.
        c.post(f"/api/forms/{made}/publish", {}, content_type="application/json")
        rows = self.client_for(self.student).get("/api/forms").json()
        row = next(f for f in rows if f["version_id"] == made)
        self.assertEqual(
            (row["description"], row["icon"], row["author"], row["published_at"]),
            ("Tell us how far you are.", "computer", version.form.author.get_full_name(), posted.isoformat()),
        )
        plain = save(icon=None, description="").json()["version_id"]
        self.assertEqual(FormVersion.objects.get(pk=plain).icon, "form")

    def test_private_response_upload_never_becomes_public(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from portal.files import store

        version = FormVersion.objects.first()
        upload = store(
            self.student, SimpleUploadedFile("response.pdf", b"%PDF-1.4 private"), form_version=version
        )
        # Simulate scanner outcome to exercise authorization, not scanner integration.
        upload.scan = "clean"
        upload.save()
        self.assertEqual(Client().get(f"/api/files/{upload.pk}").status_code, 403)
        self.assertEqual(self.client_for(self.student2).get(f"/api/files/{upload.pk}").status_code, 403)
        self.assertEqual(self.client_for(self.student).get(f"/api/files/{upload.pk}").status_code, 200)

    def editable_version(self, editable=True):
        version = FormVersion.objects.first()
        version.editable = editable
        version.save()
        return version

    def submit_via_api(self, user, version, answers):
        return self.client_for(user).post(
            f"/api/forms/{version.pk}/submit", {"answers": answers}, content_type="application/json"
        )

    def test_editable_response_is_replaced_until_the_deadline(self):
        import csv
        import io

        version = self.editable_version()
        first = self.submit_via_api(self.student, version, {"project_name": "Draft", "progress": "Research"})
        self.assertEqual(first.status_code, 200)
        second = self.submit_via_api(self.student, version, {"project_name": "Final", "progress": "Research"})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["receipt"], first.json()["receipt"])
        self.assertGreater(second.json()["updated_at"], first.json()["updated_at"])
        self.assertEqual(Submission.objects.filter(version=version).count(), 1)

        mine = next(
            f for f in self.client_for(self.student).get("/api/forms").json() if f["version_id"] == version.pk
        )
        self.assertEqual(mine["answers"], {"project_name": "Final", "progress": "Research"})
        self.assertEqual(mine["updated_at"], second.json()["updated_at"])
        self.assertLess(mine["submitted_at"], mine["updated_at"])
        theirs = next(
            f
            for f in self.client_for(self.student2).get("/api/forms").json()
            if f["version_id"] == version.pk
        )
        self.assertIsNone(theirs["answers"])

        export = self.client_for(self.owner).get(f"/api/export/form/{version.pk}")
        self.assertEqual(export.status_code, 200)
        row = next(
            r
            for r in csv.DictReader(io.StringIO(export.content.decode("utf-8-sig")))
            if r["Username"] == "student"
        )
        self.assertEqual(row["Receipt"], first.json()["receipt"])
        self.assertTrue(row["Sent"] and row["Last changed"])
        self.assertIn("Final", row.values())
        self.assertNotIn("Draft", export.content.decode())

        version.deadline = timezone.now() - timedelta(seconds=1)
        version.save()
        late = self.submit_via_api(self.student, version, {"project_name": "Late", "progress": "Research"})
        self.assertEqual(late.status_code, 400)
        latest = Submission.objects.get(version=version, user=self.student).revisions.latest("at").data
        self.assertEqual(latest["project_name"], "Final")

    def test_answers_sent_elsewhere_are_not_replaced_by_a_page_that_never_showed_them(self):
        version = self.editable_version()

        def send(name, seen):
            return self.client_for(self.student).post(
                f"/api/forms/{version.pk}/submit",
                {"answers": {"project_name": name, "progress": "Research"}, "seen": seen},
                content_type="application/json",
            )

        laptop = send("Laptop", "")
        self.assertEqual(laptop.status_code, 200)
        phone = send("Old draft", "")
        self.assertEqual(phone.status_code, 400)
        self.assertIn("another device", str(phone.json()["detail"]))
        # The same answers again, after a lost connection, are no conflict.
        self.assertEqual(send("Laptop", "").json(), laptop.json())
        changed = send("Changed", laptop.json()["updated_at"])
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(send("Old draft", laptop.json()["updated_at"]).status_code, 400)
        saved = Submission.objects.get(version=version, user=self.student)
        self.assertEqual(saved.revisions.latest("at").data["project_name"], "Changed")

    def test_spaces_and_impossible_dates_are_no_answers(self):
        version = self.editable_version()
        version.schema = {
            "fields": [
                {"id": "why", "type": "text", "label": "Why", "required": True},
                {"id": "born", "type": "date", "label": "Born", "required": False},
            ]
        }
        version.save()
        for answers, words in (
            ({"why": "   "}, "Why is required"),
            ({"why": "x", "born": "0001-01-01"}, "Born: Choose a year from 1900"),
            ({"why": "x", "born": "2026-02-30"}, "Invalid answer for Born"),
        ):
            response = self.submit_via_api(self.student, version, answers)
            self.assertEqual(response.status_code, 400)
            self.assertIn(words, str(response.json()["detail"]))
        self.assertEqual(
            self.submit_via_api(self.student, version, {"why": "x", "born": "1975-05-01"}).status_code, 200
        )

    def test_publishing_a_form_and_opening_a_poll_are_in_the_activity_log(self):
        def post(route, body):
            return self.client_for(self.owner).post(f"/api/{route}", body, content_type="application/json")

        form = {
            "title": "Trip",
            "audience": ["college"],
            "schema": {"fields": [{"id": "why", "type": "text", "label": "Why", "required": True}]},
        }
        refused = post("forms", form)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Choose a deadline", str(refused.json()["detail"]))
        deadline = (timezone.now() + timedelta(days=2)).isoformat()
        version = post("forms", {**form, "deadline": deadline}).json()["version_id"]
        for _ in range(2):  # the second time changes nothing
            self.assertEqual(post(f"forms/{version}/publish", {}).status_code, 200)
        poll = {"title": "Day", "options": ["A", "B"], "mode": "anonymous", "audience": ["college"]}
        poll |= {"deadline": deadline, "operation": str(uuid.uuid4())}
        answers = [post("polls", poll) for _ in range(2)]  # a double click opens one poll
        self.assertEqual([a.status_code for a in answers], [201, 201])
        self.assertEqual(Poll.objects.filter(title="Day").count(), 1)
        for changes in ({"title": "Another day"}, {"operation": None}):
            self.assertEqual(post("polls", {**poll, **changes}).status_code, 400)
        poll = answers[1].json()["id"]
        logged = Audit.objects.filter(actor=self.owner, action__in=["form.publish", "poll.open"])
        self.assertEqual(
            sorted(logged.values_list("action", "target")),
            [("form.publish", str(version)), ("poll.open", str(poll))],
        )

    def test_non_editable_response_cannot_be_changed_through_the_api(self):
        version = self.editable_version(False)
        answers = {"project_name": "Only", "progress": "Research"}
        self.assertEqual(self.submit_via_api(self.student, version, answers).status_code, 200)
        changed = self.submit_via_api(
            self.student, version, {"project_name": "Changed", "progress": "Research"}
        )
        self.assertEqual(changed.status_code, 400)
        self.assertIn("does not allow changes", str(changed.json()["detail"]))
        submission = Submission.objects.get(version=version, user=self.student)
        self.assertEqual(submission.revisions.count(), 1)
        self.assertEqual(submission.revisions.get().data, answers)

    def test_editing_a_response_still_checks_the_audience(self):
        version = self.editable_version()
        forms.submit(self.student, version, {"project_name": "In", "progress": "Research"})
        version.audience.remove(self.student)
        with self.assertRaises(ValidationError):
            forms.submit(self.student, version, {"project_name": "Out", "progress": "Research"})
        self.assertEqual(Submission.objects.get(version=version, user=self.student).revisions.count(), 1)

    def test_new_versions_keep_the_editable_setting_of_earlier_versions(self):
        version = FormVersion.objects.first()
        c = self.client_for(self.owner)
        payload = {
            "form_id": version.form_id,
            "audience": audience(version.form.area_id),
            "title": "Progress check",
            "schema": version.schema,
            "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
        }
        made = []
        for editable in [True, False, True]:
            response = c.post(
                "/api/forms", {**payload, "editable": editable}, content_type="application/json"
            )
            self.assertEqual(response.status_code, 201)
            made.append(response.json()["version_id"])
            self.assertEqual(
                c.post(f"/api/forms/{made[-1]}/publish", {}, content_type="application/json").status_code, 200
            )
        self.assertEqual([FormVersion.objects.get(pk=pk).editable for pk in made], [True, False, True])
        self.assertFalse(FormVersion.objects.get(pk=version.pk).editable)
        workspace = c.get("/api/workspace").json()["forms"]
        self.assertEqual(
            {f["version_id"]: f["editable"] for f in workspace if f["version_id"] in made},
            {made[0]: True, made[1]: False, made[2]: True},
        )

    def test_edited_response_keeps_its_own_upload_but_not_anyone_elses(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from portal.files import store

        base = FormVersion.objects.first()
        version = FormVersion.objects.create(
            form=base.form,
            number=base.form.versions.count() + 1,
            schema={"fields": [{"id": "evidence", "type": "upload", "label": "Evidence", "required": True}]},
            published=True,
            deadline=timezone.now() + timedelta(days=2),
            editable=True,
        )
        version.audience.set([self.student, self.student2])

        def clean_upload(user, name):
            upload = store(user, SimpleUploadedFile(name, b"%PDF-1.4 " + name.encode()), form_version=version)
            upload.scan = "clean"
            upload.save()
            return upload

        mine = clean_upload(self.student, "mine.pdf")
        submission = forms.submit(self.student, version, {"evidence": str(mine.pk)})
        mine.refresh_from_db()
        self.assertEqual(mine.submission, submission)
        forms.submit(self.student, version, {"evidence": str(mine.pk)})
        self.assertEqual(submission.revisions.count(), 1)  # nothing changed, so nothing is kept twice

        replacement = clean_upload(self.student, "replacement.pdf")
        forms.submit(self.student, version, {"evidence": str(replacement.pk)})
        replacement.refresh_from_db()
        self.assertEqual(replacement.submission, submission)

        theirs = clean_upload(self.student2, "theirs.pdf")
        forms.submit(self.student2, version, {"evidence": str(theirs.pk)})
        with self.assertRaises(ValidationError):
            forms.submit(self.student, version, {"evidence": str(theirs.pk)})
        with self.assertRaises(ValidationError):
            forms.submit(self.student2, version, {"evidence": str(mine.pk)})

    def scan_override_setup(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from portal.files import store
        from portal.models import Assignment, Role

        reader = User.objects.create_user(
            username="alerts.reader",
            email="alerts.reader@example.invalid",
            first_name="Ari",
            last_name="Reader",
        )
        alerts = Role.objects.create(name="Scan alerts", rank=1, capabilities=["files.scan.alerts"])
        grant = Assignment.objects.create(
            user=reader, role=alerts, scope=self.global_scope, assigned_by=self.owner, reason="Synthetic"
        )
        bystander = User.objects.create_user(username="no.alerts", email="no.alerts@example.invalid")
        writers = Role.objects.create(name="Writers only", rank=1, capabilities=["content.write"])
        Assignment.objects.create(
            user=bystander, role=writers, scope=self.global_scope, assigned_by=self.owner, reason="Synthetic"
        )
        revision = publishing.write_revision(
            self.owner,
            {
                "area": self.area,
                "kind": "general",
                "title": "Exam hall notice",
                "body": "Read the attached plan.",
                "summary": "Override test",
            },
        )
        upload = store(
            self.owner,
            SimpleUploadedFile("hall-plan.pdf", b"%PDF-1.4 synthetic hall plan"),
            revision=revision,
            scan_override_reason="Scanner offline during the exam briefing",
        )
        return reader, grant, bystander, revision, upload

    def test_scan_override_publication_queues_one_alert_per_holder(self):
        from portal.models import ScanOverrideAlert

        reader, _, bystander, revision, _ = self.scan_override_setup()
        recipients_before = Recipient.objects.count()
        publishing.transition(self.owner, revision, "publish")
        alerts = ScanOverrideAlert.objects.filter(revision=revision)
        holders = {a.user for a in alerts}
        self.assertIn(reader, holders)
        self.assertIn(self.owner, holders)
        self.assertNotIn(bystander, holders)
        self.assertNotIn(self.student, holders)
        self.assertTrue(all(access.has_global(user, "files.scan.alerts") for user in holders))
        self.assertTrue(all(a.published_by == self.owner for a in alerts))
        self.assertFalse(Recipient.objects.filter(revision=revision, user__in=[reader, bystander]).exists())
        self.assertGreater(Recipient.objects.count(), recipients_before)

        count = alerts.count()
        publishing.transition(self.owner, revision, "publish")
        publishing.queue_scan_alerts(revision, self.owner)
        self.assertEqual(ScanOverrideAlert.objects.filter(revision=revision).count(), count)

        clean = self.create_revision(title="Ordinary notice")
        publishing.transition(self.publisher, clean, "publish")
        self.assertFalse(ScanOverrideAlert.objects.filter(revision=clean).exists())
        entry = next(e for e in access.CATALOGUE if e["key"] == "files.scan.alerts")
        self.assertTrue(entry["global_only"])
        self.assertEqual(entry["label"], "Receive scan override alerts")

    def test_scan_override_alert_email_names_the_decision_without_the_file(self):
        from django.core import mail
        from portal.models import ScanOverrideAlert

        reader, _, _, revision, upload = self.scan_override_setup()
        publishing.transition(self.owner, revision, "publish")
        mail.outbox.clear()
        call_command("deliver_notifications", verbosity=0)
        message = next(m for m in mail.outbox if m.to == [reader.email])
        self.assertEqual(message.subject, "Scan override published: Exam hall notice")
        body = message.body
        for expected in (
            "hall-plan.pdf",
            "Scanner offline during the exam briefing",
            f"Published by: {self.owner.get_full_name() or self.owner.username} ({self.owner.username})",
            f"Audience: {self.area.name} · {self.area.scope.name}",
            f"/announcements?post={revision.item_id}",
        ):
            self.assertIn(expected, body)
        self.assertEqual(message.attachments, [])
        self.assertNotIn("/api/files", body)
        self.assertNotIn(str(upload.pk), body)
        self.assertNotIn("synthetic hall plan", body)
        alert = ScanOverrideAlert.objects.get(revision=revision, user=reader)
        self.assertEqual(alert.status, "sent")
        self.assertIsNotNone(alert.sent_at)
        self.assertFalse(
            any(m.to == [self.student.email] and "Scan override" in m.subject for m in mail.outbox)
        )

    def test_scan_override_alert_skips_former_holders_and_retries_failures(self):
        from unittest import mock
        from django.core import mail
        from portal.models import ScanOverrideAlert

        reader, grant, _, revision, _ = self.scan_override_setup()
        publishing.transition(self.owner, revision, "publish")
        grant.revoked_at = timezone.now()
        grant.save()
        with mock.patch(
            "portal.management.commands.deliver_notifications.send_mail", side_effect=OSError("down")
        ):
            call_command("deliver_notifications", verbosity=0)
        skipped = ScanOverrideAlert.objects.get(revision=revision, user=reader)
        self.assertEqual(skipped.status, "skipped")
        self.assertIn("no longer holds", skipped.error)
        failed = ScanOverrideAlert.objects.get(revision=revision, user=self.owner)
        self.assertEqual((failed.status, failed.attempts), ("retry", 1))
        self.assertGreater(failed.next_attempt, timezone.now())
        self.assertIn("transport failed", failed.error)

        ScanOverrideAlert.objects.filter(pk=failed.pk).update(next_attempt=timezone.now())
        mail.outbox.clear()
        call_command("deliver_notifications", verbosity=0)
        failed.refresh_from_db()
        self.assertEqual((failed.status, failed.attempts), ("sent", 2))
        self.assertFalse(any(m.to == [reader.email] for m in mail.outbox))

    def test_category_rules_exemption_and_weekly_reminders(self):
        c = self.client_for(self.owner)
        self.assertEqual(
            c.post(
                "/api/notification-rules",
                {"category_id": self.area.category_id, "rule": "optional", "reason": "Local test"},
                content_type="application/json",
            ).status_code,
            200,
        )
        recipient = Recipient.objects.get(revision=self.rev, user=self.student)
        self.assertEqual(
            c.post(
                "/api/recipient-exemption",
                {"recipient_id": recipient.pk, "reason": "Equivalent requirement completed"},
                content_type="application/json",
            ).status_code,
            200,
        )
        later = timezone.now() + timedelta(days=8)
        with patch("django.utils.timezone.now", return_value=later):
            call_command("queue_reminders", verbosity=0)
        count = Outbox.objects.filter(reason__startswith="reminder:").count()
        self.assertEqual(count, 1)
        with patch("django.utils.timezone.now", return_value=later):
            call_command("queue_reminders", verbosity=0)
        self.assertEqual(Outbox.objects.filter(reason__startswith="reminder:").count(), count)

    def test_timetable_notices_follow_the_current_batch(self):
        batches = [Membership.objects.get(student__user=u).batch for u in (self.student, self.student2)]
        own, other = (ContentItem.objects.get(kind="timetable", area__scope__batch=b) for b in batches)
        new = publishing.operative(own)
        guest = self.client_for()
        student = self.client_for(self.student)
        student2 = self.client_for(self.student2)
        self.assertEqual(guest.get(f"/api/public/posts/{own.pk}").status_code, 404)
        self.assertEqual(guest.get("/api/public/posts?kind=timetable").json(), [])
        self.assertEqual(student.get(f"/api/public/posts/{own.pk}").status_code, 200)
        self.assertEqual(student.get(f"/api/public/posts/{other.pk}").status_code, 404)
        self.assertEqual(student2.get(f"/api/public/posts/{own.pk}?revision={new.pk}").status_code, 404)
        self.assertEqual(self.client_for(self.publisher).get(f"/api/public/posts/{own.pk}").status_code, 200)
        self.assertEqual(
            guest.post(
                f"/api/public/revisions/{new.pk}/view", {}, content_type="application/json"
            ).status_code,
            404,
        )

        now = timezone.now()
        membership = Membership.objects.get(student__user=self.student)
        membership.ends = now
        membership.save(update_fields=["ends"])
        Membership.objects.create(student=membership.student, batch=batches[1], starts=now)
        self.assertEqual(student.get(f"/api/public/posts/{own.pk}").status_code, 404)
        self.assertEqual(student.get(f"/api/public/posts/{other.pk}").status_code, 200)
        self.assertFalse(any(p["kind"] == "timetable" for p in student.get("/api/inbox").json()))
        call_command("deliver_notifications", verbosity=0)
        self.assertEqual(
            Outbox.objects.get(recipient__user=self.student, recipient__revision=new).status, "skipped"
        )

    def test_timetable_capability_does_not_allow_general_announcements(self):
        staff = User.objects.create_user(username="scoped-staff")
        role = Role.objects.create(
            name="Timetable editor", capabilities=["content.timetable.write", "content.timetable.publish"]
        )
        Assignment.objects.create(
            user=staff,
            role=role,
            scope=self.global_scope,
            assigned_by=self.owner,
            reason="Limited timetable responsibility",
        )
        c = self.client_for(staff)
        body = {
            "audience": audience(self.area.pk),
            "title": "Schedule update",
            "body": "Classes at 9 AM.",
            "summary": "Schedule",
            "kind": "timetable",
        }
        item = ContentItem.objects.filter(kind="timetable").first()
        for refused in (
            {**body, "audience": item.audience_keys},
            {**body, "item_id": item.pk},
            {**body, "item_id": item.pk, "kind": "general"},
        ):
            response = c.post("/api/posts", refused, content_type="application/json")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(item.revisions.count(), 1)
        self.assertEqual(
            c.post("/api/posts", {**body, "kind": "general"}, content_type="application/json").status_code,
            403,
        )

    def test_assignment_revocation_removes_permissions_without_erasing_history(self):
        assignment = Assignment.objects.get(user=self.publisher)
        self.assertTrue(access.content_allowed(self.publisher, "write", self.area, "general"))
        access.revoke_assignment(self.owner, assignment, "Responsibility changed")
        access.revoke_assignment(self.owner, assignment, "Retry")
        self.assertFalse(access.content_allowed(self.publisher, "write", self.area, "general"))
        self.assertTrue(Assignment.objects.filter(pk=assignment.pk).exists())
        response = self.client_for(self.owner).get("/api/roles").json()
        history = {a["id"]: a for a in response["assignments"]}
        self.assertEqual(history[assignment.pk]["status"], "removed")
        self.assertEqual(response["roles"][0]["members"], 0)

    def test_form_titles_are_saved_per_version(self):
        version = FormVersion.objects.first()
        new_title = "Revised checkpoint request"
        response = self.client_for(self.owner).post(
            "/api/forms",
            {
                "form_id": version.form_id,
                "audience": audience(version.form.area_id),
                "title": new_title,
                "schema": version.schema,
                "deadline": version.deadline.isoformat(),
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        revised = FormVersion.objects.get(pk=response.json()["version_id"])
        self.assertEqual(revised.title, new_title)
        from portal.api import form_rows

        self.assertEqual(form_rows([revised], self.student)[0]["title"], new_title)
        self.assertNotEqual(form_rows([version], self.student)[0]["title"], new_title)

    def test_category_unsync_cannot_bypass_member_denial(self):
        role = Role.objects.create(
            name="Scoped overwrite manager", rank=1, capabilities=["overwrites.manage", "content.write"]
        )
        Assignment.objects.create(
            user=self.student,
            role=role,
            scope=self.global_scope,
            assigned_by=self.owner,
            reason="Synthetic delegation test",
        )
        Overwrite.objects.create(
            category=self.area.category,
            scope=self.global_scope,
            member=self.student,
            denies=["content.write"],
        )
        self.assertFalse(access.content_allowed(self.student, "write", self.area, "general"))
        response = self.client_for(self.student).post(
            "/api/area-sync",
            {"area_id": self.area.pk, "synced": False, "reason": "Attempt to remove category restriction"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.area.refresh_from_db()
        self.assertTrue(self.area.synced)
        self.assertFalse(access.content_allowed(self.student, "write", self.area, "general"))

        owner_response = self.client_for(self.owner).post(
            "/api/area-sync",
            {
                "area_id": self.area.pk,
                "synced": False,
                "reason": "Create independent settings without dropping existing restrictions",
            },
            content_type="application/json",
        )
        self.assertEqual(owner_response.status_code, 200)
        self.area.refresh_from_db()
        self.assertFalse(self.area.synced)
        self.assertFalse(access.content_allowed(self.student, "write", self.area, "general"))


@override_settings(DEBUG=True)
class QueryCountTests(TestCase):
    """Feeds, inbox, workspace and reports run as many queries for much content as for a little."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.publisher = User.objects.get(username="publisher")
        cls.student = User.objects.get(username="student")
        batch = Membership.objects.get(student__user=cls.student).batch
        year = Scope.objects.get(year=batch.year, batch=None, offering=None)
        cls.batch, cls.year = batch, year
        # A role on one year has to compare its scope with every subject offering.
        cls.writer = User.objects.create_user(username="year.writer", email="year.writer@example.invalid")
        role = Role.objects.create(
            name="Year writer", rank=1, capabilities=["content.write", "content.reports", "form.manage"]
        )
        Assignment.objects.create(
            user=cls.writer, role=role, scope=year, assigned_by=cls.owner, reason="Synthetic"
        )

    def setUp(self):
        self.serial = 0

    def fill(self, rounds):
        now = timezone.now()
        subject_category = Category.objects.get(name="Academics")
        for _ in range(rounds):
            self.serial += 1
            n = self.serial
            offering = academic.create_offering(
                self.owner,
                {
                    "subject": Subject.objects.create(code=f"QRY{n}", name=f"Query {n}"),
                    "period": self.batch.period,
                    "batches": [self.batch],
                },
            )
            offered = Area.objects.get(scope__offering=offering, category=subject_category)
            topic = AnnouncementTopic.objects.create(slug=f"query-{n}", label=f"Query {n}", usage="both")
            for kind, area in [
                ("general", Area.objects.get(scope=self.year, category__name="General")),
                ("exam", Area.objects.get(scope=self.year, category__name="Examinations")),
                ("policy", Area.objects.get(scope_id=1, category__name="Policies")),
                ("subject", offered),
            ]:
                item = ContentItem.objects.create(title=f"{kind} {n}", kind=kind, area=area)
                for number, state, starts in [
                    (1, "published", now - timedelta(hours=2)),
                    (2, "published", now - timedelta(hours=1)),
                    (3, "published", now + timedelta(days=1)),
                    (4, "draft", now),
                ]:
                    revision = Revision.objects.create(
                        item=item,
                        number=number,
                        title=f"{kind} {n} v{number}",
                        body="Body",
                        summary="Summary",
                        topics=[topic.slug] if kind in {"general", "policy"} else [],
                        state=state,
                        author=self.publisher,
                        acknowledgement=True,
                        announce=state == "published",
                        effective_at=starts,
                        published_at=now if state == "published" else None,
                    )
                    Upload.objects.create(
                        revision=revision,
                        owner=self.owner,
                        filename="a.pdf",
                        mime="application/pdf",
                        size=1,
                        digest="0" * 64,
                    )
                    if state == "published":
                        recipient = Recipient.objects.create(revision=revision, user=self.student)
                        Outbox.objects.create(recipient=recipient, status="failed")
            form = Form.objects.create(title=f"Form {n}", area=offered, author=self.owner)
            version = FormVersion.objects.create(
                form=form,
                number=1,
                title=form.title,
                deadline=now + timedelta(days=1),
                published=True,
                schema={"fields": [{"id": "a", "label": "A", "type": "text", "required": True}]},
            )
            version.audience.add(self.student)
            for person in (self.owner, self.publisher, self.writer):
                submission = Submission.objects.create(version=version, user=person)
                submission.revisions.create(data={"a": "Answer"})
            for mode in ("anonymous", "identified"):
                poll = Poll.objects.create(
                    title=f"{mode} {n}",
                    area=offered,
                    author=self.owner,
                    mode=mode,
                    options=["Yes", "No"],
                    opened=True,
                    deadline=now + timedelta(days=1),
                )
                poll.audience.add(self.student)
                polls.vote(self.student, poll, 1)
            meeting = Meeting.objects.create(
                title=f"Meeting {n}",
                area=offered,
                organizer=self.owner,
                starts=now + timedelta(days=1),
                audience_snapshotted=True,
            )
            meeting.audience.add(self.student)
            Conference.objects.create(meeting=meeting, resource=f"conference-{n}")
            MeetJob.objects.create(meeting=meeting, actor=self.owner, kind="discover")
            invited = User.objects.create_user(username=f"invited.{n}")
            AccountSecurity.objects.create(user=invited, must_change_password=True)
            AccountMail.objects.create(user=invited, purpose="invite", credential_stamp="x")

    def read(self, user, route):
        client = Client()
        if user:
            client.force_login(user)
        with CaptureQueriesContext(connection) as queries:
            response = client.get(f"/api/{route}")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        lists = (
            [data] if isinstance(data, list) else [v for v in data.values() if isinstance(v, (list, dict))]
        )
        return len(queries), sum(map(len, lists))

    def test_query_counts_do_not_grow_with_content(self):
        viewers = {
            "public/posts": [None, self.student],
            "public/announcements": [None, self.student],
            "inbox": [self.student],
            "workspace": [self.owner, self.publisher, self.writer],
            "reports/posts": [self.owner, self.publisher, self.writer],
            "forms": [self.student, self.owner, self.writer],
            "polls": [self.student, self.owner],
            "meetings": [self.student, self.owner],
            "academic": [self.owner],
            "onboarding": [self.owner],
            "management/deliveries?status=failed": [self.owner],
        }
        pairs = [(user, route) for route, users in viewers.items() for user in users]
        self.fill(2)
        before = [self.read(*pair) for pair in pairs]
        self.fill(5)
        for (user, route), (queries, rows) in zip(pairs, before):
            with self.subTest(route=route, user=str(user)):
                now_queries, now_rows = self.read(user, route)
                self.assertGreater(now_rows, rows)
                self.assertEqual(now_queries, queries)

    def test_batched_rows_match_single_rows_and_each_viewers_access(self):
        self.fill(2)
        workspace = self.client_get(self.writer, "workspace")
        for row in workspace["published"] + workspace["drafts"]:
            area = Area.objects.get(pk=row["area_id"])
            self.assertTrue(access.content_allowed(self.writer, "write", area, row["kind"]))
        self.assertNotIn("policy", {row["kind"] for row in workspace["published"]})
        self.assertIn("subject", {row["kind"] for row in workspace["published"]})
        exam = [r for r in workspace["published"] if r["title"] == "exam 1 v2"][0]
        self.assertEqual([h["number"] for h in exam["history"]], [2, 1])
        self.assertEqual((exam["historical"], len(exam["attachments"])), (False, 1))
        later = [r for r in workspace["published"] if r["title"] == "exam 1 v3"][0]
        self.assertEqual((later["upcoming"], later["current_revision"]), (True, exam["revision_id"]))

        Recipient.objects.filter(revision_id=exam["revision_id"]).update(acknowledged_at=timezone.now())
        report = {r["revision_id"]: r for r in self.client_get(self.writer, "reports/posts")}
        row = report[exam["revision_id"]]
        self.assertEqual([row[k] for k in ("sent", "opened", "done", "missing")], [1, 0, 1, 0])
        self.assertNotIn(later["revision_id"], report)
        mine = {r["revision_id"]: r for r in self.client_get(self.student, "public/posts")}
        guest = {r["revision_id"]: r for r in self.client_get(None, "public/posts")}
        self.assertEqual(
            [(r["kind"], r["done"]) for r in mine[exam["revision_id"]]["requests"]], [("confirm", True)]
        )
        self.assertFalse(guest[exam["revision_id"]]["eligible"])

    def test_a_post_goes_to_more_students_with_as_many_queries(self):
        """Everyone in the college gets the same few queries, whatever the size of the college."""

        def publish(students):
            item = ContentItem.objects.create(
                title="To everyone",
                kind="general",
                area=Area.objects.get(scope_id=1, category__name="General"),
            )
            revision = Revision.objects.create(
                item=item,
                number=1,
                title="To everyone",
                body="Body",
                author=self.publisher,
                state="published",
            )
            with CaptureQueriesContext(connection) as queries:
                publishing.send_out(revision, {user.pk: None for user in students})
            self.assertEqual(Outbox.objects.filter(recipient__revision=revision).count(), len(students) - 1)
            hidden = Recipient.objects.get(revision=revision, user=self.student)
            self.assertFalse(hidden.inbox)
            return len(queries)

        people = [
            User.objects.create_user(username=f"many.{n}", email=f"m{n}@example.invalid") for n in range(12)
        ]
        Preference.objects.update_or_create(
            user=self.student,
            category=Category.objects.get(name="General"),
            defaults={"inbox": False, "email": False},
        )
        self.assertEqual(publish([self.student, *people[:2]]), publish([self.student, *people]))

    def test_deliveries_come_one_page_at_a_time(self):
        self.fill(1)
        recipient = Recipient.objects.first()
        Outbox.objects.all().delete()
        Outbox.objects.bulk_create(
            Outbox(recipient=recipient, reason=f"r{n}", status="failed" if n % 2 else "sent")
            for n in range(250)
        )
        newest = list(Outbox.objects.order_by("-pk").values_list("pk", flat=True))
        first = self.client_get(self.owner, "management/deliveries")
        self.assertEqual(([row["id"] for row in first["rows"]], first["more"]), (newest[:100], True))
        last = self.client_get(self.owner, f"management/deliveries?before={newest[199]}")
        self.assertEqual(([row["id"] for row in last["rows"]], last["more"]), (newest[200:], False))
        failed = self.client_get(self.owner, "management/deliveries?status=failed")
        self.assertEqual({row["status"] for row in failed["rows"]}, {"failed"})
        client = Client()
        client.force_login(self.owner)
        for wrong in ("status=lost", "before=x", "before=-1"):
            self.assertEqual(client.get(f"/api/management/deliveries?{wrong}").status_code, 400, wrong)

    def client_get(self, user, route):
        client = Client()
        if user:
            client.force_login(user)
        return client.get(f"/api/{route}").json()

    def test_batched_permissions_match_checking_each_scope_alone(self):
        batch, period = self.batch, self.batch.period
        other = Batch.objects.exclude(year=batch.year).first()
        lab = LabGroup.objects.create(batch=batch, name="Resolver lab")
        third = StudyYear.objects.get(number=3)
        for index, taught in enumerate(
            [
                {"years": [batch.year]},
                {"years": [batch.year, third]},
                {"batches": [batch]},
                {"labs": [lab]},
                {"batches": [batch, other]},
            ]
        ):
            subject = Subject.objects.create(code=f"RES{index}", name=f"Resolver {index}")
            academic.create_offering(self.owner, {"subject": subject, "period": period, **taught})
        Scope.objects.create(name="Period", period=period)
        resolver = access.Resolver(self.writer)
        scopes = list(Scope.objects.all())
        for outer in scopes:
            for inner in scopes:
                with self.subTest(outer=outer.name, inner=inner.name):
                    self.assertEqual(resolver.contains(outer, inner), access.contains(outer, inner))
        for area in Area.objects.select_related("scope__batch"):
            for user in (self.writer, self.publisher, self.owner, self.student):
                for action in ("write", "reports", "export"):
                    self.assertEqual(
                        access.Resolver(user).content_allowed(action, area, "exam"),
                        access.content_allowed(user, action, area, "exam"),
                    )

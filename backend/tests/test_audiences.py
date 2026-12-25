"""Who receives content: one audience tree per kind, validated and resolved by Django."""

import uuid
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from portal import academic, audiences, publishing
from portal.models import (
    AdmissionCohort,
    Area,
    Assignment,
    Batch,
    ContentItem,
    FormVersion,
    LabGroup,
    Meeting,
    Membership,
    Poll,
    Recipient,
    Revision,
    Role,
    Scope,
    Student,
    Subject,
)


def keys(nodes):
    found = []
    for node in nodes:
        if node["key"]:
            found.append(node["key"])
        found.extend(keys(node["children"]))
    return found


@override_settings(DEBUG=True)
class AudienceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.publisher = User.objects.get(username="publisher")
        cls.student = User.objects.get(username="student")
        cls.student2 = User.objects.get(username="student2")
        cls.batch_a = Membership.objects.get(student__user=cls.student).batch
        cls.batch_b = Membership.objects.get(student__user=cls.student2).batch
        cls.enigma = LabGroup.objects.create(batch=cls.batch_a, name="Enigma")
        cls.lambda_lab = LabGroup.objects.create(batch=cls.batch_a, name="Lambda")
        cohort = AdmissionCohort.objects.first()
        cls.in_enigma, cls.in_lambda = [], []
        for index, lab in enumerate([cls.enigma, cls.enigma, cls.lambda_lab]):
            user = User.objects.create_user(
                username=f"audience-student-{index}", email=f"a{index}@example.invalid"
            )
            student = Student.objects.create(user=user, registration=f"AUD-{index}", admission_cohort=cohort)
            Membership.objects.create(
                student=student, batch=cls.batch_a, lab_group=lab, starts=timezone.now() - timedelta(days=5)
            )
            (cls.in_enigma if lab == cls.enigma else cls.in_lambda).append(user)
        period = cls.batch_a.period
        cls.lab_offering = academic.create_offering(
            cls.owner,
            {
                "subject": Subject.objects.create(code="AUD205", name="Audience Lab"),
                "period": period,
                "labs": [cls.enigma, cls.lambda_lab],
            },
        )
        cls.batch_offering = academic.create_offering(
            cls.owner,
            {
                "subject": Subject.objects.create(code="AUD201", name="Audience Structures"),
                "period": period,
                "batches": [cls.batch_a, cls.batch_b],
            },
        )

    def post(self, user, route, data):
        client = Client()
        client.force_login(user)
        return client.post(f"/api/{route}", data, content_type="application/json")

    def get(self, user, route):
        client = Client()
        client.force_login(user)
        return client.get(f"/api/{route}")

    def news(self, **extra):
        return {"kind": "general", "title": "Audience test", "body": "Body", "summary": "Test", **extra}

    # Trees ---------------------------------------------------------------------------------------

    def test_each_kind_offers_only_its_own_audiences(self):
        subject = keys(audiences.tree(self.owner, "subject"))
        self.assertIn(f"offering:{self.lab_offering.pk}", subject)
        self.assertIn(f"offering:{self.lab_offering.pk}/lab:{self.enigma.pk}", subject)
        self.assertIn(f"offering:{self.batch_offering.pk}/batch:{self.batch_b.pk}", subject)
        self.assertTrue(all(k.startswith("offering:") for k in subject))

        exam = keys(audiences.tree(self.owner, "exam"))
        self.assertIn("college", exam)
        self.assertIn(f"year:{self.batch_a.year_id}", exam)
        self.assertIn(f"lab:{self.enigma.pk}", exam)
        self.assertFalse(any(k.startswith("offering:") for k in exam))

        form = keys(audiences.tree(self.owner, "form"))
        self.assertIn("college", form)
        self.assertIn(f"offering:{self.lab_offering.pk}", form)

        with self.assertRaisesMessage(ValidationError, "Unknown audience kind"):
            audiences.tree(self.owner, "timetable")  # Timetables name their own batches.

        self.assertEqual(audiences.tree(self.student, "general"), [])

    def test_reading_tree_is_public_and_complete_without_counts(self):
        response = Client().get("/api/public/audiences")
        self.assertEqual(response.status_code, 200)
        tree = response.json()
        found = keys(tree)
        self.assertEqual(len(found), len(set(found)))
        self.assertEqual(set(found), set(audiences.Catalogue().targets))
        self.assertEqual([n["label"] for n in tree], ["College-wide", "Subjects"])
        self.assertEqual(set(tree[0]), {"key", "label", "summary", "children"})
        self.assertNotIn("area_audience", Client().get("/api/public/posts").json()[0])

    def scope_nodes(self, nodes, parent=""):
        for node in nodes:
            yield parent, node
            yield from self.scope_nodes(node["children"], node["label"])

    def test_scope_tree_lists_each_scope_once_under_its_parent(self):
        year = self.batch_a.year
        later = academic.create_period(
            self.owner, {"name": "2027–28", "starts": date(2027, 7, 1), "ends": date(2028, 6, 30)}
        )
        upcoming = academic.create_batch(self.owner, {"name": "A", "year": year, "period": later})
        tree = audiences.scope_tree({pk: ["General"] for pk in Scope.objects.values_list("pk", flat=True)})
        self.assertEqual([n["label"] for n in tree], ["College-wide"])
        rows = list(self.scope_nodes(tree))
        ids = [n["id"] for _, n in rows if n["id"]]
        self.assertEqual(sorted(ids), sorted(Scope.objects.values_list("pk", flat=True)))

        def siblings(node):
            labels = [c["label"] for c in node["children"]]
            self.assertEqual(len(labels), len(set(labels)), labels)
            for child in node["children"]:
                self.assertNotEqual(child["label"], node["label"])
                siblings(child)

        siblings(tree[0])
        by_id = {n["id"]: (parent, n) for parent, n in rows if n["id"]}
        name = f"Year {year.number}"
        parent, node = by_id[Scope.objects.get(batch=self.batch_a).pk]
        self.assertEqual((parent, node["label"]), (name, f"Batch {self.batch_a.name}"))
        self.assertEqual(
            [(c["id"], c["label"]) for c in node["children"]], [(None, "Enigma"), (None, "Lambda")]
        )
        parent, node = by_id[Scope.objects.get(batch=upcoming).pk]
        self.assertEqual((parent, node["label"]), (name, "Batch A · 2027–28"))
        parent, node = by_id[Scope.objects.get(offering=self.lab_offering).pk]
        self.assertEqual((parent, node["summary"]), ("Subjects", "AUD205 · Audience Lab"))

        batch_only = Scope.objects.get(batch=self.batch_a).pk
        pruned = list(self.scope_nodes(audiences.scope_tree({batch_only: ["Examinations"]})))
        self.assertEqual([n["id"] for _, n in pruned if n["id"]], [batch_only])
        self.assertEqual(
            [n["label"] for _, n in pruned][:3], ["College-wide", name, f"Batch {self.batch_a.name}"]
        )

    def test_counts_match_recipients(self):
        tree = audiences.tree(self.owner, "subject")
        lab = next(n for n in tree if n["key"] == f"offering:{self.lab_offering.pk}")
        self.assertEqual(lab["count"], len(self.in_enigma) + len(self.in_lambda))
        response = self.get(
            self.owner,
            f"audiences/count?kind=subject&key=offering:{self.lab_offering.pk}/lab:{self.enigma.pk}",
        )
        self.assertEqual(response.json(), {"count": len(self.in_enigma)})
        self.assertEqual(self.get(self.student, "audiences/count?kind=general&key=college").status_code, 403)

    def test_batch_writer_sees_and_uses_only_their_batch(self):
        writer = User.objects.create_user(username="audience-batch-writer")
        role = Role.objects.create(name="Audience batch writer", capabilities=["content.write"])
        Assignment.objects.create(
            user=writer,
            role=role,
            scope=Scope.objects.get(batch=self.batch_a),
            assigned_by=self.owner,
            reason="Test",
        )
        offered = keys(audiences.tree(writer, "general"))
        self.assertEqual(
            set(offered), {f"batch:{self.batch_a.pk}", f"lab:{self.enigma.pk}", f"lab:{self.lambda_lab.pk}"}
        )
        self.assertEqual(self.post(writer, "posts", self.news(audience=["college"])).status_code, 403)
        self.assertEqual(
            self.post(writer, "posts", self.news(audience=[f"batch:{self.batch_b.pk}"])).status_code, 403
        )
        response = self.post(
            writer, "posts", self.news(audience=[f"lab:{self.enigma.pk}", f"lab:{self.lambda_lab.pk}"])
        )
        self.assertEqual(response.status_code, 201)
        item = ContentItem.objects.get(pk=response.json()["id"])
        self.assertEqual(item.area.scope.batch_id, self.batch_a.pk)  # Filed at the narrowest covering scope.

    # Validation ----------------------------------------------------------------------------------

    def test_audience_is_required_and_must_come_from_the_kind_tree(self):
        for bad in (None, [], ["nowhere"], "college", [f"offering:{self.lab_offering.pk}"]):
            with self.subTest(audience=bad):
                response = self.post(self.publisher, "posts", self.news(audience=bad))
                self.assertEqual(response.status_code, 400)
        subject = {**self.news(audience=["college"]), "kind": "subject"}
        self.assertEqual(self.post(self.publisher, "posts", subject).status_code, 400)
        self.assertFalse(ContentItem.objects.filter(title="Audience test").exists())

    def test_children_of_a_chosen_parent_are_collapsed(self):
        chosen = audiences.plan(
            self.owner,
            "general",
            [f"lab:{self.enigma.pk}", f"batch:{self.batch_a.pk}", f"year:{self.batch_a.year_id}"],
        )
        self.assertEqual(chosen.keys, [f"year:{self.batch_a.year_id}"])
        self.assertEqual(
            audiences.plan(self.owner, "general", ["college", f"batch:{self.batch_b.pk}"]).keys, ["college"]
        )

    def test_revision_keeps_its_post_audience(self):
        response = self.post(self.publisher, "posts", self.news(audience=[f"batch:{self.batch_b.pk}"]))
        item_id = response.json()["id"]
        change = self.news(item_id=item_id, audience=["college"])
        self.assertEqual(self.post(self.publisher, "posts", change).status_code, 400)
        same = self.news(item_id=item_id)
        self.assertEqual(self.post(self.publisher, "posts", same).status_code, 201)

    # Recipients ----------------------------------------------------------------------------------

    def test_subject_update_reaches_exactly_the_chosen_lab_group(self):
        response = self.post(
            self.publisher,
            "posts",
            {
                **self.news(audience=[f"offering:{self.lab_offering.pk}/lab:{self.enigma.pk}"]),
                "kind": "subject",
            },
        )
        self.assertEqual(response.status_code, 201)
        revision = publishing.Revision.objects.get(pk=response.json()["revision_id"])
        self.assertEqual(revision.item.area.scope.offering_id, self.lab_offering.pk)
        publishing.transition(self.publisher, revision, "publish")
        reached = set(Recipient.objects.filter(revision=revision).values_list("user_id", flat=True))
        self.assertEqual(reached, {u.pk for u in self.in_enigma})
        self.assertIn("AUD205", revision.item.audience_label)

    def test_several_batches_reach_each_student_once(self):
        response = self.post(
            self.publisher,
            "posts",
            {
                **self.news(
                    audience=[f"batch:{self.batch_a.pk}", f"batch:{self.batch_b.pk}", f"lab:{self.enigma.pk}"]
                ),
                "kind": "exam",
            },
        )
        revision = publishing.Revision.objects.get(pk=response.json()["revision_id"])
        publishing.transition(self.publisher, revision, "publish")
        reached = list(Recipient.objects.filter(revision=revision).values_list("user_id", flat=True))
        expected = {self.student.pk, self.student2.pk, *(u.pk for u in self.in_enigma + self.in_lambda)}
        self.assertEqual(sorted(reached), sorted(expected))
        self.assertEqual(revision.item.area.category.name, "Examinations")

    def test_a_draft_for_last_years_batches_is_not_published_to_nobody(self):
        values = {"kind": "general", "body": "Text", "summary": "Short"}
        mine, both = [f"batch:{self.batch_a.pk}"], [f"batch:{b.pk}" for b in (self.batch_a, self.batch_b)]
        post = self.post(self.owner, "posts", {**values, "title": "Old draft", "audience": mine}).json()[
            "revision_id"
        ]
        two = self.post(self.owner, "posts", {**values, "title": "Two", "audience": both}).json()[
            "revision_id"
        ]
        form = self.post(
            self.owner,
            "forms",
            {
                "title": "Old form",
                "audience": mine,
                "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
                "schema": {"fields": [{"id": "q", "type": "text", "label": "Question", "required": True}]},
            },
        ).json()["version_id"]
        self.batch_a.archived_at = timezone.now()
        self.batch_a.save()
        for route in (f"revisions/{post}/publish", f"revisions/{two}/publish", f"forms/{form}/publish"):
            with self.subTest(route):
                refused = self.post(self.owner, route, {})
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertIn("not in the current academic year any more", str(refused.json()))
        self.assertFalse(FormVersion.objects.get(pk=form).published)

        # A new version of a post keeps its students, so it still goes to those who are left.
        item = Revision.objects.get(pk=two).item
        self.batch_a.archived_at = None
        self.batch_a.save()
        self.assertEqual(self.post(self.owner, f"revisions/{two}/publish", {}).status_code, 200)
        newer = publishing.write_revision(self.owner, {**values, "title": "Two, corrected"}, item)
        self.batch_a.archived_at = timezone.now()
        self.batch_a.save()
        self.assertEqual(self.post(self.owner, f"revisions/{newer.pk}/publish", {}).status_code, 200)
        told = set(Recipient.objects.filter(revision=newer).values_list("user", flat=True))
        self.assertIn(self.student2.pk, told)
        self.assertNotIn(self.student.pk, told)

    def test_a_draft_for_last_years_batch_goes_out_once_that_batch_is_left_out(self):
        first, second = (f"batch:{batch.pk}" for batch in (self.batch_a, self.batch_b))
        values = {"kind": "general", "title": "Two", "body": "Text", "summary": "Short"}
        draft = self.post(self.owner, "posts", {**values, "audience": [first, second]}).json()["revision_id"]
        self.batch_a.archived_at = timezone.now()
        self.batch_a.save()
        client = Client()
        client.force_login(self.owner)
        offered = keys(client.get("/api/audiences?kind=general").json())
        self.assertNotIn(first, offered)
        self.assertIn(second, offered)
        refused = client.get("/api/audiences/count", {"kind": "general", "key": [first, second]})
        self.assertEqual(refused.status_code, 400)
        saved = self.post(self.owner, "posts", {**values, "audience": [second], "revision_id": draft})
        self.assertLess(saved.status_code, 300, saved.content)
        self.assertEqual(self.post(self.owner, f"revisions/{draft}/publish", {}).status_code, 200)
        self.assertEqual(Revision.objects.get(pk=draft).item.audience_keys, [second])

    def test_a_selection_that_cannot_be_combined_says_why_instead_of_a_count(self):
        user = User.objects.create_user("two-batches", email="two@example.invalid")
        role = Role.objects.create(name="Two batches", capabilities=["content.write"])
        for batch in (self.batch_a, self.batch_b):
            Assignment.objects.create(
                user=user,
                role=role,
                scope=Scope.objects.get(batch=batch),
                assigned_by=self.owner,
                reason="Test",
            )
        chosen = [f"batch:{batch.pk}" for batch in (self.batch_a, self.batch_b)]
        client = Client()
        client.force_login(user)
        for key in chosen:
            one = client.get("/api/audiences/count", {"kind": "general", "key": key})
            self.assertEqual(one.status_code, 200, one.content)
        both = client.get("/api/audiences/count", {"kind": "general", "key": chosen})
        self.assertEqual(both.status_code, 403)
        self.assertIn("You can combine only audiences within one area", str(both.json()))

    def test_forms_polls_and_meetings_choose_who_only(self):
        lab_key = f"offering:{self.lab_offering.pk}/lab:{self.lambda_lab.pk}"
        form = self.post(
            self.owner,
            "forms",
            {
                "title": "Audience form",
                "audience": [lab_key],
                "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
                "schema": {"fields": [{"id": "q", "type": "text", "label": "Question", "required": True}]},
            },
        )
        self.assertEqual(form.status_code, 201, form.content)
        version = FormVersion.objects.get(pk=form.json()["version_id"])
        self.assertEqual(version.form.area.category.name, "General")
        self.assertEqual(self.post(self.owner, f"forms/{version.pk}/publish", {}).status_code, 200)
        self.assertEqual(set(version.audience.values_list("pk", flat=True)), {u.pk for u in self.in_lambda})

        poll = self.post(
            self.owner,
            "polls",
            {
                "operation": str(uuid.uuid4()),
                "title": "Audience poll",
                "audience": [f"batch:{self.batch_b.pk}"],
                "mode": "identified",
                "options": ["Yes", "No"],
                "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
            },
        )
        self.assertEqual(poll.status_code, 201, poll.content)
        self.assertEqual(list(Poll.objects.get(pk=poll.json()["id"]).audience.all()), [self.student2])

        meeting = self.post(
            self.owner,
            "meetings",
            {
                "operation": str(uuid.uuid4()),
                "title": "Audience meeting",
                "audience": [f"lab:{self.enigma.pk}"],
                "starts": (timezone.now() + timedelta(days=1)).isoformat(),
                "mode": "link",
                "join_uri": "https://meet.google.com/abc-defg-hij",
            },
        )
        self.assertEqual(meeting.status_code, 200, meeting.content)
        created = Meeting.objects.get(title="Audience meeting")
        self.assertEqual(set(created.audience.values_list("pk", flat=True)), {u.pk for u in self.in_enigma})
        self.assertEqual(
            created.audience_label, f"Year {self.batch_a.year.number} · Batch {self.batch_a.name} · Enigma"
        )
        self.assertEqual(
            self.post(
                self.owner,
                "polls",
                {
                    "title": "No audience",
                    "mode": "identified",
                    "options": ["A", "B"],
                    "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
                },
            ).status_code,
            400,
        )

    def test_a_poll_for_a_batch_removed_a_moment_ago_is_not_opened(self):
        def removed():
            Batch.objects.filter(pk=self.batch_b.pk).update(archived_at=timezone.now())

        poll = {
            "operation": str(uuid.uuid4()),
            "title": "Too late",
            "audience": [f"batch:{self.batch_b.pk}"],
            "mode": "identified",
            "options": ["Yes", "No"],
            "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
        }
        with patch("portal.polls.lock_portal", removed):
            self.assertEqual(self.post(self.owner, "polls", poll).status_code, 400)
        self.assertFalse(Poll.objects.filter(title="Too late").exists())

    def test_existing_records_keep_the_audience_of_their_area(self):
        for item in ContentItem.objects.all():
            self.assertEqual(item.audience_keys, [audiences.key_for_scope(item.area.scope)])
        self.assertTrue(
            Area.objects.filter(scope__year__isnull=False, category__name="Examinations").exists()
        )
        self.assertTrue(Batch.objects.exists())

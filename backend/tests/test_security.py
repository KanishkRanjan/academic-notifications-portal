"""What somebody without the rights can do with each address of the portal, and with too much of it."""

import ast
import io
import json
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import transaction
from django.http import HttpResponse
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from portal import account_recovery, audiences, files, forms, meetings, polls, publishing
from portal.middleware import MessageSizeMiddleware
from portal.models import (
    AnnouncementTopic,
    AcademicPeriod,
    Area,
    Assignment,
    AuthRateLimit,
    Batch,
    Category,
    Conference,
    ContentItem,
    DocumentFile,
    DocumentImport,
    Form,
    FormVersion,
    GuestViewDaily,
    Membership,
    Outbox,
    Poll,
    Recipient,
    Revision,
    Role,
    Upload,
)
from s3_test_support import mock_upload_bucket

PORTAL = Path(publishing.__file__).parent
SECRET = "hidden-from-others"
WHY = {"reason": "Because"}
PDF = b"%PDF-1.4 synthetic"

EVERYONE = ("visitor", "stranger", "colleague", "student")
SIGNED_IN = ("stranger", "colleague", "student")
STAFF = ("colleague",)  # any staff member, also without a role
OWN = ("student",)  # only the student it is about
NOBODY = ()
WITH_A_REASON = ("nobody",)  # refused too, but the answer may say what is wrong with the message


def pdf(name="paper.pdf"):
    return SimpleUploadedFile(name, PDF, "application/pdf")


@override_settings(DEBUG=True)
class Seeded(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.student = User.objects.get(username="student")
        cls.stranger = User.objects.get(username="student2")

    def setUp(self):
        cache.clear()
        self.enterContext(mock_upload_bucket())


@override_settings(UPLOAD_SCAN_COMMAND="synthetic")
class EveryAddressTests(Seeded):
    """Each address is asked by people who may not use it. All of them hold a student's private data."""

    def setUp(self):
        super().setUp()
        self.colleague = User.objects.create_user("no-rights", "no-rights@newtonschool.co")
        self.batch = Membership.objects.get(student__user=self.student).batch
        now, area = timezone.now(), Area.objects.filter(scope__batch=self.batch).first()
        key = audiences.key_for_scope(area.scope)
        general = Area.objects.get(name="General", scope_id=1)
        self.draft = publishing.write_revision(
            self.owner,
            {"area": general, "kind": "general", "title": SECRET, "body": SECRET, "summary": SECRET},
        )
        self.attachment = files.store(self.owner, pdf(SECRET + ".pdf"), revision=self.draft)
        self.failed = files.store(self.owner, pdf(SECRET + "-failed.pdf"), revision=self.draft)
        form = Form.objects.create(
            title=SECRET, area=area, author=self.owner, audience_keys=[key], audience_label="One batch"
        )
        fields = [
            {"id": "why", "type": "text", "label": "Why", "required": False},
            {"id": "proof", "type": "upload", "label": "Proof", "required": False},
        ]
        self.version = FormVersion.objects.create(
            form=form,
            number=1,
            title=SECRET,
            schema={"fields": fields},
            published=True,
            deadline=now + timedelta(days=1),
            editable=True,
        )
        self.version.audience.add(self.student)
        self.sent = files.store(self.student, pdf(SECRET + "-sent.pdf"), form_version=self.version)
        self.unsent = files.store(self.student, pdf(SECRET + "-unsent.pdf"), form_version=self.version)
        Upload.objects.exclude(pk=self.failed.pk).update(scan="clean")
        Upload.objects.filter(pk=self.failed.pk).update(scan="error")
        forms.submit(self.student, self.version, {"why": SECRET, "proof": str(self.sent.pk)})
        self.poll = Poll.objects.create(
            title=SECRET,
            area=area,
            author=self.owner,
            audience_keys=[key],
            mode="identified",
            options=["Yes", "No"],
            opened=True,
            deadline=now + timedelta(days=1),
        )
        self.poll.audience.add(self.student)
        polls.vote(self.student, self.poll, 0)
        self.meeting = meetings.create(
            self.owner,
            {
                "operation": uuid.uuid4(),
                "title": SECRET,
                "audience": [key],
                "starts": now + timedelta(days=1),
                "mode": "link",
                "join_uri": "https://meet.google.com/abc-defg-hij",
            },
        )
        self.conference = Conference.objects.create(meeting=self.meeting, resource="conferenceRecords/one")
        self.document = DocumentImport.objects.create(
            kind="seating", title=SECRET, author=self.owner, status="review"
        )
        self.source = Upload.objects.create(owner=self.owner, filename="plan.pdf", size=1, scan="clean")
        DocumentFile.objects.create(document=self.document, upload=self.source)
        card = ContentItem.objects.create(title=SECRET, kind="timetable", area=area, audience_keys=[key])
        self.card = Revision.objects.create(
            item=card,
            number=1,
            title=SECRET,
            body=SECRET,
            summary=SECRET,
            author=self.owner,
            state="published",
            effective_at=now,
        )
        policy = ContentItem.objects.get(kind="policy")
        self.policy = publishing.operative(policy)
        self.received = Recipient.objects.get(user=self.student, revision=self.policy)
        self.mail, _ = Outbox.objects.get_or_create(recipient=self.received)

    def addresses(self):
        """Method, address, message and who gets an answer. Everyone else is refused."""
        batch, area = self.batch.pk, Area.objects.first()
        section = {"scope": area.scope_id, "section": area.name}
        role = Role.objects.exclude(name="Owner").filter(archived_at=None).first().pk
        topic = AnnouncementTopic.objects.first().slug
        person, member = self.student.pk, self.student.student.pk
        category, period = Category.objects.first().pk, AcademicPeriod.objects.first().pk
        days = {"starts": "2031-01-01", "ends": "2031-01-02"}
        two, new = {"operation_id": str(uuid.uuid4()), **WHY}, str(uuid.uuid4())
        later = (timezone.now() + timedelta(days=2)).isoformat()
        key = audiences.key_for_scope(self.batch.scope_set.first())
        post = {"kind": "general", "title": "Mine", "body": "Mine", "summary": "Mine"}
        labs = {"batch": batch, "labs": [], "removed": [], "split": "none"}
        question = {"fields": [{"id": "a", "type": "text", "label": "A", "required": False}]}
        phone = {"endpoint": "https://fcm.googleapis.com/fcm/send/synthetic"}
        document, draft = self.document.pk, self.draft.pk
        meeting, form, poll = self.meeting.pk, self.version.pk, self.poll.pk
        yield from [
            ("GET", "session", {}, EVERYONE),
            ("GET", "public/announcements", {}, EVERYONE),
            ("GET", "public/audiences", {}, EVERYONE),
            ("GET", "public/posts", {}, EVERYONE),
            ("GET", f"public/posts/{self.policy.item_id}", {}, EVERYONE),
            ("GET", f"public/posts/{self.card.item_id}", {}, STAFF + OWN),
            ("GET", f"public/posts/{self.meeting.notice_id}", {}, NOBODY),
            ("GET", f"public/posts/{self.draft.item_id}", {}, NOBODY),
            ("POST", f"public/revisions/{self.policy.pk}/view", {}, EVERYONE),
            ("GET", f"files/{self.attachment.pk}", {}, NOBODY),
            ("GET", f"files/{self.attachment.pk}/status", {}, NOBODY),
            ("POST", f"files/{self.failed.pk}/retry", {}, NOBODY),
            ("GET", f"files/{self.sent.pk}", {}, OWN),
            ("GET", f"files/{self.sent.pk}/status", {}, OWN),
            ("GET", f"files/{self.unsent.pk}", {}, OWN),
            ("GET", f"files/{self.unsent.pk}/status", {}, OWN),
            # A student's own list, with nothing of anybody else.
            ("GET", "inbox", {}, SIGNED_IN),
            ("GET", "overview", {}, SIGNED_IN),
            ("GET", "forms", {}, SIGNED_IN),
            ("GET", "polls", {}, SIGNED_IN),
            ("GET", "meetings", {}, SIGNED_IN),
            ("GET", "my-schedule", {}, SIGNED_IN),
            ("GET", "preferences", {}, SIGNED_IN),
            ("GET", "google/status", {}, SIGNED_IN),
            ("POST", "inbox/read", {"revisions": [self.policy.pk]}, SIGNED_IN),
            ("POST", "preferences", {"category_id": category, "inbox": True, "email": True}, SIGNED_IN),
            ("POST", "phones/check", phone, SIGNED_IN),
            ("POST", "phones/remove", phone, SIGNED_IN),
            ("POST", "my-schedule/open", {"week": "2026-12-21"}, SIGNED_IN),
            ("GET", "workspace", {}, SIGNED_IN),
            ("GET", "audiences?kind=general", {}, SIGNED_IN),
            ("GET", "post-requests/choices?key=" + key, {}, SIGNED_IN),
            ("POST", f"forms/{form}/submit", {"answers": {"why": "Mine"}}, OWN),
            ("POST", f"polls/{poll}/vote", {"choice": 1, "version": polls.version(self.poll)}, WITH_A_REASON),
            ("POST", f"meetings/{meeting}/join", {}, OWN),
            ("POST", f"revisions/{self.card.pk}/open", {}, STAFF + OWN),
            ("POST", f"revisions/{self.policy.pk}/open", {}, SIGNED_IN),
            ("POST", f"revisions/{self.card.pk}/confirm", {}, WITH_A_REASON),
            ("POST", f"revisions/{self.card.pk}/reply", {"text": "Mine"}, WITH_A_REASON),
            ("POST", f"revisions/{self.card.pk}/open-link", {}, WITH_A_REASON),
            ("POST", f"revisions/{self.card.pk}/open-file", {}, WITH_A_REASON),
            # Timetables of the whole college, for anyone who works here.
            ("GET", "timetables", {}, STAFF),
            ("GET", "timetables/day", {}, STAFF),
            ("GET", f"timetables/batch/{batch}", {}, STAFF),
            # Everything else needs a role.
            ("GET", "audiences/count?kind=general&key=" + key, {}, NOBODY),
            ("GET", "announcement-topics", {}, NOBODY),
            ("POST", "announcement-topics", {"label": "Mine"}, NOBODY),
            ("POST", f"announcement-topics/{topic}", {"label": "Mine", "usage": "both"}, NOBODY),
            ("POST", f"announcement-topics/{topic}/delete", {}, NOBODY),
            ("POST", "posts", {**post, "audience": [key]}, NOBODY),
            ("POST", "posts", {**post, "revision_id": draft}, NOBODY),
            ("POST", "posts", {**post, "kind": "policy", "item_id": self.policy.item_id}, NOBODY),
            ("POST", f"posts/{self.policy.item_id}/take-down", WHY, NOBODY),
            ("POST", f"posts/{self.policy.item_id}/put-back", {}, NOBODY),
            *(("POST", f"revisions/{draft}/{a}", {}, NOBODY) for a in ("review", "approve", "publish")),
            ("POST", f"revisions/{draft}/delete", {}, NOBODY),
            ("POST", f"revisions/{draft}/upload", {}, NOBODY),
            ("POST", f"revisions/{draft}/upload-without-scan", WHY, NOBODY),
            ("POST", "forms", {"schema": question, "title": "Mine", "audience": [key]}, NOBODY),
            ("POST", "forms", {"schema": question, "form_id": self.version.form_id}, NOBODY),
            ("POST", f"forms/{form}/publish", {}, NOBODY),
            (
                "POST",
                "polls",
                {
                    "operation": str(uuid.uuid4()),
                    "title": "Mine",
                    "options": ["1", "2"],
                    "mode": "anonymous",
                    "audience": [key],
                    "deadline": later,
                },
                NOBODY,
            ),
            ("POST", f"polls/{poll}/change", {"deadline": later}, NOBODY),
            ("POST", f"polls/{poll}/close", {}, NOBODY),
            (
                "POST",
                "meetings",
                {
                    "operation": new,
                    "title": "Mine",
                    "audience": [key],
                    "starts": later,
                    "mode": "link",
                    "join_uri": "https://meet.google.com/abc-defg-hij",
                },
                NOBODY,
            ),
            ("POST", f"meetings/{meeting}/change", {"title": "Mine", "starts": later}, NOBODY),
            ("POST", f"meetings/{meeting}/cancel", WHY, NOBODY),
            ("POST", f"meetings/{meeting}/jobs", {"operation": new, "kind": "discover"}, NOBODY),
            ("GET", f"conferences/{self.conference.pk}/attendance", {}, NOBODY),
            ("GET", "management", {}, NOBODY),
            ("GET", "management/deliveries", {}, NOBODY),
            ("GET", "management/areas?scope=1&section=General", {}, NOBODY),
            ("POST", "notification-rules", {"category_id": category, "rule": "forced", **WHY}, NOBODY),
            ("POST", "area-sync", {**section, "area_id": area.pk, "synced": True, **WHY}, NOBODY),
            ("POST", "overwrites", {"area_id": area.pk, "role_id": role, "allow": [], **WHY}, NOBODY),
            ("POST", "recipient-exemption", {"recipient_id": self.received.pk, **WHY}, NOBODY),
            ("POST", "notification-retry", {"outbox_id": self.mail.pk, **WHY}, NOBODY),
            ("GET", "roles", {}, NOBODY),
            ("POST", "roles", {"name": "Mine", "capabilities": ["roles.manage"], **WHY}, NOBODY),
            ("POST", f"roles/{role}/move", {"direction": "up", **WHY}, NOBODY),
            ("POST", f"roles/{role}/impact", {"capabilities": []}, NOBODY),
            ("POST", f"roles/{role}/delete", WHY, NOBODY),
            ("POST", "assignments", {"user_id": person, "role_id": role, "scope_id": 1, **WHY}, NOBODY),
            ("POST", "assignments/revoke", {"id": Assignment.objects.first().pk, **WHY}, NOBODY),
            ("GET", f"permissions?scope=1&section=General&user={self.owner.pk}", {}, NOBODY),
            ("GET", "audit", {}, NOBODY),
            ("GET", "account-domains", {}, NOBODY),
            (
                "POST",
                "account-domains",
                {"student_domains": ["a.example"], "management_domains": ["a.example"], **WHY},
                NOBODY,
            ),
            ("POST", "student-recovery", {"user_id": person, **WHY}, NOBODY),
            ("POST", "student-recovery/cancel", {"user_id": person, **WHY}, NOBODY),
            ("GET", "student-groups", {}, NOBODY),
            (
                "POST",
                "student-groups/preview",
                {
                    "period": period,
                    "year": 1,
                    "batches": [{"name": "Mine", "labs": ["1", "2"]}],
                    "strategy": "balanced",
                    "students": [member],
                },
                NOBODY,
            ),
            ("POST", "student-groups/confirm", two, NOBODY),
            ("POST", "student-groups/create-minor", {"name": "Mine"}, NOBODY),
            ("POST", "student-groups/add-minor-groups", {"minor": 1, "groups": ["1"]}, NOBODY),
            ("POST", "student-groups/assign-minor", {"students": [member], "minor": 1, **WHY}, NOBODY),
            ("GET", "onboarding", {}, NOBODY),
            *(("POST", f"onboarding/{a}", {}, NOBODY) for a in ("staff", "invite", "staff-status")),
            ("GET", "academic", {}, NOBODY),
            ("GET", "academic/holiday-classes?starts=2031-01-01&ends=2031-01-02", {}, NOBODY),
            *(
                ("POST", f"academic/{action}", {}, NOBODY)
                for action in (
                    *("periods", "period-change", "holidays", "holiday-remove", "years", "batch-areas"),
                    *("subjects", "offerings", "students", "student-edit", "student-status"),
                )
            ),
            ("GET", "roster/batches", {}, NOBODY),
            ("GET", "roster/students", {}, NOBODY),
            ("GET", "roster/moves", {}, NOBODY),
            *(("POST", f"roster/{a}", {}, NOBODY) for a in ("move-check", "move", "undo")),
            ("POST", "roster/batch/add", {"period": period, "year": 1, "name": "Mine"}, NOBODY),
            ("POST", "roster/batch/update", {"batch": batch, "name": "Mine", "capacity": 1}, NOBODY),
            ("POST", "roster/batch/labs-check", labs, NOBODY),
            ("POST", "roster/batch/labs", labs, NOBODY),
            ("POST", "roster/batch/removal", {"batch": batch}, NOBODY),
            ("POST", "roster/batch/remove", {"batch": batch, **WHY}, NOBODY),
            ("GET", "roster/year", {}, NOBODY),
            ("GET", f"roster/year/students?batch={batch}", {}, NOBODY),
            *(
                ("POST", f"roster/year/{a}", days, NOBODY)
                for a in ("start", "setup", "students", "confirm", "discard")
            ),
            *(("GET", f"reports/{a}", {}, NOBODY) for a in ("choices", "overview", "posts", "students")),
            ("GET", f"reports/posts/{self.policy.item_id}", {}, NOBODY),
            ("GET", f"reports/students/{person}", {}, NOBODY),
            ("GET", "reports/forms", {}, SIGNED_IN),
            ("GET", f"reports/forms/{form}", {}, NOBODY),
            ("GET", f"reports/polls/{poll}", {}, NOBODY),
            (
                "POST",
                "reports/remind",
                {"revision_id": self.policy.pk, "recipient_ids": [self.received.pk]},
                NOBODY,
            ),
            ("GET", "export/students", {}, NOBODY),
            ("GET", f"export/content/{self.policy.pk}", {}, NOBODY),
            ("GET", f"export/views/{self.policy.pk}", {}, NOBODY),
            ("GET", f"export/form/{form}", {}, NOBODY),
            ("GET", f"export/poll/{poll}", {}, NOBODY),
            ("POST", "google/connect", {"purpose": "host"}, NOBODY),
            ("POST", "google/disconnect", {"account": 1}, NOBODY),
            ("POST", "google/capacity", {"account": 1, "capacity": 500}, NOBODY),
            ("POST", "meetings/plan", {"audience": ["college"], "starts": later}, NOBODY),
            ("GET", "documents", {}, NOBODY),
            ("GET", "documents?kind=timetable", {}, NOBODY),
            ("POST", "documents", {"kind": "seating", "title": "Mine"}, NOBODY),
            ("POST", "documents", {"kind": "timetable", "title": "Mine"}, NOBODY),
            ("GET", f"documents/{document}", {}, NOBODY),
            ("GET", f"documents/{document}/plan", {}, NOBODY),
            ("GET", f"documents/{document}/source/{self.source.pk}", {}, NOBODY),
            *(
                ("POST", f"documents/{document}/{action}", {}, NOBODY)
                for action in (
                    *("rows", "exclude", "resolve", "details", "map", "publish", "copy", "withdraw"),
                    "discard",
                )
            ),
            ("GET", "calendar/status", {}, NOBODY),
            ("POST", "calendar/retry", {}, NOBODY),
        ]

    # These have no owner to protect: signing in and out, and what only the person themself can do.
    APART = {
        "login",
        "logout",
        "password",
        "password-reset/request",
        "password-reset/confirm",
        "password-reset/check",
        "student-google/start",
        "student-google/redeem",
        "student-google/callback",
        "google/callback",
        "phones",
    }

    def ask(self, client, method, path, data):
        if method == "GET":
            return client.get("/api/" + path)
        return client.post("/api/" + path, data, content_type="application/json")

    @staticmethod
    def stored():
        return {
            model._meta.label: model.objects.count()
            for model in apps.get_app_config("portal").get_models()
            if model not in (GuestViewDaily, AuthRateLimit)
        }

    def test_each_address_answers_only_those_who_may_use_it(self):
        people = {"visitor": None, "stranger": self.stranger, "colleague": self.colleague}
        for name, user in [*people.items(), ("student", self.student)]:
            client = Client()
            if user:
                client.force_login(user)
            before = self.stored()
            for method, path, data, who in self.addresses():
                with self.subTest(name, method=method, path=path):
                    response = self.ask(client, method, path, data)
                    body = b"".join(response) if response.streaming else response.content
                    if name in who:
                        self.assertLess(response.status_code, 300, body[:200])
                    elif who and method == "POST":
                        self.assertIn(response.status_code, (400, 403, 404), body[:200])
                    else:
                        self.assertIn(response.status_code, (403, 404), body[:200])
                    if name != "student" and path != f"public/posts/{self.card.item_id}":
                        self.assertNotIn(SECRET.encode(), body)
            changed = {k: n - before[k] for k, n in self.stored().items() if n != before[k]}
            changed.pop("portal.Preference", None)
            self.assertEqual(changed, {"portal.SubmissionRevision": 1} if name == "student" else {})

    def test_the_addresses_exist(self):
        """A mistyped address is refused to everyone, which would prove nothing."""
        client = Client()
        client.force_login(self.owner)
        for method, path, data, who in self.addresses():
            if who != NOBODY or path.startswith("public/"):
                continue
            with self.subTest(path), transaction.atomic():
                self.assertNotIn(self.ask(client, method, path, data).status_code, (403, 404))
                transaction.set_rollback(True)

    def test_a_new_address_has_to_be_listed_here(self):
        """Every word that the routes compare an address with is part of an address above."""
        listed = {f"{path.partition('?')[0]}" for _, path, _, _ in self.addresses()} | self.APART
        words = listed | {word for path in listed for word in path.split("/")}
        words |= {"/".join(path.split("/")[1:]) for path in listed}
        for name in ("api.py", "document_api.py"):
            for node in ast.walk(ast.parse((PORTAL / name).read_text())):
                if not isinstance(node, ast.Compare):
                    continue
                left = ast.unparse(node.left)
                if left not in {"route", "action"} and not left.startswith("parts["):
                    continue
                for value in ast.walk(node.comparators[0]):
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        self.assertIn(value.value, words, f"{name}:{node.lineno}")


class SignInLimitTests(Seeded):
    PASSWORD = "Long-Enough#4821"

    def setUp(self):
        super().setUp()
        self.staff = User.objects.get(username="publisher")
        self.staff.set_password(self.PASSWORD)
        self.staff.save()

    def sign_in(self, password=PASSWORD, name="publisher", client=None, address="10.0.0.1", **headers):
        client = client or Client()
        response = client.post(
            "/api/login",
            {"username": name, "password": password},
            content_type="application/json",
            REMOTE_ADDR=address,
            **headers,
        )
        client.post("/api/logout", content_type="application/json")
        return response.status_code

    def guess(self, times, **options):
        return {self.sign_in("wrong", **options) for _ in range(times)}

    def test_wrong_passwords_lock_the_one_who_guesses_and_not_the_person(self):
        self.guess(10, address="10.0.0.66")
        self.assertEqual(self.sign_in(address="10.0.0.66"), 400)
        self.assertEqual(self.sign_in(address="10.0.0.1"), 200)

    def test_a_device_used_before_stays_usable_during_an_attack_from_the_same_network(self):
        mine = Client()
        self.assertEqual(self.sign_in(client=mine), 200)
        self.guess(10)
        self.assertEqual(self.sign_in(), 400)
        self.assertEqual(self.sign_in(client=mine), 200)
        # It has a limit of its own, and helps with no other account.
        self.guess(10, client=mine)
        self.assertEqual(self.sign_in(client=mine), 400)
        with override_settings(ACCOUNT_LOGIN_IP_LIMIT=1):
            self.assertEqual(self.sign_in(name="owner", client=mine), 400)

    def test_an_invented_device_does_not_help(self):
        self.guess(10)
        client = Client()
        client.cookies[account_recovery.SignInAttempt.COOKIE] = "invented:1:value"
        self.assertEqual(self.sign_in(client=client), 400)

    def test_right_passwords_never_use_up_the_limit(self):
        self.assertEqual({self.sign_in() for _ in range(15)}, {200})

    def test_one_address_and_one_username_have_a_limit_across_everything(self):
        with override_settings(ACCOUNT_LOGIN_IP_LIMIT=5):
            for number in range(5):
                self.sign_in("wrong", name=f"person{number}")
            self.assertEqual(self.sign_in(), 400)
            self.assertEqual(self.sign_in(address="10.0.0.2"), 200)
        with override_settings(ACCOUNT_LOGIN_NAME_LIMIT=5):
            for number in range(5):
                self.sign_in("wrong", address=f"10.0.1.{number}")
            self.assertEqual(self.sign_in(address="10.0.1.99"), 400)

    def test_the_address_comes_from_the_gateway_only(self):
        def seen(**meta):
            return account_recovery.client_address(RequestFactory().get("/", **meta))

        forged = {"REMOTE_ADDR": "10.0.0.1", "HTTP_X_CLIENT_ADDRESS": "192.0.2.1"}
        self.assertEqual(seen(**forged, HTTP_X_FORWARDED_FOR="192.0.2.2"), "10.0.0.1")
        with override_settings(TRUST_CLIENT_ADDRESS=True):
            self.assertEqual(seen(**forged, HTTP_X_FORWARDED_FOR="192.0.2.2"), "192.0.2.1")
            self.assertEqual(seen(REMOTE_ADDR="10.0.0.1"), "10.0.0.1")
        # One line at home has more IPv6 addresses than anybody can count.
        self.assertEqual(seen(REMOTE_ADDR="2001:db8::1"), seen(REMOTE_ADDR="2001:db8::ffff"))

    def test_the_device_cookie_cannot_be_read_by_a_page(self):
        client = Client()
        self.sign_in(client=client)
        cookie = client.cookies[account_recovery.SignInAttempt.COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual((cookie["path"], cookie["samesite"]), ("/api/login", "Strict"))
        self.assertNotIn("publisher", cookie.value)


class MessageSizeTests(Seeded):
    def message(self, user, size=1024**2, kind="application/json", **headers):
        """Says how long the message is and sends none of it, so nothing here can have read it."""
        request = RequestFactory().generic(
            "POST", "/api/login", b"", CONTENT_TYPE=kind, CONTENT_LENGTH=str(size), **headers
        )
        request.user = user
        return request

    def post(self, *message, **headers):
        gate = MessageSizeMiddleware(lambda _: HttpResponse())
        return gate(self.message(*message, **headers)).status_code

    def test_the_portal_uses_these_limits(self):
        body = json.dumps({"username": "x" * 70_000})
        response = Client().post("/api/login", body, content_type="application/json")
        self.assertEqual(
            (response.status_code, response.json()["detail"]), (413, "This is too large to send.")
        )

    def test_large_messages_are_refused_before_they_are_read(self):
        visitor, student = AnonymousUser(), self.student
        kilobyte, form = 1024, "multipart/form-data; boundary=x"
        self.assertEqual(self.post(visitor, 65 * kilobyte), 413)
        self.assertEqual(self.post(visitor, 65 * kilobyte, form), 413)
        self.assertEqual(self.post(student, 3 * kilobyte**2), 413)
        self.assertEqual(self.post(student, 23 * kilobyte**2, form), 413)
        self.assertNotEqual(self.post(visitor, 60 * kilobyte), 413)
        self.assertNotEqual(self.post(student, 1 * kilobyte**2), 413)
        self.assertNotEqual(self.post(student, 21 * kilobyte**2, form), 413)

    def test_slow_senders_leave_room_for_everybody_else(self):
        """Every large message here is still arriving while the next one comes in."""
        answers = []

        def arrive(people):
            def answer(_):
                if people:
                    answers.append(gate(self.message(people.pop())).status_code)
                return HttpResponse()

            return answer

        waiting = [self.student] * MessageSizeMiddleware.EACH + [self.stranger]
        gate = MessageSizeMiddleware(lambda request: arrive(waiting)(request))
        self.assertEqual(gate(self.message(self.student)).status_code, 200)
        # The stranger is let in, the student's own fourth one is not.
        self.assertEqual(sorted(answers), [200, 200, 200, 503])
        self.assertFalse(gate.arriving)
        waiting.extend([self.student])
        self.assertEqual(gate(self.message(self.student)).status_code, 200)

        answers.clear()
        crowd = User.objects.bulk_create(User(username=f"crowd-{n}") for n in range(gate.AT_A_TIME + 1))
        waiting.extend(crowd)
        self.assertEqual(gate(self.message(self.owner)).status_code, 200)
        self.assertEqual(answers.count(200), gate.AT_A_TIME - 1)
        self.assertEqual(self.post(self.owner, 1024), 200)

    def test_a_message_of_unknown_size_is_refused(self):
        self.assertEqual(self.post(self.student, 0, HTTP_TRANSFER_ENCODING="chunked"), 411)
        self.assertEqual(self.post(self.student, "many"), 400)


class UploadLimitTests(Seeded):
    def setUp(self):
        super().setUp()
        form = Form.objects.create(
            title="Files", area=Area.objects.get(name="General", scope_id=1), author=self.owner
        )
        field = {"id": "proof", "type": "upload", "label": "Proof", "required": True}
        self.version = FormVersion.objects.create(
            form=form,
            number=1,
            schema={"fields": [field]},
            published=True,
            deadline=timezone.now() + timedelta(days=30),
        )
        self.version.audience.add(self.student, self.stranger)
        self.client.force_login(self.student)

    def upload(self, file=None):
        response = self.client.post(f"/api/forms/{self.version.pk}/upload", {"file": file or pdf()})
        return response.status_code, json.dumps(response.json())

    def test_a_file_of_the_largest_size_still_arrives(self):
        self.assertEqual(self.upload(SimpleUploadedFile("a.pdf", PDF.ljust(files.MAX_SIZE)))[0], 200)

    def test_a_form_takes_only_so_many_files_that_are_not_sent(self):
        self.assertEqual({self.upload()[0] for _ in range(files.UNSENT)}, {200})
        status, body = self.upload()
        self.assertEqual(status, 400)
        self.assertIn("Send it first", body)
        # Somebody else is not affected.
        self.client.force_login(self.stranger)
        self.assertEqual(self.upload()[0], 200)

    def test_a_day_has_a_limit_that_refused_files_count_towards(self):
        with patch.object(files, "A_DAY", 2):
            for _ in range(2):
                self.assertEqual(self.upload(SimpleUploadedFile("a.exe", b"x"))[0], 400)
            self.assertIn("many files today", self.upload()[1])

    def test_an_image_has_to_be_a_png_or_a_jpeg(self):
        def picture(kind, name):
            stream = io.BytesIO()
            Image.new("RGB", (4, 4)).save(stream, kind)
            return SimpleUploadedFile(name, stream.getvalue())

        self.assertEqual(self.upload(picture("PNG", "a.png"))[0], 200)
        self.assertEqual(self.upload(picture("JPEG", "a.jpg"))[0], 200)
        for kind in ("BMP", "GIF", "TIFF"):
            self.assertIn("Invalid image", self.upload(picture(kind, "a.png"))[1])

    def test_files_that_were_never_sent_are_deleted_after_two_weeks(self):
        def add():
            return files.store(self.student, pdf(), form_version=self.version)

        old, fresh, sent = add(), add(), add()
        Upload.objects.update(scan="clean")
        forms.submit(self.student, self.version, {"proof": str(sent.pk)})
        rejected = add()
        Upload.objects.filter(pk=rejected.pk).update(scan="rejected")
        draft = Revision.objects.filter(state="published").first()
        kept = Upload.objects.create(owner=self.owner, filename="a.pdf", size=1, revision=draft)
        long_ago = timezone.now() - timedelta(days=16)
        Upload.objects.exclude(pk=fresh.pk).update(next_scan=long_ago)
        # While the form is open its page can still send the file, but never one that was rejected.
        call_command("prune_uploads", verbosity=0)
        self.assertFalse(Upload.objects.filter(pk=rejected.pk).exists())
        self.assertTrue(Upload.objects.filter(pk=old.pk).exists())
        # A newer version takes the place of this one, so nobody can send it any more.
        newer = FormVersion.objects.create(
            form=self.version.form, number=99, schema=self.version.schema, deadline=self.version.deadline
        )
        call_command("prune_uploads", verbosity=0)
        self.assertTrue(Upload.objects.filter(pk=old.pk).exists())
        FormVersion.objects.filter(pk=newer.pk).update(published=True)
        with patch("portal.upload_storage.delete", return_value=False):
            call_command("prune_uploads", verbosity=0)
        self.assertTrue(Upload.objects.filter(pk=old.pk).exists())
        call_command("prune_uploads", verbosity=0)
        self.assertFalse(Upload.objects.filter(pk=old.pk).exists())
        self.assertEqual(Upload.objects.filter(pk__in=[fresh.pk, sent.pk, kept.pk]).count(), 3)
        FormVersion.objects.filter(pk=newer.pk).update(published=False)
        FormVersion.objects.filter(pk=self.version.pk).update(deadline=timezone.now())
        Upload.objects.update(next_scan=long_ago)
        call_command("prune_uploads", verbosity=0)
        self.assertFalse(Upload.objects.filter(pk=fresh.pk).exists())
        self.assertTrue(Upload.objects.filter(pk=sent.pk).exists())


class SmallerTests(Seeded):
    def test_one_address_cannot_inflate_the_signed_out_views_for_long(self):
        revision = Revision.objects.filter(state="published").first()
        with patch("portal.view_analytics.MOST", 3):
            for _ in range(5):
                Client().post(f"/api/public/revisions/{revision.pk}/view", {}, "application/json")
            Client().post(
                f"/api/public/revisions/{revision.pk}/view",
                {},
                "application/json",
                REMOTE_ADDR="10.0.0.9",
            )
        self.assertEqual(GuestViewDaily.objects.get(revision=revision).views, 4)

    def test_values_that_cannot_be_stored_are_refused_with_a_reason(self):
        text = {
            "kind": "general",
            "audience": ["college"],
            "title": "Hours",
            "summary": "New",
            "body": "A\0B",
        }
        client = Client()
        client.force_login(self.owner)

        def send(route, body):
            return client.post(f"/api/{route}", body, content_type="application/json")

        form = FormVersion.objects.first()
        for route, data in (
            ("posts", text),
            ("posts", {**text, "body": "B", "A\0B": 1}),
            (f"forms/{form.pk}/submit", {"answers": {"a": ["fine", "A\0B"]}}),
        ):
            with self.subTest(route):
                answer = send(route, json.dumps(data))
                self.assertEqual(answer.status_code, 400)
                self.assertIn("hidden character", answer.json()["detail"][0])
        for address in (
            "roster/students?q=%00",
            "timetables/day?date=9999-12-31",
            f"timetables/batch/{Batch.objects.first().pk}?week=9999-12-27",
        ):
            with self.subTest(address):
                self.assertEqual(client.get(f"/api/{address}").status_code, 400)
        client.force_login(self.student)
        self.assertEqual(client.get("/api/my-schedule?week=9999-12-27").status_code, 400)
        # Far too deep for a function that calls itself.
        deep = '{"title": ' + "[" * 600 + "]" * 600 + "}"
        self.assertEqual(send("posts", deep).status_code, 400)

    def test_a_message_that_is_no_set_of_values_is_refused(self):
        for user in (None, self.student, self.owner):
            client = Client(raise_request_exception=False)
            if user:
                client.force_login(user)
            for route in ("posts", "login", "forms", "polls", "roles", "inbox/read", "phones", "meetings"):
                for body in ("[]", "[1]", "5", "true", "null", '"text"'):
                    with self.subTest(user=str(user), route=route, body=body):
                        answer = client.post(f"/api/{route}", body, content_type="application/json")
                        self.assertEqual(answer.status_code, 400)
                        self.assertIn("with their names", answer.json()["detail"][0])

    def test_only_staff_receive_the_list_of_sections(self):
        client = Client()
        visitor = client.get("/api/session").json()
        self.assertEqual((visitor["areas"], visitor["categories"]), ([], []))
        client.force_login(self.student)
        self.assertEqual(client.get("/api/session").json()["areas"], [])
        client.force_login(self.owner)
        self.assertTrue(client.get("/api/session").json()["areas"])

    def test_both_google_answers_are_hidden_in_the_log(self):
        import logging

        from portal.logging import GoogleCallbackFilter

        for path in ("/api/google/callback", "/api/student-google/callback"):
            record = logging.LogRecord(
                "x", 20, "", 0, f'"GET {path}?code=private&state=s HTTP/1.1"', (), None
            )
            GoogleCallbackFilter().filter(record)
            self.assertNotIn("private", record.getMessage())

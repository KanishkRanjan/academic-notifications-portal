"""Real HTTP against a loopback protocol fixture, not a live Google account."""

import json
import threading
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from portal import google_meet as google, meetings
from portal.models import (
    Area,
    AttendanceSession,
    Audit,
    Conference,
    GoogleIdentity,
    Meeting,
    MeetAuthorization,
    MeetJob,
    Organizer,
)


def audience(area_id):
    """The audience keys of an area's scope, as the publishing API now expects."""
    from portal.audiences import key_for_scope
    from portal.models import Area

    return [key_for_scope(Area.objects.get(pk=area_id).scope)]


class ProviderFixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        self.server.requests.append((self.command, self.path, body, self.headers.get("Authorization")))
        if self.path == "/token":
            if self.server.fail_token:
                return self.reply({"error": "invalid_grant", "secret": "do-not-expose"}, 400)
            return self.reply(
                {
                    "access_token": "synthetic-access",
                    "refresh_token": "synthetic-refresh",
                    "expires_in": 3600,
                    "scope": "openid email " + " ".join(google.MEET_SCOPES),
                }
            )
        if self.path == "/revoke":
            return self.reply({})
        if self.path == "/v2/spaces":
            if self.server.fail_create:
                return self.reply({"secret": "do-not-expose"}, 503)
            return self.reply({"name": "spaces/space1", "meetingUri": "https://meet.google.com/abc-defg-hij"})
        self.reply({}, 404)

    def do_GET(self):
        self.server.requests.append((self.command, self.path, "", self.headers.get("Authorization")))
        path = urlsplit(self.path).path
        if path == "/userinfo":
            return self.reply(self.server.info)
        if path == "/v2/spaces/abc-defg-hij":
            return self.reply({"name": "spaces/space1", "meetingUri": "https://meet.google.com/abc-defg-hij"})
        record = {
            "name": "conferenceRecords/call1",
            "space": self.server.space,
            "startTime": "2026-12-01T10:00:00Z",
            "endTime": "2026-12-01T11:00:00Z",
        }
        if self.server.active:
            record.pop("endTime")
        if path == "/v2/conferenceRecords":
            return self.reply({"conferenceRecords": [record]})
        if path == "/v2/conferenceRecords/call1":
            return self.reply(record)
        if path.endswith("/participants"):
            if "pageToken" not in parse_qs(urlsplit(self.path).query):
                return self.reply(
                    {
                        "participants": [
                            {
                                "name": "conferenceRecords/call1/participants/p1",
                                "signedinUser": {"user": "users/222", "displayName": "Synthetic Student"},
                            }
                        ],
                        "nextPageToken": "page-two",
                    }
                )
            return self.reply(
                {
                    "participants": [
                        {
                            "name": "conferenceRecords/call1/participants/guest",
                            "anonymousUser": {"displayName": "Synthetic Guest"},
                        }
                    ]
                }
            )
        if path.endswith("/participantSessions"):
            if self.server.fail_import and "/guest/" in path:
                return self.reply({"secret": "do-not-expose"}, 503)
            parent = path.removeprefix("/v2/").removesuffix("/participantSessions")
            spans = (
                [("10:00", "10:20"), ("10:10", "10:30"), ("10:40", "10:50")]
                if "/p1/" in path
                else [("10:05", "10:10")]
            )
            return self.reply(
                {
                    "participantSessions": [
                        {
                            "name": parent + "/participantSessions/s" + str(i),
                            "startTime": "2026-12-01T" + a + ":00Z",
                            "endTime": "2026-12-01T" + b + ":00Z",
                        }
                        for i, (a, b) in enumerate(spans)
                    ]
                }
            )
        self.reply({}, 404)

    def reply(self, data, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


@override_settings(DEBUG=True)
class MeetConnectorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ProviderFixture)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.patches = [
            patch.object(google, "TOKEN_URL", base + "/token"),
            patch.object(google, "USERINFO_URL", base + "/userinfo"),
            patch.object(google, "REVOKE_URL", base + "/revoke"),
            patch.object(google, "API_URL", base + "/v2/"),
        ]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = User.objects.get(username="owner")
        self.student = User.objects.get(username="student")
        self.area = Area.objects.filter(
            scope__batch=None, scope__year=None, scope__period=None, scope__offering=None
        ).first()
        self.client.force_login(self.owner)
        self.server.info = {
            "sub": "111",
            "email": self.owner.email,
            "email_verified": True,
            "hd": "example.edu",
        }
        self.server.requests = []
        self.server.fail_create = self.server.fail_import = self.server.fail_token = self.server.active = (
            False
        )
        self.server.space = "spaces/space1"
        self.key = Fernet.generate_key().decode()
        self.settings_override = override_settings(
            MEET_CLIENT_ID="synthetic-client",
            MEET_CLIENT_SECRET="synthetic-secret",
            MEET_TOKEN_KEY=self.key,
            MEET_REDIRECT_URI="http://127.0.0.1:3100/api/google/callback",
            MEET_ALLOWED_DOMAIN="",
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    def post(self, path, body=None, client=None):
        return (client or self.client).post("/api/" + path, body or {}, content_type="application/json")

    def connect(self, client=None, purpose="organizer"):
        client = client or self.client
        response = self.post("google/connect", {"purpose": purpose}, client)
        self.assertEqual(response.status_code, 200, response.content)
        params = parse_qs(urlsplit(response.json()["url"]).query)
        response = client.get("/api/google/callback", {"code": "synthetic-code", "state": params["state"][0]})
        return response, params

    def create(self, mode="create", operation=None):
        return self.post(
            "meetings",
            {
                "operation": str(operation or uuid.uuid4()),
                "title": "Synthetic viva",
                "audience": audience(self.area.pk),
                "starts": timezone.now().isoformat(),
                "mode": mode,
                "join_uri": "" if mode == "create" else "https://meet.google.com/abc-defg-hij",
            },
        )

    def ready(self):
        self.assertEqual(self.connect()[0]["Location"], "/meetings?google=connected")
        response = self.create()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(meetings.process_one())
        meeting = Meeting.objects.get(pk=response.json()["id"])
        self.assertEqual(meeting.status, "ready")
        return meeting

    def discover(self, meeting):
        response = self.post(
            f"meetings/{meeting.pk}/jobs", {"operation": str(uuid.uuid4()), "kind": "discover"}
        )
        self.assertEqual(response.status_code, 200, response.content)
        meetings.process_one()
        return Conference.objects.get(meeting=meeting)

    def import_conference(self, conference):
        response = self.post(
            f"meetings/{conference.meeting_id}/jobs",
            {"operation": str(uuid.uuid4()), "kind": "import", "conference_id": conference.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        meetings.process_one()
        return MeetJob.objects.get(pk=response.json()["id"])

    def test_oauth_pkce_encryption_refresh_rotation_revocation_and_no_public_secrets(self):
        response, params = self.connect()
        self.assertEqual(response["Location"], "/meetings?google=connected")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertIn("code_verifier", self.server.requests[0][2])
        self.assertFalse(MeetAuthorization.objects.exists())
        organizer = Organizer.objects.get(user=self.owner)
        self.assertNotIn("synthetic-refresh", organizer.token_ciphertext)
        value = google.unseal(organizer.token_ciphertext)
        value["expires_at"] = 0
        organizer.token_ciphertext = google.seal(value)
        organizer.save()
        with override_settings(MEET_TOKEN_KEY=Fernet.generate_key().decode() + "," + self.key):
            self.assertEqual(google.access_token(self.owner.pk), "synthetic-access")
        self.assertTrue(any("grant_type=refresh_token" in r[2] for r in self.server.requests))
        # Keep both keys while the refreshed ciphertext uses the new primary key.
        organizer.refresh_from_db()
        with override_settings(MEET_TOKEN_KEY=Fernet.generate_key().decode()):
            self.assertFalse(self.client.get("/api/google/status").json()["organizer_connected"])
        organizer.token_ciphertext = google.seal(value)
        organizer.save()
        self.assertTrue(self.client.get("/api/google/status").json()["organizer_connected"])
        self.assertNotIn("token", self.client.get("/api/google/status").content.decode())
        with override_settings(MEET_TOKEN_KEY="invalid"):
            self.assertFalse(google.configured())
        # Revocation with the original stored key, before rotation is tested separately above.
        organizer.token_ciphertext = google.seal(value)
        organizer.save()
        self.assertEqual(self.post("google/disconnect").status_code, 200)
        self.assertFalse(Organizer.objects.exists())
        self.assertTrue(GoogleIdentity.objects.filter(user=self.owner).exists())

    def test_a_permission_that_google_ended_is_said_and_can_be_connected_again(self):
        self.ready()
        organizer = Organizer.objects.get(user=self.owner)
        value = google.unseal(organizer.token_ciphertext)
        organizer.token_ciphertext = google.seal({**value, "expires_at": 0})
        organizer.save()
        self.server.fail_token = True
        meeting = Meeting.objects.get(pk=self.create().json()["id"])
        meetings.process_one()
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, "failed")
        self.assertIn("must connect again", meeting.error)
        self.assertFalse(self.client.get("/api/google/status").json()["organizer_connected"])
        self.assertEqual(Audit.objects.get(action="google.ended").target, str(self.owner.pk))
        self.server.fail_token = False
        self.connect()
        self.assertTrue(self.client.get("/api/google/status").json()["organizer_connected"])

    def test_an_organizer_whose_key_was_replaced_can_disconnect(self):
        self.ready()
        with override_settings(MEET_TOKEN_KEY=Fernet.generate_key().decode()):
            self.assertEqual(self.post("google/disconnect").status_code, 200)
        self.assertFalse(Organizer.objects.exists())

    def test_oauth_session_binding_one_time_expiry_cancellation_and_identity_validation(self):
        result = self.post("google/connect", {"purpose": "organizer"}).json()
        state = parse_qs(urlsplit(result["url"]).query)["state"][0]
        other = Client()
        other.force_login(self.owner)
        self.assertEqual(
            other.get("/api/google/callback", {"state": state, "code": "x"})["Location"],
            "/meetings?google=failed",
        )
        self.assertEqual(len(self.server.requests), 0)
        self.assertEqual(
            self.client.get("/api/google/callback", {"state": state, "error": "access_denied"})["Location"],
            "/meetings?google=failed",
        )
        self.assertFalse(MeetAuthorization.objects.exists())
        self.assertEqual(
            self.client.get("/api/google/callback", {"state": state, "code": "x"})["Location"],
            "/meetings?google=failed",
        )
        self.server.info["email"] = "wrong@example.edu"
        self.assertEqual(self.connect()[0]["Location"], "/meetings?google=failed")
        self.assertFalse(Organizer.objects.exists())
        result = self.post("google/connect", {"purpose": "identity"}).json()
        state = parse_qs(urlsplit(result["url"]).query)["state"][0]
        MeetAuthorization.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self.assertEqual(
            self.client.get("/api/google/callback", {"state": state, "code": "x"})["Location"],
            "/meetings?google=failed",
        )

    def test_student_identity_connection_has_no_meet_scope_or_staff_privileges(self):
        client = Client()
        client.force_login(self.student)
        self.server.info.update(sub="222", email=self.student.email)
        response, params = self.connect(client, "identity")
        self.assertEqual(response["Location"], "/meetings?google=connected")
        self.assertEqual(set(params["scope"][0].split()), {"openid", "email"})
        self.assertFalse(Organizer.objects.exists())
        self.assertEqual(self.post("google/connect", {"purpose": "organizer"}, client).status_code, 403)
        self.assertEqual(self.post("meetings", {}, client).status_code, 400)
        self.assertEqual(Client().get("/api/google/status").status_code, 403)

    def test_private_link_snapshot_safe_url_and_creation_retries(self):
        operation = uuid.uuid4()
        values = {
            "operation": str(operation),
            "title": "Private viva",
            "audience": audience(self.area.pk),
            "starts": timezone.now().isoformat(),
            "mode": "link",
            "join_uri": "https://meet.google.com/abc-defg-hij",
        }
        response = self.post("meetings", values)
        self.assertEqual(response.status_code, 200, response.content)
        meeting = Meeting.objects.get(pk=response.json()["id"])
        self.assertTrue(meeting.audience.filter(pk=self.student.pk).exists())
        self.assertEqual(self.post("meetings", values).json(), response.json())
        values["title"] = "Different"
        self.assertEqual(self.post("meetings", values).status_code, 400)
        values.update(operation=str(uuid.uuid4()), join_uri="https://meet.google.com.evil.test/abc-defg-hij")
        self.assertEqual(self.post("meetings", values).status_code, 400)
        self.assertEqual(Meeting.objects.count(), 1)
        student_client = Client()
        student_client.force_login(self.student)
        listing = student_client.get("/api/meetings").json()
        self.assertNotIn("meet.google.com", json.dumps(listing))
        self.assertEqual(listing[0]["conferences"], [])
        outsider = User.objects.create_user(username="outsider")
        outsider_client = Client()
        outsider_client.force_login(outsider)
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=outsider_client).status_code, 403)
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=student_client).status_code, 200)

    def test_complete_http_create_discover_paginated_import_reimport_and_private_report(self):
        meeting = self.ready()
        GoogleIdentity.objects.create(user=self.student, subject="222")
        conference = self.discover(meeting)
        job = self.import_conference(conference)
        self.assertEqual(job.status, "succeeded", job.error)
        self.assertEqual(AttendanceSession.objects.count(), 4)
        report = self.client.get(f"/api/conferences/{conference.pk}/attendance").json()
        matched = next(r for r in report["rows"] if r["user_id"] == self.student.pk)
        self.assertEqual(matched["seconds"], 2400)
        self.assertEqual(matched["sessions"], 3)
        self.assertTrue(matched["in_audience"])
        self.assertEqual(len([r for r in report["rows"] if r["user_id"] is None]), 1)
        self.assertNotIn(self.student.pk, [r["user_id"] for r in report["without_matched_session"]])
        self.import_conference(conference)
        self.assertEqual(AttendanceSession.objects.count(), 4)
        self.assertTrue(any("pageToken=page-two" in r[1] for r in self.server.requests))
        student_client = Client()
        student_client.force_login(self.student)
        self.assertEqual(student_client.get(f"/api/conferences/{conference.pk}/attendance").status_code, 403)
        self.assertEqual(
            self.post(
                f"meetings/{meeting.pk}/jobs",
                {"operation": str(uuid.uuid4()), "kind": "import", "conference_id": conference.pk},
                student_client,
            ).status_code,
            403,
        )
        self.assertFalse(meetings.process_one())

    def test_failed_partial_import_keeps_previous_complete_result_and_retries(self):
        meeting = self.ready()
        conference = self.discover(meeting)
        self.import_conference(conference)
        before = set(AttendanceSession.objects.values_list("resource", flat=True))
        self.server.fail_import = True
        job = self.import_conference(conference)
        self.assertEqual(job.status, "queued")
        self.assertEqual(set(AttendanceSession.objects.values_list("resource", flat=True)), before)
        self.assertNotIn("do-not-expose", job.error)
        self.server.fail_import = False
        MeetJob.objects.filter(pk=job.pk).update(next_attempt=timezone.now())
        meetings.process_one()
        job.refresh_from_db()
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(AttendanceSession.objects.count(), 4)

    def test_foreign_or_active_conference_never_imports_and_no_names_as_identity(self):
        meeting = self.ready()
        conference = self.discover(meeting)
        self.server.space = "spaces/another"
        self.assertEqual(self.import_conference(conference).status, "failed")
        self.server.space = "spaces/space1"
        self.server.active = True
        self.assertEqual(self.import_conference(conference).status, "failed")
        self.assertFalse(AttendanceSession.objects.exists())
        self.server.active = False
        self.import_conference(conference)
        report = meetings.report(self.owner, conference)
        self.assertTrue(all(r["user_id"] is None for r in report["rows"]))

    def test_uncertain_creation_is_not_retried_and_can_be_reconciled_by_link(self):
        self.connect()
        self.server.fail_create = True
        response = self.create()
        meeting = Meeting.objects.get(pk=response.json()["id"])
        meetings.process_one()
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, "uncertain")
        self.assertFalse(meetings.process_one())
        self.assertEqual(len([r for r in self.server.requests if r[0] == "POST" and r[1] == "/v2/spaces"]), 1)
        self.assertEqual(
            self.post(
                f"meetings/{meeting.pk}/jobs",
                {
                    "operation": str(uuid.uuid4()),
                    "kind": "associate",
                    "join_uri": "https://meet.google.com/abc-defg-hij",
                },
            ).status_code,
            200,
        )
        meetings.process_one()
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, "ready")

    def test_disabled_configuration_csrf_key_failure_and_worker_permission_loss(self):
        with override_settings(MEET_CLIENT_ID=""):
            self.assertFalse(self.client.get("/api/google/status").json()["configured"])
            self.assertEqual(self.post("google/connect", {"purpose": "organizer"}).status_code, 400)
            self.assertEqual(self.create("link").status_code, 200)
            self.assertEqual(self.create().status_code, 400)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.owner)
        self.assertEqual(self.post("google/connect", {"purpose": "organizer"}, protected).status_code, 403)
        self.connect()
        self.create()
        self.owner.is_active = False
        self.owner.save()
        meetings.process_one()
        job = MeetJob.objects.get(kind="create")
        self.assertNotEqual(job.status, "succeeded")
        self.assertFalse(any(r[1] == "/v2/spaces" for r in self.server.requests))

    def test_job_retry_identity_conflicts_and_stale_creation_are_explicit(self):
        meeting = self.ready()
        values = {"operation": str(uuid.uuid4()), "kind": "discover"}
        first = self.post(f"meetings/{meeting.pk}/jobs", values)
        self.assertEqual(first.status_code, 200)
        MeetJob.objects.filter(pk=first.json()["id"]).update(status="running", started=timezone.now())
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", values).json(), first.json())
        values["kind"] = "associate"
        values["join_uri"] = "https://meet.google.com/abc-defg-hij"
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", values).status_code, 400)
        self.assertEqual(MeetJob.objects.count(), 2)
        MeetJob.objects.filter(pk=first.json()["id"]).update(status="failed")
        GoogleIdentity.objects.filter(user=self.owner).update(subject="333")
        self.assertEqual(self.connect()[0]["Location"], "/meetings?google=failed")
        self.assertEqual(GoogleIdentity.objects.get(user=self.owner).subject, "333")
        response = self.create()
        stale = MeetJob.objects.get(meeting_id=response.json()["id"])
        stale.status = "running"
        stale.started = timezone.now() - timedelta(minutes=11)
        stale.save()
        calls = len(self.server.requests)
        self.assertFalse(meetings.process_one())
        stale.refresh_from_db()
        self.assertEqual(stale.status, "uncertain")
        self.assertEqual(len(self.server.requests), calls)

    def test_a_job_that_always_breaks_ends_as_failed(self):
        meeting = self.ready()
        discover = {"operation": str(uuid.uuid4()), "kind": "discover"}
        pk = self.post(f"meetings/{meeting.pk}/jobs", discover).json()["id"]
        job = MeetJob.objects.filter(pk=pk)
        with patch("portal.meetings.run_remote", side_effect=KeyError("private")):
            with self.assertLogs("portal.meetings", "ERROR") as log:
                self.assertTrue(meetings.process_one())
        self.assertNotIn("private", str(log.output))
        self.assertEqual(job.values_list("status", "attempts").get(), ("queued", 1))
        # One that stops its worker every time is not started forever either.
        long_ago = timezone.now() - timedelta(minutes=11)
        job.update(status="running", started=long_ago, attempts=meetings.MAX_ATTEMPTS)
        self.assertFalse(meetings.process_one())
        self.assertEqual(job.get().status, "failed")
        # Whether Google made the space is not known, so it is never made twice.
        created = MeetJob.objects.filter(meeting_id=self.create().json()["id"])
        with patch("portal.meetings.run_remote", side_effect=KeyError), self.assertLogs("portal.meetings"):
            meetings.process_one()
        self.assertEqual(created.get().status, "uncertain")

    def test_report_only_permission_does_not_grant_import_or_outside_scope_access(self):
        from portal.models import Role, Assignment, Scope, Batch

        meeting = self.ready()
        conference = self.discover(meeting)
        viewer = User.objects.create_user(username="attendance.viewer")
        role = Role.objects.create(name="Attendance reading", capabilities=["meeting.attendance.read"])
        assignment = Assignment.objects.create(
            user=viewer,
            role=role,
            scope=self.area.scope,
            assigned_by=self.owner,
            reason="Test scoped reports",
        )
        client = Client()
        client.force_login(viewer)
        self.assertEqual(client.get(f"/api/conferences/{conference.pk}/attendance").status_code, 200)
        self.assertEqual(
            self.post(
                f"meetings/{meeting.pk}/jobs", {"operation": str(uuid.uuid4()), "kind": "discover"}, client
            ).status_code,
            403,
        )
        assignment.scope = Scope.objects.create(name="Limited batch", batch=Batch.objects.first())
        assignment.save()
        self.assertEqual(client.get(f"/api/conferences/{conference.pk}/attendance").status_code, 403)
        self.assertEqual(client.get("/api/meetings").json(), [])

    def test_callback_access_log_redacts_codes_and_state(self):
        import logging
        from portal.logging import GoogleCallbackFilter

        record = logging.LogRecord(
            "django.server",
            logging.INFO,
            "",
            1,
            '"%s" %s',
            ("GET /api/google/callback?code=private-code&state=private-state HTTP/1.1", 302),
            None,
        )
        self.assertTrue(GoogleCallbackFilter().filter(record))
        self.assertNotIn("private-code", record.getMessage())
        self.assertNotIn("private-state", record.getMessage())
        self.assertIn("[redacted]", record.getMessage())

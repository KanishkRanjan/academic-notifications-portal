"""Real HTTP against a loopback protocol fixture, not a live Google account."""

import io
import json
import threading
import time
import uuid
from contextlib import suppress
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from portal import google_meet as google, meetings
from portal.models import (
    Area,
    Assignment,
    AttendanceSession,
    Audit,
    Conference,
    FormerGoogleIdentity,
    GoogleIdentity,
    MeetAccount,
    MeetAuthorization,
    MeetGuest,
    MeetJob,
    Meeting,
    Membership,
    Role,
    Scope,
    Student,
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
        test = self.server.test
        time.sleep(self.server.slow.get(self.path, 0))
        if self.server.test != test:
            return  # Nobody waits for this any more, and it must not count in the next test.
        if self.path.startswith("/v2/") and self.server.rejected:
            self.server.rejected -= 1
            return self.reply({"secret": "do-not-expose"}, 401)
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
            self.server.made += 1
            number, config = self.server.made, json.loads(body)["config"]
            code = "abc-defg-hij" if number == 1 else "abc-defg-hi" + "abcdefghijklmnopqrstuvwxyz"[number]
            return self.reply(
                {
                    "name": f"spaces/space{number}",
                    "meetingUri": "https://meet.google.com/" + code,
                    "config": {"accessType": self.server.access or config["accessType"]},
                }
            )
        if self.path.endswith("/members"):
            return self.reply(
                {"secret": "do-not-expose"}, self.server.members.get(json.loads(body)["email"], 200)
            )
        self.reply({}, 404)

    def do_PATCH(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        self.server.requests.append((self.command, self.path, body, self.headers.get("Authorization")))
        self.reply({"config": json.loads(body)["config"]}, self.server.patch)

    def do_GET(self):
        self.server.requests.append((self.command, self.path, "", self.headers.get("Authorization")))
        path = urlsplit(self.path).path
        if path == "/userinfo":
            return self.reply(self.server.info)
        if path.startswith("/v2/spaces/"):
            return self.reply({"name": path.removeprefix("/v2/")}, self.server.space_status)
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
        with suppress(BrokenPipeError):  # whoever asked did not wait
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
            "email": "meet.host@example.net",
            "email_verified": True,
        }
        self.server.requests = []
        self.server.fail_create = self.server.fail_import = self.server.fail_token = self.server.active = (
            False
        )
        self.server.space, self.server.space_status = "spaces/space1", 200
        self.server.slow, self.server.rejected = {}, 0
        self.server.test = self.id()
        self.server.made, self.server.access, self.server.members, self.server.patch = 0, None, {}, 200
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

    def connect(self, client=None, purpose="host"):
        client = client or self.client
        response = self.post("google/connect", {"purpose": purpose}, client)
        self.assertEqual(response.status_code, 200, response.content)
        params = parse_qs(urlsplit(response.json()["url"]).query)
        response = client.get("/api/google/callback", {"code": "synthetic-code", "state": params["state"][0]})
        return response, params

    def create(self, mode="create", operation=None, **extra):
        return self.post(
            "meetings",
            {
                "operation": str(operation or uuid.uuid4()),
                "title": "Synthetic viva",
                "audience": audience(self.area.pk),
                "starts": timezone.now().isoformat(),
                "mode": mode,
                "join_uri": "" if mode == "create" else "https://meet.google.com/abc-defg-hij",
                **extra,
            },
        )

    def made(self, **extra):
        response = self.create(**extra)
        self.assertEqual(response.status_code, 200, response.content)
        return Meeting.objects.get(pk=response.json()["id"])

    def sent(self, method, path):
        return [json.loads(r[2] or "{}") for r in self.server.requests if r[:2] == (method, path)]

    def status(self, client=None):
        return (client or self.client).get("/api/google/status").json()

    def later(self):
        """A minute goes by."""
        soon = timezone.now() - timedelta(seconds=61)
        MeetJob.objects.filter(status="queued").update(next_attempt=soon)
        MeetJob.objects.exclude(started=None).update(started=soon)
        MeetGuest.objects.exclude(tried_at=None).update(tried_at=soon)
        while meetings.process_one():
            pass

    def ready(self):
        self.assertEqual(self.connect()[0]["Location"], "/meetings?google=connected")
        meeting = self.made()
        self.assertEqual(
            (meeting.status, meeting.join_uri), ("ready", "https://meet.google.com/abc-defg-hij")
        )
        return meeting

    def staff(self, name, capabilities, scope=None):
        user = User.objects.create_user(username=name, email=f"{name}@example.org")
        Assignment.objects.create(
            user=user,
            role=Role.objects.create(name=name, capabilities=capabilities),
            scope=scope or self.area.scope,
            assigned_by=self.owner,
            reason="Test",
        )
        client = Client()
        client.force_login(user)
        return client

    def as_student(self):
        client = Client()
        client.force_login(self.student)
        return client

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
        self.assertEqual(set(params["scope"][0].split()), {"openid", "email"} | google.MEET_SCOPES)
        self.assertIn("code_verifier", self.server.requests[0][2])
        self.assertFalse(MeetAuthorization.objects.exists())
        account = MeetAccount.objects.get()
        # It is nobody's sign-in, so it says nothing about who attends.
        self.assertFalse(GoogleIdentity.objects.exists())
        self.assertNotIn("synthetic-refresh", account.token_ciphertext)
        value = google.unseal(account.token_ciphertext)
        value["expires_at"] = 0
        account.token_ciphertext = google.seal(value)
        account.save()
        with override_settings(MEET_TOKEN_KEY=Fernet.generate_key().decode() + "," + self.key):
            self.assertEqual(google.access_token(account.pk), "synthetic-access")
        self.assertTrue(any("grant_type=refresh_token" in r[2] for r in self.server.requests))
        # Keep both keys while the refreshed ciphertext uses the new primary key.
        with override_settings(MEET_TOKEN_KEY=Fernet.generate_key().decode()):
            self.assertFalse(self.status()["automatic"])
            self.assertFalse(self.status()["accounts"][0]["working"])
        account.token_ciphertext = google.seal(value)
        account.save()
        self.assertTrue(self.status()["automatic"])
        self.assertNotIn("token", self.client.get("/api/google/status").content.decode())
        with override_settings(MEET_TOKEN_KEY="invalid"):
            self.assertFalse(google.configured())
        self.assertEqual(self.post("google/disconnect", {"account": account.pk}).status_code, 200)
        self.assertEqual(len([r for r in self.server.requests if r[1] == "/revoke"]), 1)
        self.assertEqual((self.status()["automatic"], self.status()["accounts"]), (False, []))
        self.assertEqual(MeetAccount.objects.get().token_ciphertext, "")

    def test_a_permission_that_google_ended_is_said_and_can_be_connected_again(self):
        self.ready()
        account = MeetAccount.objects.get()
        value = google.unseal(account.token_ciphertext)
        account.token_ciphertext = google.seal({**value, "expires_at": 0})
        account.save()
        self.server.fail_token = True
        meeting = self.made()
        self.assertEqual(meeting.status, "failed")
        self.assertIn("must be connected again", meeting.error)
        [row] = self.status()["accounts"]
        self.assertEqual((row["current"], row["working"], self.status()["automatic"]), (True, False, False))
        self.assertEqual(Audit.objects.get(action="google.ended").target, str(account.pk))
        self.assertIn("not connected", str(self.create().content))
        self.server.fail_token = False
        self.connect()
        self.assertTrue(self.status()["automatic"])
        again = {"operation": str(uuid.uuid4()), "kind": "create"}
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", again).status_code, 200)
        meetings.process_one()
        meeting.refresh_from_db()
        self.assertEqual((meeting.status, meeting.error), ("ready", ""))

    def stored(self, **changes):
        """Store a token that differs from the one in use, and return its account."""
        account = MeetAccount.objects.get()
        account.token_ciphertext = google.seal({**google.unseal(account.token_ciphertext), **changes})
        account.save()
        return account

    def test_a_token_is_renewed_without_a_lock_and_never_over_a_newer_one(self):
        self.connect()
        account, ask = self.stored(expires_at=0), google.request_provider_token
        depth, seen = len(connection.savepoint_ids), []

        def alone(*args):
            seen.append(len(connection.savepoint_ids))
            return ask(*args)

        with patch.object(google, "request_provider_token", side_effect=alone):
            self.assertEqual(google.access_token(account.pk), "synthetic-access")
        # Inside a transaction, everybody who saves a meeting would wait for Google.
        self.assertEqual(seen, [depth])
        for refused in (False, True):
            self.stored(expires_at=0)

            def overtaken(*args):
                self.stored(access_token="newer", expires_at=timezone.now().timestamp() + 3600)
                if refused:
                    raise google.ProviderError("Ended", refused=True)
                return ask(*args)

            with patch.object(google, "request_provider_token", side_effect=overtaken):
                self.assertEqual(google.access_token(account.pk), "newer")
            self.assertTrue(self.status()["automatic"])
        self.assertFalse(Audit.objects.filter(action="google.ended").exists())

    def test_removing_an_account_wins_over_a_renewed_token_but_not_over_a_new_connection(self):
        self.connect()
        account, post = MeetAccount.objects.get(), google.httpx.post
        for again, left in ((False, False), (True, True)):
            self.connect()

            def meanwhile(*args, **kwargs):
                self.connect() if again else self.stored(access_token="newer")
                return post(*args, **kwargs)

            with patch.object(google.httpx, "post", side_effect=meanwhile):
                body = {"account": account.pk}
                self.assertEqual(self.post("google/disconnect", body).status_code, 200)
            self.assertEqual(self.status()["automatic"], left)

    def test_a_token_that_google_rejects_early_is_renewed_or_shows_that_the_permission_ended(self):
        self.connect()
        self.server.rejected = 1
        self.assertEqual(self.made().status, "ready")
        self.assertEqual(len([r for r in self.server.requests if "grant_type=refresh_token" in r[2]]), 1)
        self.server.rejected, self.server.fail_token = 1, True
        meeting = self.made()
        self.assertEqual(meeting.status, "failed")
        self.assertIn("must be connected again", meeting.error)
        self.assertEqual(
            (self.status()["automatic"], self.status()["accounts"][0]["working"]), (False, False)
        )

    def test_a_slow_google_does_not_keep_anybody_waiting(self):
        self.connect()
        self.server.slow = {"/v2/spaces": 2}
        with patch.object(meetings, "AT_ONCE", 1.2):
            began = time.monotonic()
            meeting = self.made()
        self.assertLess(time.monotonic() - began, 1.9)
        self.assertEqual(meeting.status, "queued")
        self.server.slow = {}
        self.later()
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, "ready")
        # Renewing the token counts too, for example when somebody presses Join.
        account = self.stored(expires_at=0)
        self.server.slow = {"/token": 1.5}
        began = time.monotonic()
        with self.assertRaises(google.ProviderError):
            google.api(account.pk, "POST", meeting.space + "/members", timeout=0.3, json={"email": "a@b.c"})
        self.assertLess(time.monotonic() - began, 1.2)

    def test_an_account_whose_key_was_replaced_can_be_removed(self):
        self.ready()
        with override_settings(MEET_TOKEN_KEY=Fernet.generate_key().decode()):
            body = {"account": MeetAccount.objects.get().pk}
            self.assertEqual(self.post("google/disconnect", body).status_code, 200)
        self.assertEqual(self.status()["accounts"], [])

    def test_oauth_session_binding_one_time_expiry_cancellation_and_identity_validation(self):
        def callback(client=None, **query):
            return (client or self.client).get("/api/google/callback", query)["Location"]

        def begin(purpose):
            result = self.post("google/connect", {"purpose": purpose}).json()
            return parse_qs(urlsplit(result["url"]).query)["state"][0]

        state = begin("host")
        other = Client()
        other.force_login(self.owner)
        self.assertEqual(callback(other, state=state, code="x"), "/meetings?google=failed")
        self.assertEqual(len(self.server.requests), 0)
        self.assertEqual(callback(state=state, error="access_denied"), "/meetings?google=failed")
        self.assertFalse(MeetAuthorization.objects.exists())
        self.assertEqual(callback(state=state, code="x"), "/meetings?google=failed")
        # The account for attendance must be the person's own. The one for meetings only has to be confirmed.
        self.assertEqual(self.connect(purpose="identity")[0]["Location"], "/meetings?google=failed")
        self.assertFalse(GoogleIdentity.objects.exists())
        # The page gets the plain sentence, and only once.
        self.assertEqual(
            self.status()["connection_error"],
            "Choose the Google account that has the same email address as your Campus account.",
        )
        self.assertEqual(self.status()["connection_error"], "")
        self.server.info["email_verified"] = False
        self.assertEqual(self.connect()[0]["Location"], "/meetings?google=failed")
        self.assertFalse(MeetAccount.objects.exists())
        state = begin("identity")
        MeetAuthorization.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self.assertEqual(callback(state=state, code="x"), "/meetings?google=failed")

    def test_only_the_permission_for_it_connects_changes_or_shows_the_account(self):
        self.connect()
        account = MeetAccount.objects.get()
        staff = self.staff("meeting.staff", ["meeting.create", "meeting.manage", "meeting.join"])
        for path, body in (
            ("google/connect", {"purpose": "host"}),
            ("google/disconnect", {"account": account.pk}),
            ("google/capacity", {"account": account.pk, "capacity": 500}),
        ):
            for client in (staff, self.as_student()):
                self.assertEqual(self.post(path, body, client).status_code, 403, path)
        self.assertEqual((self.status(staff)["automatic"], self.status(staff)["accounts"]), (True, None))
        self.assertNotIn("meet.host", staff.get("/api/google/status").content.decode())
        holder = self.staff("meeting.account", ["meeting.account"])
        body = {"account": account.pk, "capacity": 500}
        self.assertEqual(self.post("google/capacity", body, holder).status_code, 200)
        for wrong in (1, 1001, "500", True, None):
            self.assertEqual(
                self.post("google/capacity", {**body, "capacity": wrong}, holder).status_code, 400
            )
        self.assertEqual(self.status(holder)["accounts"][0]["capacity"], 500)
        self.assertEqual(self.connect(holder)[0]["Location"], "/meetings?google=connected")
        self.assertEqual(self.status(holder)["accounts"][0]["capacity"], 500)

    def test_another_account_makes_the_new_links_and_the_old_one_still_has_its_attendance(self):
        old = self.ready()
        first = MeetAccount.objects.get()
        self.server.info.update(sub="112", email="second.host@example.net")
        self.connect()
        self.assertEqual([a["email"] for a in self.status()["accounts"]][0], "second.host@example.net")
        new = self.made()
        self.assertNotEqual((old.account_id, old.space), (new.account_id, new.space))
        self.assertEqual(self.import_conference(self.discover(old)).status, "succeeded")
        self.assertEqual(self.post("google/disconnect", {"account": first.pk}).status_code, 200)
        self.assertTrue(self.status()["automatic"])
        response = self.post(f"meetings/{old.pk}/jobs", {"operation": str(uuid.uuid4()), "kind": "discover"})
        meetings.process_one()
        self.assertIn("not connected", MeetJob.objects.get(pk=response.json()["id"]).error)

    def test_student_identity_connection_has_no_meet_scope_or_staff_privileges(self):
        client = Client()
        client.force_login(self.student)
        self.server.info.update(sub="222", email=self.student.email)
        response, params = self.connect(client, "identity")
        self.assertEqual(response["Location"], "/meetings?google=connected")
        self.assertEqual(set(params["scope"][0].split()), {"openid", "email"})
        self.assertFalse(MeetAccount.objects.exists())
        self.assertEqual(self.post("google/connect", {"purpose": "host"}, client).status_code, 403)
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
        # With another Google account since then, the old call is still theirs.
        GoogleIdentity.objects.filter(user=self.student).update(subject="333")
        FormerGoogleIdentity.objects.create(user=self.student, subject="222")
        self.assertEqual(self.client.get(f"/api/conferences/{conference.pk}/attendance").json(), report)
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

    def test_a_long_import_is_not_taken_for_an_interrupted_one(self):
        meeting = self.ready()
        conference = self.discover(meeting)
        ask, began, asked = google.api, timezone.now() + timedelta(minutes=1), []

        def slowly(*args, **kwargs):
            asked.append(args)  # each answer takes four minutes
            with transaction.atomic():
                self.assertIsNone(meetings._claim(None))
            self.assertEqual(MeetJob.objects.get(kind="import").status, "running")
            return ask(*args, **kwargs)

        with (
            patch.object(google, "api", side_effect=slowly),
            patch("django.utils.timezone.now", side_effect=lambda: began + timedelta(minutes=4 * len(asked))),
        ):
            job = self.import_conference(conference)
        self.assertEqual((job.status, job.error), ("succeeded", ""))
        self.assertEqual((len(asked), AttendanceSession.objects.count()), (5, 4))

    def test_two_students_with_the_same_name_are_told_apart(self):
        meeting = self.ready()
        GoogleIdentity.objects.create(user=self.student, subject="222")
        other = meeting.audience.exclude(pk=self.student.pk).first()
        for user in (self.student, other):
            User.objects.filter(pk=user.pk).update(first_name="Asha", last_name="Rao")
        conference = self.discover(meeting)
        self.import_conference(conference)
        report = meetings.report(self.owner, conference)
        self.assertEqual(
            [(r["portal_name"], r["registration"]) for r in report["rows"]],
            [("Asha Rao", self.student.student.registration), (None, "")],
        )
        missing = report["without_matched_session"]
        self.assertIn(
            {"user_id": other.pk, "name": "Asha Rao", "registration": other.student.registration}, missing
        )
        self.assertEqual(missing, sorted(missing, key=lambda u: (u["name"].casefold(), u["registration"])))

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

    def test_a_link_that_google_could_not_make_at_once_comes_later(self):
        self.connect()
        self.server.fail_create = True
        meeting = self.made()
        self.assertEqual(meeting.status, "queued")
        self.assertIn("temporarily unavailable", meeting.error)
        self.assertFalse(meetings.process_one())  # not before a minute has gone by
        student = self.as_student()
        [row] = student.get("/api/meetings").json()
        self.assertEqual((row["joinable"], row["error"], row["jobs"]), (False, "", []))
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=student).status_code, 400)
        self.server.fail_create = False
        self.later()
        meeting.refresh_from_db()
        self.assertEqual((meeting.status, meeting.error), ("ready", ""))
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=student).status_code, 200)

    def test_after_five_failures_staff_try_again_or_use_their_own_link(self):
        self.connect()
        self.server.fail_create = True
        first, second = self.made(), self.made()
        for _ in range(5):
            self.later()
        for meeting in (first, second):
            meeting.refresh_from_db()
            self.assertEqual(meeting.status, "failed")
        self.assertFalse(meetings.process_one())
        self.server.fail_create = False
        again = {"operation": str(uuid.uuid4()), "kind": "create"}
        outsider = self.staff("other.creator", ["meeting.create"])
        self.assertEqual(self.post(f"meetings/{first.pk}/jobs", again, outsider).status_code, 403)
        self.assertEqual(self.post(f"meetings/{first.pk}/jobs", again).status_code, 200)
        meetings.process_one()
        first.refresh_from_db()
        self.assertEqual(first.status, "ready")
        self.assertEqual(
            self.post(f"meetings/{first.pk}/jobs", {**again, "operation": str(uuid.uuid4())}).status_code, 400
        )
        own = "https://meet.google.com/own-link-abc"
        body = {"title": second.title, "starts": second.starts.isoformat(), "join_uri": own}
        self.assertEqual(self.post(f"meetings/{second.pk}/change", body).status_code, 200)
        second.refresh_from_db()
        self.assertEqual((second.join_uri, second.status, second.account_id), (own, "linked", None))
        self.assertEqual(
            self.post(f"meetings/{first.pk}/change", {**body, "title": first.title}).status_code, 400
        )

    def test_a_typed_link_wins_over_one_that_google_is_still_making(self):
        self.connect()
        self.server.fail_create = True
        meeting = self.made()
        self.server.fail_create = False
        own = "https://meet.google.com/own-link-abc"

        def typed_meanwhile(job, *limits):
            result = run_remote(job, *limits)
            body = {"title": meeting.title, "starts": meeting.starts.isoformat(), "join_uri": own}
            self.assertEqual(self.post(f"meetings/{meeting.pk}/change", body).status_code, 200)
            return result

        run_remote = meetings.run_remote
        with patch("portal.meetings.run_remote", side_effect=typed_meanwhile):
            self.later()
        meeting.refresh_from_db()
        self.assertEqual((meeting.join_uri, meeting.space, meeting.status), (own, "", "linked"))

    def test_disabled_configuration_csrf_key_failure_and_worker_permission_loss(self):
        with override_settings(MEET_CLIENT_ID=""):
            self.assertFalse(self.status()["configured"])
            self.assertEqual(self.post("google/connect", {"purpose": "host"}).status_code, 400)
            self.assertEqual(self.create("link").status_code, 200)
            self.assertEqual(self.create().status_code, 400)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.owner)
        self.assertEqual(self.post("google/connect", {"purpose": "host"}, protected).status_code, 403)
        self.connect()
        self.server.fail_create = True
        self.create()
        self.server.fail_create, before = False, len(self.sent("POST", "/v2/spaces"))
        self.owner.is_active = False
        self.owner.save()
        self.later()
        self.assertEqual(MeetJob.objects.get(kind="create").status, "failed")
        self.assertEqual(len(self.sent("POST", "/v2/spaces")), before)

    def test_job_retry_identity_conflicts_and_an_interrupted_creation(self):
        meeting = self.ready()
        values = {"operation": str(uuid.uuid4()), "kind": "discover"}
        first = self.post(f"meetings/{meeting.pk}/jobs", values)
        self.assertEqual(first.status_code, 200)
        MeetJob.objects.filter(pk=first.json()["id"]).update(status="running", started=timezone.now())
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", values).json(), first.json())
        for kind in ("guests", "associate"):
            self.assertEqual(
                self.post(f"meetings/{meeting.pk}/jobs", {**values, "kind": kind}).status_code, 400
            )
        self.assertEqual(MeetJob.objects.count(), 2)
        GoogleIdentity.objects.create(user=self.owner, subject="333")
        self.server.info["email"] = self.owner.email
        self.assertEqual(self.connect(purpose="identity")[0]["Location"], "/meetings?google=failed")
        self.assertEqual(GoogleIdentity.objects.get(user=self.owner).subject, "333")
        with patch("portal.meetings._links_now"):
            other = self.made()
        MeetJob.objects.filter(meeting=other).update(
            status="running", started=timezone.now() - timedelta(minutes=11), attempts=1
        )
        self.assertTrue(meetings.process_one())
        other.refresh_from_db()
        self.assertEqual(other.status, "ready")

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
        for row in (job, MeetJob.objects.filter(kind="create")):
            row.update(status="running", started=long_ago, attempts=meetings.MAX_ATTEMPTS)
        self.assertFalse(meetings.process_one())
        self.assertEqual(job.get().status, "failed")

    # --- who gets in ------------------------------------------------------------------------------

    def test_anyone_with_the_link_or_only_the_invited(self):
        self.connect()
        open_call = self.made()
        self.assertEqual(self.sent("POST", "/v2/spaces"), [{"config": {"accessType": "OPEN"}}])
        self.assertFalse(meetings.process_one())
        closed = self.made(entry="invited")
        self.assertEqual(self.sent("POST", "/v2/spaces")[1], {"config": {"accessType": "RESTRICTED"}})
        self.later()
        students = {u.email for u in closed.audience.all()}
        self.assertGreater(len(students), 1)
        self.assertEqual({m["email"] for m in self.sent("POST", "/v2/spaces/space2/members")}, students)
        self.assertFalse(any("role" in m for m in self.sent("POST", "/v2/spaces/space2/members")))
        rows = {r["id"]: r for r in self.client.get("/api/meetings").json()}
        self.assertIsNone(rows[open_call.pk]["guests"])
        self.assertEqual(rows[closed.pk]["guests"], {"added": len(students), "refused": 0, "waiting": 0})
        self.assertIsNone(self.as_student().get("/api/meetings").json()[1]["guests"])

        def switch(meeting, entry):
            body = {"title": meeting.title, "starts": meeting.starts.isoformat(), "entry": entry}
            self.assertEqual(self.post(f"meetings/{meeting.pk}/change", body).status_code, 200)
            self.later()

        path = "/v2/spaces/space1?updateMask=config.accessType"
        switch(open_call, "invited")
        self.assertEqual(self.sent("PATCH", path), [{"config": {"accessType": "RESTRICTED"}}])
        self.assertEqual(len(self.sent("POST", "/v2/spaces/space1/members")), len(students))
        switch(open_call, "open")
        self.assertEqual(self.sent("PATCH", path)[1], {"config": {"accessType": "OPEN"}})
        switch(open_call, "invited")
        self.assertEqual(len(self.sent("POST", "/v2/spaces/space1/members")), len(students))

    def test_a_different_answer_from_google_about_who_gets_in_is_corrected(self):
        self.connect()
        self.server.access = "TRUSTED"
        self.made()
        self.later()
        path = "/v2/spaces/space1?updateMask=config.accessType"
        self.assertEqual(self.sent("PATCH", path), [{"config": {"accessType": "OPEN"}}])

    def test_a_refused_change_of_who_gets_in_is_said_and_can_be_tried_again(self):
        self.connect()
        meeting = self.made()
        invited = {"title": meeting.title, "starts": meeting.starts.isoformat(), "entry": "invited"}
        path = "/v2/spaces/space1?updateMask=config.accessType"

        def row():
            return self.client.get("/api/meetings").json()[0]

        self.assertEqual(row()["entry"], {"wanted": "open", "state": "set"})
        self.server.patch = 403
        self.post(f"meetings/{meeting.pk}/change", invited)
        self.assertEqual(row()["entry"], {"wanted": "invited", "state": "waiting"})
        self.later()
        self.assertEqual(row()["entry"], {"wanted": "invited", "state": "failed"})
        self.assertIsNone(self.as_student().get("/api/meetings").json()[0]["entry"])
        # Saving the same choice asks Google again, and so does the button.
        self.post(f"meetings/{meeting.pk}/change", invited)
        self.later()
        self.assertEqual(len(self.sent("PATCH", path)), 2)
        self.server.patch = 200
        again = {"operation": str(uuid.uuid4()), "kind": "entry"}
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", again, self.as_student()).status_code, 403)
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", again).status_code, 200)
        self.later()
        self.assertEqual(self.sent("PATCH", path)[-1], {"config": {"accessType": "RESTRICTED"}})
        self.assertEqual(row()["entry"], {"wanted": "invited", "state": "set"})
        self.assertEqual(row()["guests"]["waiting"], 0)
        # Now that Google did it, saving again asks for nothing.
        self.post(f"meetings/{meeting.pk}/change", invited)
        self.later()
        self.assertEqual(len(self.sent("PATCH", path)), 3)

    def test_somebody_with_a_new_address_is_invited_again(self):
        self.connect()
        coming, cancelled = self.made(entry="invited"), self.made(entry="invited")
        past, anyone = self.made(entry="invited"), self.made()
        for _ in range(4):
            self.later()
        Meeting.objects.filter(pk=past.pk).update(starts=timezone.now() - timedelta(days=2))
        Meeting.objects.filter(pk=cancelled.pk).update(cancelled_at=timezone.now())
        before = len(self.server.requests)
        self.student.email = "new.address@example.invalid"
        self.student.save()
        meetings.address_changed(self.student)
        for _ in range(2):
            self.later()
        asked = [(r[1], json.loads(r[2])) for r in self.server.requests[before:] if r[0] == "POST"]
        coming.refresh_from_db()
        members = f"/v2/{coming.space}/members"
        self.assertEqual(
            [r for r in asked if r[0].endswith("/members")], [(members, {"email": self.student.email})]
        )
        self.assertEqual(coming.guests.get(user=self.student).status, "added")
        self.assertFalse(anyone.guests.exists())

    def test_a_new_address_while_the_call_is_open_or_a_round_is_running(self):
        self.connect()
        meeting = self.made(entry="invited")
        path, add = f"/v2/{meeting.space}/members", meetings._add_guest

        def changes(call, email, cohost=False):
            add(call, email, cohost)
            if email == self.student.email:  # the answer is about the old address
                User.objects.filter(pk=self.student.pk).update(email="second@example.invalid")
                meetings.address_changed(self.student)

        with patch.object(meetings, "_add_guest", side_effect=changes):
            meetings.process_one()
        self.assertEqual(meeting.guests.get(user=self.student).status, "waiting")
        self.later()
        self.assertIn({"email": "second@example.invalid"}, self.sent("POST", path))
        for entry, sent in (("open", False), ("invited", True)):
            self.assertEqual(self.post(f"meetings/{meeting.pk}/change", {"entry": entry}).status_code, 200)
            if entry == "open":
                User.objects.filter(pk=self.student.pk).update(email="third@example.invalid")
                meetings.address_changed(self.student)
            self.later()
            self.assertEqual({"email": "third@example.invalid"} in self.sent("POST", path), sent)

    def test_no_address_and_no_link_after_a_call_was_opened_or_cancelled(self):
        self.connect()
        self.many(20)
        add = meetings._add_guest
        for route, body in (("change", {"entry": "open"}), ("cancel", {"reason": "The guest is ill"})):
            meeting, seen = self.made(entry="invited"), []

            def stops(call, email, cohost=False):
                seen.append(email)
                add(call, email, cohost)
                if len(seen) == 3:
                    self.assertEqual(self.post(f"meetings/{meeting.pk}/{route}", body).status_code, 200)

            with self.subTest(route), patch.object(meetings, "_add_guest", side_effect=stops):
                self.later()
                self.later()
                self.assertEqual(len(seen), 3)
            self.assertFalse(MeetJob.objects.filter(status__in=["queued", "running"]).exists())
        # The first try fails, somebody cancels the meeting while it runs, and there is no second one.
        self.server.fail_create, run = True, meetings.run_remote

        def cancelled(job, *limits):
            self.post(f"meetings/{job.meeting_id}/cancel", {"reason": "The guest is ill"})
            return run(job, *limits)

        with patch.object(meetings, "run_remote", side_effect=cancelled):
            meeting = self.made()
        self.server.fail_create, before = False, len(self.sent("POST", "/v2/spaces"))
        self.later()
        self.assertEqual(len(self.sent("POST", "/v2/spaces")), before)
        self.assertEqual(MeetJob.objects.get(meeting=meeting).status, "failed")

    def many(self, count):
        """More students in the batch of the demo student."""
        membership = Membership.objects.filter(student__user=self.student, ends=None).first()
        for number in range(count):
            user = User.objects.create_user(username=f"extra{number}", email=f"extra{number}@example.invalid")
            student = Student.objects.create(
                user=user,
                registration=f"EXTRA-{number}",
                admission_cohort=membership.student.admission_cohort,
            )
            Membership.objects.create(student=student, batch=membership.batch, starts=membership.starts)

    def test_guest_lists_keep_to_what_google_takes_in_a_minute(self):
        self.connect()
        self.many(100)
        self.server.members = {
            "extra3@example.invalid": 400,
            "extra4@example.invalid": 403,
            "extra5@example.invalid": 409,
        }
        meeting = self.made(entry="invited")
        everyone = meeting.audience.count()
        path = "/v2/spaces/space1/members"
        while meetings.process_one():
            pass
        self.assertEqual(len(self.sent("POST", path)), 80)
        MeetJob.objects.filter(status="queued").update(next_attempt=timezone.now())
        meetings.process_one()
        self.assertEqual(len(self.sent("POST", path)), 80)  # the minute is not over
        self.later()
        self.assertEqual(len(self.sent("POST", path)), everyone)
        row = self.client.get("/api/meetings").json()[0]
        self.assertEqual(row["guests"], {"added": everyone - 2, "refused": 2, "waiting": 0})
        self.assertNotIn("do-not-expose", json.dumps(row))
        self.server.members = {}
        again = {"operation": str(uuid.uuid4()), "kind": "guests"}
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", again).status_code, 200)
        self.later()
        self.assertEqual(len(self.sent("POST", path)), everyone + 2)
        self.assertEqual(self.client.get("/api/meetings").json()[0]["guests"]["refused"], 0)

    def test_a_google_account_that_may_not_invite_blames_no_address(self):
        self.connect()
        self.many(10)
        path = "/v2/spaces/space1/members"
        # Google does not let the account at the call at all.
        self.server.members, self.server.space_status = {self.student.email: 403}, 403
        for n in range(10):
            self.server.members[f"extra{n}@example.invalid"] = 403
        meeting = self.made(entry="invited")
        MeetJob.objects.filter(kind="guests").update(next_attempt=timezone.now())
        while meetings.process_one():
            pass
        job = MeetJob.objects.get(kind="guests")
        self.assertEqual((job.status, job.error[:25]), ("failed", "Google did not allow this"))
        self.assertFalse(meeting.guests.filter(status="refused").exists())
        # Or it may see the call, but not invite anybody. A few tries are enough to know.
        User.objects.filter(pk__in=meeting.audience.exclude(username__startswith="extra")).update(
            is_active=False
        )
        self.server.space_status, before = 200, len(self.sent("POST", path))
        again = {"operation": str(uuid.uuid4()), "kind": "guests"}
        self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", again).status_code, 200)
        self.later()
        self.assertEqual(MeetJob.objects.get(pk=again["operation"]).status, "failed")
        self.assertEqual(len(self.sent("POST", path)) - before, meetings.TOO_MANY_REFUSED)
        self.assertFalse(meeting.guests.filter(status="refused").exists())

    def test_guests_are_invited_after_whoever_made_the_meeting_has_left(self):
        self.connect()
        staff = self.staff("leaver", ["meeting.create"])
        response = self.post(
            "meetings",
            {
                "operation": str(uuid.uuid4()),
                "title": "Synthetic viva",
                "audience": audience(self.area.pk),
                "starts": timezone.now().isoformat(),
                "mode": "create",
                "join_uri": "",
                "entry": "invited",
            },
            staff,
        )
        self.assertEqual(response.status_code, 200, response.content)
        meeting = Meeting.objects.get(pk=response.json()["id"])
        User.objects.filter(username="leaver").update(is_active=False)
        self.later()
        guests = meeting.guests.filter(cohost=False)
        self.assertTrue(guests.filter(user=self.student, status="added").exists())
        self.student.email = "new.address@example.invalid"
        self.student.save()
        meetings.address_changed(self.student)
        self.later()
        self.assertIn({"email": self.student.email}, self.sent("POST", f"/v2/{meeting.space}/members"))
        self.assertFalse(guests.exclude(status="added").exists())

    def test_a_deactivated_student_is_invited_only_after_coming_back(self):
        from portal import academic

        self.connect()
        self.server.members = {self.student.email: 429}
        meeting = self.made(entry="invited")
        self.later()
        self.assertEqual(meeting.guests.get(user=self.student).status, "waiting")
        self.server.members, before = {}, len(self.server.requests)
        change = {"student": self.student.student, "reason": "Test"}
        academic.set_student_active(self.owner, {**change, "active": False})
        self.later()
        self.assertFalse([r for r in self.server.requests[before:] if self.student.email in r[2]])
        self.assertEqual(meeting.guests.get(user=self.student).status, "waiting")
        self.assertEqual(MeetJob.objects.get(kind="guests").status, "succeeded")
        academic.set_student_active(self.owner, {**change, "active": True})
        self.later()
        self.assertEqual(meeting.guests.get(user=self.student).status, "added")

    def test_an_evening_meeting_goes_on_after_midnight(self):
        from datetime import datetime

        from portal import overview, reports

        start = datetime(2027, 1, 12, 23, 30, tzinfo=reports.zone())
        self.connect()
        meeting = self.made(starts=start.isoformat())
        for minutes, over in ((35, False), (170, False), (185, True)):
            with (
                self.subTest(minutes=minutes),
                patch("django.utils.timezone.now", return_value=start + timedelta(minutes=minutes)),
            ):
                self.assertEqual(meetings.over(meeting), over)
                self.assertEqual(len(overview.meetings_ahead(self.student, 14)), 0 if over else 1)
                [row] = meetings.listing(self.owner)
                self.assertEqual(row["change"] is None, over)
        # In the daytime the whole day counts, as before.
        Meeting.objects.filter(pk=meeting.pk).update(starts=start.replace(hour=9))
        meeting.refresh_from_db()
        with patch("django.utils.timezone.now", return_value=start):
            self.assertFalse(meetings.over(meeting))

    def test_a_long_request_asks_between_its_parts_whether_to_go_on(self):
        meeting = self.ready()
        conference = self.discover(meeting)
        self.many(4)
        invited = self.made(entry="invited")
        job = MeetJob.objects.get(kind="guests")
        kinds = {
            "guests": lambda: invited.guests.filter(status="added").count(),
            "import": lambda: AttendanceSession.objects.count(),
        }
        for kind, done in kinds.items():
            if kind == "import":
                body = {"operation": str(uuid.uuid4()), "kind": kind, "conference_id": conference.pk}
                self.assertEqual(self.post(f"meetings/{meeting.pk}/jobs", body).status_code, 200)
                job = MeetJob.objects.get(pk=body["operation"])
            # The worker is told to stop at the second question of the request, more often than it may fail.
            for _ in range(meetings.MAX_ATTEMPTS + 1):
                asked = iter([True, True, False])
                before = done()
                call_command("process_meet_jobs", stdout=io.StringIO(), go_on=lambda: next(asked, False))
                job.refresh_from_db()
                self.assertEqual((job.status, job.attempts, job.error), ("queued", 0, ""))
                self.assertEqual(done() - before, 1 if kind == "guests" else 0)
                if kind == "guests" and done() > 2:
                    break
            call_command("process_meet_jobs", stdout=io.StringIO())
            job.refresh_from_db()
            self.assertEqual(job.status, "succeeded")
        self.assertEqual(kinds["guests"](), invited.audience.count())
        self.assertEqual(kinds["import"](), 4)

    def test_guest_counts_leave_out_accounts_that_are_off(self):
        self.connect()
        self.many(4)
        self.server.members = {"extra0@example.invalid": 400}
        meeting = self.made(entry="invited")
        self.later()
        guests = meeting.guests.order_by("pk")
        guests.filter(user__username="extra1").update(status="waiting")
        everyone = meeting.audience.count()
        for name, expected in (
            ("extra2", {"added": everyone - 3, "refused": 1, "waiting": 1}),
            ("extra0", {"added": everyone - 3, "refused": 0, "waiting": 1}),
        ):
            User.objects.filter(username=name).update(is_active=False)
            self.assertEqual(self.client.get("/api/meetings").json()[0]["guests"], expected)

    def test_a_busy_google_does_not_lose_or_repeat_a_guest(self):
        self.connect()
        self.server.members = {self.student.email: 429}
        meeting = self.made(entry="invited")
        self.later()
        job = MeetJob.objects.get(kind="guests")
        self.assertEqual(job.status, "queued")
        self.server.members = {}
        self.later()
        job.refresh_from_db()
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(
            meeting.guests.filter(status="added").count(), meeting.audience.filter(is_active=True).count()
        )

    def test_staff_with_the_permission_join_any_call_as_co_host(self):
        self.connect()
        meeting = self.made()
        joiner = self.staff("talk.giver", ["meeting.join"])
        for _ in range(2):
            self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=joiner).status_code, 200)
        path = "/v2/spaces/space1/members"
        self.assertEqual(self.sent("POST", path), [{"email": "talk.giver@example.org", "role": "COHOST"}])
        [row] = joiner.get("/api/meetings").json()
        self.assertEqual((row["joinable"], row["change"]), (True, None))
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=self.as_student()).status_code, 200)
        self.assertEqual(len(self.sent("POST", path)), 1)
        # Google said no: they still get the link.
        self.server.members = {"second.giver@example.org": 403}
        second = self.staff("second.giver", ["meeting.join"])
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=second).status_code, 200)
        # Reading attendance is not joining, and another area is another area.
        reader = self.staff("reader", ["meeting.attendance.read"])
        self.assertFalse(reader.get("/api/meetings").json()[0]["joinable"])
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=reader).status_code, 403)
        elsewhere = self.staff(
            "elsewhere", ["meeting.join"], Scope.objects.filter(batch__isnull=False, offering=None).first()
        )
        self.assertEqual(elsewhere.get("/api/meetings").json(), [])
        self.assertEqual(self.post(f"meetings/{meeting.pk}/join", client=elsewhere).status_code, 403)

    def test_report_only_permission_does_not_grant_import_or_outside_scope_access(self):
        from portal.models import Batch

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

import time
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from google.auth import crypt, jwt

from portal.models import AccountMail, Batch, FormerGoogleIdentity, GoogleIdentity, Scope, Student


@override_settings(
    DEBUG=True,
    GOOGLE_SIGNIN_CLIENT_ID="fixture-client",
    GOOGLE_SIGNIN_CLIENT_SECRET="fixture-secret",
    GOOGLE_SIGNIN_REDIRECT_URI="http://127.0.0.1:3100/api/student-google/callback",
    ACCOUNT_PUBLIC_ORIGIN="http://127.0.0.1:3100",
)
class StudentSignInTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.signer = crypt.RSASigner.from_string(
            private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
            key_id="fixture",
        )
        cls.certificate = (
            private_key.public_key()
            .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
            .decode()
        )

    def setUp(self):
        self.student = User.objects.get(username="student")
        self.owner = Client()
        self.owner.force_login(User.objects.get(username="owner"))

    def post(self, client, route, payload):
        return client.post("/api/" + route, data=payload, content_type="application/json")

    def google(self, client, email, subject, *, recovery_token=None, **overrides):
        route = "student-google/redeem" if recovery_token else "student-google/start"
        started = self.post(client, route, {"token": recovery_token} if recovery_token else {})
        self.assertEqual(started.status_code, 200, started.content)
        query = parse_qs(urlsplit(started.json()["url"]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        claims = {
            "aud": "fixture-client",
            "iss": "https://accounts.google.com",
            "iat": int(time.time()) - 1,
            "exp": int(time.time()) + 600,
            "nonce": query["nonce"][0],
            "email": email,
            "email_verified": True,
            "hd": email.rsplit("@", 1)[1],
            "sub": subject,
            **overrides,
        }
        with patch("portal.google_meet.http_request") as provider:
            provider.side_effect = [
                {"id_token": jwt.encode(self.signer, claims).decode()},
                {"fixture": self.certificate},
            ]
            result = client.get(
                "/api/student-google/callback", {"state": query["state"][0], "code": "fixture-code"}
            )
            self.assertTrue(provider.call_args_list[0].kwargs["data"]["code_verifier"])
        return result.url

    def test_roster_import_creates_two_batch_memberships_and_enables_google_only(self):
        first, second = Batch.objects.select_related("year").order_by("pk")[:2]
        rows = f"River Rao,river@adypu.edu.in,001,{first.name}\n"
        rows += f"Dev Sen,dev@adypu.edu.in,002,{second.name}\n"
        draft = self.post(
            self.owner,
            "student-groups/preview",
            {
                "period": first.period_id,
                "cohort": self.student.student.admission_cohort_id,
                "year": first.year.number,
                "batches": [{"name": batch.name, "labs": ["One", "Two"]} for batch in (first, second)],
                "strategy": "file",
                "file": "Name,Email,Roll No.,Batch\n" + rows,
                "send_welcome": True,
            },
        ).json()
        self.assertEqual(draft["errors"], [])
        self.assertFalse(Student.objects.filter(registration="001").exists())
        confirmation = {"operation_id": draft["id"], "reason": "Synthetic roster"}
        self.assertEqual(self.post(self.owner, "student-groups/confirm", confirmation).json()["count"], 2)
        self.assertEqual(self.post(self.owner, "student-groups/confirm", confirmation).json()["count"], 2)
        for roll, batch in (("001", first), ("002", second)):
            student = Student.objects.get(registration=roll)
            self.assertEqual(student.membership_set.get().batch, batch)
            self.assertFalse(student.user.has_usable_password())
            self.assertTrue(AccountMail.objects.filter(user=student.user, purpose="welcome").exists())
        client = Client()
        self.assertEqual(self.google(client, "river@adypu.edu.in", "12301"), "/?google-signin=success")
        self.assertEqual(client.get("/api/session").json()["user"]["category"], "student")
        # The policy is older than this student, and signing in is enough to be asked for it.
        waiting = [p["title"] for p in client.get("/api/inbox").json() if p["todo"]]
        self.assertEqual(waiting, ["Academic integrity policy"])
        self.assertEqual(client.get("/api/roles").status_code, 403)
        self.assertEqual(client.get("/api/onboarding").status_code, 403)

    def test_login_fails_for_unknown_email_wrong_tenant_nonce_and_new_subject(self):
        client = Client()
        count = User.objects.count()
        self.assertEqual(self.google(client, "unknown@adypu.edu.in", "28900"), "/?google-signin=failed")
        self.assertEqual(User.objects.count(), count)
        self.assertEqual(
            self.google(client, self.student.email, "28900", hd="other.example"), "/?google-signin=failed"
        )
        self.assertEqual(
            self.google(client, self.student.email, "28900", nonce="wrong"), "/?google-signin=failed"
        )
        self.assertEqual(self.google(client, self.student.email, "28901"), "/?google-signin=success")
        self.assertEqual(self.google(Client(), self.student.email, "28902"), "/?google-signin=failed")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_permissioned_recovery_switches_google_and_invalidates_old_sessions(self):
        old_browser = Client()
        self.assertEqual(self.google(old_browser, self.student.email, "7801"), "/?google-signin=success")
        request = {"user_id": self.student.pk, "email": "replacement@adypu.edu.in", "reason": "Test"}
        self.assertEqual(self.post(old_browser, "student-recovery", request).status_code, 403)
        self.assertEqual(self.post(self.owner, "student-recovery", request).status_code, 202)
        call_command("deliver_account_mail", verbosity=0)
        self.assertEqual(mail.outbox[0].to, [request["email"]])
        self.assertEqual(AccountMail.objects.get(user=self.student, purpose="recovery").status, "sent")
        token = mail.outbox[0].body.split("#student_recovery=", 1)[1].splitlines()[0]
        with patch("portal.meetings.address_changed") as told:
            self.assertEqual(
                self.google(Client(), request["email"], "7802", recovery_token=token),
                "/?google-signin=success",
            )
        told.assert_called_once_with(self.student)
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, request["email"])
        self.assertEqual(GoogleIdentity.objects.get(user=self.student).subject, "7802")
        # Attendance of earlier calls still finds them by the old account.
        self.assertEqual(FormerGoogleIdentity.objects.get(user=self.student).subject, "7801")
        self.assertIsNone(old_browser.get("/api/session").json()["user"])
        self.assertEqual(self.post(Client(), "student-google/redeem", {"token": token}).status_code, 400)

    def test_owner_can_require_google_for_management_but_cannot_assign_student_roles(self):
        manager = User.objects.get(username="publisher")
        manager.set_password("Fixture-password-only-887!")
        manager.save(update_fields=["password"])
        scope = Scope.objects.get(pk=1)
        draft = {
            "scope_id": scope.pk,
            "name": "Google sign-in fixture",
            "rank": 5,
            "capabilities": ["content.write"],
            "google_required": True,
            "reason": "Fixture",
        }
        role = self.post(self.owner, "roles", draft).json()["id"]
        grant = {"role_id": role, "scope_id": scope.pk, "reason": "Fixture"}
        self.assertEqual(
            self.post(self.owner, "assignments", {**grant, "user_id": self.student.pk}).status_code, 400
        )
        self.assertEqual(
            self.post(self.owner, "assignments", {**grant, "user_id": manager.pk}).status_code, 400
        )
        password = {"username": manager.username, "password": "Fixture-password-only-887!"}
        old_browser = Client()
        self.assertEqual(self.post(old_browser, "login", password).status_code, 200)
        self.assertEqual(self.google(Client(), manager.email, "887"), "/?google-signin=success")
        self.assertEqual(
            self.post(self.owner, "assignments", {**grant, "user_id": manager.pk}).status_code, 200
        )
        self.assertIsNone(old_browser.get("/api/session").json()["user"])
        self.assertNotEqual(self.post(Client(), "login", password).status_code, 200)
        google_browser = Client()
        self.assertEqual(self.google(google_browser, manager.email, "887"), "/?google-signin=success")
        self.assertEqual(google_browser.get("/api/session").json()["user"]["category"], "management")

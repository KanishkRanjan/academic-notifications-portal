import re
import time
import uuid
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from google.auth import crypt, jwt

from portal.models import (
    AccountMail,
    Audit,
    Batch,
    FormerGoogleIdentity,
    GoogleIdentity,
    Phone,
    Scope,
    Student,
)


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

    def new_staff(self, name):
        data = {
            "username": name,
            "email": f"{name}@newtonschool.co",
            "first_name": "New",
            "last_name": "Staff",
        }
        made = self.post(
            self.owner, "onboarding/staff", {"operation_id": str(uuid.uuid4()), **data, "reason": "Synthetic"}
        )
        self.assertEqual(made.status_code, 200, made.content)
        return User.objects.get(pk=made.json()["id"])

    def link(self):
        call_command("deliver_account_mail", verbosity=0)
        found = re.search(r"#reset_uid=([^&]+)&reset_token=(\S+)", mail.outbox[-1].body)
        return {"uid": found[1], "token": found[2]}

    def choose(self, link, password):
        return self.post(
            Client(), "password-reset/confirm", {**link, "password": password, "confirmation": password}
        ).status_code

    def test_new_staff_may_start_with_google_and_choose_a_password_later(self):
        staff, browser = self.new_staff("first.google"), Client()
        invitation = self.link()
        self.assertEqual(self.google(browser, staff.email, "701"), "/?google-signin=success")
        self.assertFalse(browser.get("/api/session").json()["user"]["must_change_password"])
        self.assertEqual(browser.get("/api/inbox").status_code, 200)
        for route in ("roles", "academic", "management", "onboarding"):
            self.assertEqual(browser.get("/api/" + route).status_code, 403)
        refused = self.post(
            browser, "password", {"current_password": "x", "new_password": "Quite-Long#8821x"}
        )
        self.assertIn("have no password yet", str(refused.json()))
        self.assertEqual(self.choose(invitation, "Quite-Long#8821x"), 400)
        self.post(Client(), "password-reset/request", {"email": staff.email})
        self.assertEqual(self.choose(self.link(), "Quite-Long#8821x"), 200)
        # A first password that somebody else knows still has to be replaced.
        known = self.new_staff("first.password")
        known.set_password("Fixture-password-only-887!")
        known.save()
        browser = Client()
        self.assertEqual(self.google(browser, known.email, "702"), "/?google-signin=success")
        self.assertTrue(browser.get("/api/session").json()["user"]["must_change_password"])
        self.assertEqual(browser.get("/api/inbox").status_code, 403)

    def test_an_unfinished_recovery_leaves_the_browser_free_for_others(self):
        other = User.objects.get(username="student2")
        data = {"user_id": self.student.pk, "email": "replacement@adypu.edu.in", "reason": "Synthetic"}
        self.assertEqual(self.post(self.owner, "student-recovery", data).status_code, 202)
        entry = Audit.objects.get(action="student.recovery.issued")
        self.assertEqual(entry.details, {"person": self.student.get_full_name()})
        call_command("deliver_account_mail", verbosity=0)
        token = mail.outbox[-1].body.split("#student_recovery=", 1)[1].split()[0]
        browser = Client()
        self.assertEqual(self.post(browser, "student-google/redeem", {"token": token}).status_code, 200)
        # A wrong account changes nothing, and the right one may still follow.
        self.assertEqual(self.google(browser, "unknown@adypu.edu.in", "900"), "/?google-signin=failed")
        self.assertEqual(self.google(browser, other.email, "901"), "/?google-signin=success")
        self.assertEqual(browser.get("/api/session").json()["user"]["id"], other.pk)
        self.assertFalse(GoogleIdentity.objects.filter(user=self.student).exists())
        self.post(browser, "logout", {})
        self.assertEqual(self.google(browser, "replacement@adypu.edu.in", "902"), "/?google-signin=failed")

    def test_a_recovery_survives_a_first_try_with_the_wrong_account(self):
        data = {"user_id": self.student.pk, "email": "replacement@adypu.edu.in", "reason": "Synthetic"}
        self.post(self.owner, "student-recovery", data)
        call_command("deliver_account_mail", verbosity=0)
        token = mail.outbox[-1].body.split("#student_recovery=", 1)[1].split()[0]
        browser = Client()
        wrong = self.google(browser, "unknown@adypu.edu.in", "900", recovery_token=token)
        self.assertEqual(wrong, "/?google-signin=failed")
        self.assertEqual(self.google(browser, data["email"], "903"), "/?google-signin=success")
        self.assertEqual(browser.get("/api/session").json()["user"]["id"], self.student.pk)

    def test_removing_a_domain_signs_out_only_the_people_on_it(self):
        staff, browsers = self.new_staff("on.domain"), {}
        phone = {"endpoint": "https://fcm.googleapis.com/x", "p256dh": "a", "auth": "b"}
        Phone.objects.create(user=staff, **phone)
        for user in (staff, self.student):
            browsers[user.pk] = Client()
            browsers[user.pk].force_login(user)

        def signed_in(user):
            return bool(browsers[user.pk].get("/api/session").json()["user"])

        def save(**values):
            now = self.owner.get("/api/account-domains").json()
            result = self.post(self.owner, "account-domains", {**now, **values, "reason": "Synthetic"})
            self.assertEqual(result.status_code, 200, result.content)

        save(student_domains=["adypu.edu.in", "example.invalid", "other.example"])
        self.assertTrue(signed_in(staff) and signed_in(self.student))
        save(management_domains=["example.invalid"])
        self.assertEqual((signed_in(staff), signed_in(self.student)), (False, True))
        self.assertFalse(Phone.objects.filter(user=staff).exists())
        save(student_domains=["other.example"])
        self.assertFalse(signed_in(self.student))
        self.assertTrue(self.owner.get("/api/session").json()["user"])

    def test_staff_link_a_replaced_google_account_after_resetting_by_email(self):
        staff = self.new_staff("replaced.google")
        self.assertEqual(self.google(Client(), staff.email, "801"), "/?google-signin=success")
        self.assertEqual(self.google(Client(), staff.email, "802"), "/?google-signin=failed")
        self.post(Client(), "password-reset/request", {"email": staff.email})
        self.assertEqual(self.choose(self.link(), "Quite-Long#8821x"), 200)
        self.assertEqual(FormerGoogleIdentity.objects.get(subject="801").user, staff)
        # Only the same college address links it, and only through a verified account of the college.
        for email, claims in (
            ("somebody.else@newtonschool.co", {}),
            (staff.email, {"email_verified": False}),
            (staff.email, {"hd": "example.com"}),
        ):
            self.assertEqual(self.google(Client(), email, "802", **claims), "/?google-signin=failed")
        self.assertEqual(self.google(Client(), staff.email, "802"), "/?google-signin=success")
        self.assertEqual(self.google(Client(), staff.email, "801"), "/?google-signin=failed")
        # A student has no password link, so the bound account of a student stays.
        self.assertEqual(self.google(Client(), self.student.email, "803"), "/?google-signin=success")
        count = AccountMail.objects.count()
        self.post(Client(), "password-reset/request", {"email": self.student.email})
        self.assertEqual(AccountMail.objects.count(), count)
        self.assertEqual(self.google(Client(), self.student.email, "804"), "/?google-signin=failed")

    def test_a_new_password_silences_the_other_phones(self):
        staff = self.new_staff("lost.phone")
        self.assertEqual(self.choose(self.link(), "Quite-Long#8821x"), 200)
        addresses = ["https://fcm.googleapis.com/lost", "https://fcm.googleapis.com/kept"]

        def add():
            for address in addresses:
                Phone.objects.create(user=staff, endpoint=address, p256dh="a", auth="b")

        def left():
            return list(Phone.objects.filter(user=staff).values_list("endpoint", flat=True))

        add()
        browser, other = Client(), Client()
        for client in (browser, other):
            data = {"username": "Lost.Phone", "password": "Quite-Long#8821x"}
            self.assertEqual(self.post(client, "login", data).status_code, 200)
        data = {"current_password": "Quite-Long#8821x", "new_password": "Other-Long#8821x"}
        self.assertEqual(self.post(browser, "password", {**data, "phone": addresses[1]}).status_code, 200)
        self.assertEqual(left(), addresses[1:])
        self.assertTrue(browser.get("/api/session").json()["user"])
        self.assertIsNone(other.get("/api/session").json()["user"])
        # Signing out also works when the session was already over.
        self.assertEqual(self.post(other, "logout", {}).status_code, 200)
        self.post(Client(), "password-reset/request", {"email": staff.email})
        self.assertEqual(self.choose(self.link(), "Third-Long#8821x"), 200)
        self.assertEqual(left(), [])

    def test_capitals_in_a_username_make_no_difference_but_share_one_limit(self):
        self.new_staff("priya.rao")
        self.assertEqual(self.choose(self.link(), "Quite-Long#8821x"), 200)

        def enter(name, password="Quite-Long#8821x"):
            return self.post(Client(), "login", {"username": name, "password": password}).status_code

        self.assertEqual([enter(n) for n in ("priya.rao", "Priya.Rao", "PRIYA.RAO")], [200] * 3)
        for name in ("priya", "priya.rao%", "priya_rao"):
            self.assertEqual(enter(name), 400)
        with override_settings(ACCOUNT_LOGIN_USER_LIMIT=2):
            self.assertEqual([enter("Priya.rao", "wrong"), enter("priya.Rao", "wrong")], [400, 400])
            self.assertEqual(enter("priya.rao"), 400)

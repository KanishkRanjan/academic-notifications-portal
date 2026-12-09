import json
import stat
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.management import call_command
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from portal import account_recovery
from portal.models import (
    AccountMail,
    AccountSecurity,
    Assignment,
    AuthRateLimit,
    Membership,
    GroupSetupPreview,
)


@override_settings(DEBUG=True)
class OnboardingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = User.objects.get(username="owner")
        self.student = User.objects.get(username="student")
        self.client = Client()
        self.client.force_login(self.owner)
        membership = Membership.objects.get(student__user=self.student)
        self.batch = membership.batch
        self.cohort = self.student.student.admission_cohort
        self.csv = "Name,Email,Roll No.\nAya Sen,aya@example.invalid,IMPORT-001\nLee,lee@example.invalid,IMPORT-002\n"

    def post(self, route, data, client=None):
        return (client or self.client).post("/api/" + route, data, content_type="application/json")

    def preview(self, csv=None):
        return self.post(
            "student-groups/preview",
            {
                "file": self.csv if csv is None else csv,
                "period": self.batch.period_id,
                "year": self.batch.year.number,
                "batches": [{"name": self.batch.name, "labs": ["Lab One", "Lab Two"]}],
                "cohort": self.cohort.pk,
                "strategy": "balanced",
            },
        )

    def staff(self, **updates):
        return {
            "operation_id": str(uuid.uuid4()),
            "username": "new.staff",
            "email": "staff@example.invalid",
            "first_name": "Pat",
            "last_name": "Singh",
            "reason": "Synthetic staff onboarding",
            **updates,
        }

    def test_import_preview_confirm_and_retry_create_once_without_passwords(self):
        before = User.objects.count()
        preview = self.preview().json()
        self.assertFalse(preview["errors"])
        self.assertIsNotNone(preview["id"])
        self.assertEqual(User.objects.count(), before)
        payload = {"operation_id": preview["id"], "reason": "Confirmed batch intake"}
        self.assertEqual(self.post("student-groups/confirm", payload).json(), {"count": 2, "confirmed": True})
        self.assertEqual(self.post("student-groups/confirm", payload).json(), {"count": 2, "confirmed": True})
        self.assertEqual(User.objects.count(), before + 2)
        self.assertEqual(AccountMail.objects.count(), 0)
        self.assertEqual(len(GroupSetupPreview.objects.get(pk=preview["id"]).result["rows"]), 2)
        for email in ["aya@example.invalid", "lee@example.invalid"]:
            user = User.objects.get(email=email)
            self.assertFalse(user.has_usable_password())
            self.assertFalse(user.is_staff)
            self.assertFalse(user.is_superuser)
            self.assertFalse(AccountSecurity.objects.get(user=user).must_change_password)
            self.assertEqual(Membership.objects.get(student__user=user).batch, self.batch)
        self.assertNotIn("password", json.dumps(preview))

    def test_bad_rows_duplicate_headers_extra_fields_and_duplicates_block_import(self):
        invalids = [
            self.csv.replace("lee@example.invalid", "aya@example.invalid"),
            self.csv.replace("IMPORT-002", "IMPORT-001"),
            self.csv.replace("lee@example.invalid", "bad-email"),
            self.csv.replace("lee@example.invalid", self.student.email),
        ]
        for value in invalids:
            response = self.preview(value)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["errors"])
            self.assertIsNone(response.json()["id"])
        self.assertEqual(self.preview("Name,Name\na,b").status_code, 400)
        self.assertEqual(self.preview(self.csv.replace("Roll No.", "is_superuser")).status_code, 400)
        self.assertFalse(
            User.objects.filter(email__in=["aya@example.invalid", "lee@example.invalid"]).exists()
        )

    def test_confirm_revalidates_and_rolls_back_all_rows_on_conflict(self):
        preview = self.preview().json()
        User.objects.create_user(username="device-staff", email="lee@example.invalid")
        self.assertEqual(
            self.post(
                "student-groups/confirm", {"operation_id": preview["id"], "reason": "Conflict test"}
            ).status_code,
            400,
        )
        self.assertFalse(User.objects.filter(email="aya@example.invalid").exists())
        self.assertFalse(AccountMail.objects.exists())
        self.assertFalse(GroupSetupPreview.objects.get(pk=preview["id"]).confirmed)

    def test_staff_is_unprivileged_idempotent_and_owner_status_is_protected(self):
        payload = self.staff()
        first = self.post("onboarding/staff", payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), self.post("onboarding/staff", payload).json())
        user = User.objects.get(pk=first.json()["id"])
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(Assignment.objects.filter(user=user).exists())
        self.assertEqual(AccountMail.objects.filter(user=user).count(), 1)
        self.assertEqual(
            self.post(
                "onboarding/staff", {**self.staff(username="privileged.staff"), "is_superuser": True}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                "onboarding/staff-status", {"user_id": self.owner.pk, "active": False, "reason": "No"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                "onboarding/staff-status", {"user_id": user.pk, "active": False, "reason": "Temporary leave"}
            ).status_code,
            200,
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_permissions_preview_author_and_expiry(self):
        preview = self.preview().json()
        for name in ["student", "publisher"]:
            client = Client()
            client.force_login(User.objects.get(username=name))
            self.assertEqual(client.get("/api/onboarding").status_code, 403)
            self.assertEqual(self.post("onboarding/staff", self.staff(), client).status_code, 403)
            self.assertEqual(
                self.post(
                    "student-groups/confirm", {"operation_id": preview["id"], "reason": "No"}, client
                ).status_code,
                403,
            )
        GroupSetupPreview.objects.filter(pk=preview["id"]).update(
            created=timezone.now() - timedelta(minutes=31)
        )
        self.assertEqual(
            self.post(
                "student-groups/confirm", {"operation_id": preview["id"], "reason": "Expired"}
            ).status_code,
            400,
        )

    def test_invite_mail_uses_fragment_no_raw_token_in_database_and_activates_once(self):
        created = self.post("onboarding/staff", self.staff()).json()
        user = User.objects.get(pk=created["id"])
        with (
            tempfile.TemporaryDirectory() as directory,
            override_settings(
                EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend",
                EMAIL_FILE_PATH=directory,
                ACCOUNT_PUBLIC_ORIGIN="http://127.0.0.1:3100",
            ),
        ):
            call_command("deliver_account_mail", verbosity=0)
            mail = "".join(p.read_text() for p in Path(directory).glob("*.log"))
            self.assertEqual(stat.S_IMODE(Path(directory).stat().st_mode), 0o700)
        url = next(line for line in mail.splitlines() if "/#reset_uid=" in line)
        parts = urlsplit(url)
        self.assertFalse(parts.query)
        values = {key: value[0] for key, value in parse_qs(parts.fragment).items()}
        payload = {
            "uid": values["reset_uid"],
            "token": values["reset_token"],
            "password": "New-Campus-Starlight#9247",
            "confirmation": "New-Campus-Starlight#9247",
        }
        guest = Client()
        self.assertTrue(
            self.post(
                "password-reset/check", {"uid": payload["uid"], "token": payload["token"]}, guest
            ).json()["valid"]
        )
        self.assertEqual(self.post("password-reset/confirm", payload, guest).status_code, 200)
        self.assertFalse(
            self.post(
                "password-reset/check", {"uid": payload["uid"], "token": payload["token"]}, guest
            ).json()["valid"]
        )
        user.refresh_from_db()
        self.assertTrue(user.check_password(payload["password"]))
        self.assertFalse(AccountSecurity.objects.get(user=user).must_change_password)
        self.assertEqual(self.post("password-reset/confirm", payload, guest).status_code, 400)
        self.assertNotIn(values["reset_token"], json.dumps(list(AccountMail.objects.values()), default=str))
        self.assertTrue(guest.login(username=user.username, password=payload["password"]))

    def test_resending_invitation_supersedes_queued_copy_and_enforces_limit(self):
        user_id = self.post("onboarding/staff", self.staff()).json()["id"]
        payload = {"operation_id": str(uuid.uuid4()), "user_id": user_id, "reason": "New link request"}
        self.assertEqual(self.post("onboarding/invite", payload).status_code, 200)
        self.assertEqual(self.post("onboarding/invite", payload).status_code, 200)
        self.assertEqual(AccountMail.objects.filter(user_id=user_id, status="queued").count(), 1)
        self.assertEqual(AccountMail.objects.filter(user_id=user_id, status="skipped").count(), 1)
        payload["operation_id"] = str(uuid.uuid4())
        self.assertEqual(self.post("onboarding/invite", payload).status_code, 200)
        payload["operation_id"] = str(uuid.uuid4())
        self.assertEqual(self.post("onboarding/invite", payload).status_code, 400)

    def test_recovery_is_generic_rate_limited_and_inactive_accounts_get_no_mail(self):
        staff = User.objects.get(username="publisher")
        guest = Client()
        with override_settings(ACCOUNT_RESET_EMAIL_LIMIT=1):
            known = self.post("password-reset/request", {"email": staff.email}, guest)
            unknown = self.post("password-reset/request", {"email": "unknown@example.invalid"}, guest)
            again = self.post("password-reset/request", {"email": staff.email}, guest)
        self.assertEqual(known.json(), unknown.json())
        self.assertEqual(known.json(), again.json())
        self.assertEqual(AccountMail.objects.filter(purpose="reset").count(), 1)
        staff.is_active = False
        staff.save()
        before = AccountMail.objects.count()
        self.post("password-reset/request", {"email": staff.email}, guest)
        self.assertEqual(AccountMail.objects.count(), before)
        self.assertTrue(
            all(
                len(key) == 64 and staff.email not in key
                for key in AuthRateLimit.objects.values_list("key", flat=True)
            )
        )

    def test_recovery_requires_csrf_valid_token_matching_passwords_and_strength(self):
        staff = User.objects.get(username="publisher")
        protected = Client(enforce_csrf_checks=True)
        self.assertEqual(
            self.post("password-reset/request", {"email": staff.email}, protected).status_code, 403
        )
        self.assertEqual(
            self.post(
                "password-reset/confirm",
                {
                    "uid": "bad",
                    "token": "bad",
                    "password": "Strong-Enough#8472",
                    "confirmation": "Strong-Enough#8472",
                },
                protected,
            ).status_code,
            403,
        )
        guest = Client()
        uid = urlsafe_base64_encode(force_bytes(staff.pk))
        token = default_token_generator.make_token(staff)
        for password, confirmation in [
            ("123456789012", "123456789012"),
            ("Strong-Enough#8472", "Mismatch#Really934"),
        ]:
            self.assertEqual(
                self.post(
                    "password-reset/confirm",
                    {"uid": uid, "token": token, "password": password, "confirmation": confirmation},
                    guest,
                ).status_code,
                400,
            )
        self.assertEqual(
            self.post(
                "password-reset/confirm",
                {
                    "uid": "bad",
                    "token": token,
                    "password": "Strong-Enough#8472",
                    "confirmation": "Strong-Enough#8472",
                },
                guest,
            ).status_code,
            400,
        )
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertEqual(
                self.post(
                    "password-reset/confirm",
                    {
                        "uid": uid,
                        "token": token,
                        "password": "Strong-Enough#8472",
                        "confirmation": "Strong-Enough#8472",
                    },
                    guest,
                ).status_code,
                400,
            )

    def test_changed_credentials_skip_queued_mail_and_reset_invalidates_old_sessions(self):
        staff = User.objects.get(username="publisher")
        self.post("password-reset/request", {"email": staff.email}, Client())
        session = Client()
        session.force_login(staff)
        token = default_token_generator.make_token(staff)
        data = {
            "uid": urlsafe_base64_encode(force_bytes(staff.pk)),
            "token": token,
            "password": "Another-Galaxy#2749",
            "confirmation": "Another-Galaxy#2749",
        }
        self.assertEqual(self.post("password-reset/confirm", data, Client()).status_code, 200)
        self.assertIsNone(session.get("/api/session").json()["user"])
        with (
            tempfile.TemporaryDirectory() as directory,
            override_settings(
                EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend", EMAIL_FILE_PATH=directory
            ),
        ):
            call_command("deliver_account_mail", verbosity=0)
            self.assertFalse(list(Path(directory).glob("*.log")))
        self.assertEqual(AccountMail.objects.get().status, "skipped")

    def test_login_limits_are_shared_and_trusted_origin_ignores_host_header(self):
        staff = User.objects.get(username="publisher")
        guest = Client()
        staff.set_password("Login-Test#839475")
        staff.save()
        with override_settings(ACCOUNT_LOGIN_USER_LIMIT=1):
            self.assertEqual(
                self.post("login", {"username": staff.username, "password": "wrong"}, guest).status_code,
                400,
            )
            self.assertEqual(
                self.post(
                    "login", {"username": staff.username, "password": "Login-Test#839475"}, guest
                ).status_code,
                400,
            )
        with override_settings(ACCOUNT_PUBLIC_ORIGIN="https://campus.example.invalid", DEBUG=False):
            self.assertTrue(account_recovery.link(staff).startswith("https://campus.example.invalid/#"))
        with override_settings(ACCOUNT_PUBLIC_ORIGIN="http://campus.example.invalid", DEBUG=False):
            from django.core.exceptions import ValidationError

            with self.assertRaises(ValidationError):
                account_recovery.link(staff)

"""Django reset tokens, queued mail and database-backed request limits."""

from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import serializers
from . import access, account_domains, onboarding
from .academic_api import StrictInput
from .models import AccountMail, AccountSecurity, AuthRateLimit


class LoginInput(StrictInput):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class ResetRequestInput(StrictInput):
    email = serializers.EmailField(max_length=254)


class ResetCheckInput(StrictInput):
    uid = serializers.CharField(max_length=100)
    token = serializers.CharField(max_length=200)


def valid_link(data):
    try:
        user_id = urlsafe_base64_decode(data["uid"]).decode()
        if not user_id.isdecimal():
            return False
        user = User.objects.get(pk=int(user_id), is_active=True)
    except (ValueError, TypeError, UnicodeDecodeError, OverflowError, User.DoesNotExist):
        return False
    return (
        not access.is_student(user)
        and account_domains.allowed_email(user.email, "management")
        and default_token_generator.check_token(user, data["token"])
    )


class ResetConfirmInput(StrictInput):
    uid = serializers.CharField(max_length=100)
    token = serializers.CharField(max_length=200)
    password = serializers.CharField(min_length=12, max_length=128, trim_whitespace=False)
    confirmation = serializers.CharField(min_length=12, max_length=128, trim_whitespace=False)


@transaction.atomic
def allowed(kind, value, limit, seconds):
    # The portal lock makes limits shared across workers, including new keys.
    access.lock_portal()
    key = salted_hmac("portal.auth.rate", kind + ":" + value, algorithm="sha256").hexdigest()
    row, _ = AuthRateLimit.objects.get_or_create(pk=key)
    now = timezone.now()
    if row.starts <= now - timedelta(seconds=seconds):
        row.starts = now
        row.count = 0
    if row.count >= limit:
        return False
    row.count += 1
    row.save(update_fields=["starts", "count"])
    return True


def login_allowed(request, username):
    ip = request.META.get("REMOTE_ADDR", "")
    return allowed("login-ip", ip, settings.ACCOUNT_LOGIN_IP_LIMIT, 900) and allowed(
        "login-user", str(username).casefold(), settings.ACCOUNT_LOGIN_USER_LIMIT, 900
    )


@transaction.atomic
def request_reset(request, email):
    ip = request.META.get("REMOTE_ADDR", "")
    if not allowed("reset-ip", ip, settings.ACCOUNT_RESET_IP_LIMIT, 3600) or not allowed(
        "reset-email", email.casefold(), settings.ACCOUNT_RESET_EMAIL_LIMIT, 3600
    ):
        return
    if not account_domains.allowed_email(email, "management"):
        return
    users = User.objects.filter(email__iexact=email, is_active=True, student__isnull=True)
    for user in users:
        # Invitation-only users may establish their first password through this flow.
        if (
            user.has_usable_password()
            or AccountSecurity.objects.filter(user=user, must_change_password=True).exists()
        ):
            AccountMail.objects.create(user=user, purpose="reset", credential_stamp=onboarding.stamp(user))


def link(user):
    origin = settings.ACCOUNT_PUBLIC_ORIGIN.rstrip("/")
    parsed = urlsplit(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or (not settings.DEBUG and parsed.scheme != "https")
    ):
        raise ValidationError("Configure a trusted HTTPS account origin for production.")
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f"{origin}/#reset_uid={uid}&reset_token={token}"


@transaction.atomic
def confirm(data):
    try:
        user_id = urlsafe_base64_decode(data["uid"]).decode()
        if not user_id.isdecimal():
            raise ValueError
        user = User.objects.select_for_update().get(pk=int(user_id), is_active=True)
    except (ValueError, TypeError, UnicodeDecodeError, OverflowError, User.DoesNotExist) as exc:
        raise ValidationError("This link is invalid or expired. Request a new one.") from exc
    if (
        access.is_student(user)
        or not account_domains.allowed_email(user.email, "management")
        or not default_token_generator.check_token(user, data["token"])
    ):
        raise ValidationError("This link is invalid or expired. Request a new one.")
    form = SetPasswordForm(user, {"new_password1": data["password"], "new_password2": data["confirmation"]})
    if not form.is_valid():
        raise ValidationError([str(message) for errors in form.errors.values() for message in errors])
    user = form.save()
    AccountSecurity.objects.update_or_create(user=user, defaults={"must_change_password": False})
    access.audit(user, "account.password.reset", user.pk, "Email reset or invitation link")

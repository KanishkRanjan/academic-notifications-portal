"""Django reset tokens, queued mail and database-backed request limits."""

import ipaddress
import secrets
from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core import signing
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import serializers
from . import access, account_domains, onboarding
from .academic_api import StrictInput
from .models import AccountMail, AccountSecurity, AuthRateLimit, FormerGoogleIdentity, GoogleIdentity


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


def _hash(kind, value):
    return salted_hmac("portal.auth.rate", kind + ":" + value, algorithm="sha256").hexdigest()


@transaction.atomic
def allowed(kind, value, limit, seconds):
    """Count one more attempt, unless there were too many. The count is shared by all workers."""
    key = _hash(kind, value)
    AuthRateLimit.objects.get_or_create(pk=key)
    row = AuthRateLimit.objects.select_for_update().get(pk=key)
    now = timezone.now()
    if row.starts <= now - timedelta(seconds=seconds):
        row.starts = now
        row.count = 0
    if row.count >= limit:
        return False
    row.count += 1
    row.save(update_fields=["starts", "count"])
    return True


def forgive(kind, value):
    """Take one attempt back."""
    AuthRateLimit.objects.filter(pk=_hash(kind, value), count__gt=0).update(count=F("count") - 1)


def client_address(request):
    """Where a request comes from. One connection can use a whole IPv6 /64, so that counts as one."""
    value = request.META.get("REMOTE_ADDR", "")
    if settings.TRUST_CLIENT_ADDRESS:
        # The gateway replaces this header, so a visitor cannot choose it.
        value = request.META.get("HTTP_X_CLIENT_ADDRESS") or value
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return value[:100]
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def known_username(typed):
    """The username as it was given out. Capitals make no difference, as no two accounts differ only there."""
    names = User.objects.filter(username__iexact=typed).values_list("username", flat=True)[:2]
    return names[0] if len(names) == 1 else typed


class SignInAttempt:
    """Limits wrong passwords, without letting one person lock another one out.

    The whole college can share one address, so a device that this person signed in on before has a
    count of its own. Every other device shares the counts of its address and of the username. An
    attempt counts before the password is checked, so many at once cannot slip through, and is taken
    back when the password was right. A new password makes every device unknown again.
    """

    COOKIE = "campus-device"
    SALT = "portal.device"
    LASTS = 180 * 24 * 60 * 60

    def __init__(self, request, username):
        name, address = username.casefold(), client_address(request)
        password = User.objects.filter(username=username).values_list("password", flat=True).first()
        self.owner = _hash("device-of", f"{name}:{password or ''}")
        device = self._device(request)
        self.limits = (
            [("login-device", f"{device}:{name}", settings.ACCOUNT_LOGIN_USER_LIMIT)]
            if device
            else [
                ("login-pair", f"{address}:{name}", settings.ACCOUNT_LOGIN_USER_LIMIT),
                ("login-user", name, settings.ACCOUNT_LOGIN_NAME_LIMIT),
                ("login-ip", address, settings.ACCOUNT_LOGIN_IP_LIMIT),
            ]
        )

    def _device(self, request):
        try:
            device, owner = signing.loads(
                request.COOKIES.get(self.COOKIE, ""), salt=self.SALT, max_age=self.LASTS
            )
        except (signing.BadSignature, TypeError, ValueError):
            return None
        return device if owner == self.owner else None

    def allowed(self):
        return all(allowed(kind, value, limit, 900) for kind, value, limit in self.limits)

    def succeeded(self, response):
        for kind, value, _ in self.limits:
            forgive(kind, value)
        response.set_cookie(
            self.COOKIE,
            signing.dumps([secrets.token_urlsafe(16), self.owner], salt=self.SALT),
            max_age=self.LASTS,
            path="/api/login",
            httponly=True,
            secure=settings.SESSION_COOKIE_SECURE,
            samesite="Strict",
        )
        return response


@transaction.atomic
def request_reset(request, email):
    if not allowed("reset-ip", client_address(request), settings.ACCOUNT_RESET_IP_LIMIT, 3600) or not allowed(
        "reset-email", email.casefold(), settings.ACCOUNT_RESET_EMAIL_LIMIT, 3600
    ):
        return
    if not account_domains.allowed_email(email, "management"):
        return
    users = User.objects.filter(email__iexact=email, is_active=True, student__isnull=True)
    for user in users:
        # Those who were invited, or only used Google so far, choose their first password this way.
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
    access.sign_out_everywhere(user)
    # The college may have replaced the Google account. Whoever reads this mailbox links it again at the
    # next Google sign-in, which still needs a verified college account with this same address.
    identity = GoogleIdentity.objects.filter(user=user).first()
    if identity:
        FormerGoogleIdentity.objects.update_or_create(subject=identity.subject, defaults={"user": user})
        identity.delete()
    access.audit(user, "account.password.reset", user.pk, "Email reset or invitation link")

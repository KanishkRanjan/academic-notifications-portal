"""Google-only student login and staff-issued, recovery-only re-linking."""

import base64
import hashlib
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from google.auth import jwt
from google.auth.exceptions import GoogleAuthError
from rest_framework import serializers

from . import access, account_domains, google_calendar, google_meet, meetings, newcomers
from .academic_api import StrictInput
from .models import (
    AccountMail,
    AccountSecurity,
    FormerGoogleIdentity,
    GoogleIdentity,
    GoogleSignInAttempt,
    Scope,
    StudentRecovery,
)

RECOVERY_SALT = "portal.student.google.recovery"
RECOVERY_SECONDS = 30 * 60
GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v1/certs"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


class RecoveryInput(StrictInput):
    user_id = serializers.IntegerField(min_value=1)
    email = serializers.EmailField(max_length=254, required=False)
    reason = serializers.CharField(max_length=500)


class CancelInput(StrictInput):
    user_id = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=500)


@transaction.atomic
def cancel(actor, data):
    access.require(actor, "accounts.recover", scope=Scope.objects.get(pk=1))
    access.lock_portal()
    StudentRecovery.objects.filter(user_id=data["user_id"], closed_at=None).update(closed_at=timezone.now())
    student = User.objects.filter(pk=data["user_id"]).first()
    access.audit(
        actor,
        "student.recovery.cancelled",
        data["user_id"],
        data["reason"],
        {"person": student.get_full_name() or student.username} if student else None,
    )


class RedeemInput(StrictInput):
    token = serializers.CharField(max_length=250)


def configured():
    try:
        uri = urlsplit(settings.GOOGLE_SIGNIN_REDIRECT_URI)
        return bool(
            settings.GOOGLE_SIGNIN_CLIENT_ID
            and settings.GOOGLE_SIGNIN_CLIENT_SECRET
            and uri.hostname
            and not (uri.username or uri.password or uri.query or uri.fragment)
            and uri.path == "/api/student-google/callback"
            and (
                uri.scheme == "https"
                or settings.DEBUG
                and uri.scheme == "http"
                and uri.hostname in {"localhost", "127.0.0.1"}
            )
        )
    except ValueError:
        return False


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@transaction.atomic
def issue(actor, data):
    access.require(actor, "accounts.recover", scope=Scope.objects.get(pk=1))
    access.lock_portal()
    user = (
        User.objects.select_for_update()
        .filter(pk=data["user_id"], is_active=True, student__isnull=False)
        .first()
    )
    if user is None:
        raise ValidationError("Select an active student account.")
    email = data.get("email", user.email).strip().casefold()
    if not account_domains.allowed_email(email, "student"):
        raise ValidationError("Use an approved student email domain.")
    if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
        raise ValidationError("That email is already registered.")
    StudentRecovery.objects.filter(user=user, closed_at=None).update(closed_at=timezone.now())
    grant = StudentRecovery.objects.create(
        user=user, issued_by=actor, email=email, expires=timezone.now() + timedelta(seconds=RECOVERY_SECONDS)
    )
    AccountMail.objects.create(
        user=user, requested_by=actor, purpose="recovery", recovery=grant, credential_stamp=""
    )
    access.audit(
        actor,
        "student.recovery.issued",
        grant.pk,
        data["reason"],
        {"person": user.get_full_name() or user.username},
    )
    return grant


def recovery_link(grant):
    origin = settings.ACCOUNT_PUBLIC_ORIGIN.rstrip("/")
    parsed = urlsplit(origin)
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or (
            parsed.scheme != "https"
            and not (
                settings.DEBUG and parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
            )
        )
    ):
        raise ValidationError("Configure a trusted account origin.")
    token = signing.dumps(str(grant.pk), salt=RECOVERY_SALT)
    return f"{origin}/#student_recovery={token}"


@transaction.atomic
def redeem(request, token):
    try:
        identifier = signing.loads(token, salt=RECOVERY_SALT, max_age=RECOVERY_SECONDS)
        grant = StudentRecovery.objects.select_for_update().get(
            pk=identifier, expires__gt=timezone.now(), redeemed_at=None, closed_at=None, user__is_active=True
        )
    except (signing.BadSignature, StudentRecovery.DoesNotExist, ValidationError, ValueError):
        raise ValidationError("This recovery link is invalid or expired.") from None
    grant.redeemed_at = timezone.now()
    grant.save(update_fields=["redeemed_at"])
    if request.user.is_authenticated:
        raise PermissionDenied("Sign out before starting account recovery.")
    request.session.flush()
    request.session["student_recovery"] = str(grant.pk)
    request.session.save()


def begin(request):
    if not configured():
        raise ValidationError("Google sign-in is unavailable.")
    if request.user.is_authenticated:
        raise PermissionDenied("Sign out before starting a new sign-in.")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    nonce = secrets.token_urlsafe(32)
    # A visitor who does not finish leaves a session behind, so this one is short.
    request.session.set_expiry(RECOVERY_SECONDS)
    if not request.session.session_key:
        request.session.save()
    GoogleSignInAttempt.objects.filter(expires__lte=timezone.now()).delete()
    GoogleSignInAttempt.objects.create(
        state_hash=digest(state),
        session_hash=digest(request.session.session_key),
        expires=timezone.now() + timedelta(minutes=10),
    )
    request.session["student_google_verifier"] = verifier
    request.session["student_google_nonce"] = nonce
    return (
        google_meet.AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": settings.GOOGLE_SIGNIN_CLIENT_ID,
                "redirect_uri": settings.GOOGLE_SIGNIN_REDIRECT_URI,
                "response_type": "code",
                "scope": "openid email",
                "state": state,
                "nonce": nonce,
                "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("="),
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
    )


def complete(request):
    if not configured() or request.user.is_authenticated:
        raise ValidationError("Start a new Google sign-in.")
    verifier = request.session.get("student_google_verifier")
    nonce = request.session.get("student_google_nonce")
    session_key = request.session.session_key
    if not verifier or not nonce or not session_key:
        raise ValidationError("Start a new Google sign-in.")
    deleted, _ = GoogleSignInAttempt.objects.filter(
        state_hash=digest(request.GET.get("state", "")),
        session_hash=digest(session_key),
        expires__gt=timezone.now(),
    ).delete()
    if deleted != 1:
        raise ValidationError("Start a new Google sign-in.")
    request.session.pop("student_google_verifier", None)
    request.session.pop("student_google_nonce", None)
    if request.GET.get("error") or not request.GET.get("code"):
        raise ValidationError("Google sign-in was not completed.")
    token = google_meet.http_request(
        "POST",
        google_meet.TOKEN_URL,
        data={
            "client_id": settings.GOOGLE_SIGNIN_CLIENT_ID,
            "client_secret": settings.GOOGLE_SIGNIN_CLIENT_SECRET,
            "code": request.GET["code"],
            "grant_type": "authorization_code",
            "redirect_uri": settings.GOOGLE_SIGNIN_REDIRECT_URI,
            "code_verifier": verifier,
        },
    ).get("id_token")
    if not isinstance(token, str) or not token:
        raise ValidationError("Google sign-in was not completed.")
    certificates = google_meet.http_request("GET", GOOGLE_CERTS_URL)
    try:
        info = jwt.decode(
            token,
            certs=certificates,
            audience=settings.GOOGLE_SIGNIN_CLIENT_ID,
            clock_skew_in_seconds=30,
        )
    except (GoogleAuthError, TypeError, ValueError):
        raise ValidationError("Google sign-in could not be verified.") from None
    if info.get("iss") not in GOOGLE_ISSUERS or info.get("nonce") != nonce:
        raise ValidationError("Google sign-in could not be verified.")
    user = bind(info, request.session.get("student_recovery"))
    request.session.pop("student_recovery", None)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session["portal_authentication"] = "google"
    request.session.set_expiry(None)
    newcomers.ask(user)


@transaction.atomic
def bind(info, recovery_id=None):
    subject, email, hosted_domain = info.get("sub"), info.get("email"), info.get("hd")
    if (
        not isinstance(subject, str)
        or not re.fullmatch(r"[0-9]{1,200}", subject)
        or not isinstance(email, str)
        or not isinstance(hosted_domain, str)
        or info.get("email_verified") is not True
    ):
        raise ValidationError("Use your college Google account.")
    email = email.strip().casefold()
    state = access.lock_portal()
    query = User.objects.select_for_update(of=("self",)).filter(is_active=True)
    grant = None
    # A recovery that was not finished, or is for another address, does not stand in the way.
    if recovery_id:
        grant = (
            StudentRecovery.objects.select_for_update()
            .filter(
                pk=recovery_id,
                expires__gt=timezone.now(),
                redeemed_at__isnull=False,
                closed_at=None,
                email=email,
            )
            .first()
        )
    if grant:
        user = query.filter(pk=grant.user_id, student__isnull=False).first()
    else:
        candidates = list(query.filter(email__iexact=email)[:2])
        user = candidates[0] if len(candidates) == 1 else None
    if user is None or GoogleIdentity.objects.filter(subject=subject).exclude(user=user).exists():
        raise ValidationError("Could not match an active student account.")
    category = "student" if access.is_student(user) else "management"
    domains = state.student_domains if category == "student" else state.management_domains
    if not account_domains.allowed_email(email, category, state) or hosted_domain.casefold() not in domains:
        raise ValidationError("Use your college Google account.")
    identity = GoogleIdentity.objects.filter(user=user).first()
    if not grant and identity and identity.subject != subject:
        raise ValidationError("Contact management to recover your account.")
    if grant:
        if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
            raise ValidationError("Could not match an active student account.")
        before, user.email = user.email, email
        user.set_unusable_password()
        user.save(update_fields=["email", "password"])
        meetings.address_changed(user)
        google_calendar.address_changed(user, before)
        # Whoever had the old account may still hold a phone or a browser that is signed in.
        access.sign_out_everywhere(user)
        grant.closed_at = timezone.now()
        grant.save(update_fields=["closed_at"])
        access.audit(user, "student.recovery.completed", grant.pk)
    if identity and identity.subject != subject:
        FormerGoogleIdentity.objects.update_or_create(subject=identity.subject, defaults={"user": user})
    FormerGoogleIdentity.objects.filter(subject=subject).delete()
    GoogleIdentity.objects.update_or_create(user=user, defaults={"subject": subject})
    # Google has said who this is, and there is no first password that somebody else knows.
    if category == "student" or not user.has_usable_password():
        AccountSecurity.objects.filter(user=user, must_change_password=True).update(
            must_change_password=False
        )
    return user

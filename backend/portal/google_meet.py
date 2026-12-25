"""Google's OAuth/Meet HTTP boundary. Provider response bodies are never logged."""

import base64
import hashlib
import json
import re
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode, urlsplit
import httpx
from cryptography.fernet import Fernet, MultiFernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from . import access
from .models import FormerGoogleIdentity, GoogleIdentity, MeetAccount, MeetAuthorization

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_URL = "https://meet.googleapis.com/v2/"
# Calls that Campus made: their links, guest lists and attendance. Nothing else in the account.
MEET_SCOPES = {"https://www.googleapis.com/auth/meetings.space.created"}
PATIENCE = 20  # seconds for one answer from Google


class ProviderError(Exception):
    def __init__(self, message, retryable=False, refused=False, status=None):
        self.refused = refused  # Google ended the permission itself, so trying again cannot help.
        self.retryable = retryable
        self.status = status
        super().__init__(message)


def cipher():
    try:
        return MultiFernet(
            [Fernet(k.strip().encode()) for k in settings.MEET_TOKEN_KEY.split(",") if k.strip()]
        )
    except (ValueError, TypeError):
        raise ValidationError("Google Meet token encryption is not configured.") from None


def configured():
    try:
        uri = urlsplit(settings.MEET_REDIRECT_URI)
    except ValueError:
        return False
    if not (settings.MEET_CLIENT_ID and settings.MEET_CLIENT_SECRET and uri.netloc):
        return False
    if uri.path != "/api/google/callback" or uri.query or uri.fragment or uri.username or uri.password:
        return False
    if uri.scheme != "https" and not (
        settings.DEBUG and uri.scheme == "http" and uri.hostname in {"localhost", "127.0.0.1"}
    ):
        return False
    try:
        cipher()
    except ValidationError:
        return False
    return True


def require_configuration():
    if not configured():
        raise ValidationError("Google Meet is not configured. Link sharing remains available.")


def seal(value):
    return cipher().encrypt(json.dumps(value).encode()).decode()


def unseal(value):
    try:
        return json.loads(cipher().decrypt(value.encode()))
    except (InvalidToken, ValueError, TypeError):
        raise ProviderError("Google credentials cannot be decrypted. Check the key or reconnect.") from None


def permission_ended(response):
    """Whether Google says that the stored permission was withdrawn or ran out."""
    try:
        return response.status_code == 400 and response.json()["error"] == "invalid_grant"
    except (ValueError, KeyError, TypeError):
        return False


def http_request(method, url, timeout=PATIENCE, **kwargs):
    try:
        response = httpx.request(method, url, timeout=timeout, follow_redirects=False, **kwargs)
    except httpx.TransportError:
        raise ProviderError("Google could not be reached. Try again later.", retryable=True) from None
    if response.status_code >= 400 or response.is_redirect:
        if response.status_code in {401, 403}:
            raise ProviderError(
                "Google did not allow this. Connect the Google account for meetings again.",
                status=response.status_code,
            )
        raise ProviderError(
            "Google rejected the request or is temporarily unavailable.",
            retryable=response.status_code == 429 or response.status_code >= 500,
            refused=url == TOKEN_URL and permission_ended(response),
            status=response.status_code,
        )
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (ValueError, TypeError):
        raise ProviderError("Google returned an invalid response.") from None


def begin(request, purpose):
    """The address at Google where someone connects their own account, or the one that makes the links."""
    if purpose not in {"identity", "host"}:
        raise ValidationError("Choose which Google account to connect.")
    if purpose == "host":
        access.require_global(request.user, "meeting.account")
    require_configuration()
    if not request.session.session_key:
        request.session.save()
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    MeetAuthorization.objects.filter(user=request.user, expires__lt=timezone.now()).delete()
    MeetAuthorization.objects.create(
        state_hash=hashlib.sha256(state.encode()).hexdigest(),
        user=request.user,
        session_hash=hashlib.sha256(request.session.session_key.encode()).hexdigest(),
        verifier_ciphertext=seal(verifier),
        purpose=purpose,
        expires=timezone.now() + timedelta(minutes=10),
    )
    scopes = {"openid", "email"} | (MEET_SCOPES if purpose == "host" else set())
    params = {
        "client_id": settings.MEET_CLIENT_ID,
        "redirect_uri": settings.MEET_REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(sorted(scopes)),
        "state": state,
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode(),
        "code_challenge_method": "S256",
        "prompt": "consent select_account",
    }
    if purpose == "host":
        params["access_type"] = "offline"
    return AUTH_URL + "?" + urlencode(params)


def complete(request):
    require_configuration()
    # Consume state before network I/O. A failed exchange requires a fresh connection attempt.
    with transaction.atomic():
        state = request.GET.get("state", "")
        auth = (
            MeetAuthorization.objects.select_for_update()
            .filter(state_hash=hashlib.sha256(state.encode()).hexdigest())
            .first()
        )
        session_hash = hashlib.sha256((request.session.session_key or "").encode()).hexdigest()
        if (
            not auth
            or auth.user_id != request.user.pk
            or auth.session_hash != session_hash
            or auth.expires < timezone.now()
        ):
            raise ValidationError("Google connection expired or belongs to another session. Start again.")
        purpose, verifier = auth.purpose, unseal(auth.verifier_ciphertext)
        auth.delete()
    if request.GET.get("error") or not request.GET.get("code"):
        raise ValidationError("Google connection was cancelled. No account was connected.")
    if purpose == "host" and not access.has_global(request.user, "meeting.account"):
        raise ValidationError("Your permissions changed. No account was connected.")
    token = request_provider_token(
        {
            "code": request.GET["code"],
            "grant_type": "authorization_code",
            "redirect_uri": settings.MEET_REDIRECT_URI,
            "code_verifier": verifier,
        }
    )
    info = http_request("GET", USERINFO_URL, headers={"Authorization": "Bearer " + token["access_token"]})
    subject, email = info.get("sub", ""), info.get("email")
    if (
        not isinstance(subject, str)
        or not re.fullmatch(r"[0-9]{1,200}", subject)
        or info.get("email_verified") is not True
        or not isinstance(email, str)
        or not email
    ):
        raise ValidationError("Google did not confirm the address of this account.")
    if purpose == "host":
        return _connect_host(request.user, subject, email, token)
    if not request.user.email or email.casefold() != request.user.email.casefold():
        raise ValidationError(
            "Choose the Google account that has the same email address as your Campus account."
        )
    if settings.MEET_ALLOWED_DOMAIN and info.get("hd") != settings.MEET_ALLOWED_DOMAIN:
        raise ValidationError("Use your college Google Workspace account.")
    with transaction.atomic():
        # Serialize identity binding for one portal account; uniqueness also guards Google subject reuse.
        from django.contrib.auth.models import User

        User.objects.select_for_update().get(pk=request.user.pk)
        existing = GoogleIdentity.objects.filter(user=request.user).first()
        if GoogleIdentity.objects.filter(subject=subject).exclude(user=request.user).exists() or (
            existing and existing.subject != subject
        ):
            raise ValidationError(
                "This Google identity conflicts with an existing connection. Contact an administrator."
            )
        FormerGoogleIdentity.objects.filter(subject=subject).delete()
        GoogleIdentity.objects.get_or_create(user=request.user, subject=subject)
        access.audit(request.user, "google.connected", purpose, "Verified Google account connection")


@transaction.atomic
def _connect_host(user, subject, email, token):
    """Make this the account for new meetings. It may be any account, also one that nobody here signs in with."""
    if not MEET_SCOPES.issubset(set(token.get("scope", "").split())) or not token.get("refresh_token"):
        raise ValidationError("Google did not allow Campus to make meetings. Connect again and allow it.")
    access.lock_portal()
    MeetAccount.objects.filter(current=True).exclude(subject=subject).update(current=False)
    account, _ = MeetAccount.objects.update_or_create(
        subject=subject,
        defaults={
            "email": email,
            "token_ciphertext": seal(token),
            "current": True,
            "connected_by": user,
            "connected_at": timezone.now(),
        },
    )
    access.audit(user, "google.connected", account.pk, "Google account for meetings")


def request_provider_token(values, timeout=PATIENCE):
    token = http_request(
        "POST",
        TOKEN_URL,
        timeout=timeout,
        data={"client_id": settings.MEET_CLIENT_ID, "client_secret": settings.MEET_CLIENT_SECRET, **values},
    )
    if not isinstance(token.get("access_token"), str) or not token["access_token"]:
        raise ProviderError("Google did not return an access token.")
    seconds = token.get("expires_in")
    if not isinstance(seconds, int) or seconds <= 0 or seconds > 86400:
        raise ProviderError("Google returned an invalid token expiry.")
    token["expires_at"] = (timezone.now() + timedelta(seconds=seconds)).timestamp()
    return {k: token[k] for k in ("access_token", "refresh_token", "expires_at", "scope") if k in token}


NOT_CONNECTED = "The Google account of this meeting is not connected."


def _stored_token(account_id):
    account = MeetAccount.objects.filter(pk=account_id).first()
    if not account or not account.token_ciphertext:
        raise ProviderError(NOT_CONNECTED)
    return account.token_ciphertext, unseal(account.token_ciphertext)


def _works(token, rejected):
    soon = (timezone.now() + timedelta(seconds=60)).timestamp()
    return token["expires_at"] > soon and token["access_token"] != rejected


def access_token(account_id, timeout=PATIENCE, rejected=None):
    """A token for the Meet API, renewed when it is about to run out or when Google rejected it.

    Nothing is locked while Google answers. Whoever saves a meeting would wait for the account, and
    everybody else for them.
    """
    require_configuration()
    stored, token = _stored_token(account_id)
    if _works(token, rejected):
        return token["access_token"]
    try:
        new = request_provider_token(
            {"grant_type": "refresh_token", "refresh_token": token["refresh_token"]}, timeout
        )
    except ProviderError as error:
        if not error.refused:
            raise
        new = None
    with transaction.atomic():
        # A permission that ended is worth nothing. Without it the page says so and offers to connect.
        saved = MeetAccount.objects.filter(pk=account_id, token_ciphertext=stored).update(
            token_ciphertext=seal({**token, **new}) if new else ""
        )
        if saved and not new:
            access.audit(None, "google.ended", account_id)
    if saved and new:
        return new["access_token"]
    if saved:
        raise ProviderError(
            "Google ended the permission of the account for meetings. It must be connected again."
        )
    # Somebody else renewed it, connected it again or removed it meanwhile.
    _, token = _stored_token(account_id)
    if _works(token, rejected):
        return token["access_token"]
    raise ProviderError("The Google account was changed just now. Try again.", retryable=True)


def usable(account):
    """Whether the portal holds a permission from this account that it can still read."""
    try:
        return bool(account and account.token_ciphertext and unseal(account.token_ciphertext))
    except (ProviderError, ValidationError):
        return False


def current():
    """The account that makes the links of new meetings, if there is one that works."""
    account = MeetAccount.objects.filter(current=True).first() if configured() else None
    return account if usable(account) else None


def status(user):
    """What the Meetings page needs to know about Google. Only those who connect the account see which it is."""
    may_connect = access.has_global(user, "meeting.account")
    return {
        "configured": configured(),
        "identity_connected": GoogleIdentity.objects.filter(user=user).exists(),
        "automatic": current() is not None,
        "accounts": [
            {
                "id": row.pk,
                "email": row.email,
                "capacity": row.capacity,
                "current": row.current,
                "working": usable(row),
            }
            for row in MeetAccount.objects.exclude(token_ciphertext="", current=False).order_by(
                "-current", "-connected_at"
            )
        ]
        if may_connect
        else None,
    }


def capacity():
    """How many people one call of the account for meetings takes."""
    return MeetAccount.objects.filter(current=True).values_list("capacity", flat=True).first() or 100


@transaction.atomic
def set_capacity(user, account_id, capacity):
    access.require_global(user, "meeting.account")
    if not isinstance(capacity, int) or isinstance(capacity, bool) or not 2 <= capacity <= 1000:
        raise ValidationError({"capacity": "Enter a number from 2 to 1,000."})
    account = MeetAccount.objects.select_for_update().filter(pk=account_id).first()
    if not account:
        raise ValidationError("This Google account is no longer connected.")
    before, account.capacity = account.capacity, capacity
    account.save(update_fields=["capacity"])
    access.audit(user, "google.capacity", account.pk, details={"before": before, "after": capacity})


def api(account_id, method, resource, timeout=PATIENCE, **kwargs):
    """Ask Google Meet. The time limit counts for the token too, if that has to be renewed first."""
    until = time.monotonic() + timeout

    def left():
        return max(0.1, until - time.monotonic())

    def ask(token):
        headers = {"Authorization": "Bearer " + token}
        return http_request(method, API_URL + resource, timeout=left(), headers=headers, **kwargs)

    token = access_token(account_id, timeout)
    try:
        return ask(token)
    except ProviderError as error:
        if error.status != 401:
            raise
    # Google no longer takes this token. Renewing it shows whether the permission itself has ended.
    return ask(access_token(account_id, left(), rejected=token))


def pages(account_id, resource, key, params=None):
    seen = set()
    params = dict(params or {}, pageSize=100)
    for _ in range(1000):
        data = api(account_id, "GET", resource, params=params)
        rows = data.get(key, [])
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise ProviderError("Google returned invalid attendance data.")
        yield from rows
        token = data.get("nextPageToken")
        if not token:
            return
        if not isinstance(token, str) or token in seen:
            raise ProviderError("Google returned invalid pagination.")
        seen.add(token)
        params["pageToken"] = token
    raise ProviderError("Google pagination exceeded the import limit.")


def disconnect(user, account_id):
    """Take the permission of an account back at Google, then forget it here."""
    access.require_global(user, "meeting.account")
    require_configuration()
    account = MeetAccount.objects.filter(pk=account_id).first()
    if not account:
        return
    try:
        token = unseal(account.token_ciphertext) if account.token_ciphertext else None
    except ProviderError:
        # The key was replaced, so nobody can use this permission or ask Google to end it.
        token = None
    if token:
        # Revoke first; if Google is unreachable, retain credentials and show an honest failure.
        try:
            response = httpx.post(
                REVOKE_URL, data={"token": token["refresh_token"]}, timeout=20, follow_redirects=False
            )
        except httpx.TransportError:
            raise ProviderError("Google could not be reached, so the account is still connected.") from None
        if response.status_code not in {200, 400}:
            raise ProviderError("Google refused to end the permission. Try again.")
    # Not when somebody connected it again meanwhile. A token that was only renewed goes as well.
    MeetAccount.objects.filter(pk=account.pk, connected_at=account.connected_at).update(
        token_ciphertext="", current=False
    )
    access.audit(user, "google.disconnected", account.pk, "Google account for meetings")

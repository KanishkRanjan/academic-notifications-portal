"""Google's OAuth/Meet HTTP boundary. Provider response bodies are never logged."""

import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit
import httpx
from cryptography.fernet import Fernet, MultiFernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from . import access
from .models import GoogleIdentity, Organizer, MeetAuthorization

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_URL = "https://meet.googleapis.com/v2/"
MEET_SCOPES = {
    "https://www.googleapis.com/auth/meetings.space.created",
    "https://www.googleapis.com/auth/meetings.space.readonly",
}


class ProviderError(Exception):
    def __init__(self, message, retryable=False, uncertain=False, refused=False):
        self.refused = refused  # Google ended the permission itself, so trying again cannot help.
        self.retryable = retryable
        self.uncertain = uncertain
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


def http_request(method, url, **kwargs):
    try:
        response = httpx.request(method, url, timeout=20, follow_redirects=False, **kwargs)
    except httpx.TransportError:
        raise ProviderError(
            "Google could not be reached. Try again later.", retryable=True, uncertain=method == "POST"
        ) from None
    if response.status_code >= 400 or response.is_redirect:
        if response.status_code in {401, 403}:
            raise ProviderError("Google authorization is unavailable. Reconnect or check Workspace access.")
        raise ProviderError(
            "Google rejected the request or is temporarily unavailable.",
            retryable=response.status_code == 429 or response.status_code >= 500,
            uncertain=method == "POST" and response.status_code >= 500,
            refused=url == TOKEN_URL and permission_ended(response),
        )
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (ValueError, TypeError):
        raise ProviderError("Google returned an invalid response.", uncertain=method == "POST") from None


def organizer_allowed(user):
    from .models import Area

    return any(
        {"meeting.create", "meeting.manage"} & set(access.resolve(user, area)["permissions"])
        for area in Area.objects.select_related("scope", "category")
    )


def begin(request, purpose):
    if purpose not in {"identity", "organizer"}:
        raise ValidationError("Choose identity or organizer connection.")
    if purpose == "organizer" and not organizer_allowed(request.user):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied("Meeting creation or management permission is required.")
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
    scopes = {"openid", "email"} | (MEET_SCOPES if purpose == "organizer" else set())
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
    if purpose == "organizer":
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
    if purpose == "organizer" and not organizer_allowed(request.user):
        raise ValidationError("Your meeting permissions changed. No account was connected.")
    token = request_provider_token(
        {
            "code": request.GET["code"],
            "grant_type": "authorization_code",
            "redirect_uri": settings.MEET_REDIRECT_URI,
            "code_verifier": verifier,
        }
    )
    info = http_request("GET", USERINFO_URL, headers={"Authorization": "Bearer " + token["access_token"]})
    subject = info.get("sub", "")
    if (
        not isinstance(subject, str)
        or not re.fullmatch(r"[0-9]{1,200}", subject)
        or info.get("email_verified") is not True
        or not request.user.email
        or not isinstance(info.get("email"), str)
        or info["email"].casefold() != request.user.email.casefold()
    ):
        raise ValidationError("Use the verified Google email recorded on your college account.")
    if settings.MEET_ALLOWED_DOMAIN and info.get("hd") != settings.MEET_ALLOWED_DOMAIN:
        raise ValidationError("Use your college Google Workspace account.")
    if purpose == "organizer" and (
        not MEET_SCOPES.issubset(set(token.get("scope", "").split())) or not token.get("refresh_token")
    ):
        raise ValidationError(
            "Google did not grant offline Meet access. Reconnect and grant the requested permissions."
        )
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
        GoogleIdentity.objects.get_or_create(user=request.user, subject=subject)
        if purpose == "organizer":
            Organizer.objects.update_or_create(user=request.user, defaults={"token_ciphertext": seal(token)})
        access.audit(request.user, "google.connected", purpose, "Verified Google account connection")


def request_provider_token(values):
    token = http_request(
        "POST",
        TOKEN_URL,
        data={"client_id": settings.MEET_CLIENT_ID, "client_secret": settings.MEET_CLIENT_SECRET, **values},
    )
    if not isinstance(token.get("access_token"), str) or not token["access_token"]:
        raise ProviderError("Google did not return an access token.")
    seconds = token.get("expires_in")
    if not isinstance(seconds, int) or seconds <= 0 or seconds > 86400:
        raise ProviderError("Google returned an invalid token expiry.")
    token["expires_at"] = (timezone.now() + timedelta(seconds=seconds)).timestamp()
    return {k: token[k] for k in ("access_token", "refresh_token", "expires_at", "scope") if k in token}


def access_token(user_id):
    require_configuration()
    with transaction.atomic():
        organizer = Organizer.objects.select_for_update().filter(user_id=user_id).first()
        if not organizer:
            raise ProviderError("The organizer must connect their Google account.")
        token = unseal(organizer.token_ciphertext)
        if token["expires_at"] > (timezone.now() + timedelta(seconds=60)).timestamp():
            return token["access_token"]
        try:
            new = request_provider_token(
                {"grant_type": "refresh_token", "refresh_token": token["refresh_token"]}
            )
        except ProviderError as error:
            if not error.refused:
                raise
            # The stored permission is worth nothing now. Without it the page says so and offers to connect.
            organizer.delete()
            access.audit(None, "google.ended", user_id)
        else:
            token.update(new)
            organizer.token_ciphertext = seal(token)
            organizer.save(update_fields=["token_ciphertext"])
            return token["access_token"]
    raise ProviderError("Google ended the organizer's permission. The organizer must connect again.")


def connected(user):
    """Whether the portal holds a permission from this organizer that it can still read."""
    organizer = Organizer.objects.filter(user=user).first()
    try:
        return bool(organizer and unseal(organizer.token_ciphertext))
    except (ProviderError, ValidationError):
        return False


def api(user_id, method, resource, **kwargs):
    return http_request(
        method, API_URL + resource, headers={"Authorization": "Bearer " + access_token(user_id)}, **kwargs
    )


def pages(user_id, resource, key, params=None):
    seen = set()
    params = dict(params or {}, pageSize=100)
    for _ in range(1000):
        data = api(user_id, "GET", resource, params=params)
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


def disconnect(user):
    require_configuration()
    organizer = Organizer.objects.filter(user=user).first()
    if not organizer:
        return
    try:
        token = unseal(organizer.token_ciphertext)
    except ProviderError:
        # The key was replaced, so nobody can use this permission or ask Google to end it.
        organizer.delete()
        access.audit(user, "google.disconnected", "organizer", "Unreadable organizer authorization removed")
        return
    # Revoke first; if Google is unreachable, retain credentials and show an honest failure.
    try:
        response = httpx.post(
            REVOKE_URL, data={"token": token["refresh_token"]}, timeout=20, follow_redirects=False
        )
    except httpx.TransportError:
        raise ProviderError("Google revocation could not be reached. Try again.") from None
    if response.status_code not in {200, 400}:
        raise ProviderError("Google revocation failed. Try again.")
    Organizer.objects.filter(pk=organizer.pk, token_ciphertext=organizer.token_ciphertext).delete()
    access.audit(user, "google.disconnected", "organizer", "Organizer authorization revoked")

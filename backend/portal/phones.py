"""Notifications on the devices, phones and computers, that people have turned them on for.

A browser gives the portal an address at its maker's push service, and two keys. The portal encrypts
a short notice with them and sends it there: the title of the post and what kind of post it is. The
service cannot read it. Whatever reaches someone's inbox also reaches their device. Off unless
PUSH_PRIVATE_KEY and PUSH_CONTACT are set.
"""

import base64
import json
import re
from functools import lru_cache
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from pywebpush import WebPushException, webpush
from urllib3.exceptions import MaxRetryError

from .models import Outbox, Phone

# Only the services of the known browsers, so that nobody can make the portal call another server.
SERVICES = re.compile(
    r"fcm\.googleapis\.com"
    r"|updates\.push\.services\.mozilla\.com"
    r"|([a-z0-9-]+\.)+push\.apple\.com"
    r"|([a-z0-9-]+\.)+notify\.windows\.com"
)
MOST = 10  # phones for one person; the oldest goes when there are more
KEEP = 2 * 24 * 60 * 60  # seconds that the service keeps a notice for a phone that is switched off
GONE = {404, 410}
KINDS = {
    "general": "Announcement",
    "subject": "Subject update",
    "exam": "Exam notice",
    "policy": "Policy",
    "timetable": "Class card",
    "meeting": "Meeting",
}


def encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@lru_cache(maxsize=2)
def _public(private_key):
    key = ec.derive_private_key(int.from_bytes(decode(private_key)), ec.SECP256R1())
    return encode(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))


def new_key():
    return encode(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32))


def enabled():
    return bool(settings.PUSH_PRIVATE_KEY and settings.PUSH_CONTACT)


def public_key():
    """What a browser needs to accept notices from this portal, or nothing while they are off."""
    return _public(settings.PUSH_PRIVATE_KEY) if enabled() else ""


def _address(data):
    value = data.get("endpoint")
    if not isinstance(value, str) or len(value) > 1000:
        raise ValidationError("This device sent an address that cannot be used.")
    return value


@transaction.atomic
def register(user, data):
    """Turn notifications on for this phone. A phone belongs to the person who did it last."""
    if not enabled():
        raise ValidationError("Device notifications are not set up on this portal.")
    endpoint = _address(data)
    try:
        url = urlsplit(endpoint)
        known = url.scheme == "https" and SERVICES.fullmatch(url.netloc)
    except ValueError:
        known = None
    if not known or not endpoint.isascii():
        raise ValidationError("This browser’s notification service is not supported.")
    try:
        point, secret = decode(data["p256dh"]), decode(data["auth"])
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        if len(point) != 65 or len(secret) != 16:
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ValidationError("This device sent keys that cannot be used.") from error
    phone, _ = Phone.objects.update_or_create(
        endpoint=endpoint, defaults={"user": user, "p256dh": encode(point), "auth": encode(secret)}
    )
    old = Phone.objects.filter(user=user).exclude(pk=phone.pk).order_by("-pk")[MOST - 1 :]
    Phone.objects.filter(pk__in=[p.pk for p in old]).delete()


def check(user, data):
    """Whether this phone notifies this person. Somebody else's stops: they no longer use it."""
    endpoint = _address(data)
    Phone.objects.filter(endpoint=endpoint).exclude(user=user).delete()
    return enabled() and Phone.objects.filter(endpoint=endpoint, user=user).exists()


def remove(data):
    """Only the phone itself knows its address, so whoever is signed in on it may stop it."""
    Phone.objects.filter(endpoint=_address(data)).delete()


def reach(recipients):
    """Those who get this post in their inbox and have a phone turned on."""
    if not enabled():
        return []
    owners = set(
        Phone.objects.filter(
            user__in=[r.user_id for r in recipients if r.inbox], user__is_active=True
        ).values_list("user_id", flat=True)
    )
    return [r for r in recipients if r.inbox and r.user_id in owners]


class _Session(requests.Session):
    """Never follows a redirect, which could lead away from the known services."""

    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


def notice(row, reminding):
    """What the locked screen shows: no seat, no answer and nothing about the student."""
    revision = row.recipient.revision
    kind = KINDS[revision.item.kind]
    meeting = revision.item.kind == "meeting"
    return {
        "title": revision.title,
        # "New meeting", "New meeting time" or "Meeting cancelled".
        "body": revision.summary if meeting else f"Reminder: {kind.lower()}" if reminding else kind,
        "url": f"/meetings?meeting={revision.item.meeting.pk}" if meeting else f"/?post={revision.item_id}",
        # A newer notice about the same post takes the place of the one before it.
        "tag": f"post-{revision.item_id}",
    }


class Unreachable(Exception):
    """No connection to the push services of this person's phones, so nothing was sent."""


def send(row, reminding, down):
    """Send one notice to every phone of the recipient.

    Returns False when no phone is left. It counts as sent once one phone's service accepted it, so
    that a second phone with a problem does not make the first one ring again. `down` collects the
    services that could not be reached, which are not asked again in the same run.
    """
    phones = list(Phone.objects.filter(user=row.recipient.user, user__is_active=True))
    body, accepted, failed, unreached = json.dumps(notice(row, reminding)), False, False, False
    with _Session() as session:
        for phone in phones:
            service = urlsplit(phone.endpoint).netloc
            if service in down:
                unreached = True
                continue
            try:
                webpush(
                    {"endpoint": phone.endpoint, "keys": {"p256dh": phone.p256dh, "auth": phone.auth}},
                    body,
                    vapid_private_key=settings.PUSH_PRIVATE_KEY,
                    vapid_claims={"sub": settings.PUSH_CONTACT},
                    ttl=KEEP,
                    timeout=10,
                    requests_session=session,
                )
                accepted = True
            except (WebPushException, requests.RequestException) as error:
                # The error names the phone's address, so it is not kept or logged.
                if getattr(getattr(error, "response", None), "status_code", None) in GONE:
                    phone.delete()
                elif isinstance(error, requests.ConnectionError) and isinstance(
                    next(iter(error.args), None), MaxRetryError
                ):
                    down.add(service)
                    unreached = True
                else:
                    failed = True
    if unreached and not accepted and not failed:
        raise Unreachable
    if failed and not accepted:
        raise ConnectionError("No push service accepted the notice.")
    return accepted


def queue(recipients, reason, again=False):
    """Queue a notice for everyone among them who has the post in the inbox and a phone turned on.

    With `again`, some of them may have one already, and keep it as it is.
    """
    Outbox.objects.bulk_create(
        [Outbox(recipient=r, reason=reason, channel=Outbox.Channel.PHONE) for r in reach(recipients)],
        ignore_conflicts=again,
    )

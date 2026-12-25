"""Unattributed detail-open counts. No visitor records or identifiers are stored."""

from datetime import UTC, timedelta
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Sum, Min
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from . import publishing
from .account_recovery import client_address
from .models import GuestViewDaily, Revision

MOST = 300  # opens an hour from one address, which can be a whole college


def utc_day():
    return timezone.now().astimezone(UTC).date()


@transaction.atomic
def record_guest_view(request, revision_id):
    revision = get_object_or_404(
        Revision.objects.exclude(item__kind__in=["timetable", "meeting"]),
        pk=revision_id,
        state="published",
        effective_at__lte=timezone.now(),
        item__withdrawn=False,
    )
    if publishing.replaced(revision):
        raise Http404
    if (
        request.user.is_authenticated
        or not settings.ANONYMOUS_VIEWS_ENABLED
        or request.META.get("HTTP_DNT") == "1"
        or request.META.get("HTTP_SEC_GPC") == "1"
    ):
        return
    # In the memory of this worker only: nothing about a visitor is stored.
    key = "guest-views:" + client_address(request)
    cache.add(key, 0, 3600)
    if cache.incr(key) > MOST:
        return
    bucket, _ = GuestViewDaily.objects.get_or_create(revision=revision, day=utc_day())
    GuestViewDaily.objects.filter(pk=bucket.pk).update(views=F("views") + 1)


def report(revision):
    buckets = GuestViewDaily.objects.filter(revision=revision)
    aggregate = buckets.aggregate(total=Sum("views"), first_day=Min("day"))
    today = utc_day()
    start = today - timedelta(days=29)
    counts = dict(buckets.filter(day__gte=start, day__lte=today).values_list("day", "views"))
    return {
        "enabled": settings.ANONYMOUS_VIEWS_ENABLED,
        "total": aggregate["total"] or 0,
        "first_day": aggregate["first_day"].isoformat() if aggregate["first_day"] else None,
        "timezone": "UTC",
        "daily": [
            {"day": (day := start + timedelta(days=i)).isoformat(), "views": counts.get(day, 0)}
            for i in range(30)
        ],
    }

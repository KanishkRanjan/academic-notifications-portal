"""Public, account-independent policy snapshots for offline reading."""

import hashlib
import json

from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import parse_etags
from django.views.decorators.http import require_GET

from . import publishing
from .models import ContentItem


@require_GET
def catalogue(request):
    checked_at = timezone.now()
    policies = []
    for item in ContentItem.objects.filter(kind="policy", withdrawn=False).order_by("pk"):
        revision = publishing.operative(item, at=checked_at)
        if revision is not None:
            policies.append(
                {
                    "id": item.pk,
                    "revision": revision.pk,
                    "version": revision.number,
                    "title": revision.title,
                    "body": revision.body,
                    "summary": revision.summary,
                    "effective_at": revision.effective_at.isoformat(),
                }
            )

    payload = json.dumps(policies, ensure_ascii=False, separators=(",", ":")).encode()
    etag = '"' + hashlib.sha256(payload).hexdigest() + '"'
    matches = {tag.removeprefix("W/") for tag in parse_etags(request.headers.get("If-None-Match", ""))}
    if etag in matches or "*" in matches:
        response = HttpResponse(status=304)
    else:
        response = HttpResponse(payload, content_type="application/json")
    response["ETag"] = etag
    response["Cache-Control"] = "no-store"
    response["X-Policies-Checked-At"] = checked_at.isoformat()
    return response

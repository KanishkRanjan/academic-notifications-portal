"""HTTP routes for importing seating plans and timetables. Permissions live in documents.py."""

import datetime

from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from . import access, documents, files, google_calendar
from .access import require_global
from .models import Area, Category, DocumentImport, LabGroup, Subject


class Strict(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) - set(self.fields):
            raise serializers.ValidationError("Unexpected input fields.")
        return super().to_internal_value(data)


class RowInput(Strict):
    key = serializers.CharField(max_length=20)
    values = serializers.DictField()
    reason = serializers.CharField(max_length=500)


class ExcludeInput(Strict):
    key = serializers.CharField(max_length=20)
    reason = serializers.CharField(max_length=500, allow_null=True)


class ResolveInput(Strict):
    issue = serializers.CharField(max_length=200)
    reason = serializers.CharField(max_length=500, allow_null=True, allow_blank=True)


class MapInput(Strict):
    kind = serializers.ChoiceField(choices=["batch", "group", "subject"])
    label = serializers.CharField(max_length=240)
    target = serializers.IntegerField(min_value=1, allow_null=True)


class PublishInput(Strict):
    fingerprint = serializers.CharField(max_length=64)


class DiscardInput(Strict):
    reason = serializers.CharField(max_length=500)


def parsed(schema, data):
    form = schema(data=data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def summary(document):
    return {
        "id": str(document.pk),
        "kind": document.kind,
        "title": document.title,
        "status": document.status,
        "error": document.error,
        "author": document.author.get_full_name() or document.author.username,
        "created": document.created.isoformat(),
        "published_at": document.published_at.isoformat() if document.published_at else None,
        "replaces": str(document.replaces_id) if document.replaces_id else None,
        "replaced": document.replacements.filter(status="published").exists(),
    }


def detail(document, user):
    result = summary(document)
    result["files"] = [
        {
            "id": str(f.upload_id),
            "filename": f.upload.filename,
            "scan": f.upload.scan,
            "detail": f.upload.scan_detail,
        }
        for f in document.files.select_related("upload")
    ]
    result["context"] = document.context
    if document.status in {"review", "published"}:
        state = documents.review(document)
        result.update(state)
        result["plan"] = documents.plan(document, state)
        result["format"] = document.result.get("format")
        result["compared_with"] = document.result.get("compared_with")
        result["pages"] = document.result.get("pages", [])
        result["source_upload"] = document.result.get("upload")
        if document.kind == "seating":
            result["rooms"] = document.result.get("rooms", [])
        else:
            result["slots"] = document.result.get("slots", [])
            result["timetable_rows"] = document.result.get("rows", [])
            candidates = documents.candidate_batches(document)
            result["options"] = {
                "batches": [
                    {"id": b.pk, "label": f"Year {b.year.number} · {b.name} · {b.period.name}"}
                    for b in candidates
                ],
                "groups": [
                    {"id": g.pk, "batch_id": g.batch_id, "label": g.name}
                    for g in LabGroup.objects.filter(batch__in=candidates).order_by("name")
                ],
                "subjects": [
                    {"id": s.pk, "label": f"{s.code} · {s.name}"} for s in Subject.objects.order_by("code")
                ],
                "categories": [{"id": c.pk, "label": c.name} for c in Category.objects.order_by("name")],
            }
        if document.kind == "seating":
            result["options"] = {
                "areas": [
                    {"id": a.pk, "label": f"{a.scope.name} · {a.name}"}
                    for a in Area.objects.select_related("scope", "category").order_by("scope__name", "name")
                    if access.content_allowed(user, "publish", a, "exam")
                ]
            }
    return result


def handle(request, route, parts, method, data):
    user = request.user
    if route == "documents" and method == "GET":
        documents.require_import(user)
        found = DocumentImport.objects.select_related("author").order_by("-created")[:200]
        return Response([summary(documents.refresh(d)) for d in found])
    if route == "documents" and method == "POST":
        replaces = data.get("replaces") or None
        document = documents.create(
            user,
            data.get("kind"),
            data.get("title", ""),
            request.FILES.getlist("files"),
            get_object_or_404(DocumentImport, pk=replaces) if replaces else None,
        )
        return Response(summary(document), status=201)
    if route == "my-schedule" and method == "GET":
        week = request.query_params.get("week")
        start = datetime.date.fromisoformat(week) if week else None
        if start and start.weekday() != 0:
            raise ValidationError("Choose a Monday.")
        return Response({"seats": documents.my_seats(user), "classes": documents.my_sessions(user, start)})
    if route == "calendar/status" and method == "GET":
        require_global(user, "calendar.manage")
        return Response(google_calendar.status())
    if route == "calendar/retry" and method == "POST":
        require_global(user, "calendar.manage")
        return Response({"queued": google_calendar.retry_failed()})
    if len(parts) < 2 or parts[0] != "documents":
        return None
    document = get_object_or_404(DocumentImport, pk=parts[1])
    documents.require_import(user)
    action = parts[2] if len(parts) == 3 else None
    if len(parts) == 4 and parts[2] == "source" and method == "GET":
        link = get_object_or_404(document.files.select_related("upload"), upload_id=parts[3])
        if link.upload.scan != "clean":
            raise ValidationError("The file has not passed the malware scan.")
        response = HttpResponse(files.verified_bytes(link.upload), content_type=link.upload.mime)
        response["Content-Disposition"] = "inline"
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    if action is None and method == "GET":
        return Response(detail(documents.refresh(document), user))
    if method != "POST":
        return None
    if action == "rows":
        values = parsed(RowInput, data)
        document = documents.edit_row(user, document, values["key"], values["values"], values["reason"])
    elif action == "exclude":
        values = parsed(ExcludeInput, data)
        document = documents.exclude_row(user, document, values["key"], values["reason"])
    elif action == "resolve":
        values = parsed(ResolveInput, data)
        document = documents.resolve_issue(user, document, values["issue"], values["reason"])
    elif action == "details":
        document = documents.set_context(user, document, data)
    elif action == "map":
        values = parsed(MapInput, data)
        document = documents.map_label(user, document, values["kind"], values["label"], values["target"])
    elif action == "publish":
        document = documents.publish(user, document, parsed(PublishInput, data)["fingerprint"])
    elif action == "discard":
        document = documents.discard(user, document, parsed(DiscardInput, data)["reason"])
    else:
        return None
    document.refresh_from_db()
    return Response(detail(document, user))

"""HTTP routes for seating plans and class timetables. Permissions live in documents.py."""

import datetime
from itertools import islice

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, Max, OuterRef, Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from . import documents, files, google_calendar, timetables
from .access import require_global
from .models import DocumentImport, LabGroup, TimetableCoverage


class Strict(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) - set(self.fields):
            raise serializers.ValidationError("Unexpected input fields.")
        return super().to_internal_value(data)


class RowInput(Strict):
    key = serializers.CharField(max_length=20)
    values = serializers.DictField()
    reason = serializers.CharField(max_length=500, allow_blank=True, default="")


class ExcludeInput(Strict):
    key = serializers.CharField(max_length=20)
    reason = serializers.CharField(max_length=500, allow_null=True, allow_blank=True)


class ResolveInput(Strict):
    issue = serializers.CharField(max_length=200)
    reason = serializers.CharField(max_length=500, allow_null=True, allow_blank=True)


class MapInput(Strict):
    kind = serializers.ChoiceField(choices=["batch", "group", "subject"])
    label = serializers.CharField()
    target = serializers.IntegerField(min_value=1, allow_null=True)


class PublishInput(Strict):
    fingerprint = serializers.CharField(max_length=64)


class DiscardInput(Strict):
    reason = serializers.CharField(max_length=500, allow_blank=True)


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
        "replaced": document.kind == "seating"
        and (
            document.is_replaced
            if hasattr(document, "is_replaced")
            else document.replacements.filter(status="published").exists()
        ),
    }


def timetable_summary(document, rights, live=None):
    """A timetable for the lists: its batches, its dates and what this person can do with it."""
    if document.status in {"published", "withdrawn"}:
        batches = [c.batch for c in document.coverages.all()]
        ids = {b.pk for b in batches}
    else:
        ids = documents.batch_ids(document, rights.known)
        batches = [rights.areas[pk].scope.batch for pk in ids if pk in rights.areas]
    dates = documents.span(document)
    if document.status == "withdrawn":
        state = "withdrawn"
    elif document.status != "published" or not dates:
        state = "draft"
    elif dates[1] < documents.today():
        state = "past"
    elif live is not None and document.pk not in live:
        state = "replaced"
    else:
        state = "later" if dates[0] > documents.today() else "now"
    return {
        **summary(document),
        "typed": documents.is_typed(document),
        "batches": [
            documents.batch_name(b) for b in sorted(batches, key=lambda b: (b.year.number, b.name, b.pk))
        ],
        "starts_on": dates and dates[0].isoformat(),
        "ends_on": dates and dates[1].isoformat(),
        "state": state,
        "can_write": any(rights.may("write", pk) for pk in ids) or (not ids and rights.any("write")),
        "can_publish": bool(ids) and rights.all("publish", ids),
    }


def live_timetables():
    """Published timetables that some batch still follows on a date from today."""
    today = documents.today()
    last = TimetableCoverage.objects.filter(document__status="published").aggregate(last=Max("ends"))["last"]
    if last is None or last < today:
        return set()
    shown = documents.Shown(today, last)
    return {c.document_id for batch_id in shown.by_batch for c in shown.all(batch_id)}


def timetable_list(user):
    rights = documents.TimetableRights(user)
    if not (rights.any("write") or rights.any("publish")):
        raise PermissionDenied("You cannot manage timetables.")
    found = DocumentImport.objects.filter(kind="timetable").select_related("author").order_by("-created")
    drafts = (documents.refresh(d) for d in found.filter(status__in=["scanning", "review", "failed"]))
    drafts = list(islice((d for d in drafts if rights.open(d)), 200))
    # The newest 200 of this person's batches, and every older one that some batch still follows.
    mine = [pk for pk in rights.areas if rights.may("write", pk) or rights.may("publish", pk)]
    live = live_timetables()
    published = found.filter(
        status__in=["published", "withdrawn"],
        pk__in=TimetableCoverage.objects.filter(batch__in=mine).values("document"),
    ).order_by("-published_at")
    newest = list(published.values_list("pk", flat=True)[:200])
    published = published.filter(pk__in={*newest, *live}).prefetch_related(
        Prefetch("coverages", queryset=TimetableCoverage.objects.select_related("batch__year"))
    )
    return [timetable_summary(d, rights, live) for d in [*drafts, *published]]


def seating_list():
    """Every published plan, and the newest of the others."""
    plans = DocumentImport.objects.filter(kind="seating")
    newest = plans.exclude(status="published").order_by("-created").values_list("pk", flat=True)[:200]
    newer = DocumentImport.objects.filter(replaces=OuterRef("pk"), status="published")
    found = (
        plans.filter(Q(status="published") | Q(pk__in=list(newest)))
        .annotate(is_replaced=Exists(newer))
        .select_related("author")
        .defer("result", "edits", "excluded", "resolved", "context")
        .order_by("-created")
    )
    return [summary(documents.refresh(d)) for d in found]


def detail(document, user):
    timetable = document.kind == "timetable"
    rights = documents.TimetableRights(user) if timetable else None
    result = timetable_summary(document, rights) if timetable else summary(document)
    result["files"] = [
        {
            "id": str(f.upload_id),
            "filename": f.upload.filename,
            "scan": f.upload.scan,
            "detail": f.upload.scan_detail,
            "can_retry": files.can_retry(user, f.upload),
        }
        for f in document.files.select_related("upload")
    ]
    result["context"] = document.context
    if document.status in {"review", "published", "withdrawn"}:
        state = documents.review(document, rights if document.status == "review" else None)
        result.update(state)
        result["format"] = document.result.get("format")
        result["compared_with"] = document.result.get("compared_with")
        result["pages"] = document.result.get("pages", [])
        result["source_upload"] = document.result.get("upload")
        if not timetable:
            result["plan"] = documents.plan(document, state)
            result["rooms"] = document.result.get("rooms", [])
        else:
            left_out = document.context.get("left_out", [])
            result["left_out"] = [
                {"key": key, "label": label}
                for key, label in {
                    documents.normal(r["batch"]): r["batch"] for r in document.result.get("rows", [])
                }.items()
                if key in left_out
            ]
            before = document.replaces
            result["replaces_shown"] = bool(
                before and before.status == "published" and documents.span(before)[1] >= documents.today()
            )
            result["timetable_rows"] = documents.class_groups(document)
            candidates = documents.candidate_batches(document)
            period = candidates[0].period if candidates else None
            result["period"] = period and timetables.period_dates(period)
            candidates = [b for b in candidates if rights.may("write", b.pk)]
            result["options"] = {
                "batches": [{"id": b.pk, "label": documents.batch_name(b)} for b in candidates],
                "groups": [
                    {"id": g.pk, "batch_id": g.batch_id, "label": g.name}
                    for g in LabGroup.objects.open().filter(batch__in=candidates).order_by("name")
                ],
                "subjects": [
                    {"id": s.pk, "label": f"{s.code} · {s.name}", "name": s.name}
                    for s in documents.offered_subjects(document)
                ],
            }
    return result


def timetable_details(data):
    """The dates and batches sent with a new timetable. A form upload sends them as text."""
    fields = ["starts_on", "ends_on", "days_off", "batches"]
    found = {f: data.get(f) for f in fields if data.get(f)}
    if isinstance(found.get("days_off"), str):
        found["days_off"] = found["days_off"].split(",")
    return found


def handle(request, route, parts, method, data):
    user = request.user
    if route == "documents" and method == "GET":
        if request.query_params.get("kind") == "timetable":
            return Response(timetable_list(user))
        require_global(user, "documents.import")
        return Response(seating_list())
    if route == "documents" and method == "POST":
        replaces = data.get("replaces") or None
        document = documents.create(
            user,
            data.get("kind"),
            data.get("title", ""),
            request.FILES.getlist("files"),
            get_object_or_404(DocumentImport, pk=replaces) if replaces else None,
            timetable_details(data) if data.get("kind") == "timetable" else None,
        )
        return Response(summary(document), status=201)
    if route == "my-schedule" and method == "GET":
        week = request.query_params.get("week")
        start = datetime.date.fromisoformat(week) if week else None
        if start and start.weekday() != 0:
            raise ValidationError("Choose a Monday.")
        return Response(
            {
                "seats": documents.my_seats(user),
                "exams": documents.my_seats(user, start or documents.monday(documents.today())),
                "classes": documents.my_sessions(user, start),
            }
        )
    if route == "calendar/status" and method == "GET":
        require_global(user, "calendar.manage")
        return Response(google_calendar.status())
    if route == "calendar/retry" and method == "POST":
        require_global(user, "calendar.manage")
        return Response({"queued": google_calendar.retry_failed()})
    if len(parts) < 2 or parts[0] != "documents":
        return None
    document = get_object_or_404(DocumentImport, pk=parts[1])
    documents.require_open(user, document)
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
    if action == "plan" and method == "GET" and document.status == "review":
        return Response({"plan": documents.plan(document)})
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
    elif action == "copy":
        document = documents.copy(user, document)
    elif action == "withdraw":
        document = documents.withdraw(user, document, parsed(DiscardInput, data)["reason"])
    elif action == "discard":
        document = documents.discard(user, document, parsed(DiscardInput, data)["reason"])
    else:
        return None
    document.refresh_from_db()
    return Response(detail(document, user))

import csv
import io
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError, ObjectDoesNotExist
from django.db import transaction, IntegrityError
from django.db.models import prefetch_related_objects, Count, Prefetch, Q
from django.http import Http404, HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_protect
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from . import (
    audiences,
    access,
    publishing,
    roster,
    forms,
    polls,
    files,
    academic,
    academic_api,
    management_views,
    onboarding,
    student_groups,
    account_recovery,
    view_analytics,
    meetings,
    google_meet,
    student_signin,
    account_domains,
    document_api,
    documents,
)
from .models import (
    AnnouncementTopic,
    GoogleIdentity,
    Organizer,
    Conference,
    Area,
    AccountSecurity,
    Scope,
    Category,
    ContentItem,
    DocumentImport,
    Revision,
    Recipient,
    Preference,
    Form,
    FormVersion,
    Submission,
    SubmissionRevision,
    Poll,
    Participation,
    Role,
    Assignment,
    RosterOperation,
    Upload,
    Meeting,
    Outbox,
)


def moment(value, default=None):
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValidationError("Expected an ISO date and time.")
    result = parse_datetime(value)
    if result is None or timezone.is_naive(result):
        raise ValidationError("Use an ISO date and time with a timezone.")
    return result


def signed_in(request):
    if not request.user.is_authenticated:
        raise PermissionDenied("Sign in to continue.")
    if (
        request.path.rstrip("/") not in {"/api/password", "/api/logout"}
        and AccountSecurity.objects.filter(user=request.user, must_change_password=True).exists()
    ):
        raise PermissionDenied("Change your initial password before using your account.")


def text(data, key, max_length=200):
    value = data.get(key, "")
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValidationError(f"{key} requires 1–{max_length} characters.")
    return value.strip()


def number(value):
    if type(value) is not int:
        raise ValidationError("Expected an integer ID.")
    return value


def area_for(request, data, capability):
    area = get_object_or_404(Area, pk=number(data.get("area_id")))
    access.require(request.user, capability, area)
    return area


def current_items():
    return ContentItem.objects.filter(withdrawn=False).select_related("area__scope", "area__category")


def announcement_topics(request):
    if not hasattr(request, "_announcement_topics"):
        request._announcement_topics = dict(AnnouncementTopic.objects.values_list("slug", "label"))
    return request._announcement_topics


REVISION_FIELDS = (
    "item__area__scope__batch",
    "item__area__scope__offering",
    "item__area__category",
    "author",
    "reminder_of",
)


def revision_data(revision, request, detail=False):
    return revision_rows([revision], request, detail)[0]


def revision_rows(revisions, request, detail=False):
    """Response data for many revisions, with a fixed number of queries.

    A notice from an imported document adds the signed-in recipient's own seat or classes.
    """
    revisions = list(revisions)
    ids = [r.pk for r in revisions]
    records = (
        {r.revision_id: r for r in Recipient.objects.filter(user_id=request.user.pk, revision__in=ids)}
        if request.user.is_authenticated
        else {}
    )
    imported = (
        set(
            DocumentImport.revisions.through.objects.filter(revision__in=records).values_list(
                "revision_id", flat=True
            )
        )
        if records
        else set()
    )
    now, histories = timezone.now(), {}
    if detail:
        prefetch_related_objects(revisions, "attachments")
        for version in (
            Revision.objects.filter(
                item__in={r.item_id for r in revisions}, state="published", effective_at__lte=now
            )
            .select_related("author")
            .only(
                "item_id",
                "number",
                "summary",
                "effective_at",
                "author__first_name",
                "author__last_name",
                "author__username",
            )
            .order_by("-number")
        ):
            histories.setdefault(version.item_id, []).append(version)
    return [
        _revision_row(
            r,
            request,
            records.get(r.pk),
            r.pk in imported,
            (histories.get(r.item_id, []), now) if detail else None,
        )
        for r in revisions
    ]


def _revision_row(revision, request, record, imported, versions):
    item = revision.item
    result = {
        "id": item.pk,
        "revision_id": revision.pk,
        "number": revision.number,
        "kind": item.kind,
        "topics": [
            {"id": topic, "label": label}
            for topic in revision.topics
            if (label := announcement_topics(request).get(topic))
        ],
        "title": revision.title,
        "body": revision.body,
        "summary": revision.summary,
        "scope_id": item.area.scope_id,
        "area_id": item.area_id,
        "area": item.area.name,
        "audience": item.audience_label,
        "audience_keys": item.audience_keys,
        "category_id": item.area.category_id,
        "category": item.area.category.name,
        "author_id": revision.author_id,
        "author": revision.author.get_full_name() or revision.author.username,
        "effective_at": revision.effective_at.isoformat(),
        "published_at": revision.published_at.isoformat() if revision.published_at else None,
        "acknowledgement": revision.acknowledgement,
        "mandatory": revision.mandatory or revision.resolved_rule == "forced",
        "acknowledged": bool(record and record.acknowledged_at),
        "eligible": bool(record),
        "deadline": revision.deadline.isoformat() if revision.deadline else None,
        "action_label": revision.action_label,
        "action_url": revision.action_url,
        "reminder_of": revision.reminder_of_id
        if revision.reminder_of_id and not revision.reminder_of.withdrawn
        else None,
        "announcement_notice": revision.announce and item.kind in publishing.NOTICE_KINDS,
        "state": revision.state,
        # The recipient's own seat or classes, never shown to anyone else.
        "personal": documents.personal_lines(revision, request.user)
        if imported and item.kind in {"exam", "timetable"}
        else [],
    }
    if versions:
        history, now = versions
        current = max(history, key=lambda r: (r.effective_at, r.number), default=None)
        result.update(
            links=list(dict.fromkeys(revision.links)),
            current_revision=current.pk if current else None,
            historical=not current or current.pk != revision.pk,
            upcoming=revision.state == "published" and revision.effective_at > now,
            history=[
                {
                    "id": r.pk,
                    "number": r.number,
                    "summary": r.summary,
                    "effective_at": r.effective_at.isoformat(),
                    "author": r.author.get_full_name() or r.author.username,
                }
                for r in history
            ],
            attachments=[
                {"id": str(u.pk), "filename": u.filename, "mime": u.mime, "scan": u.scan}
                for u in revision.attachments.all()
            ],
        )
    return result


def allowed_forms(request):
    return [
        v
        for v in FormVersion.objects.filter(published=True).select_related("form__area")
        if not FormVersion.objects.filter(form=v.form, published=True, number__gt=v.number).exists()
        and (
            v.audience.filter(pk=request.user.pk).exists()
            or "form.manage" in access.resolve(request.user, v.form.area)["permissions"]
        )
    ]


def form_data(version, user):
    return form_rows([version], user)[0]


def form_rows(versions, user):
    """Response data for many form versions, with this user's own submissions."""
    versions = list(versions)
    submissions = {
        s.version_id: s
        for s in Submission.objects.filter(version__in=versions, user=user).prefetch_related(
            Prefetch("revisions", SubmissionRevision.objects.order_by("at", "pk"))
        )
    }
    return [_form_row(v, submissions.get(v.pk)) for v in versions]


def _form_row(version, submission):
    revisions = list(submission.revisions.all()) if submission else []
    return {
        "id": version.form_id,
        "version_id": version.pk,
        "number": version.number,
        "title": version.title or version.form.title,
        "area_id": version.form.area_id,
        "audience": version.form.audience_label,
        "audience_keys": version.form.audience_keys,
        "schema": version.schema,
        "published": version.published,
        "deadline": version.deadline.isoformat(),
        "editable": version.editable,
        "submitted": bool(submission),
        "receipt": str(submission.pk) if submission else None,
        "answers": revisions[-1].data if revisions else None,
        "submitted_at": revisions[0].at.isoformat() if revisions else None,
        "updated_at": revisions[-1].at.isoformat() if revisions else None,
    }


def poll_data(poll, user):
    return {
        "id": poll.pk,
        "title": poll.title,
        "area_id": poll.area_id,
        "audience": poll.audience_label,
        "audience_keys": poll.audience_keys,
        "options": poll.options,
        "mode": poll.mode,
        "deadline": poll.deadline.isoformat(),
        "opened": poll.opened,
        "threshold": poll.threshold,
        "voted": Participation.objects.filter(poll=poll, user=user).exists(),
    }


def safe_csv(rows):
    stream = io.StringIO()
    writer = csv.writer(stream)
    for row in rows:
        writer.writerow(
            ["'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else str(v) for v in row]
        )
    response = HttpResponse(stream.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="report.csv"'
    return response


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def dispatch(request, route=""):
    try:
        return handle(request, route.strip("/"))
    except (ObjectDoesNotExist, ValueError, TypeError, KeyError):
        return Response({"detail": "Invalid or missing request data."}, status=400)
    except IntegrityError:
        return Response({"detail": "This operation conflicts with an existing record."}, status=409)


def handle(request, route):
    method = request.method
    data = request.data if method == "POST" else {}
    if (
        request.user.is_authenticated
        and request.session.get("portal_authentication") != "google"
        and access.management_google_required(request.user)
    ):
        logout(request)
        if route not in {"session", "logout", "login", "student-google/start"}:
            raise PermissionDenied("Your management roles require Google sign-in.")
    if route == "session" and method == "GET":
        user = request.user
        resolver = access.Resolver(user)
        return Response(
            {
                "csrf": get_token(request._request),
                "user": {
                    "id": user.pk,
                    "name": user.get_full_name() or user.username,
                    "username": user.username,
                    "category": "student" if access.is_student(user) else "management",
                    "super_admin": access.is_owner(user),
                    "must_change_password": AccountSecurity.objects.filter(
                        user=user, must_change_password=True
                    ).exists(),
                }
                if user.is_authenticated
                else None,
                "google_signin": student_signin.configured(),
                "can_manage_announcement_topics": "categories.manage"
                in resolver.resolve(scope=Scope())["permissions"],
                "announcement_topics": [
                    {"id": topic, "label": label} for topic, label in announcement_topics(request).items()
                ],
                "areas": [
                    {
                        "id": a.pk,
                        "name": a.name,
                        "scope_id": a.scope_id,
                        "batch_id": a.scope.batch_id,
                        "category_id": a.category_id,
                        "permissions": resolver.resolve(a)["permissions"],
                    }
                    for a in Area.objects.select_related("scope__batch", "scope__offering")
                ],
                "categories": list(Category.objects.values("id", "name", "notification_rule")),
                "integrations": {
                    "email": "local file transport"
                    if "filebased" in __import__("django.conf", fromlist=["settings"]).settings.EMAIL_BACKEND
                    else "configured SMTP; delivery unverified",
                    "meet": "configured; Google account verification required"
                    if google_meet.configured()
                    else "not configured",
                },
            }
        )
    if route == "login" and method == "POST":
        # DRF's session authentication omits CSRF for anonymous users. Protect login explicitly.
        @csrf_protect
        def login_view(raw):
            credentials = account_recovery.LoginInput(data=data)
            credentials.is_valid(raise_exception=True)
            if not account_recovery.login_allowed(request, credentials.validated_data["username"]):
                return Response(
                    {"detail": "Incorrect username or password, or too many attempts. Try again later."},
                    status=400,
                )
            user = authenticate(request, **credentials.validated_data)
            if (
                user is None
                or access.is_student(user)
                or not account_domains.allowed_email(user.email, "management")
                or access.management_google_required(user)
            ):
                return Response(
                    {"detail": "Incorrect username or password, or use Google sign-in."}, status=400
                )
            login(request, user)
            request.session["portal_authentication"] = "password"
            return Response({"ok": True})

        return login_view(request._request)
    if (
        route in {"password-reset/request", "password-reset/confirm", "password-reset/check"}
        and method == "POST"
    ):

        @csrf_protect
        def recovery_view(raw):
            schema = {
                "password-reset/request": account_recovery.ResetRequestInput,
                "password-reset/confirm": account_recovery.ResetConfirmInput,
                "password-reset/check": account_recovery.ResetCheckInput,
            }[route]
            parsed = schema(data=data)
            parsed.is_valid(raise_exception=True)
            if route.endswith("check"):
                return Response({"valid": account_recovery.valid_link(parsed.validated_data)})
            if route.endswith("request"):
                account_recovery.request_reset(request, parsed.validated_data["email"])
            else:
                account_recovery.confirm(parsed.validated_data)
                logout(request)
            return Response({"ok": True})

        return recovery_view(request._request)
    if route in {"student-google/start", "student-google/redeem"} and method == "POST":

        @csrf_protect
        def google_start(raw):
            if route.endswith("redeem"):
                parsed = student_signin.RedeemInput(data=data)
                parsed.is_valid(raise_exception=True)
                student_signin.redeem(raw, parsed.validated_data["token"])
            elif data:
                raise ValidationError("Google sign-in accepts no credentials.")
            return Response({"url": student_signin.begin(raw)})

        return google_start(request._request)
    if route == "student-google/callback" and method == "GET":
        from django.http import HttpResponseRedirect

        try:
            student_signin.complete(request._request)
            outcome = "success"
        except (ValidationError, PermissionDenied, google_meet.ProviderError):
            outcome = "failed"
        response = HttpResponseRedirect("/?google-signin=" + outcome)
        response["Referrer-Policy"] = "no-referrer"
        return response
    if route == "logout" and method == "POST":
        signed_in(request)
        logout(request)
        return Response({"ok": True})
    if route == "public/announcements" and method == "GET":
        notices = Revision.objects.filter(
            item__withdrawn=False,
            state="published",
            announce=True,
            item__kind__in=publishing.NOTICE_KINDS,
        ).select_related(*REVISION_FIELDS)
        entries = revision_rows(notices, request)
        for entry in entries:
            entry["body"] = entry["summary"]
            entry["deadline"] = None
        general = publishing.operative_revisions(current_items().filter(kind="general"))
        entries += revision_rows(general.values(), request)
        return Response(sorted(entries, key=lambda entry: entry["published_at"] or "", reverse=True))
    if route == "public/audiences" and method == "GET":
        # Published posts already name their audience, so filtering by it is public too.
        return Response(audiences.reading_tree())
    if route == "public/posts" and method == "GET":
        results = []
        query = request.query_params.get("q", "").lower()
        kind = request.query_params.get("kind", "")
        area = request.query_params.get("area", "")
        topics = set(request.query_params.getlist("topic"))
        for rev in publishing.operative_revisions(current_items().exclude(kind="timetable")).values():
            if (
                (not kind or rev.item.kind == kind)
                and (not area or str(rev.item.area_id) == area)
                and (not topics or not topics.isdisjoint(rev.topics))
                and (not query or query in (rev.title + " " + rev.body).lower())
            ):
                results.append(rev)
        return Response(
            sorted(revision_rows(results, request), key=lambda r: r["published_at"] or "", reverse=True)
        )
    parts = route.split("/")
    if len(parts) == 3 and parts[:2] == ["public", "posts"] and method == "GET":
        item = get_object_or_404(current_items(), pk=parts[2])
        if item.kind == "timetable":
            if not access.can_read_class_card(request.user, item.area):
                raise Http404
            signed_in(request)
        rev_id = request.query_params.get("revision")
        visible = Q(effective_at__lte=timezone.now())
        if request.query_params.get("notice") == "1" and item.kind in publishing.NOTICE_KINDS:
            visible |= Q(announce=True)
        rev = (
            get_object_or_404(item.revisions.filter(visible), state="published", pk=rev_id)
            if rev_id
            else publishing.operative(item)
        )
        if not rev:
            return Response({"detail": "No published revision."}, status=404)
        return Response(revision_data(rev, request, True))
    if len(parts) == 4 and parts[:2] == ["public", "revisions"] and parts[3] == "view" and method == "POST":

        @csrf_protect
        def guest_view(raw):
            if data != {}:
                raise ValidationError("View counting accepts no visitor data.")
            if not parts[2].isdecimal():
                raise ValidationError("Use a numeric revision ID.")
            view_analytics.record_guest_view(request, int(parts[2]))
            response = Response({"ok": True})
            response["Cache-Control"] = "no-store"
            return response

        return guest_view(request._request)
    if len(parts) == 2 and parts[0] == "files" and method == "GET":
        return files.download(request.user, get_object_or_404(Upload, pk=parts[1]))
    signed_in(request)
    if len(parts) == 3 and parts[0] == "files" and parts[2] in {"status", "retry", "remove"}:
        upload = get_object_or_404(Upload, pk=parts[1])
        if parts[2] == "status" and method == "GET":
            return Response(files.status(request.user, upload))
        if method == "POST" and parts[2] in {"retry", "remove"}:
            if data != {}:
                raise ValidationError("This action accepts no file status supplied by the client.")
            if parts[2] == "retry":
                files.retry(request.user, upload)
            else:
                files.remove(request.user, upload)
            return Response({"ok": True})
    if route == "password" and method == "POST":
        parsed = academic_api.PasswordInput(data=data)
        parsed.is_valid(raise_exception=True)
        user = academic.change_password(
            request.user, parsed.validated_data["current_password"], parsed.validated_data["new_password"]
        )
        update_session_auth_hash(request, user)
        return Response({"ok": True})
    if route == "account-domains" and method in {"GET", "POST"}:
        access.require_global(request.user, "accounts.domains")
        if method == "POST":
            parsed = account_domains.DomainSettingsInput(data=data)
            parsed.is_valid(raise_exception=True)
            state = account_domains.save(request.user, parsed.validated_data)
        else:
            from .models import PortalState

            state = PortalState.objects.get(pk=1)
        return Response(
            {"student_domains": state.student_domains, "management_domains": state.management_domains}
        )
    if route == "student-recovery" and method == "POST":
        parsed = student_signin.RecoveryInput(data=data)
        parsed.is_valid(raise_exception=True)
        student_signin.issue(request.user, parsed.validated_data)
        return Response({"ok": True}, status=202)
    if route == "student-recovery/cancel" and method == "POST":
        parsed = student_signin.CancelInput(data=data)
        parsed.is_valid(raise_exception=True)
        student_signin.cancel(request.user, parsed.validated_data)
        return Response({"ok": True})
    if route == "student-groups" and method == "GET":
        return Response(student_groups.directory(request.user))
    if route.startswith("student-groups/") and method == "POST":
        handlers = {
            "preview": (student_groups.PreviewInput, student_groups.preview),
            "create-minor": (student_groups.MinorInput, student_groups.create_minor),
            "add-minor-groups": (student_groups.MinorGroupsInput, student_groups.add_minor_groups),
            "assign-minor": (student_groups.MinorAssignmentInput, student_groups.assign_minors),
        }
        action = route.split("/")[-1]
        if action == "confirm":
            parsed = student_groups.ConfirmInput(data=data)
            parsed.is_valid(raise_exception=True)
            values = parsed.validated_data
            return Response(student_groups.confirm(request.user, values["operation_id"], values["reason"]))
        if action in handlers:
            schema, handler = handlers[action]
            parsed = schema(data=data)
            parsed.is_valid(raise_exception=True)
            result = handler(request.user, parsed.validated_data)
            if action in {"create-minor", "add-minor-groups"}:
                return Response({"id": result.pk})
            return Response({"count": result} if action == "assign-minor" else result)
    if route == "onboarding" and method == "GET":
        return Response(onboarding.overview(request.user))
    if route.startswith("onboarding/") and method == "POST":
        onboarding.require(request.user)
        action = route.split("/")[1]
        schemas = {
            "staff": onboarding.StaffInput,
            "invite": onboarding.InviteInput,
            "staff-status": onboarding.StaffStatusInput,
        }
        if action not in schemas:
            return Response({"detail": "Unknown onboarding action."}, status=404)
        parsed = schemas[action](data=data)
        parsed.is_valid(raise_exception=True)
        values = parsed.validated_data
        if action == "staff":
            return Response({"id": onboarding.create_staff(request.user, values).pk})
        if action == "invite":
            return Response({"id": str(onboarding.invite(request.user, values).pk)})
        onboarding.staff_status(request.user, values)
        return Response({"ok": True})
    if route == "academic" and method == "GET":
        return Response(academic_api.metadata(request.user))
    if len(parts) == 2 and parts[0] == "academic" and method == "POST":
        return academic_api.mutate(request, parts[1])
    if route == "workspace" and method == "GET":
        resolver = access.Resolver(request.user)
        drafts = [
            r
            for r in Revision.objects.select_related(*REVISION_FIELDS)
            .exclude(state="published")
            .order_by("pk")
            if any(
                resolver.content_allowed(action, r.item.area, r.item.kind)
                for action in ["write", "review", "approve", "publish"]
            )
        ]
        versions = [
            v
            for v in FormVersion.objects.select_related(
                "form__area__scope__batch", "form__area__scope__offering"
            ).order_by("pk")
            if resolver.allows("form.manage", v.form.area)
        ]
        # Each item's operative revision, then its announced notices that take effect later.
        upcoming = Revision.objects.filter(
            item__in=current_items().filter(kind__in=publishing.NOTICE_KINDS),
            announce=True,
            state="published",
            effective_at__gt=timezone.now(),
        ).select_related(*REVISION_FIELDS)
        published = [*publishing.operative_revisions(current_items()).values(), *upcoming.order_by("pk")]
        published = [r for r in published if resolver.content_allowed("write", r.item.area, r.item.kind)]
        published.sort(key=lambda r: r.item_id)
        return Response(
            {
                "drafts": revision_rows(drafts, request, True),
                "forms": form_rows(versions, request.user),
                "published": revision_rows(published, request, True),
            }
        )
    if route == "class-cards" and method == "GET":
        batch_id = access.class_card_batch_id(request.user)
        if batch_id is None:
            return Response([])
        items = current_items().filter(kind="timetable", area__scope__batch_id=batch_id)
        cards = revision_rows(publishing.operative_revisions(items).values(), request)
        return Response(sorted(cards, key=lambda card: card["effective_at"], reverse=True))
    if route == "inbox" and method == "GET":
        batch_id = access.class_card_batch_id(request.user)
        visibility = ~Q(revision__item__kind="timetable")
        if batch_id is not None:
            visibility |= Q(revision__item__area__scope__batch_id=batch_id)
        return Response(
            revision_rows(
                (
                    r.revision
                    for r in Recipient.objects.filter(
                        user=request.user,
                        inbox=True,
                        revision__effective_at__lte=timezone.now(),
                        revision__item__withdrawn=False,
                    )
                    .filter(visibility)
                    .select_related(*(f"revision__{field}" for field in REVISION_FIELDS))
                    .order_by("-pk")
                ),
                request,
            )
        )
    if route == "preferences":
        if method == "GET":
            return Response(
                list(Preference.objects.filter(user=request.user).values("category_id", "inbox", "email"))
            )
        cat = get_object_or_404(Category, pk=number(data.get("category_id")))
        if type(data.get("inbox")) is not bool or type(data.get("email")) is not bool:
            raise ValidationError("Choose inbox and email settings.")
        Preference.objects.update_or_create(
            user=request.user, category=cat, defaults={"inbox": data["inbox"], "email": data["email"]}
        )
        return Response({"ok": True})
    if route == "announcement-topics" and method == "POST":
        topic = publishing.create_announcement_topic(request.user, text(data, "label", 60))
        return Response({"id": topic.slug, "label": topic.label}, status=201)
    if route == "audiences" and method == "GET":
        return Response(audiences.tree(request.user, request.query_params.get("kind", "")))
    if route == "audiences/count" and method == "GET":
        kind = request.query_params.get("kind", "")
        if kind not in audiences.FAMILIES:
            raise ValidationError({"kind": "Unknown audience kind."})
        return Response({"count": audiences.count(request.user, kind, request.query_params.getlist("key"))})
    if route == "posts" and method == "POST":
        values = {
            **{k: v for k, v in data.items() if k not in {"area", "area_id"}},
            "title": text(data, "title"),
            "body": text(data, "body", 50000),
            "summary": text(data, "summary", 500),
            "effective_at": moment(data.get("effective_at"), timezone.now()),
            "deadline": moment(data.get("deadline")),
            "reminder_of": get_object_or_404(
                current_items().filter(kind="general"), pk=number(data["reminder_of"])
            )
            if data.get("reminder_of") is not None
            else None,
        }
        if values.get("kind") not in {"general", "subject", "exam", "policy", "timetable"}:
            raise ValidationError("Invalid content type.")
        for field in ["acknowledgement", "mandatory"]:
            if type(values.get(field, False)) is not bool:
                raise ValidationError("Flags must be boolean.")
        item = get_object_or_404(ContentItem, pk=number(data["item_id"])) if data.get("item_id") else None
        if not item:
            values["audience"] = data.get("audience")
        rev = publishing.write_revision(request.user, values, item)
        return Response({"id": rev.item_id, "revision_id": rev.pk}, status=201)
    if len(parts) == 3 and parts[0] == "revisions" and method == "POST":
        rev = get_object_or_404(Revision, pk=parts[1])
        action = parts[2]
        if action in {"acknowledge", "open"} and rev.item.kind == "timetable":
            if not access.can_read_class_card(request.user, rev.item.area):
                raise Http404
        if action in {"review", "approve", "publish"}:
            publishing.transition(request.user, rev, action)
        elif action == "acknowledge":
            publishing.acknowledge(request.user, rev)
        elif action == "open":
            Recipient.objects.filter(
                revision=rev,
                user=request.user,
                opened_at=None,
                revision__state="published",
                revision__effective_at__lte=timezone.now(),
            ).update(opened_at=timezone.now())
        elif action in {"upload", "upload-without-scan"}:
            access.require_content(request.user, "write", rev.item.area, rev.item.kind)
            if rev.state != "draft":
                raise ValidationError("Only draft attachments may change.")
            reason = text(data, "reason", 500) if action == "upload-without-scan" else None
            upload = files.store(
                request.user, request.FILES["file"], revision=rev, scan_override_reason=reason
            )
            return Response({"id": str(upload.pk), "scan": upload.scan})
        else:
            raise ValidationError("Unknown revision action.")
        return Response({"ok": True})
    if route == "forms" and method == "GET":
        return Response([form_data(v, request.user) for v in allowed_forms(request)])
    if route == "forms" and method == "POST":
        schema = forms.validate_schema(data.get("schema"))
        with transaction.atomic():
            access.lock_portal()
            if data.get("form_id"):
                form = get_object_or_404(Form, pk=number(data["form_id"]))
                if data.get("audience") not in (None, form.audience_keys):
                    raise ValidationError({"audience": "A new version keeps the form's audience."})
            else:
                chosen = audiences.plan(request.user, "form", data.get("audience"))
                form = Form.objects.create(
                    title=text(data, "title"),
                    area=chosen.area,
                    author=request.user,
                    audience_keys=chosen.keys,
                    audience_label=chosen.label,
                )
            access.require(request.user, "form.manage", form.area)
            previous = form.versions.order_by("-number").first()
            version = FormVersion.objects.create(
                form=form,
                title=text(data, "title"),
                number=previous.number + 1 if previous else 1,
                schema=schema,
                deadline=moment(data.get("deadline")),
                editable=data.get("editable") is True,
            )
            access.audit(request.user, "form.version", version.pk)
        return Response({"id": form.pk, "version_id": version.pk}, status=201)
    if len(parts) >= 3 and parts[0] == "forms" and method == "POST":
        version = get_object_or_404(FormVersion, pk=parts[1])
        if parts[2] == "publish":
            access.require(request.user, "form.manage", version.form.area)
            with transaction.atomic():
                access.lock_portal()
                version = FormVersion.objects.select_for_update().get(pk=version.pk)
                if not version.published:
                    if version.deadline <= timezone.now():
                        raise ValidationError("Choose a future deadline.")
                    version.audience.set(audiences.recipients(version.form.audience_keys).keys())
                    version.published = True
                    version.save()
            return Response({"ok": True})
        if parts[2] == "submit":
            result = forms.submit(request.user, version, data.get("answers"))
            return Response(
                {"receipt": str(result.pk), "updated_at": result.revisions.latest("at").at.isoformat()}
            )
        if parts[2] == "upload":
            if (
                not version.published
                or version.deadline <= timezone.now()
                or not version.audience.filter(pk=request.user.pk).exists()
            ):
                raise PermissionDenied("You cannot upload to this form.")
            upload = files.store(request.user, request.FILES["file"], form_version=version)
            return Response({"id": str(upload.pk), "scan": upload.scan})
    if route == "polls" and method == "GET":
        return Response(
            [
                poll_data(p, request.user)
                for p in Poll.objects.filter(opened=True).select_related("area__scope")
                if p.audience.filter(pk=request.user.pk).exists()
                or "poll.manage" in access.resolve(request.user, p.area)["permissions"]
            ]
        )
    if route == "polls" and method == "POST":
        chosen = audiences.plan(request.user, "poll", data.get("audience"))
        options = data.get("options")
        if (
            data.get("mode") not in {"identified", "anonymous"}
            or not isinstance(options, list)
            or not 2 <= len(options) <= 20
            or any(not isinstance(o, str) or not o.strip() or len(o) > 200 for o in options)
            or len(set(options)) != len(options)
        ):
            raise ValidationError("Choose a mode and 2–20 unique options.")
        deadline = moment(data.get("deadline"))
        if not deadline or deadline <= timezone.now():
            raise ValidationError("Choose a future deadline.")
        with transaction.atomic():
            access.lock_portal()
            poll = Poll.objects.create(
                title=text(data, "title"),
                area=chosen.area,
                author=request.user,
                audience_keys=chosen.keys,
                audience_label=chosen.label,
                mode=data["mode"],
                options=options,
                deadline=deadline,
                opened=True,
                threshold=5,
            )
            poll.audience.set(audiences.recipients(chosen.keys).keys())
        return Response({"id": poll.pk}, status=201)
    if len(parts) == 3 and parts[0] == "polls":
        poll = get_object_or_404(Poll, pk=parts[1])
        if parts[2] == "vote" and method == "POST":
            polls.vote(request.user, poll, data.get("choice"))
            return Response({"ok": True})
        if parts[2] == "results" and method == "GET":
            if not poll.audience.filter(pk=request.user.pk).exists():
                access.require(request.user, "poll.answers", poll.area)
            return Response(polls.aggregate(poll))
    if route == "management" and method == "GET":
        return Response(management_views.overview(request.user))
    if route == "management/areas" and method == "GET":
        area = audiences.section_area(
            request.query_params.get("scope", ""), request.query_params.get("section", "")
        )
        return Response(management_views.area_controls(request.user, area))
    if len(parts) == 3 and parts[:2] == ["management", "people"] and method == "GET":
        if not parts[2].isdecimal():
            raise ValidationError("Use a numeric record ID.")
        return Response(management_views.person_report(request.user, int(parts[2])))
    if route == "notification-rules" and method == "POST":
        reason = text(data, "reason", 500)
        management_views.change_rule(
            request.user,
            get_object_or_404(Category, pk=number(data.get("category_id"))),
            data.get("rule"),
            reason,
        )
        return Response({"ok": True})
    if route == "area-sync" and method == "POST":
        area = area_for(request, data, "overwrites.manage")
        access.set_area_sync(request.user, area, data.get("synced"), data.get("reason"))
        return Response({"ok": True})
    if route == "recipient-exemption" and method == "POST":
        reason = text(data, "reason", 500)
        management_views.exempt(
            request.user,
            get_object_or_404(Recipient, pk=number(data.get("recipient_id"))),
            reason,
            data.get("exempt", True),
        )
        return Response({"ok": True})
    if route == "notification-retry" and method == "POST":
        reason = text(data, "reason", 500)
        management_views.retry(
            request.user, get_object_or_404(Outbox, pk=number(data.get("outbox_id"))), reason
        )
        return Response({"ok": True})
    if route == "roles" and method == "GET":
        return Response(management_views.role_overview(request.user))
    if route == "roles" and method == "POST":
        role = access.save_role(request.user, data, data.get("id"))
        return Response({"id": role.pk})
    if len(parts) == 3 and parts[0] == "roles" and parts[1].isdecimal() and method == "POST":
        role = get_object_or_404(Role, pk=int(parts[1]), archived_at=None)
        if parts[2] == "move":
            access.move_role(request.user, role, data.get("direction"), data.get("reason"))
            return Response({"ok": True})
        if parts[2] == "delete":
            access.delete_role(request.user, role, data.get("reason"))
            return Response({"ok": True})
        if parts[2] == "impact":
            return Response(management_views.role_impact(request.user, role, data.get("capabilities")))
        raise Http404
    if route == "assignments/revoke" and method == "POST":
        assignment = get_object_or_404(Assignment, pk=number(data.get("id")))
        access.revoke_assignment(request.user, assignment, data.get("reason"))
        return Response({"ok": True})
    if route == "assignments" and method == "POST":
        result = access.assign_role(request.user, data)
        return Response({"id": result.pk})
    if route == "permissions" and method == "GET":
        user_id = request.query_params.get("user", "")
        if user_id and not user_id.isdecimal():
            raise ValidationError("Choose a person, a scope and a section.")
        area = audiences.section_area(
            request.query_params.get("scope", ""), request.query_params.get("section", "")
        )
        target = get_object_or_404(User, pk=int(user_id)) if user_id else request.user
        return Response(management_views.explain(request.user, target, area))
    if route == "overwrites" and method == "POST":
        area = area_for(request, data, "overwrites.manage")
        result = access.set_overwrite(
            request.user,
            area,
            {**data, "reason": text(data, "reason", 500), "expires": moment(data.get("expires"))},
        )
        return Response({"id": result.pk})
    if route == "roster/batches" and method == "GET":
        return Response(roster.batch_directory(request.user))
    if route == "roster/students" and method == "GET":
        batch = request.query_params.get("batch", "")
        if batch and not batch.isdecimal():
            raise ValidationError("Choose a batch from the list.")
        return Response(
            roster.student_rows(
                request.user,
                batch_id=int(batch) if batch else None,
                term=request.query_params.get("q", "")[:100],
                unplaced=request.query_params.get("unplaced") == "1",
            )
        )
    if route == "roster/moves" and method == "GET":
        return Response(roster.recent_moves(request.user))
    if route in {"roster/move-check", "roster/move", "roster/undo"} and method == "POST":
        access.require(request.user, "roster.manage", scope=Scope.objects.get(pk=1))
        schema = {
            "roster/move-check": academic_api.MoveCheckInput,
            "roster/move": academic_api.MoveInput,
            "roster/undo": academic_api.UndoInput,
        }[route]
        parsed = schema(data=data)
        parsed.is_valid(raise_exception=True)
        values = dict(parsed.validated_data)
        if route == "roster/move-check":
            return Response(roster.check_move(request.user, values))
        if route == "roster/move":
            done = roster.move(request.user, values.pop("operation_id"), values)
            return Response({"id": str(done.pk), "count": len(done.payload["moves"])})
        done = roster.undo(request.user, values["operation_id"], values["undoes"], values["reason"])
        return Response(
            {"id": str(done.pk), "count": len(done.payload["moves"]), "skipped": done.payload["skipped"]}
        )
    if route == "roster/scheduled" and method == "GET":
        return Response(roster.scheduled(request.user))
    if route == "roster/correct" and method == "POST":
        access.require(request.user, "roster.manage", scope=Scope.objects.get(pk=1))
        parsed = academic_api.ScheduleCorrectionInput(data=data)
        parsed.is_valid(raise_exception=True)
        values = dict(parsed.validated_data)
        correction = roster.correct_schedule(request.user, values.pop("operation_id"), values)
        return Response({"id": str(correction.pk), "ok": True})
    if route == "roster/rollover-plan" and method == "POST":
        access.require(request.user, "roster.manage", scope=Scope.objects.get(pk=1))
        parsed = academic_api.RolloverPlanInput(data=data)
        parsed.is_valid(raise_exception=True)
        values = parsed.validated_data
        return Response(
            roster.rollover_plan(
                request.user,
                values["source"],
                values["target"],
                cohort_id=values.get("cohort"),
                starts=values.get("starts"),
                source_batches=values["source_batches"],
            )
        )
    if route == "roster/preview" and method == "POST":
        import uuid

        result = roster.prepare(
            request.user, uuid.UUID(data["operation_id"]), data["moves"], moment(data.get("at")), kind="year"
        )
        return Response({"id": str(result.pk), "payload": result.payload, "confirmed": result.confirmed})
    if route == "roster/confirm" and method == "POST":
        result = roster.confirm(request.user, get_object_or_404(RosterOperation, pk=data["operation_id"]))
        return Response({"confirmed": result.confirmed})
    if len(parts) == 3 and parts[0] == "reports" and method == "GET":
        if parts[1] == "content":
            rev = get_object_or_404(Revision, pk=parts[2])
            access.require_content(request.user, "reports", rev.item.area, rev.item.kind)
            return Response(
                {
                    "guest_views": view_analytics.report(rev),
                    "recipients": list(
                        rev.recipients.values(
                            "id",
                            "user_id",
                            "user__username",
                            "user__first_name",
                            "user__last_name",
                            "opened_at",
                            "acknowledged_at",
                            "exempt_reason",
                            "batch_id",
                            "batch__name",
                            "batch__year__number",
                            "batch__period__name",
                        )
                    ),
                    "outbox": list(
                        Outbox.objects.filter(recipient__revision=rev).values(
                            "id", "recipient_id", "status", "attempts", "error"
                        )
                    ),
                }
            )
        if parts[1] == "poll":
            poll = get_object_or_404(Poll, pk=parts[2])
            access.require(request.user, "poll.participation", poll.area)
            voters = set(poll.participation_set.values_list("user_id", flat=True))
            people = [
                {"id": u.pk, "username": u.username, "voted": u.pk in voters} for u in poll.audience.all()
            ]
            response = {"mode": poll.mode, "people": people}
            if "poll.answers" in access.resolve(request.user, poll.area)["permissions"]:
                response["aggregate"] = polls.aggregate(poll)
                if poll.mode == "identified":
                    from .models import IdentifiedAnswer

                    response["answers"] = list(
                        IdentifiedAnswer.objects.filter(participation__poll=poll).values(
                            "participation__user__username", "choice"
                        )
                    )
            return Response(response)
    if route == "reports" and method == "GET":
        reports = []
        resolver = access.Resolver(request.user)
        allowed = [
            rev
            for rev in Revision.objects.filter(state="published")
            .select_related("item__area__scope__batch", "item__area__scope__offering")
            .defer("body")
            .order_by("pk")
            if resolver.content_allowed("reports", rev.item.area, rev.item.kind)
        ]
        totals = {
            row["revision"]: row
            for row in Recipient.objects.filter(revision__in=allowed)
            .values("revision")
            .annotate(
                recipients=Count("pk"),
                opened=Count("opened_at"),
                acknowledged=Count("acknowledged_at"),
                pending=Count("pk", filter=Q(acknowledged_at=None, exempt_reason="")),
            )
        }
        failed = dict(
            Outbox.objects.filter(recipient__revision__in=allowed, status="failed")
            .values_list("recipient__revision")
            .annotate(Count("pk"))
        )
        for rev in allowed:
            counts = totals.get(rev.pk, {})
            reports.append(
                {
                    "revision_id": rev.pk,
                    "area_id": rev.item.area_id,
                    "acknowledgement": rev.acknowledgement,
                    "can_export": resolver.content_allowed("export", rev.item.area, rev.item.kind),
                    "title": rev.title,
                    "number": rev.number,
                    "recipients": counts.get("recipients", 0),
                    "opened": counts.get("opened", 0),
                    "acknowledged": counts.get("acknowledged", 0),
                    "pending": counts.get("pending", 0) if rev.acknowledgement else 0,
                    "failed_email": failed.get(rev.pk, 0),
                }
            )
        return Response(reports)
    if route == "audit" and method == "GET":
        return Response(management_views.audit_log(request.user))
    if len(parts) == 3 and parts[0] == "export" and method == "GET":
        if parts[1] == "views":
            if not parts[2].isdecimal():
                raise ValidationError("Use a numeric revision ID.")
            rev = get_object_or_404(Revision, pk=int(parts[2]))
            access.require_content(request.user, "export", rev.item.area, rev.item.kind)
            from .models import GuestViewDaily

            return safe_csv(
                [["Revision", "UTC date", "Signed-out detail views"]]
                + [
                    [rev.number, b.day.isoformat(), b.views]
                    for b in GuestViewDaily.objects.filter(revision=rev).order_by("day")
                ]
            )
        if parts[1] == "content":
            rev = get_object_or_404(Revision, pk=parts[2])
            access.require_content(request.user, "export", rev.item.area, rev.item.kind)
            return safe_csv(
                [["Student", "Opened at", "Acknowledged at", "Exemption"]]
                + [
                    [r.user.username, r.opened_at or "", r.acknowledged_at or "", r.exempt_reason]
                    for r in rev.recipients.select_related("user")
                ]
            )
        if parts[1] == "form":
            version = get_object_or_404(FormVersion, pk=parts[2])
            access.require(request.user, "form.export", version.form.area)
            import json

            rows = [["Student", "Receipt", "Submitted at", "Last edited at", "Answers"]]
            for s in version.submission_set.select_related("user").order_by("user__username"):
                revisions = list(s.revisions.order_by("at", "pk"))
                edited = revisions[-1].at.isoformat() if len(revisions) > 1 else ""
                rows.append(
                    [
                        s.user.username,
                        s.pk,
                        revisions[0].at.isoformat(),
                        edited,
                        json.dumps(revisions[-1].data),
                    ]
                )
            return safe_csv(rows)
        if parts[1] == "poll":
            poll = get_object_or_404(Poll, pk=parts[2])
            access.require(request.user, "poll.export", poll.area)
            # Anonymous exports contain participation only, never answer-level records.
            rows = [["Student", "Participated"]]
            for user in poll.audience.all():
                rows.append([user.username, Participation.objects.filter(poll=poll, user=user).exists()])
            return safe_csv(rows)
    if route == "google/status" and method == "GET":
        return Response(
            {
                "configured": google_meet.configured(),
                "identity_connected": GoogleIdentity.objects.filter(user=request.user).exists(),
                "organizer_connected": Organizer.objects.filter(user=request.user).exists(),
                "can_organize": google_meet.organizer_allowed(request.user),
                "connection_error": request.session.get("google_connection_error", ""),
            }
        )
    if route == "google/connect" and method == "POST":
        return Response({"url": google_meet.begin(request, data.get("purpose"))})
    if route == "google/disconnect" and method == "POST":
        try:
            google_meet.disconnect(request.user)
        except google_meet.ProviderError as error:
            raise ValidationError(str(error)) from None
        return Response({"ok": True})
    if route == "google/callback" and method == "GET":
        from django.http import HttpResponseRedirect

        try:
            google_meet.complete(request._request)
            result = "connected"
            request.session.pop("google_connection_error", None)
        except (ValidationError, google_meet.ProviderError) as error:
            result = "failed"
            request.session["google_connection_error"] = str(error)[:300]
        response = HttpResponseRedirect("/?meet=" + result)
        response["Referrer-Policy"] = "no-referrer"
        return response
    if route == "meetings" and method == "GET":
        return Response(meetings.listing(request.user))
    if route == "meetings" and method == "POST":
        parsed = meetings.CreateInput(data=data)
        parsed.is_valid(raise_exception=True)
        return Response({"id": meetings.create(request.user, parsed.validated_data).pk})
    if len(parts) == 3 and parts[0] == "meetings" and parts[1].isdecimal():
        meeting = get_object_or_404(Meeting, pk=parts[1])
        if parts[2] == "join" and method == "POST":
            if request.user.pk != meeting.organizer_id and not meetings.member(request.user, meeting):
                access.require(request.user, "meeting.manage", meeting.area)
            if not meeting.join_uri:
                raise ValidationError("This meeting has no available join link yet.")
            return Response({"url": meetings.link(meeting.join_uri)})
        if parts[2] == "jobs" and method == "POST":
            parsed = meetings.JobInput(data=data)
            parsed.is_valid(raise_exception=True)
            return Response({"id": str(meetings.queue(request.user, meeting, parsed.validated_data).pk)})
    if (
        len(parts) == 3
        and parts[0] == "conferences"
        and parts[1].isdecimal()
        and parts[2] == "attendance"
        and method == "GET"
    ):
        conference = get_object_or_404(Conference, pk=parts[1])
        return Response(meetings.report(request.user, conference))
    found = document_api.handle(request, route, parts, method, data)
    if found is not None:
        return found
    return Response({"detail": "Endpoint not found."}, status=404)

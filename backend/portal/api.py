import csv
import io
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError, ObjectDoesNotExist
from django.db import transaction, IntegrityError
from django.db.models import Q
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
    Revision,
    Recipient,
    Preference,
    Form,
    FormVersion,
    Submission,
    Poll,
    Participation,
    Role,
    Assignment,
    Student,
    Batch,
    RosterOperation,
    Upload,
    Meeting,
    Audit,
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


def revision_data(revision, request, detail=False):
    item = revision.item
    record = (
        Recipient.objects.filter(revision=revision, user_id=request.user.pk).first()
        if request.user.is_authenticated
        else None
    )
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
        "audience": item.area.scope.name,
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
    }
    if detail:
        current = publishing.operative(item)
        result.update(
            links=list(dict.fromkeys(revision.links)),
            current_revision=current.pk if current else None,
            historical=not current or current.pk != revision.pk,
            upcoming=revision.state == "published" and revision.effective_at > timezone.now(),
            history=[
                {
                    "id": r.pk,
                    "number": r.number,
                    "summary": r.summary,
                    "effective_at": r.effective_at.isoformat(),
                    "author": r.author.get_full_name() or r.author.username,
                }
                for r in item.revisions.filter(state="published", effective_at__lte=timezone.now()).order_by(
                    "-number"
                )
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
    submission = Submission.objects.filter(version=version, user=user).first()
    return {
        "id": version.form_id,
        "version_id": version.pk,
        "number": version.number,
        "title": version.title or version.form.title,
        "area_id": version.form.area_id,
        "audience": version.form.area.scope.name,
        "schema": version.schema,
        "published": version.published,
        "deadline": version.deadline.isoformat(),
        "editable": version.editable,
        "submitted": bool(submission),
        "receipt": str(submission.pk) if submission else None,
    }


def poll_data(poll, user):
    return {
        "id": poll.pk,
        "title": poll.title,
        "area_id": poll.area_id,
        "audience": poll.area.scope.name,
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
                "can_manage_announcement_topics": "announcement.topics.manage"
                in access.resolve(user, scope=Scope())["permissions"],
                "announcement_topics": [
                    {"id": topic, "label": label} for topic, label in announcement_topics(request).items()
                ],
                "areas": [
                    {
                        "id": a.pk,
                        "name": a.name,
                        "scope": a.scope.name,
                        "scope_id": a.scope_id,
                        "publishing_kind": publishing.audience_kind(a),
                        "audience_year": a.scope.batch.year.number
                        if a.scope.batch_id
                        else (a.scope.year.number if a.scope.year_id else None),
                        "audience_batch": a.scope.batch.name if a.scope.batch_id else None,
                        "scope_path": a.scope.picker_path(),
                        "batch_id": a.scope.batch_id,
                        "category_id": a.category_id,
                        "permissions": access.resolve(user, a)["permissions"],
                    }
                    for a in Area.objects.select_related(
                        "scope__batch__year",
                        "scope__batch__period",
                        "scope__year",
                        "scope__period",
                        "category",
                    )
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
        ).select_related("item__area__scope", "item__area__category", "author", "reminder_of")
        entries = []
        for revision in notices:
            entry = revision_data(revision, request)
            entry["body"] = revision.summary
            entry["deadline"] = None
            entries.append(entry)
        for item in current_items().filter(kind="general"):
            revision = publishing.operative(item)
            if revision:
                entries.append(revision_data(revision, request))
        return Response(sorted(entries, key=lambda entry: entry["published_at"] or "", reverse=True))
    if route == "public/posts" and method == "GET":
        results = []
        query = request.query_params.get("q", "").lower()
        kind = request.query_params.get("kind", "")
        area = request.query_params.get("area", "")
        topics = set(request.query_params.getlist("topic"))
        for item in current_items().exclude(kind="timetable"):
            rev = publishing.operative(item)
            if (
                rev
                and (not kind or item.kind == kind)
                and (not area or str(item.area_id) == area)
                and (not topics or not topics.isdisjoint(rev.topics))
                and (not query or query in (rev.title + " " + rev.body).lower())
            ):
                results.append(revision_data(rev, request))
        return Response(sorted(results, key=lambda r: r["published_at"] or "", reverse=True))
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
        if not access.is_owner(request.user):
            raise PermissionDenied("Only the Super Admin manages email domains.")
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
        revisions = [
            revision_data(r, request, True)
            for r in Revision.objects.select_related(
                "item__area__scope", "item__area__category", "author"
            ).exclude(state="published")
            if any(
                access.content_allowed(request.user, action, r.item.area, r.item.kind)
                for action in ["write", "review", "approve", "publish"]
            )
        ]
        versions = [
            form_data(v, request.user)
            for v in FormVersion.objects.select_related("form__area__scope")
            if "form.manage" in access.resolve(request.user, v.form.area)["permissions"]
        ]
        published = []
        for item in current_items():
            if not access.content_allowed(request.user, "write", item.area, item.kind):
                continue
            if current := publishing.operative(item):
                published.append(revision_data(current, request, True))
            if item.kind in publishing.NOTICE_KINDS:
                for revision in item.revisions.filter(
                    announce=True, state="published", effective_at__gt=timezone.now()
                ):
                    published.append(revision_data(revision, request, True))
        return Response({"drafts": revisions, "forms": versions, "published": published})
    if route == "class-cards" and method == "GET":
        batch_id = access.class_card_batch_id(request.user)
        if batch_id is None:
            return Response([])
        cards = [
            revision_data(revision, request)
            for item in current_items().filter(kind="timetable", area__scope__batch_id=batch_id)
            if (revision := publishing.operative(item))
        ]
        return Response(sorted(cards, key=lambda card: card["effective_at"], reverse=True))
    if route == "inbox" and method == "GET":
        batch_id = access.class_card_batch_id(request.user)
        visibility = ~Q(revision__item__kind="timetable")
        if batch_id is not None:
            visibility |= Q(revision__item__area__scope__batch_id=batch_id)
        return Response(
            [
                revision_data(r.revision, request)
                for r in Recipient.objects.filter(
                    user=request.user,
                    inbox=True,
                    revision__effective_at__lte=timezone.now(),
                    revision__item__withdrawn=False,
                )
                .filter(visibility)
                .select_related("revision__item__area__scope", "revision__item__area__category")
                .order_by("-pk")
            ]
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
    if route == "posts" and method == "POST":
        area = get_object_or_404(Area, pk=number(data.get("area_id")))
        values = {
            **data,
            "area": area,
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
        area = area_for(request, data, "form.manage")
        schema = forms.validate_schema(data.get("schema"))
        with transaction.atomic():
            access.lock_portal()
            form = (
                get_object_or_404(Form, pk=number(data["form_id"]))
                if data.get("form_id")
                else Form.objects.create(title=text(data, "title"), area=area, author=request.user)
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
                    version.audience.set(publishing.audience(version.form.area.scope).keys())
                    version.published = True
                    version.save()
            return Response({"ok": True})
        if parts[2] == "submit":
            result = forms.submit(request.user, version, data.get("answers"))
            return Response({"receipt": str(result.pk)})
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
        area = area_for(request, data, "poll.manage")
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
                area=area,
                author=request.user,
                mode=data["mode"],
                options=options,
                deadline=deadline,
                opened=True,
                threshold=5,
            )
            poll.audience.set(publishing.audience(area.scope).keys())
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
    if len(parts) == 3 and parts[0] == "management" and parts[1] in {"areas", "people"} and method == "GET":
        if not parts[2].isdecimal():
            raise ValidationError("Use a numeric record ID.")
        record_id = int(parts[2])
        if parts[1] == "areas":
            return Response(
                management_views.area_controls(request.user, get_object_or_404(Area, pk=record_id))
            )
        return Response(management_views.person_report(request.user, record_id))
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
        # Removing category restrictions can otherwise grant the manager their own denied permissions.
        if not access.resolve(request.user, area)["bypass"]:
            raise PermissionDenied(
                "Changing category synchronization requires college-wide Administrator capability."
            )
        if type(data.get("synced")) is not bool:
            raise ValidationError("Choose synchronized or independent permissions.")
        reason = text(data, "reason", 500)
        with transaction.atomic():
            access.lock_portal()
            area = Area.objects.select_for_update().get(pk=area.pk)
            if area.synced and not data["synced"]:
                from .models import Overwrite

                Overwrite.objects.filter(area=area).delete()
                for overwrite in Overwrite.objects.filter(category=area.category, area=None):
                    overwrite.pk = None
                    overwrite.area = area
                    overwrite.category = None
                    overwrite.save()
            area.synced = data["synced"]
            area.save(update_fields=["synced"])
            access.audit(request.user, "area.sync", area.pk, reason)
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
    if route == "roles":
        access.require(request.user, "roles.manage", scope=Scope.objects.get(pk=1))
        if method == "GET":
            return Response(
                {
                    "roles": list(
                        Role.objects.values("id", "name", "rank", "capabilities", "google_required")
                    ),
                    "capabilities": sorted(access.CAPABILITIES),
                    "scopes": [
                        {"id": scope.pk, "name": scope.name, "path": scope.picker_path()}
                        for scope in Scope.objects.select_related(
                            "batch__year", "batch__period", "year", "period"
                        )
                    ],
                    "users": list(
                        User.objects.filter(is_active=True, student__isnull=True).values(
                            "id", "username", "first_name", "last_name"
                        )
                    ),
                    "assignments": list(
                        Assignment.objects.filter(revoked_at=None, user__student__isnull=True).values(
                            "id", "user_id", "role_id", "scope_id", "starts", "ends"
                        )
                    ),
                }
            )
        role = access.save_role(request.user, data, data.get("id"))
        return Response({"id": role.pk})
    if route == "assignments/revoke" and method == "POST":
        assignment = get_object_or_404(Assignment, pk=number(data.get("id")))
        access.revoke_assignment(request.user, assignment, text(data, "reason", 500))
        return Response({"ok": True})
    if route == "assignments" and method == "POST":
        values = {
            **data,
            "starts": moment(data.get("starts"), timezone.now()),
            "ends": moment(data.get("ends")),
        }
        result = access.assign_role(request.user, values)
        return Response({"id": result.pk})
    if route == "permissions" and method == "GET":
        area = get_object_or_404(Area, pk=request.query_params.get("area"))
        target = request.user
        if request.query_params.get("user"):
            access.require(request.user, "roles.manage", scope=Scope.objects.get(pk=1))
            target = get_object_or_404(User, pk=request.query_params["user"])
        return Response(access.resolve(target, area))
    if route == "overwrites" and method == "POST":
        area = area_for(request, data, "overwrites.manage")
        result = access.set_overwrite(
            request.user,
            area,
            {**data, "reason": text(data, "reason", 500), "expires": moment(data.get("expires"))},
        )
        return Response({"id": result.pk})
    if route == "roster" and method == "GET":
        access.require(request.user, "roster.manage", scope=Scope.objects.get(pk=1))
        return Response(
            {
                "students": [
                    {
                        "id": s.pk,
                        "name": s.user.get_full_name() or s.user.username,
                        "registration": s.registration,
                        "batch": str(m.batch)
                        if (m := roster.current_membership(s, timezone.now()))
                        else None,
                    }
                    for s in Student.objects.select_related("user")
                ],
                "batches": [
                    {"id": b.pk, "name": str(b)} for b in Batch.objects.select_related("year", "period")
                ],
            }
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
            request.user, uuid.UUID(data["operation_id"]), data["moves"], moment(data.get("at"))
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
        for rev in Revision.objects.filter(state="published").select_related("item__area"):
            if not access.content_allowed(request.user, "reports", rev.item.area, rev.item.kind):
                continue
            records = rev.recipients.all()
            reports.append(
                {
                    "revision_id": rev.pk,
                    "area_id": rev.item.area_id,
                    "acknowledgement": rev.acknowledgement,
                    "can_export": access.content_allowed(
                        request.user, "export", rev.item.area, rev.item.kind
                    ),
                    "title": rev.title,
                    "number": rev.number,
                    "recipients": records.count(),
                    "opened": records.exclude(opened_at=None).count(),
                    "acknowledged": records.exclude(acknowledged_at=None).count(),
                    "pending": records.filter(acknowledged_at=None, exempt_reason="").count()
                    if rev.acknowledgement
                    else 0,
                    "failed_email": Outbox.objects.filter(recipient__revision=rev, status="failed").count(),
                }
            )
        return Response(reports)
    if route == "audit" and method == "GET":
        if not access.is_owner(request.user):
            raise PermissionDenied("Only the portal owner can inspect the global audit log.")
        return Response(
            list(
                Audit.objects.order_by("-pk").values(
                    "id", "actor__username", "action", "target", "reason", "at"
                )[:200]
            )
        )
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

            return safe_csv(
                [["Student", "Receipt", "Answers"]]
                + [
                    [s.user.username, s.pk, json.dumps(s.revisions.latest("at").data)]
                    for s in version.submission_set.select_related("user")
                ]
            )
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
    return Response({"detail": "Endpoint not found."}, status=404)

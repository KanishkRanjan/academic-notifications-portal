import uuid

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied, ValidationError, ObjectDoesNotExist
from django.db import transaction, IntegrityError
from django.db.models import Exists, OuterRef, prefetch_related_objects, Q
from django.http import Http404
from django.middleware.csrf import get_token
from django.db.utils import DataError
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
    post_requests,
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
    batches,
    year_change,
    timetables,
    reminders,
    reports,
    overview,
    phones,
    shared,
)
from .dates import sensible
from .models import (
    AnnouncementTopic,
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
    Poll,
    Participation,
    Role,
    Assignment,
    Upload,
    Meeting,
    Outbox,
)


def moment(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError("Expected an ISO date and time.")
    result = parse_datetime(value)
    if result is None or timezone.is_naive(result):
        raise ValidationError("Use an ISO date and time with a timezone.")
    return sensible(result)


def seen_version(data):
    """The version on this person's screen, when the page says which one it was."""
    seen = data.get("version")
    if seen is not None and not isinstance(seen, str):
        raise ValidationError("Load the page again.")
    return seen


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
    """Posts anybody may read. A meeting's messages are only for the people it invited."""
    return (
        ContentItem.objects.filter(withdrawn=False)
        .exclude(kind="meeting")
        .select_related("area__scope", "area__category")
    )


def announcement_topics(request):
    if not hasattr(request, "_announcement_topics"):
        request._announcement_topics = {topic.slug: topic for topic in AnnouncementTopic.objects.all()}
    return request._announcement_topics


REVISION_FIELDS = (
    "item__area__scope__batch",
    "item__area__scope__offering",
    "item__area__category",
    "author",
    "reminder_of",
)


def topic_data(topic):
    return {"id": topic.slug, "label": topic.label, "usage": topic.usage}


def revision_topics(revision, request):
    catalogue = announcement_topics(request)
    return [
        topic
        for slug in revision.topics
        if (topic := catalogue.get(slug)) and topic.supports(revision.item.kind)
    ]


def revision_data(revision, request, detail=False):
    return revision_rows([revision], request, detail)[0]


def shared_rows(posts):
    """What a visitor reads in the lists about each version, by version."""

    class Everybody:
        user = AnonymousUser()

    rows = revision_rows(posts.versions.values(), Everybody())
    return dict(zip(posts.versions, rows))


def list_rows(posts, revisions, request, records=None):
    """Rows for a list. What everybody reads is made once; a recipient's own part is added to it here."""
    rows = posts.once("rows", shared_rows)
    revisions = list(revisions)
    found = [dict(rows[r.pk]) for r in revisions]
    if not request.user.is_authenticated:
        return found
    if records is None:
        mine = Recipient.objects.filter(user=request.user, revision__in=[r.pk for r in revisions])
        records = {r.revision_id: r for r in mine}
    if not records:
        return found
    imported = imported_among(records)
    asks = post_requests.for_reader([r for r in revisions if r.pk in records], records, timezone.now())
    for revision, row in zip(revisions, found):
        if record := records.get(revision.pk):
            row.update(own_part(revision, record, revision.pk in imported, request.user))
            row["requests"] = asks.get(revision.pk, [])
    return found


def imported_among(records):
    """Which of these notices come from a seating plan or timetable, and so have a part for each person."""
    through = DocumentImport.revisions.through.objects
    return set(through.filter(revision__in=records).values_list("revision_id", flat=True))


def own_part(revision, record, imported, user):
    """What only this recipient reads about a version."""
    due = post_requests.deadline(revision, record)
    return {
        "eligible": True,
        "excused": bool(record.exempt_reason),
        "deadline": due.isoformat() if due else None,
        # The recipient's own seat or classes, never shown to anyone else.
        "personal": documents.personal_lines(revision, user)
        if imported and revision.item.kind in {"exam", "timetable"}
        else [],
    }


def revision_rows(revisions, request, detail=False, editing=False):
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
    imported = imported_among(records) if records else set()
    now, histories = timezone.now(), {}
    asks = post_requests.for_reader(revisions, records, now)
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
        if not editing:
            for item in {r.item_id: r.item for r in revisions}.values():
                if item.kind not in publishing.KEEPS_OLD and not publishing.reads_old(request.user, item):
                    current = max(histories.get(item.pk, []), key=publishing.place, default=None)
                    histories[item.pk] = [current] if current else []
    rows = [
        _revision_row(
            r,
            request,
            records.get(r.pk),
            r.pk in imported,
            (histories.get(r.item_id, []), now) if detail else None,
        )
        for r in revisions
    ]
    written = post_requests.for_editor(revisions, now) if editing else {}
    corrections = publishing.corrections(revisions) if editing else {}
    saved = publishing.saved_at(revisions) if editing else {}
    wrote = publishing.contributors(revisions) if editing else {}
    written_by = publishing.from_document({r.item_id for r in revisions}) if editing else set()
    subjects = audiences.subjects({r.item_id: r.item.audience_keys for r in revisions})
    for revision, row in zip(revisions, rows):
        row["subjects"] = subjects[revision.item_id]
        row["requests"] = asks.get(revision.pk, [])
        if editing:
            row["asks"] = written[revision.pk]
            for request_row in row["requests"]:
                if request_row["kind"] in {"form", "poll"}:
                    request_row["title"] = row["asks"]["target_title"]
            row["saved_at"] = saved[revision.pk].isoformat() if revision.pk in saved else row["effective_at"]
            if revision.effective_at is None:
                row["effective_at"] = row["saved_at"]
            # Empty while nobody chose a start, so that it starts when it is published.
            row["starts"] = revision.effective_at and revision.effective_at.isoformat()
            row["mandatory_reason"] = revision.mandatory_reason
            row["mandatory_set"] = revision.mandatory
            row["taken_down"] = revision.item.withdrawn
            row["seating_plan"] = revision.item_id in written_by
            row["correction"] = correction_row(corrections.get(revision.pk))
            row["version"] = publishing.version(revision)
            # Whoever worked on a version may not approve it.
            row["own_work"] = request.user.pk in wrote[revision.pk]
    return rows


def correction_row(correction):
    def named(version):
        return {"title": version.title, "effective_at": version.effective_at.isoformat()}

    return correction and {
        **correction,
        "waiting": [named(version) for version in correction["waiting"]],
        "newer": correction["newer"] and named(correction["newer"]),
    }


def _revision_row(revision, request, record, imported, versions):
    item = revision.item
    result = {
        "id": item.pk,
        "revision_id": revision.pk,
        "number": revision.number,
        "kind": item.kind,
        "topics": [topic_data(topic) for topic in revision_topics(revision, request)],
        "title": revision.title,
        "body": revision.body,
        "summary": revision.summary,
        "description": revision.description,
        "icon": publishing.icon(revision),
        "scope_id": item.area.scope_id,
        "area_id": item.area_id,
        "area": item.area.name,
        "audience": item.audience_label,
        "audience_keys": item.audience_keys,
        "category_id": item.area.category_id,
        "category": item.area.category.name,
        "author_id": revision.author_id,
        "author": revision.author.get_full_name() or revision.author.username,
        "effective_at": (revision.effective_at or timezone.now()).isoformat(),
        "published_at": revision.published_at.isoformat() if revision.published_at else None,
        "mandatory": revision.mandatory or revision.resolved_rule == "forced",
        "eligible": False,
        "excused": False,
        "deadline": revision.deadline.isoformat() if revision.deadline else None,
        "action_label": revision.action_label,
        "action_url": revision.action_url,
        "reminder_of": revision.reminder_of_id
        if revision.reminder_of_id and not revision.reminder_of.withdrawn
        else None,
        "announcement_notice": revision.announce and item.kind in publishing.NOTICE_KINDS,
        "state": revision.state,
        "meeting_id": item.meeting.pk if item.kind == "meeting" else None,
        "personal": [],
    }
    if record:
        result.update(own_part(revision, record, imported, request.user))
    if versions:
        history, now = versions
        current = max(history, key=publishing.place, default=None)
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


def inbox_rows(request):
    """This person's notices, newest first: the latest version of each post that was sent to them."""
    latest = {}
    posts = shared.posts()
    records = overview.inbox(request.user, posts)
    for record in records:
        known = latest.get(record.revision.item_id)
        if not known or publishing.place(known.revision) < publishing.place(record.revision):
            latest[record.revision.item_id] = record
    records = [record for record in records if latest[record.revision.item_id] is record]
    rows = list_rows(
        posts, (r.revision for r in records), request, {record.revision_id: record for record in records}
    )
    for row, record in zip(rows, records):
        row["todo"], row["due"] = record.todo, record.due.isoformat() if record.due else None
        row["at"], row["unread"] = record.at.isoformat(), record.unread
        if record.reminder:
            row["reminded_at"], row["reminder_note"] = record.reminder.at.isoformat(), record.reminder.note
    # Somebody who left the audience was not sent the correction, and must not read the old text either.
    behind = {
        record.revision.item_id: row
        for row, record in zip(rows, records)
        if not record.current and record.revision.item.kind in {"general", "subject", "exam"}
    }
    if behind:
        current = posts.current()
        for item, revision in ((item, current[item]) for item in behind if item in current):
            if not behind[item]["personal"]:
                for field in ("title", "body", "summary"):
                    behind[item][field] = getattr(revision, field)
    return rows


def allowed_forms(request):
    """The newest version of every form this person was asked to fill in, or manages."""
    resolver = access.Resolver(request.user)
    asked = set(request.user.eligible_forms.values_list("pk", flat=True))
    newer = FormVersion.objects.filter(form=OuterRef("form"), published=True, number__gt=OuterRef("number"))
    return [
        v
        for v in FormVersion.objects.filter(published=True)
        .exclude(Exists(newer))
        .select_related("form__area__scope__batch", "form__area__scope__offering", "form__author")
        .order_by("pk")
        if v.pk in asked or resolver.allows("form.manage", v.form.area)
    ]


def form_rows(versions, user):
    """Response data for many form versions, with this user's own submissions."""
    versions = list(versions)
    submissions = {
        saved["submission__version_id"]: saved
        for saved in forms.latest(Submission.objects.filter(version__in=versions, user=user))
    }
    asked = set(user.eligible_forms.filter(pk__in=[v.pk for v in versions]).values_list("pk", flat=True))
    return [{**_form_row(v, submissions.get(v.pk)), "eligible": v.pk in asked} for v in versions]


def _form_row(version, saved):
    return {
        "id": version.form_id,
        "version_id": version.pk,
        "number": version.number,
        "title": version.title or version.form.title,
        "description": version.description,
        "icon": version.icon,
        "author": version.form.author.get_full_name() or version.form.author.username,
        "area_id": version.form.area_id,
        "audience": version.form.audience_label,
        "audience_keys": version.form.audience_keys,
        "schema": version.schema,
        "published": version.published,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "deadline": version.deadline.isoformat(),
        "editable": version.editable,
        "submitted": bool(saved),
        "receipt": str(saved["submission_id"]) if saved else None,
        "answers": saved["data"] if saved else None,
        "submitted_at": saved["first"].isoformat() if saved else None,
        "updated_at": saved["at"].isoformat() if saved else None,
    }


def poll_rows(user):
    """Every poll this person was asked to answer, or manages, with a fixed number of queries."""
    resolver = access.Resolver(user)
    asked = set(Poll.objects.filter(opened=True, audience=user).values_list("pk", flat=True))
    found = [
        p
        for p in Poll.objects.filter(opened=True)
        .select_related("area__scope__batch", "area__scope__offering")
        .order_by("pk")
        if p.pk in asked or resolver.allows("poll.manage", p.area)
    ]
    took_part = Participation.objects.filter(poll__in=found)
    mine = set(took_part.filter(user=user).values_list("poll_id", flat=True))
    tally = polls.Tally(found)
    return [_poll_row(p, resolver, p.pk in asked, p.pk in mine, tally) for p in found]


def _poll_row(poll, resolver, eligible, voted, tally):
    open_ = poll.deadline > timezone.now()
    # Seeing how others voted first could sway a vote.
    shown = voted or not open_ if eligible else resolver.allows("poll.answers", poll.area)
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
        # Whether it was over when this was read, because a page can stay open for longer.
        "closed": not open_,
        "threshold": poll.threshold,
        "eligible": eligible,
        "voted": voted,
        "version": polls.version(poll),
        # What staff may still change: "all", or the "deadline" once someone has voted.
        "change": ("deadline" if tally.votes[poll.pk] else "all")
        if open_ and resolver.allows("poll.manage", poll.area)
        else None,
        "results": tally.result(poll) if shown else None,
    }


def _has_null(value):
    """Whether any text in a request holds the one character that PostgreSQL cannot store."""
    left = [value]
    while left:
        part = left.pop()
        if isinstance(part, dict):
            left += [*part, *part.values()]
        elif isinstance(part, list):
            left += part
        elif isinstance(part, str) and "\0" in part:
            return True
    return False


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def dispatch(request, route=""):
    try:
        if request.method == "POST" and not isinstance(request.data, dict):
            raise ValidationError("Send the values with their names.")
        if _has_null(request.query_params) or (request.method == "POST" and _has_null(request.data)):
            raise ValidationError(
                "The text has a hidden character that cannot be saved. Type it again, or paste it as plain text."
            )
        return handle(request, route.strip("/"))
    # The last two are values that the database or the calendar has no room for, such as the year 9999.
    except (ObjectDoesNotExist, ValueError, TypeError, KeyError, DataError, OverflowError):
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
        # Only staff work with sections, and only someone signed in has preferences.
        staff = user.is_authenticated and not access.is_student(user)
        areas = Area.objects.select_related("scope__batch", "scope__offering") if staff else []
        categories = Category.objects.select_related("parent") if user.is_authenticated else []
        return Response(
            {
                "csrf": get_token(request._request),
                "user": {
                    "id": user.pk,
                    "name": user.get_full_name() or user.username,
                    "username": user.username,
                    # Students who sign in with Google have a generated username that nobody knows.
                    "registration": user.student.registration if access.is_student(user) else "",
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
                "announcement_topics": [topic_data(topic) for topic in announcement_topics(request).values()],
                "areas": [
                    {
                        "id": a.pk,
                        "name": a.name,
                        "scope_id": a.scope_id,
                        "batch_id": a.scope.batch_id,
                        "category_id": a.category_id,
                        "permissions": resolver.resolve(a)["permissions"],
                    }
                    for a in areas
                ],
                "categories": [
                    {"id": c.pk, "name": c.name, "notification_rule": publishing.notification_rule(c)}
                    for c in categories
                ],
                "integrations": {
                    "email": "local file transport"
                    if "filebased" in settings.EMAIL_BACKEND
                    else "configured SMTP; delivery unverified",
                    "meet": "configured; Google account verification required"
                    if google_meet.configured()
                    else "not configured",
                    # The key a phone needs to accept notifications from this portal, or empty when off.
                    "phone": phones.public_key(),
                },
            }
        )
    if route == "login" and method == "POST":
        # DRF's session authentication omits CSRF for anonymous users. Protect login explicitly.
        @csrf_protect
        def login_view(raw):
            credentials = account_recovery.LoginInput(data=data)
            credentials.is_valid(raise_exception=True)
            username = account_recovery.known_username(credentials.validated_data["username"])
            attempt = account_recovery.SignInAttempt(request, username)
            if not attempt.allowed():
                return Response(
                    {"detail": "Incorrect username or password, or too many attempts. Try again later."},
                    status=400,
                )
            user = authenticate(request, username=username, password=credentials.validated_data["password"])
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
            request.session.set_expiry(None)
            return attempt.succeeded(Response({"ok": True}))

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
            if not route.endswith("request") and not account_recovery.allowed(
                "reset-link", account_recovery.client_address(request), settings.ACCOUNT_RESET_LINK_LIMIT, 900
            ):
                raise ValidationError("Too many attempts. Try again in 15 minutes.")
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
        logout(request)  # also when the session was already over
        return Response({"ok": True})
    if route == "public/announcements" and method == "GET":
        # Only the notices about other posts. The announcements themselves are in public/posts, and
        # every page reads both lists.
        posts, now = shared.posts(), timezone.now()
        current = posts.current(now)
        entries = list_rows(
            posts,
            (
                notice
                for notice in posts.versions.values()
                if notice.announce
                and notice.item.kind in publishing.NOTICE_KINDS
                and (
                    notice.effective_at > now
                    or notice.item.kind in publishing.KEEPS_OLD
                    or current[notice.item_id].pk == notice.pk
                )
            ),
            request,
        )
        for entry in entries:
            entry["topics"] = [topic for topic in entry["topics"] if topic["usage"] == "both"]
            entry["body"] = entry["summary"]
            entry["deadline"] = None
        return Response(sorted(entries, key=lambda entry: entry["published_at"] or "", reverse=True))
    if route == "public/audiences" and method == "GET":
        # Published posts already name their audience, so filtering by it is public too.
        return Response(shared.reading_tree())
    if route == "public/posts" and method == "GET":
        # The page searches and filters these itself.
        posts = shared.posts()
        # Anybody may read these. A meeting's messages are only for the people it invited.
        listed = [r for r in posts.current().values() if r.item.kind not in {"timetable", "meeting"}]
        listed.sort(key=publishing.posted_at, reverse=True)
        return Response(list_rows(posts, listed, request))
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
            get_object_or_404(
                item.revisions.filter(Q(visible, state="published") | Q(state="dropped")), pk=rev_id
            )
            if rev_id
            else publishing.operative(item)
        )
        if rev and rev.state == "dropped":
            rev = publishing.operative(item)
        elif rev and publishing.replaced(rev) and not publishing.reads_old(request.user, item):
            rev = publishing.operative(item)  # an old link still leads to the post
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
    if len(parts) == 3 and parts[0] == "files" and parts[2] in {"status", "retry"}:
        upload = get_object_or_404(Upload, pk=parts[1])
        if parts[2] == "status" and method == "GET":
            return Response(files.status(request.user, upload))
        if method == "POST" and parts[2] == "retry":
            if data != {}:
                raise ValidationError("This action accepts no file status supplied by the client.")
            files.retry(request.user, upload)
            return Response({"ok": True})
    if route == "password" and method == "POST":
        parsed = academic_api.PasswordInput(data=data)
        parsed.is_valid(raise_exception=True)
        # Counted before the password is checked, like a sign-in, and taken back unless it was wrong.
        attempts = ("password-change", str(request.user.pk))
        if not account_recovery.allowed(*attempts, 10, 900):
            raise ValidationError("Too many attempts. Try again in 15 minutes.")
        try:
            user = academic.change_password(
                request.user,
                parsed.validated_data["current_password"],
                parsed.validated_data["new_password"],
                parsed.validated_data["phone"],
            )
        except academic.WrongPassword:
            raise
        except ValidationError:
            account_recovery.forgive(*attempts)  # only the new password was refused
            raise
        account_recovery.forgive(*attempts)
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
    if route == "academic/holiday-classes" and method == "GET":
        return academic_api.holiday_classes(request)
    if len(parts) == 2 and parts[0] == "academic" and method == "POST":
        return academic_api.mutate(request, parts[1])
    if route == "workspace" and method == "GET":
        resolver = access.Resolver(request.user)
        drafts = [
            r
            for r in Revision.objects.filter(state__in=publishing.UNPUBLISHED)
            .select_related(*REVISION_FIELDS)
            .order_by("pk")
            if any(
                resolver.content_allowed(action, r.item.area, r.item.kind)
                for action in ["write", "review", "approve", "publish"]
            )
        ]
        versions = [
            v
            for v in FormVersion.objects.select_related(
                "form__area__scope__batch", "form__area__scope__offering", "form__author"
            ).order_by("pk")
            if resolver.allows("form.manage", v.form.area)
        ]
        # Each post as students see it now, or saw it until it was taken down, then every version that
        # starts later. Workspace lists the timetables themselves.
        posts = ContentItem.objects.exclude(kind="timetable")
        upcoming = Revision.objects.filter(
            item__in=posts, state="published", effective_at__gt=timezone.now()
        ).select_related(*REVISION_FIELDS)
        published = [
            *publishing.operative_revisions(posts).values(),
            *upcoming.order_by("pk"),
        ]
        published.sort(key=lambda r: r.item_id)
        published = [
            r
            for r in published
            if any(resolver.content_allowed(a, r.item.area, r.item.kind) for a in ("write", "publish"))
        ]
        return Response(
            {
                "drafts": revision_rows(drafts, request, True, editing=True),
                "forms": form_rows(versions, request.user),
                "published": revision_rows(published, request, True, editing=True),
            }
        )
    if parts[0] == "timetables" and method == "GET":
        access.require_staff(request.user)
        if len(parts) == 1:
            return Response(timetables.directory(request.user))
        if parts[1:] == ["day"]:
            return Response(timetables.day(request.query_params.get("date")))
        if len(parts) == 3 and parts[1] == "batch" and parts[2].isdecimal():
            return Response(timetables.week(request.user, int(parts[2]), request.query_params.get("week")))
        raise Http404
    if route == "inbox" and method == "GET":
        return Response(inbox_rows(request))
    if route == "inbox/read" and method == "POST":
        # Only what the student had on the page, so a post that has just arrived stays unread.
        shown = data.get("revisions")
        if not isinstance(shown, list):
            raise ValidationError("Choose the notifications to mark as read.")
        Recipient.objects.filter(user=request.user, revision__in=[number(pk) for pk in shown]).update(
            read_at=timezone.now()
        )
        return Response({"ok": True})
    if route == "overview" and method == "GET":
        return Response(overview.read(request.user))
    if route == "preferences":
        if method == "GET":
            return Response(
                list(Preference.objects.filter(user=request.user).values("category_id", "inbox", "email"))
            )
        cat = get_object_or_404(Category, pk=number(data.get("category_id")))
        if type(data.get("inbox")) is not bool or type(data.get("email")) is not bool:
            raise ValidationError("Choose inbox and email settings.")
        if publishing.notification_rule(cat) == "forced" and not (data["inbox"] and data["email"]):
            raise ValidationError(f"{cat.name} is always sent to your inbox and email.")
        if data["email"] and not data["inbox"]:
            raise ValidationError("Choose the inbox and email, the inbox only, or neither.")
        with transaction.atomic():
            access.lock_portal()
            Preference.objects.update_or_create(
                user=request.user, category=cat, defaults={"inbox": data["inbox"], "email": data["email"]}
            )
            publishing.follow_choices(request.user)
        return Response({"ok": True})
    if route == "phones" and method == "POST":
        with transaction.atomic():
            access.lock_portal()
            phones.register(request.user, data)
            publishing.follow_choices(request.user)
        return Response({"ok": True})
    if route == "phones/check" and method == "POST":
        return Response({"on": phones.check(request.user, data)})
    if route == "phones/remove" and method == "POST":
        phones.remove(data)
        return Response({"ok": True})
    if route == "announcement-topics" and method == "GET":
        counts = publishing.topic_counts(request.user)
        return Response(
            [
                {**topic_data(topic), "posts": counts[topic.slug]}
                for topic in announcement_topics(request).values()
            ]
        )
    if route == "announcement-topics" and method == "POST":
        topic = publishing.create_announcement_topic(
            request.user, text(data, "label", 60), data.get("usage", AnnouncementTopic.Usage.ANNOUNCEMENTS)
        )
        return Response(topic_data(topic), status=201)
    if route.startswith("announcement-topics/") and method == "POST":
        topic = get_object_or_404(AnnouncementTopic, slug=parts[1])
        if parts[2:] == ["delete"]:
            publishing.delete_topic(request.user, topic)
            return Response({"ok": True})
        if parts[2:]:
            raise Http404
        return Response(
            topic_data(
                publishing.change_topic(request.user, topic, text(data, "label", 60), data.get("usage"))
            )
        )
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
            "effective_at": moment(data.get("effective_at")),
            "deadline": moment(data.get("deadline")),
            "reminder_of": get_object_or_404(
                current_items().filter(kind="general"), pk=number(data["reminder_of"])
            )
            if data.get("reminder_of") is not None
            else None,
        }
        if values.get("kind") not in {"general", "subject", "exam", "policy"}:
            raise ValidationError("Invalid content type.")
        if type(values.get("mandatory", False)) is not bool:
            raise ValidationError("Flags must be boolean.")
        removed = data.get("remove_files", [])
        if not isinstance(removed, list) or any(not isinstance(pk, str) for pk in removed):
            raise ValidationError("Choose the files to remove.")
        if data.get("revision_id"):
            draft = get_object_or_404(Revision, pk=number(data["revision_id"]))
            values["audience"] = data.get("audience")
            rev = publishing.edit_draft(request.user, draft, values, removed, seen=seen_version(data))
            return Response({"id": rev.item_id, "revision_id": rev.pk})
        item = get_object_or_404(ContentItem, pk=number(data["item_id"])) if data.get("item_id") else None
        if item and item.kind == "timetable":
            raise ValidationError("Change the timetable in Workspace instead.")
        if not item:
            values["audience"] = data.get("audience")
        if item:
            # The version on the screen, when another one that starts later is published as well.
            base = (
                get_object_or_404(
                    item.revisions.exclude(state__in=publishing.UNPUBLISHED), pk=number(data["base_revision"])
                )
                if data.get("base_revision")
                else None
            )
            rev = publishing.new_version(request.user, values, item, removed, base)
        else:
            rev = publishing.write_revision(request.user, values)
        return Response({"id": rev.item_id, "revision_id": rev.pk}, status=201)
    if len(parts) == 3 and parts[0] == "posts" and parts[1].isdecimal() and method == "POST":
        item = get_object_or_404(ContentItem, pk=int(parts[1]))
        if parts[2] == "take-down":
            publishing.take_down(request.user, item, data.get("reason"))
        elif parts[2] == "put-back":
            publishing.put_back(request.user, item)
        else:
            raise Http404
        return Response({"ok": True})
    if route == "post-requests/choices" and method == "GET":
        return Response(post_requests.available(request.user, request.query_params.getlist("key")))
    if len(parts) == 3 and parts[0] == "revisions" and method == "POST":
        rev = get_object_or_404(Revision, pk=parts[1])
        action = parts[2]
        if action == "open" and rev.item.kind == "timetable":
            if not access.can_read_class_card(request.user, rev.item.area):
                raise Http404
        if action in {"review", "approve", "publish"}:
            tell, overwrite = data.get("tell", True), data.get("overwrite", False)
            if type(tell) is not bool or type(overwrite) is not bool:
                raise ValidationError("Choose whether to tell students again.")
            waiting = data.get("waiting")
            if waiting not in (None, "drop", "keep"):
                raise ValidationError("Choose what happens to the version that is planned.")
            publishing.transition(
                request.user,
                rev,
                action,
                tell=tell,
                seen=seen_version(data),
                waiting=waiting,
                overwrite=overwrite,
            )
        elif action == "delete":
            publishing.delete_draft(request.user, rev)
        elif action in {"confirm", "open-link", "open-file"}:
            post_requests.stamp(request.user, rev, action.removeprefix("open-"))
        elif action == "reply":
            post_requests.reply(request.user, rev, data)
        elif action == "open":
            post_requests.opened(request.user, rev)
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
        return Response({"ok": True, "unreached": action == "publish" and publishing.unreached(rev)})
    if route == "my-schedule/open" and method == "POST":
        reports.open_class_card(request.user, data.get("week"))
        return Response({"ok": True})
    if route == "forms" and method == "GET":
        return Response(form_rows(allowed_forms(request), request.user))
    if route == "forms" and method == "POST":
        schema = forms.validate_schema(data.get("schema"))
        about = data.get("description") or ""
        if not isinstance(about, str) or len(about.strip()) > 500:
            raise ValidationError("Say what the form is for in 500 characters at most.")
        icon = data.get("icon") or Revision.Icon.FORM
        if icon not in Revision.Icon.values:
            raise ValidationError({"icon": "Choose an icon from the list."})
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
            if data.get("deadline") is None:
                raise ValidationError("Choose a deadline.")
            previous = form.versions.order_by("-number").first()
            version = FormVersion.objects.create(
                form=form,
                title=text(data, "title"),
                description=about.strip(),
                icon=icon,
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
            forms.publish(request.user, version)
            return Response({"ok": True})
        if parts[2] == "delete":
            forms.delete_draft(request.user, version)
            return Response({"ok": True})
        if parts[2] == "submit":
            result = forms.submit(request.user, version, data.get("answers"), data.get("seen"))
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
        return Response(poll_rows(request.user))
    if route == "polls" and method == "POST":
        words = polls.clean(text(data, "title"), data.get("options"), data.get("mode"))
        deadline = polls.clean_deadline(moment(data.get("deadline")))
        operation = uuid.UUID(str(data.get("operation")))
        poll = polls.create(request.user, words, deadline, data.get("audience"), operation)
        return Response({"id": poll.pk}, status=201)
    if len(parts) == 3 and parts[0] == "polls":
        poll = get_object_or_404(Poll, pk=parts[1])
        if parts[2] == "vote" and method == "POST":
            polls.vote(request.user, poll, data.get("choice"), text(data, "version"))
            return Response({"ok": True})
        if parts[2] == "change" and method == "POST":
            words = None
            if "title" in data:
                words = polls.clean(text(data, "title"), data.get("options"), data.get("mode"))
            polls.change(request.user, poll, moment(data.get("deadline")), words)
            return Response({"ok": True})
        if parts[2] == "close" and method == "POST":
            polls.close(request.user, poll)
            return Response({"ok": True})
    if route == "management" and method == "GET":
        return Response(management_views.overview(request.user))
    if route == "management/deliveries" and method == "GET":
        return Response(
            management_views.deliveries(
                request.user, request.query_params.get("status", ""), request.query_params.get("before", "")
            )
        )
    if route == "management/areas" and method == "GET":
        area = audiences.section_area(
            request.query_params.get("scope", ""), request.query_params.get("section", "")
        )
        return Response(management_views.area_controls(request.user, area))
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
        reason, everything = text(data, "reason", 500), data.get("all", False)
        if type(everything) is not bool:
            raise ValidationError("Choose one message or all of them.")
        row = None if everything else get_object_or_404(Outbox, pk=number(data.get("outbox_id")))
        return Response({"count": management_views.retry(request.user, reason, row)})
    if route == "roles" and method == "GET":
        return Response(management_views.role_overview(request.user))
    if route == "roles" and method == "POST":
        if data.get("id") and not data.get("version"):
            raise ValidationError("Load this role again before you change it.")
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
        return Response({"id": result})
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
                next_year=request.query_params.get("next", ""),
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
    if route.startswith("roster/batch/") and method == "POST":
        return Response(batches.handle(request.user, route.removeprefix("roster/batch/"), data))
    if route == "roster/year" or route.startswith("roster/year/"):
        access.require(request.user, "roster.manage", scope=Scope.objects.get(pk=1))
        return Response(year_change.handle(request, route, method, data))
    if parts[0] == "reports" and method == "GET":
        return Response(reports.read(request, parts[1:]))
    if route == "reports/remind" and method == "POST":
        return Response(
            reminders.remind(
                request.user,
                number(data.get("revision_id")),
                data.get("recipient_ids"),
                data.get("note", ""),
            )
        )
    if route == "audit" and method == "GET":
        before = request.query_params.get("before")
        if before is not None and not (before.isascii() and before.isdigit() and len(before) < 19):
            raise ValidationError("Expected an integer ID.")
        return Response(management_views.audit_log(request.user, before and int(before)))
    if parts[0] == "export" and method == "GET":
        return reports.download(request, parts[1:])
    if route == "google/status" and method == "GET":
        return Response(
            {
                **google_meet.status(request.user),
                # Said once, to whoever just came back from Google.
                "connection_error": request.session.pop("google_connection_error", ""),
            }
        )
    if route == "google/connect" and method == "POST":
        return Response({"url": google_meet.begin(request, data.get("purpose"))})
    if route == "google/disconnect" and method == "POST":
        try:
            google_meet.disconnect(request.user, number(data.get("account")))
        except google_meet.ProviderError as error:
            raise ValidationError(str(error)) from None
        return Response({"ok": True})
    if route == "google/capacity" and method == "POST":
        google_meet.set_capacity(request.user, number(data.get("account")), data.get("capacity"))
        return Response({"ok": True})
    if route == "google/callback" and method == "GET":
        from django.http import HttpResponseRedirect

        try:
            google_meet.complete(request._request)
            result = "connected"
            request.session.pop("google_connection_error", None)
        except (ValidationError, google_meet.ProviderError) as error:
            result = "failed"
            # Django keeps the messages of a ValidationError in a list.
            words = " ".join(error.messages) if isinstance(error, ValidationError) else str(error)
            request.session["google_connection_error"] = words[:300]
        response = HttpResponseRedirect("/meetings?google=" + result)
        response["Referrer-Policy"] = "no-referrer"
        return response
    if route == "meetings" and method == "GET":
        return Response(meetings.listing(request.user))
    if route == "meetings" and method == "POST":
        parsed = meetings.CreateInput(data=data)
        parsed.is_valid(raise_exception=True)
        return Response({"id": meetings.create(request.user, parsed.validated_data).pk})
    if route == "meetings/plan" and method == "POST":
        parsed = meetings.DivideInput(data=data)
        parsed.is_valid(raise_exception=True)
        return Response(meetings.preview(request.user, parsed.validated_data))
    if len(parts) == 3 and parts[0] == "meetings" and parts[1].isdecimal():
        meeting = get_object_or_404(Meeting, pk=parts[1])
        if parts[2] == "join" and method == "POST":
            return Response({"url": meetings.join(request.user, meeting)})
        if parts[2] in {"change", "cancel"} and method == "POST":
            schema = meetings.ChangeInput if parts[2] == "change" else meetings.CancelInput
            parsed = schema(data=data)
            parsed.is_valid(raise_exception=True)
            if parts[2] == "change":
                meetings.change(request.user, meeting, parsed.validated_data)
            else:
                meetings.cancel(request.user, meeting, **parsed.validated_data)
            return Response({"ok": True})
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

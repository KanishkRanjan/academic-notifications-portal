"""Who opened, acted on or missed a published post, and what may explain it.

Every report, download, exemption and reminder goes through `Viewer`. A person with the report
permission on a post's own area sees all its recipients. Anyone else sees only recipients whose batch
at publication is one where their role allows reports for that type of post. Forms and polls keep
their own permissions and are never opened by batch.

An open is recorded only while signed in, and posts can be read without signing in. Nothing here may
call a missing open "unread".
"""

import csv
import datetime
import io
import re
from collections import Counter
from statistics import median
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Case, Count, Exists, F, Max, OuterRef, Q, When
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from . import access, audiences, documents, polls, post_requests, view_analytics
from .forms import is_empty
from .forms import latest as latest_answers
from .models import (
    AcademicPeriod,
    Area,
    Batch,
    ContentItem,
    FormVersion,
    GuestViewDaily,
    IdentifiedAnswer,
    Membership,
    Outbox,
    Participation,
    Poll,
    Preference,
    Recipient,
    Reminder,
    Revision,
    Student,
    Submission,
    Upload,
)
from .roster import current_membership, studying

EVERYONE = None  # a scope with no batch limit
ATTENTION_LIMIT = 10


def zone():
    return ZoneInfo(settings.ACADEMIC_TIME_ZONE)


def local_day(moment):
    return moment.astimezone(zone()).date()


def visible_from(revision):
    """When recipients could first open this version."""
    return max(revision.published_at or revision.effective_at, revision.effective_at)


def shown_to(recipient, revision):
    """When this recipient could first open it: later for a student who joined after publication."""
    return max(visible_from(revision), recipient.added_at or visible_from(revision))


def mandatory(revision):
    return revision.mandatory or revision.resolved_rule == "forced"


def important(revision):
    return bool(post_requests.asked(revision) or revision.deadline or mandatory(revision))


# One definition of "missing": these queries, over rows from `Asks.annotate`, for totals, and
# `Asks.groups` for a single row. The tests compare the two for every state.
NEEDS = Q(asks=True)
DONE = Q(asks=True, left=False) | Q(asks=False, opened_at__isnull=False)
TODO = Q(asks=True, left=True, exempt_reason="")
MISSING = TODO | Q(asks=False, opened_at=None, exempt_reason="")


def counts(*wanted):
    """The totals to ask the database for. Each one costs time over every recipient, so ask for few."""
    found = {
        "sent": Count("pk"),
        "opened": Count("pk", filter=Q(opened_at__isnull=False)),
        "done": Count("pk", filter=DONE),
        "missing": Count("pk", filter=MISSING),
        "required": Count("pk", filter=TODO | (NEEDS & Q(left=False))),
        "finished": Count("pk", filter=NEEDS & Q(left=False)),
        "todo": Count("pk", filter=TODO),
        "overdue": Count("pk", filter=Q(left_late=True, exempt_reason="")),
    }
    return {name: found[name] for name in wanted} if wanted else found


STATES = ("missing", "not_opened", "opened_not_done", "late", "done", "excused")


def batch_label(batch):
    """A batch's name, with the academic year when that is not the current one."""
    if not batch:
        return "No batch"
    return f"Year {batch.year.number} · {batch.name}{audiences.period_note(batch.period)}"


def counted(count, word):
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def person_name(user):
    return user.get_full_name() or user.username


def person(user):
    student = getattr(user, "student", None)
    return {
        "user_id": user.pk,
        "name": person_name(user),
        "username": user.username,
        "registration": student.registration if student else "",
    }


class Viewer:
    """What one person may see, resolved once for any number of posts."""

    def __init__(self, user):
        self.user, self.now = user, timezone.now()
        self.resolver = access.Resolver(user, self.now)
        self._areas = None
        self._batches = {}

    def areas(self):
        if self._areas is None:
            self._areas = list(
                Area.objects.select_related("scope__batch", "scope__offering", "category").order_by("pk")
            )
        return self._areas

    def may_report(self, action="reports"):
        """Whether this person has a report permission anywhere."""
        return any(
            self.resolver.content_allowed(action, area, kind)
            for area in self.areas()
            for kind in access.CONTENT_KINDS
        )

    def require_any(self):
        """Refuse people without a report permission anywhere, instead of showing them empty lists."""
        if not self.may_report():
            raise PermissionDenied("You do not have permission to see reports.")

    def batches(self, action, kind):
        """Batches where this person holds the permission for this type of post."""
        if (action, kind) not in self._batches:
            self._batches[action, kind] = frozenset(
                area.scope.batch_id
                for area in self.areas()
                if area.scope.batch_id
                and not area.scope.offering_id
                and area.category.name == audiences.CATEGORY[kind]
                and self.resolver.content_allowed(action, area, kind)
            )
        return self._batches[action, kind]

    def scope(self, revision, action="reports"):
        """EVERYONE, or the batches whose recipients this person may act on. Empty means none."""
        item = revision.item
        if self.resolver.content_allowed(action, item.area, item.kind):
            return EVERYONE
        return self.batches(action, item.kind)

    def covers(self, revision, batch_id, action="reports"):
        scope = self.scope(revision, action)
        return scope is EVERYONE or batch_id in scope

    def recipients(self, revisions, action="reports"):
        """Every recipient of these versions this person may see, in one query."""
        everyone, limited = [], {}
        for revision in revisions:
            scope = self.scope(revision, action)
            if scope is EVERYONE:
                everyone.append(revision.pk)
            elif scope:
                limited.setdefault(scope, []).append(revision.pk)
        allowed = Q(revision__in=everyone)
        for scope, ids in limited.items():
            allowed |= Q(revision__in=ids, batch__in=scope)
        return Recipient.objects.filter(allowed)

    def asks(self, revisions, action="reports"):
        """What these posts ask for, without the forms and polls whose completion is not theirs to see."""
        needs = post_requests.MAY_EXPORT if action == "export" else post_requests.MAY_SEE
        return post_requests.Asks(revisions, self.now, self.resolver, needs)

    def require(self, recipient, action="reports"):
        if not self.covers(recipient.revision, recipient.batch_id, action):
            raise PermissionDenied("This student is outside your reporting permissions.")


REPORT_FIELDS = ("item__area__scope__batch", "item__area__scope__offering", "item__area__category", "author")


def current_versions(now, **only):
    """The version students see now, for every post that has not been withdrawn."""
    return list(
        Revision.objects.filter(state="published", effective_at__lte=now, item__withdrawn=False, **only)
        .select_related(*REPORT_FIELDS)
        .defer("body")
        .order_by("item_id", "-effective_at", "-number")
        .distinct("item_id")
    )


# --- filters -------------------------------------------------------------------------------------


def _whole(value, message):
    if not value:
        return None
    if not str(value).isdecimal():
        raise ValidationError(message)
    return int(value)


def filters(params):
    since = params.get("since") or "year"
    if since not in {"7", "30", "year", "all"}:
        raise ValidationError("Choose a period from the list.")
    kind = params.get("kind") or None
    if kind and kind not in access.CONTENT_KINDS:
        raise ValidationError("Choose a type of post from the list.")
    return {
        "since": since,
        "kind": kind,
        "batch": _whole(params.get("batch"), "Choose a batch from the list."),
    }


def _since(value, now):
    if value == "all":
        return None
    if value == "year":
        # Between two years this is still the one that ended last.
        period = AcademicPeriod.objects.filter(starts__lte=local_day(now)).order_by("-starts").first()
        if period is None:
            return None
        return datetime.datetime.combine(period.starts, datetime.time(), tzinfo=zone())
    return now - datetime.timedelta(days=int(value))


def _matching(viewer, chosen, action="reports", wanted=lambda revision: True):
    """The current versions inside the filters, what they ask for, and their visible recipients."""
    start = _since(chosen["since"], viewer.now)
    revisions = [
        r
        for r in current_versions(viewer.now)
        if (not chosen["kind"] or r.item.kind == chosen["kind"])
        and (start is None or visible_from(r) >= start)
        and wanted(r)
    ]
    rows = viewer.recipients(revisions, action)
    if chosen["batch"]:
        rows = rows.filter(batch=chosen["batch"])
    asks = viewer.asks(revisions, action)
    return revisions, asks, asks.annotate(rows)


def choices(viewer, params=None):
    """Batches and types of post this person has any report for, for the filter lists."""
    revisions = current_versions(viewer.now)
    found = {
        (row["batch"], row["revision__item__kind"])
        for row in viewer.recipients(revisions).values("batch", "revision__item__kind").distinct()
    }
    batches = Batch.objects.filter(pk__in={b for b, _ in found if b}).select_related("year", "period")
    kinds = {kind for _, kind in found}
    return {
        "batches": [
            {"id": b.pk, "label": batch_label(b)}
            for b in batches.order_by("-period__starts", "year__number", "name")
        ],
        "kinds": [
            {"id": kind, "label": label} for kind, label in access.CONTENT_KINDS.items() if kind in kinds
        ],
    }


# --- posts ---------------------------------------------------------------------------------------


def _next_deadline(revision, asks, overdue):
    """The deadline that matters now: the first one missed, or else the next one to come."""
    due = [asks.due(revision, kind) for kind in asks.kinds(revision)] or [revision.deadline]
    due = [d for d in due if d]
    ahead = [d for d in due if d > asks.now]
    return min(due if overdue else ahead or due, default=revision.deadline)


def _post_row(revision, count, viewer, asks):
    due = _next_deadline(revision, asks, count["overdue"])
    return {
        "id": revision.item_id,
        "revision_id": revision.pk,
        "number": revision.number,
        "title": revision.title,
        "kind": revision.item.kind,
        "audience": revision.item.audience_label,
        "visible_from": visible_from(revision).isoformat(),
        "deadline": due.isoformat() if due else None,
        "asks": bool(asks.kinds(revision)),
        "important": important(revision),
        "own_batches_only": viewer.scope(revision) is not EVERYONE,
        **{key: count[key] for key in ("sent", "opened", "done", "missing", "overdue")},
    }


def _post_rows(viewer, revisions, asks, rows):
    shown = counts("sent", "opened", "done", "missing", "overdue")
    totals = {row["revision"]: row for row in rows.order_by().values("revision").annotate(**shown)}
    return [_post_row(r, totals[r.pk], viewer, asks) for r in revisions if r.pk in totals]


def posts(viewer, params):
    found = _post_rows(viewer, *_matching(viewer, filters(params)))
    return sorted(found, key=lambda row: row["visible_from"], reverse=True)


def _urgency(row):
    """Overdue first, then the nearest deadline, then the most students missing."""
    return (
        not row["overdue"],
        -row["overdue"],
        row["deadline"] is None or not row["asks"],
        row["deadline"] or "",
        -row["missing"],
    )


def _attention(found):
    return sorted((r for r in found if r["important"] and r["missing"]), key=_urgency)


def urgent(viewer):
    """This year's important posts with students missing, most urgent first."""
    return _attention(_post_rows(viewer, *_matching(viewer, filters({}), wanted=important)))


def overview(viewer, params):
    revisions, asks, rows = _matching(viewer, filters(params))
    # Counted once for each post and batch, and then added up both ways.
    by_post, by_batch, wanted = {}, {}, counts()
    for row in rows.order_by().values("revision", "batch").annotate(**wanted):
        for totals, key in ((by_post, row["revision"]), (by_batch, row["batch"])):
            totals.setdefault(key, Counter()).update({name: row[name] for name in wanted})
    found = [_post_row(r, by_post[r.pk], viewer, asks) for r in revisions if r.pk in by_post]
    attention = _attention(found)
    named = Batch.objects.filter(pk__in=[pk for pk in by_batch if pk]).select_related("year", "period")
    behind = {
        row["user"]: row
        for row in rows.order_by().values("user").annotate(**counts("todo", "overdue")).filter(todo__gt=0)
    }
    worst = sorted(
        User.objects.filter(pk__in=list(behind)),
        key=lambda u: (-behind[u.pk]["overdue"], -behind[u.pk]["todo"], person_name(u), u.pk),
    )[:ATTENTION_LIMIT]
    listed = {row["user_id"]: row for row in _student_rows(rows.filter(user__in=worst))}
    return {
        "totals": {
            "posts": len(found),
            "important": len([r for r in found if r["important"]]),
            "attention": len(attention),
            **{key: sum(r[key] for r in found) for key in ("sent", "opened", "missing", "overdue")},
        },
        "attention": attention[:ATTENTION_LIMIT],
        "batches": [
            {
                "id": batch.pk,
                "label": batch_label(batch),
                **{k: by_batch[batch.pk][k] for k in ("sent", "opened", "required", "finished", "overdue")},
            }
            for batch in named.order_by("-period__starts", "year__number", "name")
        ],
        "students": [listed[user.pk] for user in worst],
        "students_behind": len(behind),
    }


def _state(revision, current, now):
    if revision.item.withdrawn:
        return "withdrawn"
    if revision.effective_at > now:
        return "upcoming"
    return "current" if current and current.pk == revision.pk else "replaced"


def _reason(recipient, email, phone, seen, revision):
    """A possible explanation for a missing open, from facts the portal already holds."""
    user, shown = recipient.user, shown_to(recipient, revision)
    if recipient.opened_at:
        return "Opened it, but has not done everything it asks"
    if user.last_login is None:
        return "Has never signed in"
    if email == "failed":
        return "The email could not be delivered"
    if seen is None or seen < shown:
        return "Has not signed in since it was posted"
    if email == "off" and phone == "off" and not recipient.added_at:
        return "Has turned off emails for these posts"
    return "Has used the portal since, without opening it"


def _sent(recipients, channel):
    """The state of the publication's email or device notification for each recipient, or `off`."""
    sent = dict(
        Outbox.objects.filter(recipient__in=recipients, reason="publication", channel=channel).values_list(
            "recipient_id", "status"
        )
    )
    return {r.pk: sent.get(r.pk, "off") for r in recipients}


def wants_email(revision, user_ids):
    """Users who receive email about this post: all when it is mandatory, else as each one chose."""
    ids = set(user_ids)
    if not mandatory(revision):
        ids -= set(
            Preference.objects.filter(
                category=revision.item.area.category_id, email=False, user__in=ids
            ).values_list("user_id", flat=True)
        )
    return ids


def wants_inbox(revision, recipients):
    """Recipients who have the post in their inbox and have not turned such posts off since."""
    found = [r for r in recipients if r.inbox]
    if mandatory(revision):
        return found
    off = set(
        Preference.objects.filter(
            category=revision.item.area.category_id, inbox=False, user__in=[r.user_id for r in found]
        ).values_list("user_id", flat=True)
    )
    return [r for r in found if r.user_id not in off]


def _timeline(revision, recipients, now):
    """Opens since publication, by hour for the first two days and by day after that."""
    start = visible_from(revision).astimezone(zone())
    opens = sorted(max(r.opened_at.astimezone(zone()), start) for r in recipients if r.opened_at)
    hourly = now - start <= datetime.timedelta(days=2)
    if hourly:
        step, first = datetime.timedelta(hours=1), start.replace(minute=0, second=0, microsecond=0)
    else:
        step, first = datetime.timedelta(days=1), start.replace(hour=0, minute=0, second=0, microsecond=0)
    limit = 48 if hourly else 60
    points, edge, index = [], first, 0
    while edge <= now and len(points) < limit:
        before = index
        while index < len(opens) and opens[index] < edge + step:
            index += 1
        points.append({"at": edge.isoformat(), "opened": index - before, "total": index})
        edge += step
    return {"unit": "hour" if hourly else "day", "points": points, "later": len(opens) - index}


def _tellable(viewer, asks, revisions):
    """Reminders this person may know about.

    A reminder shows that something was not done. When that may have been a form or poll they cannot
    see, they are told only about the reminders they sent themselves.
    """
    hidden = [r.pk for r in revisions if asks.hidden(r)]
    return Reminder.objects.filter(revision__in=revisions).filter(
        ~Q(revision__in=hidden) | Q(sent_by=viewer.user)
    )


def _reminders(viewer, asks, revision, visible):
    """Reminders about this version, counting only the recipients this person may see."""
    found, untimed = [], "poll" in asks.kinds(revision)
    for reminder in (
        _tellable(viewer, asks, [revision])
        .select_related("sent_by")
        .prefetch_related("recipients")
        .order_by("at")
    ):
        reached = [visible[r.pk] for r in reminder.recipients.all() if r.pk in visible]
        if not reached:
            continue
        found.append(
            {
                "id": reminder.pk,
                "at": reminder.at.isoformat(),
                "kind": reminder.kind,
                "by": (reminder.sent_by.get_full_name() or reminder.sent_by.username)
                if reminder.sent_by
                else None,
                "note": reminder.note,
                "students": len(reached),
                "opened_after": len([r for r in reached if r.opened_at and r.opened_at > reminder.at]),
                # A vote has no recorded time, so this is unknown for a post with a poll.
                "done_after": None
                if untimed
                else len([r for r in reached if (at := asks.done_at(r)) and at > reminder.at]),
            }
        )
    return found


def reminded(viewer, asks, recipients):
    """When each recipient was last reminded about their post, as far as this person may know."""
    revisions = [asks.revisions[pk] for pk in {r.revision_id for r in recipients}]
    return dict(
        Reminder.recipients.through.objects.filter(
            recipient__in=recipients, reminder__in=_tellable(viewer, asks, revisions)
        )
        .values_list("recipient_id")
        .annotate(Max("reminder__at"))
    )


def _recipient_rows(viewer, revision, state, action="reports"):
    recipients = list(
        viewer.recipients([revision], action)
        .select_related("user__student", "batch__year", "batch__period")
        .order_by(
            F("batch__period__starts").desc(nulls_last=True),
            "batch__year__number",
            "batch__name",
            "user__first_name",
            "user__last_name",
            "pk",
        )
    )
    now = viewer.now
    asks = viewer.asks([revision], action).load(recipients)
    waiting = {r.user_id for r in recipients if not r.opened_at and "missing" in asks.groups(r)}
    seen = {
        row["user"]: row["last"]
        for row in Recipient.objects.filter(user__in=waiting).values("user").annotate(last=Max("opened_at"))
    }
    emails, notices = (_sent(recipients, channel) for channel in Outbox.Channel)
    last = reminded(viewer, asks, recipients)
    by_email = wants_email(revision, [r.user_id for r in recipients])
    by_inbox = {r.pk for r in wants_inbox(revision, recipients)}
    here = set(
        studying(now)
        .filter(student__user__in=[r.user_id for r in recipients])
        .values_list("student__user", flat=True)
    )
    readers = (
        set(
            access.class_card_readers(revision.item.area.scope.batch_id).values_list(
                "student__user", flat=True
            )
        )
        if revision.item.kind == "timetable"
        else here
    )
    may_remind = viewer.scope(revision, "publish")
    rows = []
    for r in recipients:
        lists, reply = asks.groups(r), asks.replies.get(r.pk)
        missing = "missing" in lists
        active = [moment for moment in (r.user.last_login, seen.get(r.user_id)) if moment]
        blocked = None
        if missing and state == "current":
            if not r.user.is_active:
                blocked = "The account is not active"
            elif r.user_id not in here:
                blocked = "Is not studying at the moment"
            elif r.user_id not in readers:
                blocked = "Is no longer in this batch"
            elif r.pk not in by_inbox and not (r.user_id in by_email and r.user.email):
                blocked = "Has turned off these notices"
            elif r.pk in last and local_day(last[r.pk]) == local_day(now):
                blocked = "Already reminded today"
            elif not asks.left_open(r):
                blocked = "What is left has closed"
        rows.append(
            {
                "id": r.pk,
                **person(r.user),
                "batch_id": r.batch_id,
                "batch": batch_label(r.batch),
                "opened_at": r.opened_at.isoformat() if r.opened_at else None,
                "steps": {
                    s.kind: {"done": s.done, "at": s.at.isoformat() if s.at else None, "late": s.late}
                    for s in asks.steps(r)
                },
                "reply": {
                    "choice": reply.choice,
                    "text": reply.text,
                    "changed_at": reply.changed_at.isoformat() if reply.changed_at else None,
                }
                if reply
                else None,
                "exempt_reason": r.exempt_reason,
                "groups": lists,
                "email": emails[r.pk],
                "phone": notices[r.pk],
                "reason": _reason(r, emails[r.pk], notices[r.pk], max(active, default=None), revision)
                if missing
                else None,
                "reminded_at": last[r.pk].isoformat() if r.pk in last else None,
                "can_remind": missing
                and state == "current"
                and blocked is None
                and (may_remind is EVERYONE or r.batch_id in may_remind),
                "blocked": blocked,
            }
        )
    return asks, recipients, rows


def _requests(revision, asks, rows):
    """Each thing this post asks for, with how many were asked and how many did it."""
    found = []
    for kind in asks.kinds(revision):
        steps = [row["steps"][kind] for row in rows if kind in row["steps"]]
        due = asks.due(revision, kind)
        chosen = Counter(row["reply"]["choice"] for row in rows if row["reply"])
        found.append(
            {
                "kind": kind,
                "title": asks.title(revision, kind),
                "question": revision.question if kind == "reply" else "",
                "options": [
                    {"label": label, "count": chosen[index]} for index, label in enumerate(revision.options)
                ]
                if kind == "reply"
                else [],
                "due": due.isoformat() if due else None,
                "asked": len(steps),
                "done": len([s for s in steps if s["done"]]),
            }
        )
    return found


def _version(viewer, item_id, version, action="reports"):
    item = get_object_or_404(ContentItem, pk=item_id)
    published = list(
        item.revisions.filter(state="published").select_related(*REPORT_FIELDS).order_by("-number")
    )
    live = [r for r in published if r.effective_at <= viewer.now]
    current = max(live, key=lambda r: (r.effective_at, r.number), default=None)
    chosen = next((r for r in published if r.pk == version), None) if version else current or None
    if chosen is None and not version and published:
        chosen = published[0]
    if chosen is None:
        raise Http404
    if viewer.scope(chosen, action) == frozenset():
        raise PermissionDenied(f"Missing permission for {item.kind}: {action}.")
    return chosen, published, current


def post(viewer, item_id, params):
    version = _whole(params.get("version"), "Choose a version from the list.")
    revision, published, current = _version(viewer, item_id, version)
    state = _state(revision, current, viewer.now)
    asks, recipients, rows = _recipient_rows(viewer, revision, state)
    everyone = viewer.scope(revision) is EVERYONE
    if not rows and not everyone:
        raise PermissionDenied("None of your students received this post.")
    totals = Counter(name for row in rows for name in row["groups"])
    batches = {}
    for r, row in zip(recipients, rows):
        entry = batches.setdefault(
            r.batch_id,
            {"id": r.batch_id, "label": row["batch"], "sent": 0, "opened": 0, "done": 0, "missing": 0},
        )
        entry["sent"] += 1
        entry["opened"] += bool(r.opened_at)
        entry["done"] += "done" in row["groups"]
        entry["missing"] += "missing" in row["groups"]
    waits = [
        max(r.opened_at - shown_to(r, revision), datetime.timedelta()) for r in recipients if r.opened_at
    ]
    may_remind = viewer.scope(revision, "publish")
    # A version that was corrected quietly has no students any more: they moved on to the next one.
    had = set(Recipient.objects.filter(revision__in=published).values_list("revision", flat=True).distinct())
    return {
        "id": revision.item_id,
        "revision_id": revision.pk,
        "number": revision.number,
        "title": revision.title,
        "kind": revision.item.kind,
        "audience": revision.item.audience_label,
        "author": revision.author.get_full_name() or revision.author.username,
        "visible_from": visible_from(revision).isoformat(),
        "deadline": revision.deadline.isoformat() if revision.deadline else None,
        "requests": _requests(revision, asks, rows),
        "hidden_requests": asks.hidden(revision),
        "mandatory": mandatory(revision),
        "state": state,
        "versions": [
            {"revision_id": r.pk, "number": r.number, "state": _state(r, current, viewer.now)}
            for r in published
            if viewer.scope(r) != frozenset() and (r.pk in had or r in (revision, current))
        ],
        "own_batches_only": not everyone,
        "can_export": viewer.scope(revision, "export") != frozenset(),
        "can_remind": state == "current" and may_remind != frozenset(),
        "totals": {
            "sent": len(rows),
            "opened": len(waits),
            **{key: totals[key] for key in STATES},
        },
        "typical_seconds": round(median(w.total_seconds() for w in waits)) if waits else None,
        "timeline": _timeline(revision, recipients, viewer.now),
        "reminders": _reminders(viewer, asks, revision, {r.pk: r for r in recipients}),
        "batches": list(batches.values()),
        "recipients": rows,
        # Signed-out views cover the whole post, so they are not shown for one batch.
        "guest_views": {
            **view_analytics.report(revision),
            "can_export": viewer.scope(revision, "export") is EVERYONE,
        }
        if everyone
        else None,
    }


# --- students ------------------------------------------------------------------------------------


def _student_rows(rows):
    """One row per student over these recipients, with a fixed number of queries."""
    shown = ("sent", "opened", "missing", "todo", "overdue")
    totals = {row["user"]: row for row in rows.order_by().values("user").annotate(**counts(*shown))}
    batches = dict(
        rows.order_by("user", "-revision__published_at", "-pk").distinct("user").values_list("user", "batch")
    )
    # A notice about next year's timetable names the batch they are planned into, not the one they are in.
    batches |= dict(
        studying(timezone.now())
        .filter(student__user__in=list(totals))
        .order_by("starts", "pk")
        .values_list("student__user", "batch")
    )
    named = {
        b.pk: batch_label(b)
        for b in Batch.objects.filter(pk__in={b for b in batches.values() if b}).select_related(
            "year", "period"
        )
    }
    return [
        {
            **person(user),
            "batch_id": batches[user.pk],
            "batch": named.get(batches[user.pk], "No batch"),
            "last_login": user.last_login.isoformat() if user.last_login else None,
            **{k: totals[user.pk][k] for k in shown},
        }
        for user in User.objects.filter(pk__in=list(totals)).select_related("student")
    ]


def students(viewer, params, action="reports"):
    found = _student_rows(_matching(viewer, filters(params), action)[2])
    found.sort(key=lambda r: (-r["overdue"], -r["todo"], -r["missing"], r["name"], r["user_id"]))
    return found


def student(viewer, user_id):
    """Everything one student received, with what they are missing first."""
    revisions = current_versions(viewer.now)
    rows = list(
        viewer.recipients(revisions).filter(user=user_id).select_related("batch__year", "batch__period")
    )
    by_revision = {r.pk: r for r in revisions}
    forms_due = _asked(viewer, user_id)
    if not rows and not forms_due:
        raise PermissionDenied("No authorized recipient records for this account.")
    asks = viewer.asks(revisions).load(rows)
    last = reminded(viewer, asks, rows)
    found = []
    for r in rows:
        revision, steps = by_revision[r.revision_id], asks.steps(r)
        due = min((s.due for s in steps if s.due and not s.done), default=None)
        done_at = asks.done_at(r)
        found.append(
            {
                "id": r.pk,
                "item_id": revision.item_id,
                "title": revision.title,
                "kind": revision.item.kind,
                "important": important(revision),
                "asks": bool(steps),
                "left": [s.kind for s in steps if not s.done],
                "visible_from": visible_from(revision).isoformat(),
                "due": due.isoformat() if due else None,
                "opened_at": r.opened_at.isoformat() if r.opened_at else None,
                "done_at": done_at.isoformat() if done_at else None,
                "exempt_reason": r.exempt_reason,
                "reminded_at": last[r.pk].isoformat() if r.pk in last else None,
                "groups": asks.groups(r),
            }
        )
    found.sort(key=lambda row: row["visible_from"], reverse=True)
    found.sort(
        key=lambda row: (
            "missing" not in row["groups"],
            "late" not in row["groups"],
            not row["asks"],
            not row["important"],
        )
    )
    user = User.objects.select_related("student").get(pk=user_id)
    newest = max(rows, key=lambda r: (by_revision[r.revision_id].published_at, r.pk), default=None)
    now_in = _people([user], viewer.now, viewer.now)[0]
    return {
        **person(user),
        # Someone who is in no batch now is named by the one of their newest post.
        "batch": batch_label(newest.batch) if newest and now_in["batch_id"] is None else now_in["batch"],
        "last_login": user.last_login.isoformat() if user.last_login else None,
        "posts": found,
        "forms": forms_due,
    }


# --- forms and polls -----------------------------------------------------------------------------


def _form_versions(viewer):
    """Published form versions whose responses this person may read, newest first."""
    versions = list(
        FormVersion.objects.filter(published=True)
        .select_related("form__area__scope__batch", "form__area__scope__offering", "form__area__category")
        .order_by("-deadline", "-pk")
    )
    return [v for v in versions if viewer.resolver.allows("form.responses", v.form.area)]


def _polls(viewer):
    found = Poll.objects.select_related("area__scope__batch", "area__scope__offering", "area__category")
    return [
        p for p in found.order_by("-deadline", "-pk") if viewer.resolver.allows("poll.participation", p.area)
    ]


def _per(through, field, ids):
    return dict(
        through.objects.filter(**{f"{field}__in": ids}).values_list(field).annotate(Count("pk")).order_by()
    )


def forms(viewer):
    """Every form and poll this person may report on, with how many finished."""
    versions, voted = _form_versions(viewer), _polls(viewer)
    asked = _per(FormVersion.audience.through, "formversion_id", [v.pk for v in versions])
    answered = _per(Submission, "version_id", [v.pk for v in versions])
    eligible = _per(Poll.audience.through, "poll_id", [p.pk for p in voted])
    took_part = _per(Participation, "poll_id", [p.pk for p in voted])
    newest = {}
    for v in versions:
        newest[v.form_id] = max(newest.get(v.form_id, 0), v.number)
    return {
        "forms": [
            {
                "id": v.pk,
                "title": v.title or v.form.title,
                "number": v.number,
                "replaced": newest[v.form_id] != v.number,
                "audience": v.form.audience_label,
                "deadline": v.deadline.isoformat(),
                "open": v.deadline > viewer.now,
                "asked": asked.get(v.pk, 0),
                "finished": answered.get(v.pk, 0),
            }
            for v in versions
        ],
        "polls": [
            {
                "id": p.pk,
                "title": p.title,
                "mode": p.mode,
                "audience": p.audience_label,
                "deadline": p.deadline.isoformat(),
                "open": p.opened and p.deadline > viewer.now,
                "asked": eligible.get(p.pk, 0),
                "finished": took_part.get(p.pk, 0),
            }
            for p in voted
            if p.opened or p.pk in eligible
        ],
    }


def _asked(viewer, user_id):
    """The forms and polls one student was asked to answer. Never when they voted."""
    versions = {v.pk: v for v in _form_versions(viewer)}
    voted = {p.pk: p for p in _polls(viewer)}
    form_ids = FormVersion.audience.through.objects.filter(
        user_id=user_id, formversion_id__in=versions
    ).values_list("formversion_id", flat=True)
    poll_ids = Poll.audience.through.objects.filter(user_id=user_id, poll_id__in=voted).values_list(
        "poll_id", flat=True
    )
    answered = set(
        Submission.objects.filter(user=user_id, version__in=versions).values_list("version_id", flat=True)
    )
    took_part = set(
        Participation.objects.filter(user=user_id, poll__in=voted).values_list("poll_id", flat=True)
    )
    newest = {}
    for v in versions.values():
        newest[v.form_id] = max(newest.get(v.form_id, 0), v.number)
    found = [
        {
            "type": "form",
            "id": pk,
            "title": versions[pk].title or versions[pk].form.title,
            "deadline": versions[pk].deadline.isoformat(),
            "closed": versions[pk].deadline <= viewer.now,
            "finished": pk in answered,
        }
        for pk in form_ids
        if pk in answered or newest[versions[pk].form_id] == versions[pk].number
    ] + [
        {
            "type": "poll",
            "id": pk,
            "title": voted[pk].title,
            "deadline": voted[pk].deadline.isoformat(),
            "closed": voted[pk].deadline <= viewer.now,
            "finished": pk in took_part,
        }
        for pk in poll_ids
    ]
    return sorted(found, key=lambda row: (row["finished"], row["deadline"]))


def _people(users, deadline, now):
    """People with the batch they were in at the deadline, or today while it is still open."""
    at = min(deadline, now)
    placed = {}
    for membership in (
        Membership.objects.filter(student__user__in=users, starts__lte=at, cancelled_at=None)
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .select_related("student", "batch__year", "batch__period")
        .order_by("starts", "pk")
    ):
        placed[membership.student.user_id] = membership.batch
    found = []
    for user in users:
        batch = placed.get(user.pk)
        found.append({**person(user), "batch_id": batch.pk if batch else None, "batch": batch_label(batch)})
    return sorted(found, key=lambda p: (p["batch"], p["name"], p["user_id"]))


def _question(field, answers):
    """How one question was answered. `blank` counts submitted responses that left it empty."""
    given = [a.get(field["id"]) for a in answers]
    given = [value for value in given if not is_empty(field, value)]
    row = {
        "id": field["id"],
        "label": field["label"],
        "type": field["type"],
        "required": bool(field.get("required")),
        "answered": len(given),
        "blank": len(answers) - len(given),
        "options": [],
        "range": None,
    }
    if field["type"] in {"select", "radio", "multi"}:
        picked = Counter(x for value in given for x in (value if isinstance(value, list) else [value]))
        row["options"] = [{"label": option, "count": picked[option]} for option in field["options"]]
    elif field["type"] in {"number", "date"} and given:
        average = sum(given) / len(given) if field["type"] == "number" else None
        row["range"] = {
            "lowest": str(min(given)),
            "highest": str(max(given)),
            "average": f"{average:.1f}" if average is not None else None,
        }
    return row


def _may_export(viewer, kind, area):
    """A download shows the same as the page, so it needs the right to see that too."""
    return all(viewer.resolver.allows(right, area) for right in post_requests.MAY_EXPORT[kind])


def _require_export(viewer, kind, area):
    for right in post_requests.MAY_EXPORT[kind]:
        access.require(viewer.user, right, area)


def form(viewer, version_id):
    version = get_object_or_404(
        FormVersion.objects.select_related(
            "form__area__scope__batch", "form__area__scope__offering", "form__area__category"
        ),
        pk=version_id,
        published=True,
    )
    if not viewer.resolver.allows("form.responses", version.form.area):
        raise PermissionDenied("Missing permission: form.responses.")
    saved = {row["submission__user_id"]: row for row in latest_answers(version.submission_set.all())}
    fields = version.schema["fields"]
    uploads = {
        str(u.pk): {"id": str(u.pk), "filename": u.filename, "scan": u.scan}
        for u in Upload.objects.filter(submission__version=version)
    }
    users = list(version.audience.select_related("student"))
    people = _people(users, version.deadline, viewer.now)
    for row in people:
        entry = saved.get(row["user_id"])
        row["finished"] = entry is not None
        row["submitted_at"] = entry["first"].isoformat() if entry else None
        row["edited_at"] = entry["at"].isoformat() if entry and entry["at"] != entry["first"] else None
        row["answers"] = (
            [
                uploads.get(entry["data"].get(f["id"]))
                if f["type"] == "upload"
                else None
                if is_empty(f, entry["data"].get(f["id"]))
                else entry["data"][f["id"]]
                for f in fields
            ]
            if entry
            else None
        )
    return {
        "id": version.pk,
        "title": version.title or version.form.title,
        "number": version.number,
        "audience": version.form.audience_label,
        "deadline": version.deadline.isoformat(),
        "open": version.deadline > viewer.now,
        "can_export": _may_export(viewer, "form", version.form.area),
        "questions": [_question(f, [e["data"] for e in saved.values()]) for f in fields],
        "people": people,
    }


def poll(viewer, poll_id):
    found = get_object_or_404(
        Poll.objects.select_related("area__scope__batch", "area__scope__offering", "area__category"),
        pk=poll_id,
    )
    if not viewer.resolver.allows("poll.participation", found.area):
        raise PermissionDenied("Missing permission: poll.participation.")
    voters = set(found.participation_set.values_list("user_id", flat=True))
    sees_answers = viewer.resolver.allows("poll.answers", found.area)
    picked = (
        dict(
            IdentifiedAnswer.objects.filter(participation__poll=found).values_list(
                "participation__user_id", "choice"
            )
        )
        if sees_answers and found.mode == "identified"
        else {}
    )
    people = _people(list(found.audience.select_related("student")), found.deadline, viewer.now)
    for row in people:
        # Participation has no time on purpose: it could be matched with an anonymous answer.
        row["finished"] = row["user_id"] in voters
        row["choice"] = picked.get(row["user_id"])
    return {
        "id": found.pk,
        "title": found.title,
        "mode": found.mode,
        "options": found.options,
        "audience": found.audience_label,
        "deadline": found.deadline.isoformat(),
        "open": found.opened and found.deadline > viewer.now,
        "can_export": _may_export(viewer, "poll", found.area),
        "results": polls.aggregate(found) if sees_answers else None,
        "people": people,
    }


# --- downloads -----------------------------------------------------------------------------------


# Texts that Excel would change: it drops first and last zeros, rounds long numbers, and reads 22E0145 as
# a power of ten and 22-05 as a day. A whole date such as 2026-12-31 may stay one.
CHANGED = re.compile(
    r"0[0-9]+|[0-9]{12,}|[0-9]+\.[0-9]*0|[0-9]+(\.[0-9]*)?[eE][+-]?[0-9]+"
    r"|(?![0-9]{4}-[0-9]{2}-[0-9]{2}$)[0-9]{1,4}([-/][0-9]{1,4}){1,2}"
)


def _cell(value):
    """A text that Excel would calculate as a formula gets a mark in front. A number stays a number.

    A text that Excel would take for a number or a day is written as `="0012"`, which spreadsheets show
    as it is.
    """
    text = str(value)
    if isinstance(value, str) and CHANGED.fullmatch(text):
        return f'="{text}"'
    if isinstance(value, (int, float)) or not text.lstrip().startswith(("=", "+", "-", "@")):
        return text
    return "'" + text


def safe_csv(rows, name="report"):
    stream = io.StringIO()
    writer = csv.writer(stream)
    for row in rows:
        writer.writerow([_cell(value) for value in row])
    # Without the mark at the start Excel takes the file for an old encoding, and garbles Hindi names.
    response = HttpResponse("\ufeff" + stream.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    return response


def _when(value):
    """A stored time, written in the college's timezone."""
    if not value:
        return ""
    if isinstance(value, str):
        value = datetime.datetime.fromisoformat(value)
    return value.astimezone(zone()).strftime("%Y-%m-%d %H:%M")


def _download(viewer, what, target, rows, details=None):
    access.audit(viewer.user, "report.export", target, what, details)
    return safe_csv(rows, what.lower().replace(" ", "-"))


def export_post(viewer, revision_id, params):
    revision = get_object_or_404(Revision, pk=revision_id, state="published")
    revision, _, current = _version(viewer, revision.item_id, revision.pk, "export")
    wanted, batch = params.get("show") or "all", _whole(params.get("batch"), "Choose a batch from the list.")
    term = (params.get("q") or "").strip().lower()[:100]
    asks, _, rows = _recipient_rows(viewer, revision, _state(revision, current, viewer.now), "export")
    kinds = asks.kinds(revision)
    if wanted.removeprefix("todo_") in asks.hidden(revision):
        raise PermissionDenied("You cannot download who finished this form or poll.")
    if wanted not in {"all", *STATES, *(f"todo_{kind}" for kind in kinds)}:
        raise ValidationError("Choose a list to download.")
    rows = [
        r
        for r in rows
        if (wanted == "all" or wanted in r["groups"])
        and (batch is None or r["batch_id"] == batch)
        and (not term or term in f"{r['name']} {r['username']} {r['registration']}".lower())
    ]
    names = {"done": "Done", "excused": "Excused", "missing": "Missing"}
    titles = {
        "link": "Opened the link",
        "file": "Opened the file",
        "confirm": "Confirmed",
        "reply": f"Replied: {revision.question}",
        "form": "Finished the form",
        "poll": "Took part in the poll",
    }
    table = [
        ["Name", "Username", "Roll number", "Batch", "Status", "Late", "Opened while signed in"]
        + [titles[kind] for kind in kinds]
        + (["Reply"] if "reply" in kinds else [])
        + ["Excused because", "Possible reason", "Email", "Device notification", "Last reminded"]
    ]
    for r in rows:
        answer = r["reply"]
        said = "" if not answer else answer["text"] or revision.options[answer["choice"]]
        table.append(
            [
                r["name"],
                r["username"],
                r["registration"],
                r["batch"],
                names[r["groups"][0]],
                "Yes" if "late" in r["groups"] else "",
                _when(r["opened_at"]),
                *(_step_cell(r["steps"].get(kind)) for kind in kinds),
                *([said] if "reply" in kinds else []),
                r["exempt_reason"],
                r["reason"] or "",
                r["email"],
                r["phone"],
                _when(r["reminded_at"]),
            ]
        )
    return _download(viewer, "Post report", revision.pk, table, {"show": wanted, "students": len(rows)})


def _step_cell(step):
    """When it was done. A vote has no time, so it says only that they took part."""
    if step is None:
        return "Not asked"
    return (_when(step["at"]) or "Yes") if step["done"] else "No"


def export_students(viewer, params):
    if not viewer.may_report("export"):
        raise PermissionDenied("You cannot download a student report.")
    rows = students(viewer, params, "export")
    table = [["Name", "Username", "Roll number", "Batch", "Received", "Opened while signed in"]]
    table[0] += ["Not opened or not done", "Still to do", "Overdue", "Last sign-in"]
    for r in rows:
        table.append(
            [r["name"], r["username"], r["registration"], r["batch"], r["sent"], r["opened"]]
            + [r["missing"], r["todo"], r["overdue"], _when(r["last_login"])]
        )
    return _download(viewer, "Student report", "students", table, {"students": len(rows)})


def export_views(viewer, revision_id):
    revision = get_object_or_404(Revision, pk=revision_id)
    access.require_content(viewer.user, "export", revision.item.area, revision.item.kind)
    rows = [["Revision", "UTC date", "Signed-out detail views"]] + [
        [revision.number, b.day.isoformat(), b.views]
        for b in GuestViewDaily.objects.filter(revision=revision).order_by("day")
    ]
    return _download(viewer, "Signed-out views", revision.pk, rows)


def _answer_cell(field, value):
    """One answer as somebody reads it in a spreadsheet. A file is its address in the portal."""
    if is_empty(field, value):
        return ""
    if field["type"] == "checkbox":
        return "Yes"
    if field["type"] == "multi":
        return ", ".join(value)
    if field["type"] == "upload":
        return f"{settings.ACCOUNT_PUBLIC_ORIGIN.rstrip('/')}/api/files/{value}"
    return value


def export_form(viewer, version_id):
    version = get_object_or_404(FormVersion, pk=version_id)
    _require_export(viewer, "form", version.form.area)
    fields = version.schema["fields"]
    saved = {row["submission__user_id"]: row for row in latest_answers(version.submission_set.all())}
    people = _people(
        list(User.objects.filter(pk__in=saved).select_related("student")), version.deadline, viewer.now
    )
    rows = [
        ["Name", "Username", "Roll number", "Batch", "Sent", "Last changed", "Receipt"]
        + [field["label"] for field in fields]
    ]
    for p in people:
        row = saved[p["user_id"]]
        changed = _when(row["at"]) if row["at"] != row["first"] else ""
        rows.append(
            [p["name"], p["username"], p["registration"], p["batch"], _when(row["first"]), changed]
            + [row["submission_id"]]
            + [_answer_cell(field, row["data"].get(field["id"])) for field in fields]
        )
    return _download(viewer, "Form responses", version.pk, rows)


def export_poll(viewer, poll_id):
    found = get_object_or_404(Poll, pk=poll_id)
    _require_export(viewer, "poll", found.area)
    # Anonymous exports contain participation only, never answer-level records.
    voters = set(found.participation_set.values_list("user_id", flat=True))
    people = _people(list(found.audience.select_related("student")), found.deadline, viewer.now)
    rows = [["Name", "Username", "Roll number", "Batch", "Participated"]] + [
        [p["name"], p["username"], p["registration"], p["batch"], "Yes" if p["user_id"] in voters else "No"]
        for p in people
    ]
    return _download(viewer, "Poll participation", found.pk, rows)


# --- routes --------------------------------------------------------------------------------------


def _number(value):
    if not value.isdecimal():
        raise ValidationError("Use a numeric record ID.")
    return int(value)


def visible_deliveries(viewer):
    """Emails and device notifications this person may send again.

    It leaves out the reminders that would tell them who has not finished a form or poll.
    """
    allowed = {a.pk for a in viewer.areas() if viewer.resolver.allows("notification.retry", a)}
    found = Outbox.objects.all()
    if len(allowed) < len(viewer.areas()):
        found = found.filter(recipient__revision__item__area__in=allowed)
    asking = list(Revision.objects.exclude(form=None, poll=None).defer("body"))
    asks = viewer.asks(asking)
    private = [r.pk for r in asking if asks.hidden(r)]
    if private:
        found = found.exclude(reason__startswith="reminder:", recipient__revision__in=private)
    return found


def with_replaced(deliveries):
    """Mark the messages about a version that no longer counts: the worker would leave them out."""
    later = Revision.objects.filter(
        Q(effective_at__gt=OuterRef("recipient__revision__effective_at"))
        | Q(
            effective_at=OuterRef("recipient__revision__effective_at"),
            number__gt=OuterRef("recipient__revision__number"),
        ),
        item=OuterRef("recipient__revision__item"),
        state="published",
        effective_at__lte=timezone.now(),
    )
    theirs = later.filter(recipients__user=OuterRef("recipient__user"))
    return deliveries.annotate(
        replaced=Case(When(reason__startswith="reminder:", then=Exists(later)), default=Exists(theirs))
    )


def failed_deliveries(viewer):
    """The failed messages this person can send again with a chance that they go out."""
    return with_replaced(visible_deliveries(viewer)).filter(
        status="failed",
        replaced=False,
        recipient__revision__item__withdrawn=False,
        recipient__user__is_active=True,
    )


def not_sendable(row):
    """Why a failed message from `with_replaced` cannot be sent again, or nothing."""
    if row.recipient.revision.item.withdrawn:
        return "This post is taken down."
    if row.replaced:
        return "A newer version of this post took its place."
    if not row.recipient.user.is_active:
        return "This account is turned off."
    return ""


def open_class_card(user, week):
    """Seeing the class card opens the posts that announced that week's timetables to this student."""
    try:
        start = datetime.date.fromisoformat(week)
    except (TypeError, ValueError) as error:
        raise ValidationError("Choose a week.") from error
    student = Student.objects.filter(user=user).first()
    membership = student and current_membership(student, timezone.now())
    if not membership:
        return
    batch = membership.batch_id
    shown = documents.Shown(start, start + datetime.timedelta(days=6), [batch]).all(batch)
    # A timetable that changes in the middle of the week can have a notice of its own.
    for coverage in shown:
        if notice := documents.notice(coverage.document, batch):
            post_requests.opened(user, notice)


def read(request, parts):
    """GET /api/reports/…"""
    viewer, params = Viewer(request.user), request.query_params
    lists = {"choices": choices, "overview": overview, "posts": posts, "students": students}
    if len(parts) == 1 and parts[0] in lists:
        viewer.require_any()
        return lists[parts[0]](viewer, params)
    if parts == ["forms"]:
        return forms(viewer)
    if len(parts) == 2 and parts[0] == "posts":
        return post(viewer, _number(parts[1]), params)
    one = {"students": student, "forms": form, "polls": poll}
    if len(parts) == 2 and parts[0] in one:
        return one[parts[0]](viewer, _number(parts[1]))
    raise Http404


def download(request, parts):
    """GET /api/export/…"""
    viewer, params = Viewer(request.user), request.query_params
    if parts == ["students"]:
        return export_students(viewer, params)
    if len(parts) == 2 and parts[0] == "content":
        return export_post(viewer, _number(parts[1]), params)
    one = {"views": export_views, "form": export_form, "poll": export_poll}
    if len(parts) == 2 and parts[0] in one:
        return one[parts[0]](viewer, _number(parts[1]))
    raise Http404

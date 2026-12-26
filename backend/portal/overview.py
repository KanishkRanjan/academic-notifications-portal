"""What the overview shows: what one person has to do, and what is happening today.

Each section comes from the module that owns it, so its rules stay in one place. A section the role
does not allow is None. Reading the overview records nothing, not even that a post was seen.
"""

import datetime

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from . import access, documents, meetings, post_requests, publishing, reminders, reports, timetables
from .models import (
    AcademicPeriod,
    DocumentImport,
    FormVersion,
    Meeting,
    Outbox,
    Participation,
    Poll,
    Recipient,
    Revision,
    Submission,
    Upload,
)
from .roster import studying

SHOWN = 5
AHEAD = 14  # days to look for classes and meetings
# Scan results after which an import needs its author. After an error it waits until they try again.
SETTLED = ("clean", "infected", "rejected", "error")


def read(user):
    student = access.is_student(user)
    return {
        "student": for_student(user) if student else None,
        "staff": None if student else for_staff(user),
    }


# --- students ------------------------------------------------------------------------------------


def inbox(user, *related):
    """This person's notices, newest first, with what is left to do and whether each one is unread."""
    now = timezone.now()
    visible = ~Q(revision__item__kind="timetable") | Q(
        revision__item__area__scope__batch_id__in=access.class_card_batches(user)
    )
    records = list(
        Recipient.objects.filter(
            visible,
            user=user,
            inbox=True,
            revision__effective_at__lte=now,
            revision__item__withdrawn=False,
        )
        .select_related("revision__item", *(f"revision__{field}" for field in related))
        .order_by("-pk")
    )
    sent = reminders.latest(records)
    asks = post_requests.Asks([r.revision for r in records], now).load(records)
    current = {
        r.pk for r in publishing.operative_revisions({r.revision.item_id for r in records}, now).values()
    }
    for record in records:
        missing = "missing" in asks.groups(record)
        record.current = record.revision_id in current
        record.steps = asks.steps(record)
        record.left = [s for s in record.steps if not s.done and not s.closed]
        record.reminder = sent.get(record.pk) if missing else None
        record.todo = missing and bool(record.left) and record.current
        record.due = min((s.due for s in record.left if s.due), default=None) if record.todo else None
        # A reminder brings the post back to the top as unread.
        shown = reports.shown_to(record, record.revision)
        record.at = max(shown, record.reminder.at) if record.reminder else shown
        record.unread = record.read_at is None or bool(record.reminder and record.read_at < record.at)
    records.sort(key=lambda r: (r.at, r.pk), reverse=True)
    return records


def for_student(user):
    now = timezone.now()
    return {
        "tasks": tasks(user, inbox(user), now),
        "classes": next_classes(user, now),
        # The page tells today's from the ones to come, so it stays right while it is open.
        "seats": documents.my_seats(user),
        "meetings": meetings_ahead(user, AHEAD),
    }


def tasks(user, records, now):
    """Everything still to do, soonest deadline first, so what is overdue leads."""
    found = [
        {
            "type": "post",
            "id": r.revision.item_id,
            "title": r.revision.title,
            "icon": publishing.icon(r.revision),
            "left": [s.kind for s in r.left],
            "due": r.due,
        }
        for r in records
        if r.todo
    ]
    # A form or poll a post asks for belongs to that post, also when the student was excused from it.
    asked = {
        (step.kind, getattr(r.revision, f"{step.kind}_id"))
        for r in records
        if r.current
        for step in r.steps
        if step.kind in ("form", "poll")
    }
    newer = FormVersion.objects.filter(form=OuterRef("form"), published=True, number__gt=OuterRef("number"))
    versions = (
        FormVersion.objects.filter(published=True, deadline__gt=now, audience=user)
        .exclude(Exists(newer))
        .exclude(Exists(Submission.objects.filter(version=OuterRef("pk"), user=user)))
        .select_related("form")
    )
    found += [
        {
            "type": "form",
            "id": v.pk,
            "title": v.title or v.form.title,
            "icon": v.icon,
            "left": ["form"],
            "due": v.deadline,
        }
        for v in versions
        if ("form", v.form_id) not in asked
    ]
    polls = Poll.objects.filter(opened=True, deadline__gt=now, audience=user).exclude(
        Exists(Participation.objects.filter(poll=OuterRef("pk"), user=user))
    )
    found += [
        {
            "type": "poll",
            "id": p.pk,
            "title": p.title,
            "icon": Revision.Icon.FORM,
            "left": ["poll"],
            "due": p.deadline,
        }
        for p in polls
        if ("poll", p.pk) not in asked
    ]
    found.sort(key=lambda t: (t["due"] is None, t["due"].timestamp() if t["due"] else 0, t["title"]))
    return [{**t, "due": t["due"].isoformat() if t["due"] else None} for t in found]


def _placed(user, now, today):
    """Whether the student is in a batch, one of the current academic year once there is one."""
    placed = studying(now).filter(student__user=user)
    if AcademicPeriod.objects.filter(starts__lte=today, ends__gte=today).exists():
        placed = placed.filter(batch__period__starts__lte=today, batch__period__ends__gte=today)
    return placed.exists()


def next_classes(user, now):
    """Today's classes while one is left, or else those of the next day that has any.

    `today` is the college day this was read on. A phone without a connection shows it for days.
    """
    today = documents.today()
    covered, off = False, documents.holidays(today, today).get(today)
    found_on = {
        "today": today.isoformat(),
        "placed": _placed(user, now, today),
        "holiday": off,
    }
    for week in range(AHEAD // 7 + 1):
        found = documents.my_sessions(user, documents.monday(today) + datetime.timedelta(days=7 * week))
        covered = covered or found["covered"]
        if found["week_start"] is None:
            break
        ahead = [s for s in found["sessions"] if datetime.datetime.fromisoformat(s["ends"]) > now]
        if not ahead:
            continue
        date = _day(datetime.datetime.fromisoformat(ahead[0]["starts"]))
        if date > today + datetime.timedelta(days=AHEAD):
            break
        same = [s for s in found["sessions"] if _day(datetime.datetime.fromisoformat(s["starts"])) == date]
        return {"date": date.isoformat(), "sessions": same, "covered": True, **found_on}
    return {"date": None, "sessions": [], "covered": covered, **found_on}


# --- staff ---------------------------------------------------------------------------------------


def for_staff(user):
    viewer = reports.Viewer(user)
    rights = documents.TimetableRights(user)
    college = set(viewer.resolver.resolve(scope=access.college_scope())["permissions"])
    may = {
        capability: any(viewer.resolver.allows(capability, area) for area in viewer.areas())
        for capability in ("form.manage", "meeting.create", "notification.retry")
    }
    return {
        "waiting": waiting(viewer, rights, college, may),
        "missing": reports.urgent(viewer)[:SHOWN] if viewer.may_report() else None,
        "actions": [
            name
            for name, allowed in (
                ("announcement", _content(viewer, "write", "general")),
                ("form", may["form.manage"]),
                ("timetable", rights.any("write")),
                ("batches", bool(college & {"roster.manage", "academic.manage"})),
                ("meeting", may["meeting.create"]),
            )
            if allowed
        ],
        "today": college_day(viewer),
    }


def _content(viewer, action, *kinds):
    return any(
        viewer.resolver.content_allowed(action, area, kind)
        for area in viewer.areas()
        for kind in kinds or access.CONTENT_KINDS
    )


def waiting(viewer, rights, college, may):
    """What this person can act on now. Others' work waits first, then their own drafts."""
    if not (
        any(_content(viewer, action) for action in ("write", "approve", "publish"))
        or may["form.manage"]
        or may["notification.retry"]
        or rights.any("write")
        or "documents.import" in college
    ):
        return None
    return [
        *posts_waiting(viewer),
        *failed_emails(viewer, may["notification.retry"]),
        *imports_waiting(viewer.user, rights, college),
        *form_drafts(viewer, may["form.manage"]),
    ]


def next_step(viewer, revision, contributors):
    """What this person can do next with an unpublished post, by the rules of `publishing.transition`."""
    item, mine = revision.item, revision.author_id == viewer.user.pk

    def may(action):
        return viewer.resolver.content_allowed(action, item.area, item.kind)

    if revision.state == "draft":
        return "finish" if mine and may("write") else None
    if item.kind == "policy" and revision.state == "review":
        own_work = viewer.user.pk in contributors[revision.pk]
        return "approve" if not own_work and revision.scanned and may("approve") else None
    if not may("publish"):
        return None
    if (
        revision.mandatory
        and publishing.notification_rule(item.area.category) != "forced"
        and not viewer.resolver.allows("notification.mandatory", item.area)
    ):
        return None
    return "publish"


def posts_waiting(viewer):
    unfinished = Upload.objects.filter(revision=OuterRef("pk")).exclude(scan="clean")
    revisions = (
        Revision.objects.filter(state__in=publishing.UNPUBLISHED)
        .exclude(item__kind="timetable")
        .filter(item__withdrawn=False)
        .annotate(scanned=~Exists(unfinished))
        .select_related(*reports.REPORT_FIELDS)
        .defer("body")
        .order_by("-pk")
    )
    contributors = publishing.contributors(revisions)
    found = [
        {
            "type": "post",
            "id": r.pk,
            "title": r.title,
            "kind": r.item.kind,
            "step": step,
            "detail": r.item.audience_label,
            "count": 1,
        }
        for r in revisions
        if (step := next_step(viewer, r, contributors))
    ]
    return sorted(found, key=lambda row: ("approve", "publish", "finish").index(row["step"]))


def failed_emails(viewer, allowed):
    """One line for every email that failed and that this person can send again."""
    if not allowed:
        return []
    count = reports.failed_deliveries(viewer).filter(channel=Outbox.Channel.EMAIL).count()
    if not count:
        return []
    return [
        {
            "type": "email",
            "id": 0,
            "title": "",
            "kind": "email",
            "step": "retry",
            "detail": "",
            "count": count,
        }
    ]


def imports_waiting(user, rights, college):
    """This person's own unfinished timetables and seating plans, once their files are scanned."""
    kinds = [
        kind
        for kind, allowed in (("timetable", rights.any("write")), ("seating", "documents.import" in college))
        if allowed
    ]
    files_ = Upload.objects.filter(document_file__document=OuterRef("pk"))
    scanning = files_.exclude(scan__in=SETTLED)
    documents_ = (
        DocumentImport.objects.filter(
            kind__in=kinds, author=user, status__in=["scanning", "review", "failed"]
        )
        .exclude(Exists(scanning))
        .annotate(unscanned=Exists(files_.filter(scan="error")))
        .order_by("-created")
    )

    def detail(document):
        if document.status == "scanning" and document.unscanned:
            return "The virus scan of a file did not work. Try it again."
        return document.error if document.status == "failed" else ""

    return [
        {
            "type": d.kind,
            "id": str(d.pk),
            "title": d.title,
            "kind": d.kind,
            "step": "fix" if detail(d) else "check",
            "detail": detail(d),
            "count": 1,
        }
        for d in documents_
    ]


def form_drafts(viewer, allowed):
    if not allowed:
        return []
    versions = (
        FormVersion.objects.filter(published=False)
        .select_related("form__area__scope__batch", "form__area__scope__offering", "form__area__category")
        .defer("schema")
        .order_by("-pk")
    )
    return [
        {
            "type": "form",
            "id": v.pk,
            "title": v.title or v.form.title,
            "kind": "form",
            "step": "finish" if v.form.author_id == viewer.user.pk else "open",
            "detail": v.form.audience_label,
            "count": 1,
        }
        for v in versions
        if viewer.resolver.allows("form.manage", v.form.area)
    ]


def college_day(viewer):
    """Classes now and next across the college, batches without a timetable, and today's meetings."""
    day = timetables.day()
    now = viewer.now
    ahead = [s for s in day["sessions"] if datetime.datetime.fromisoformat(s["starts"]) > now]

    def reduced(sessions):
        return [
            {key: s[key] for key in ("id", "subject", "kind", "rooms", "starts", "ends", "audience")}
            for s in sessions
        ]

    return {
        "classes": len(day["sessions"]),
        "holiday": day["holiday"],
        "now": reduced(
            s
            for s in day["sessions"]
            if datetime.datetime.fromisoformat(s["starts"])
            <= now
            < datetime.datetime.fromisoformat(s["ends"])
        ),
        "next": reduced(s for s in ahead if s["starts"] == ahead[0]["starts"]),
        "missing": day["missing"],
        "meetings": meetings_ahead(viewer.user, 1, viewer.resolver),
    }


# --- both ----------------------------------------------------------------------------------------


def _day(moment):
    return moment.astimezone(documents.zone()).date()


def meetings_ahead(user, days, resolver=None):
    """The meetings of these days that still take place, today first, that this person sees on the Meetings page."""
    today = documents.at(documents.today(), "00:00")
    found = list(
        Meeting.objects.filter(
            cancelled_at=None,
            starts__gte=meetings.not_over_since(),
            starts__lt=today + datetime.timedelta(days=days),
        )
        .select_related("area__scope__batch", "area__scope__offering", "area__category")
        .order_by("starts", "pk")
    )
    invited = set(
        Meeting.audience.through.objects.filter(meeting__in=found, user=user).values_list(
            "meeting_id", flat=True
        )
    )

    def sees(meeting):
        if meeting.organizer_id == user.pk:
            return True
        if resolver and any(resolver.allows(capability, meeting.area) for capability in meetings.STAFF):
            return True
        return meeting.pk in invited if meeting.audience_snapshotted else meetings.member(user, meeting)

    return [
        {
            "id": m.pk,
            "title": m.title,
            "starts": m.starts.isoformat(),
            "minutes": m.minutes,
            "audience": m.audience_label,
            # Staff see the calls of a divided meeting together. A student has only their own.
            "group": str(m.group) if m.group and resolver else None,
        }
        for m in found
        if sees(m)
    ]

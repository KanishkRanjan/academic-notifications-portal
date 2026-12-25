"""What each entry of the activity log is about, in words its reader may see.

An entry keeps only the number of its target. The names are looked up when somebody reads the log, by
the rules of the pages that show the same things: a post by its public title, or a draft's for staff who
work with such posts; a student for staff who manage students, and in a report's entries for staff who
may see that student there. A name the reader may not see is left out.

Nothing is written when a student votes, so no entry can tell who took part in a poll or what they chose.
"""

import uuid

from django.contrib.auth.models import User

from . import access, audiences, documents, meetings, publishing, reports
from .academic import offering_name
from .models import (
    AcademicPeriod,
    Batch,
    Category,
    ContentItem,
    DocumentImport,
    Form,
    FormVersion,
    Holiday,
    MeetJob,
    Meeting,
    Minor,
    Offering,
    Outbox,
    Poll,
    Recipient,
    Revision,
    RosterOperation,
    StudentRecovery,
    StudyYear,
    Subject,
    Upload,
    YearChange,
)
from .roster import placement_label

# The start of an action, and what its target is. The first one that fits counts.
TARGETS = (
    ("academic.period.", "period"),
    ("academic.year.", "study_year"),
    ("academic.holiday.", "holiday"),
    ("academic.batch.", "batch"),
    ("academic.subject.", "subject"),
    ("academic.offering.", "offering"),
    ("student.recovery.cancelled", "account"),
    ("student.recovery.", "recovery"),
    ("student.", "student"),
    ("accounts.staff.", "account"),
    ("accounts.invite", "account"),
    ("form.delete", "deleted_form"),
    ("form.", "form"),
    ("poll.", "poll"),
    ("meeting.job_queued", "job"),
    ("meeting.", "meeting"),
    ("notification.rule", "category"),
    ("notification.retry", "message"),
    ("recipient.", "recipient"),
    ("revision.delete", "deleted_revision"),
    ("revision.", "revision"),
    ("post.remind", "revision"),
    ("post.", "item"),
    ("document.", "document"),
    ("upload.", "file"),
    ("onboarding.minor.", "minor"),
    ("roster.year.", "year_change"),
    ("roster.", "move"),
)
EXPORTS = {
    "Post report": "revision",
    "Signed-out views": "revision",
    "Form responses": "form",
    "Poll participation": "poll",
}
# What the page shows of an entry's details. The rest can hold names and answers of students.
SHOWN = ("role", "person", "scope", "area", "applies_to", "active")
AREA = ("area__scope__batch", "area__scope__offering", "area__category")
ITEM_AREA = tuple(f"item__{field}" for field in AREA)


def target_kind(entry):
    if entry.action == "report.export":
        return EXPORTS.get(entry.reason)
    return next((kind for start, kind in TARGETS if entry.action.startswith(start)), None)


def _numbers(targets):
    return {int(t) for t in targets if t.isascii() and t.isdecimal() and len(t) < 19}


def _uuids(targets):
    found = set()
    for target in targets:
        try:
            found.add(uuid.UUID(target))
        except ValueError:
            continue
    return found


def _joined(*parts):
    return " · ".join(part for part in parts if part)


class Names:
    """The names of the targets of some entries, with a fixed number of queries for each kind."""

    def __init__(self, reader, entries):
        self.viewer = reports.Viewer(reader)
        self.resolver = self.viewer.resolver
        self.college = set(self.resolver.resolve(scope=access.college_scope())["permissions"])
        self.sees_students = bool(self.college & {"accounts.provision", "accounts.recover", "roster.manage"})
        targets = {}
        for entry in entries:
            if kind := target_kind(entry):
                targets.setdefault(kind, []).append(entry)
        self.found = {kind: getattr(self, f"_{kind}")(rows) for kind, rows in targets.items()}
        self.members = self._members(entries)

    def actor(self, entry):
        if not entry.actor:
            return "System"
        return self._person(entry.actor) or "A student"

    def about(self, entry):
        if entry.action == "notification.retry" and entry.target == "all":
            return reports.counted(entry.details["count"], "message")
        return self.found.get(target_kind(entry), {}).get(entry.target, "")

    def details(self, entry):
        """The part of the details that the page shows."""
        kept = {key: entry.details[key] for key in SHOWN if key in entry.details}
        if target_kind(entry) in {"account", "recovery", "student"}:
            kept.pop("person", None)  # `about` names them, when this reader may know who it is
        kept |= {
            key: {"capabilities": value["capabilities"]}
            for key in ("before", "after")
            if isinstance(value := entry.details.get(key), dict) and "capabilities" in value
        }
        if name := self.members.get(kept.get("applies_to")):
            kept["applies_to"] = name
        return kept

    # --- what the reader may see ---

    def _works_with(self, area, kind):
        """Whether the reader also sees drafts and old versions of such posts."""
        return any(self.resolver.content_allowed(action, area, kind) for action in access.CONTENT_ACTIONS)

    def _holds(self, area, *capabilities):
        return any(self.resolver.allows(capability, area) for capability in capabilities)

    def _person(self, user):
        return reports.person_name(user) if self.sees_students or not access.is_student(user) else ""

    def _titles(self, revisions):
        """The title of each version, by its number: its own, or the one everybody reads now."""
        shown = publishing.operative_revisions({r.item_id for r in revisions})
        found = {}
        for r in revisions:
            if self._works_with(r.item.area, r.item.kind):
                found[r.pk] = r.title
            elif r.item.kind in access.CONTENT_KINDS and not r.item.withdrawn and r.item_id in shown:
                found[r.pk] = shown[r.item_id].title
        return found

    # --- the names, by the target as it is written in the log ---

    def _by_number(self, rows, query, name):
        return {str(r.pk): name(r) for r in query.filter(pk__in=_numbers(e.target for e in rows))}

    def _by_uuid(self, rows, query, name):
        return {str(r.pk): name(r) for r in query.filter(pk__in=_uuids(e.target for e in rows))}

    def _members(self, entries):
        """The people that overrides were saved for, by how the entry names them."""
        named = {str(e.details.get("applies_to", "")) for e in entries if e.action == "overwrite.save"}
        numbers = _numbers(n.removeprefix("member ") for n in named if n.startswith("member "))
        users = User.objects.filter(pk__in=numbers).select_related("student")
        return {f"member {u.pk}": name for u in users if (name := self._person(u))}

    def _period(self, rows):
        return self._by_number(rows, AcademicPeriod.objects, lambda p: p.name)

    def _study_year(self, rows):
        return self._by_number(rows, StudyYear.objects, lambda y: f"Year {y.number}")

    def _holiday(self, rows):
        # One that was removed since keeps the name it had in the log.
        kept = {
            e.target: e.details.get("name") or (e.details.get("before") or [""])[0] for e in reversed(rows)
        }
        return kept | self._by_number(rows, Holiday.objects, lambda h: h.name)

    def _batch(self, rows):
        kept = {e.target: e.details["batch"] for e in rows if isinstance(e.details.get("batch"), str)}
        return kept | self._by_number(
            rows,
            Batch.objects.select_related("year", "period"),
            lambda b: placement_label(b) + audiences.period_note(b.period),
        )

    def _subject(self, rows):
        return self._by_number(rows, Subject.objects, lambda s: f"{s.code} · {s.name}")

    def _offering(self, rows):
        offerings = Offering.objects.select_related("subject", "period").prefetch_related(
            "years", "batches__year", "labs__batch__year"
        )
        return self._by_number(rows, offerings, offering_name)

    def _category(self, rows):
        return self._by_number(rows, Category.objects, lambda c: c.name)

    def _minor(self, rows):
        return self._by_number(rows, Minor.objects, lambda m: m.name)

    def _year_change(self, rows):
        return self._by_number(rows, YearChange.objects, lambda c: c.name)

    def _student(self, rows):
        if not self.sees_students:
            return {}
        students = User.objects.filter(student__in=_numbers(e.target for e in rows)).select_related("student")
        return {str(user.student.pk): reports.person_name(user) for user in students}

    def _account(self, rows):
        return self._by_number(rows, User.objects.select_related("student"), self._person)

    def _recovery(self, rows):
        grants = StudentRecovery.objects.select_related("user__student")
        return self._by_uuid(rows, grants, lambda g: self._person(g.user))

    def _move(self, rows):
        moved = {
            str(o.pk): [m["student_id"] for m in o.payload.get("moves", []) if "student_id" in m]
            for o in RosterOperation.objects.filter(pk__in=_uuids(e.target for e in rows)).only("payload")
        }
        alone = {students[0] for students in moved.values() if len(students) == 1}
        named = {}
        if self.sees_students:
            users = User.objects.filter(student__in=alone).select_related("student")
            named = {user.student.pk: reports.person_name(user) for user in users}
        return {
            target: (len(students) == 1 and named.get(students[0]))
            or reports.counted(len(students), "student")
            for target, students in moved.items()
            if students
        }

    def _revision(self, rows):
        revisions = list(
            Revision.objects.filter(pk__in=_numbers(e.target for e in rows))
            .select_related(*ITEM_AREA)
            .defer("body")
        )
        return {str(pk): title for pk, title in self._titles(revisions).items()}

    def _item(self, rows):
        newest = (
            Revision.objects.filter(item__in=_numbers(e.target for e in rows), state="published")
            .select_related(*ITEM_AREA)
            .defer("body")
            .order_by("item_id", "-effective_at", "-number")
            .distinct("item_id")
        )
        revisions = {r.pk: r.item_id for r in newest}
        return {str(revisions[pk]): title for pk, title in self._titles(list(newest)).items()}

    def _deleted(self, rows, records, field, allowed):
        """Drafts that are gone. Without the post or form they belonged to, the college decides."""
        ids = {e.details[field] for e in rows if type(e.details.get(field)) is int}
        kept = {r.pk: r for r in records.filter(pk__in=ids).select_related(*AREA)}
        college = access.college_scope()
        areas = [area for area in self.viewer.areas() if area.scope_id == college.pk]
        return {
            e.target: e.details.get("title", "")
            for e in rows
            if (
                allowed(record.area, record)
                if (record := kept.get(e.details.get(field)))
                else any(allowed(area, None) for area in areas)
            )
        }

    def _deleted_revision(self, rows):
        return self._deleted(
            rows,
            ContentItem.objects,
            "item",
            lambda area, item: all(
                self._works_with(area, kind) for kind in ([item.kind] if item else access.CONTENT_KINDS)
            ),
        )

    def _deleted_form(self, rows):
        return self._deleted(
            rows, Form.objects, "form", lambda area, _: self._holds(area, "form.manage", "form.responses")
        )

    def _form_title(self, version):
        seen = self._holds(version.form.area, "form.manage", "form.responses")
        return (version.title or version.form.title) if seen else ""

    def _form(self, rows):
        versions = FormVersion.objects.select_related(*(f"form__{field}" for field in AREA)).defer("schema")
        return self._by_number(rows, versions, self._form_title)

    def _poll(self, rows):
        def title(poll):
            return poll.title if self._holds(poll.area, "poll.manage", "poll.participation") else ""

        return self._by_number(rows, Poll.objects.select_related(*AREA), title)

    def _meeting_title(self, meeting):
        return meeting.title if self._holds(meeting.area, "meeting.create", *meetings.STAFF) else ""

    def _meeting(self, rows):
        return self._by_number(rows, Meeting.objects.select_related(*AREA), self._meeting_title)

    def _job(self, rows):
        jobs = MeetJob.objects.select_related(*(f"meeting__{field}" for field in AREA))
        return self._by_uuid(rows, jobs, lambda job: self._meeting_title(job.meeting))

    def _recipient(self, rows):
        found = list(
            Recipient.objects.filter(pk__in=_numbers(e.target for e in rows))
            .select_related("user__student", *(f"revision__{field}" for field in ITEM_AREA))
            .defer("revision__body")
        )
        titles = self._titles([r.revision for r in found])
        return {
            str(r.pk): _joined(
                reports.person_name(r.user) if self.viewer.covers(r.revision, r.batch_id) else "",
                titles.get(r.revision_id),
            )
            for r in found
        }

    def _message(self, rows):
        sent = list(
            Outbox.objects.filter(pk__in=_numbers(e.target for e in rows))
            .select_related(
                "recipient__user__student", *(f"recipient__revision__{field}" for field in ITEM_AREA)
            )
            .defer("recipient__revision__body")
        )
        # A reminder can tell who has not answered a form or poll, so it follows the list of deliveries.
        listed = set(
            reports.visible_deliveries(self.viewer)
            .filter(pk__in=[m.pk for m in sent])
            .values_list("pk", flat=True)
        )
        titles = self._titles([m.recipient.revision for m in sent])
        return {
            str(m.pk): _joined(
                reports.person_name(m.recipient.user) if m.pk in listed else "",
                titles.get(m.recipient.revision_id),
            )
            for m in sent
        }

    def _document_title(self, document):
        if document.kind == "seating":
            return document.title if "documents.import" in self.college else ""
        return document.title if self.rights.open(document) else ""

    def _document(self, rows):
        self.rights = documents.TimetableRights(self.viewer.user)
        found = DocumentImport.objects.prefetch_related("coverages")
        return self._by_uuid(rows, found, self._document_title)

    def _file(self, rows):
        """The post, sheet or form that a file belongs to. Its own name can be a student's."""
        self.rights = documents.TimetableRights(self.viewer.user)
        files = list(
            Upload.objects.filter(pk__in=_uuids(e.target for e in rows)).select_related(
                "document_file__document",
                *(f"revision__{field}" for field in ITEM_AREA),
                *(f"form_version__form__{field}" for field in AREA),
            )
        )
        titles = self._titles([f.revision for f in files if f.revision])
        found = {}
        for file in files:
            if file.revision:
                found[str(file.pk)] = titles.get(file.revision_id, "")
            elif document := getattr(file, "document_file", None):
                found[str(file.pk)] = self._document_title(document.document)
            elif file.form_version:
                found[str(file.pk)] = self._form_title(file.form_version)
        return found

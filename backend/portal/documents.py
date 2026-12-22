"""Import exam seating plans and weekly timetables, review what was read, then publish.

Reading is exact (see document_import). Staff then correct, exclude or resolve anything the checks
raise, map document labels to batches, lab groups and subjects, and publish. Publication is the
only step that notifies students, and it reaches exactly the students named in the document.
"""

import datetime
import hashlib
import json
import re
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Upper
from django.utils import timezone

from . import access, audiences, files, publishing
from .document_import import PARSER_VERSION, grid as grids, seating, timetable
from .models import (
    Area,
    ContentItem,
    Batch,
    ClassSession,
    DocumentFile,
    DocumentImport,
    LabelAlias,
    LabGroup,
    Membership,
    Seat,
    Student,
    Subject,
)

SEAT_FIELDS = ("roll", "name", "room", "position")
SESSION_FIELDS = ("day", "start", "end", "subject", "kind", "rooms", "groups")
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def zone():
    return ZoneInfo(settings.ACADEMIC_TIME_ZONE)


def normal(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).strip()


def require_import(actor):
    access.require_global(actor, "documents.import")


def clean_text(value, field, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValidationError(f"Enter {field} of up to {limit} characters.")
    return re.sub(r"\s+", " ", value).strip()


# Creating and reading -------------------------------------------------------------------------


def create(actor, kind, title, uploads, replaces=None):
    require_import(actor)
    if kind not in dict(DocumentImport.KINDS):
        raise ValidationError("Choose a seating plan or a timetable.")
    title = clean_text(title, "a title", 200)
    if not 1 <= len(uploads) <= 2:
        raise ValidationError("Upload the PDF export, the .xlsx sheet, or one of each.")
    suffixes = [u.name.lower().rsplit(".", 1)[-1] for u in uploads]
    if any(s not in {"pdf", "xlsx"} for s in suffixes) or len(set(suffixes)) != len(suffixes):
        raise ValidationError("Upload at most one PDF and one .xlsx file of the same document.")
    if replaces is not None:
        if replaces.kind != kind or replaces.status != "published":
            raise ValidationError("A new version can only replace a published document of the same type.")
        if replaces.replacements.exclude(status="discarded").exists():
            raise ValidationError("That document already has a newer version. Replace the newest one.")
    with transaction.atomic():
        document = DocumentImport.objects.create(kind=kind, title=title, author=actor, replaces=replaces)
        for upload in uploads:
            stored = files.store(actor, upload)
            DocumentFile.objects.create(document=document, upload=stored)
        access.audit(actor, "document.upload", document.pk, details={"kind": kind, "files": len(uploads)})
    refresh(document)
    return document


def refresh(document):
    """Read the document once every file has passed the malware scan."""
    if document.status != "scanning":
        return document
    uploads = [f.upload for f in document.files.select_related("upload")]
    if any(u.scan in {"infected", "rejected"} for u in uploads):
        return _fail(document, "A file was rejected by the malware scanner. Upload a clean copy.")
    if any(u.scan != "clean" for u in uploads):
        return document
    try:
        result = read_files(document, uploads)
    except ValidationError as error:
        return _fail(document, " ".join(error.messages)[:300])
    with transaction.atomic():
        locked = DocumentImport.objects.select_for_update().get(pk=document.pk)
        if locked.status != "scanning":
            return locked
        locked.result = result
        locked.parser_version = PARSER_VERSION
        locked.status = "review"
        if document.kind == "timetable" and result.get("week_start"):
            locked.context = {**locked.context, "week_start": result["week_start"]}
        locked.save()
    return locked


def _fail(document, message):
    DocumentImport.objects.filter(pk=document.pk, status="scanning").update(status="failed", error=message)
    document.refresh_from_db()
    return document


def parse(kind, raw, filename):
    grid = grids.read(raw, filename)
    result = seating.parse(grid) if kind == "seating" else timetable.parse(grid, filename)
    result["format"] = grid.format
    result["pages"] = grid.pages
    return result


def read_files(document, uploads):
    parsed = []
    for upload in sorted(uploads, key=lambda u: not u.filename.lower().endswith(".xlsx")):
        result = parse(document.kind, files.verified_bytes(upload), upload.filename)
        result["upload"] = str(upload.pk)
        parsed.append(result)
    primary = parsed[0]
    if len(parsed) == 2:
        primary["issues"] = primary["issues"] + compare(document.kind, primary, parsed[1])
        primary["compared_with"] = parsed[1]["format"]
    return primary


def comparable(kind, result):
    if kind == "seating":
        return {s["roll"].upper(): (s["room"], s["position"], normal(s["name"])) for s in result["seats"]}
    return {
        (s["day"], s["start"], s["end"], tuple(sorted((g["batch"], g["group"]) for g in s["groups"]))): (
            normal(s["subject"]),
            s["kind"],
            tuple(s["rooms"]),
        )
        for s in result["sessions"]
    }


def compare(kind, first, second):
    one, two = comparable(kind, first), comparable(kind, second)
    issues = []
    for key in sorted(set(one) | set(two), key=str):
        if one.get(key) != two.get(key):
            what = key if kind == "seating" else f"{DAY_NAMES[key[0]]} {key[1]}–{key[2]}"
            issues.append(
                {
                    "id": f"x{len(issues) + 1}",
                    "level": "blocking",
                    "code": "formats_differ",
                    "message": f"The PDF and the sheet disagree about {what}. Check which is right.",
                    "source": None,
                    "row": None,
                    "detail": "",
                }
            )
    return issues


# Review state -----------------------------------------------------------------------------------


def rows(document):
    """The document's rows after corrections, with manual additions; excluded rows are marked."""
    base = document.result.get("seats" if document.kind == "seating" else "sessions", [])
    found = []
    for row in base + [
        r for k, r in document.edits.items() if k.startswith("m") and isinstance(r, dict) and "key" in r
    ]:
        row = dict(row)
        changes = document.edits.get(row["key"], {}) if not row["key"].startswith("m") else {}
        row.update(changes)
        row["edited"] = sorted(changes) if changes else ([] if not row["key"].startswith("m") else ["added"])
        row["excluded"] = document.excluded.get(row["key"])
        found.append(row)
    return found


def week_start(document):
    value = document.context.get("week_start")
    return datetime.date.fromisoformat(value) if value else None


def labels_of(document):
    batches, groups, subjects = {}, {}, {}
    for row in rows(document):
        if row["excluded"]:
            continue
        for g in row.get("groups", []):
            if g.get("all"):
                continue
            batches.setdefault(normal(g["batch"]), g["batch"])
            if g["group"]:
                groups.setdefault(normal(g["batch"]) + "/" + normal(g["group"]), (g["batch"], g["group"]))
        subjects.setdefault(normal(row.get("subject", "")), row.get("subject", ""))
    return batches, groups, subjects


def candidate_batches(document):
    start = week_start(document)
    found = Batch.objects.open().select_related("year", "period")
    if start:
        found = found.filter(period__starts__lte=start, period__ends__gte=start)
    return list(found.order_by("year__number", "name"))


def offered_subjects(document):
    """Subjects taught in the academic period of this week, the only ones a class can link to."""
    periods = {b.period_id for b in candidate_batches(document)}
    return Subject.objects.filter(offering__period__in=periods).distinct().order_by("code")


def resolve_labels(document):
    """Map each batch, sub-batch and subject label to a portal record, by saved alias or exact name."""
    batches, groups, subjects = labels_of(document)
    options = candidate_batches(document)
    mapping = {"batch": {}, "group": {}, "subject": {}}
    offered = list(offered_subjects(document))
    aliases = {(a.kind, a.label): a for a in LabelAlias.objects.all()}
    for key, label in batches.items():
        alias = aliases.get(("batch", key))
        match = alias.batch if alias and alias.batch in options else None
        if match is None:
            bare = re.sub(r"\b(batch|section)\b", "", key).strip()
            same = [b for b in options if normal(b.name) in {key, bare}]
            match = same[0] if len(same) == 1 else None
        mapping["batch"][key] = {"label": label, "id": match.pk if match else None, "alias": bool(alias)}
    for key, (batch_label, label) in groups.items():
        batch_id = mapping["batch"].get(normal(batch_label), {}).get("id")
        alias = aliases.get(("group", key))
        match = (
            alias.lab_group
            if alias
            and alias.lab_group
            and alias.lab_group.batch_id == batch_id
            and not alias.lab_group.archived_at
            else None
        )
        if match is None and batch_id:
            same = list(LabGroup.objects.open().filter(batch_id=batch_id, name__iexact=label.strip()))
            match = same[0] if len(same) == 1 else None
        mapping["group"][key] = {
            "label": f"{batch_label} · {label}",
            "id": match.pk if match else None,
            "batch_id": batch_id,
            "alias": bool(alias),
        }
    for key, label in subjects.items():
        if not key:
            continue
        alias = aliases.get(("subject", key))
        match = alias.subject if alias and alias.subject in offered else None
        if match is None:
            same = [s for s in offered if label.strip().casefold() in {s.code.casefold(), s.name.casefold()}]
            match = same[0] if len(same) == 1 else None
        mapping["subject"][key] = {"label": label, "id": match.pk if match else None, "alias": bool(alias)}
    return mapping


def issue(code, level, message, row=None):
    return {
        "id": f"d:{code}:{row or ''}",
        "level": level,
        "code": code,
        "message": message,
        "source": None,
        "row": row,
        "detail": "",
    }


RECOMPUTED = {"duplicate_roll", "duplicate_seat", "double_booked", "room_clash", "colour_mismatch"}


def review(document):
    """Rows, issues and readiness. Static issues on corrected or excluded rows are dropped."""
    current = rows(document)
    touched = {r["key"] for r in current if r["edited"] or r["excluded"]}
    issues = [
        i
        for i in document.result.get("issues", [])
        if not (i.get("row") in touched or i["code"] in RECOMPUTED)
    ]
    active = [r for r in current if not r["excluded"]]
    mapping = None
    if document.kind == "seating":
        issues += seating_checks(document, active)
    else:
        mapping = resolve_labels(document)
        issues += timetable_checks(document, active, mapping)
    for item in issues:
        item["resolution"] = document.resolved.get(item["id"])
    open_blocking = [i for i in issues if i["level"] == "blocking" and not i["resolution"]]
    open_warnings = [i for i in issues if i["level"] == "warning" and not i["resolution"]]
    state = {
        "rows": current,
        "issues": issues,
        "mapping": mapping,
        "open_blocking": len(open_blocking),
        "open_warnings": len(open_warnings),
    }
    state["fingerprint"] = hashlib.sha256(
        json.dumps(
            [
                current,
                [(i["id"], i["resolution"]) for i in issues],
                mapping,
                document.context,
                document.title,
            ],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    return state


def seating_checks(document, active):
    found = []
    pattern = seating.roll_pattern()
    by_roll, by_place = {}, {}
    for row in active:
        if not pattern.fullmatch(row["roll"].upper()):
            found.append(
                issue("bad_roll", "blocking", f"“{row['roll']}” is not a complete roll number.", row["key"])
            )
        by_roll.setdefault(row["roll"].upper(), []).append(row)
        by_place.setdefault((normal(row["room"]), normal(row["position"])), []).append(row)
    for roll, group in by_roll.items():
        if len(group) > 1:
            for row in group:
                found.append(
                    issue("duplicate_roll", "blocking", f"{roll} is seated {len(group)} times.", row["key"])
                )
    for group in by_place.values():
        if len(group) > 1:
            for row in group:
                found.append(
                    issue(
                        "duplicate_seat",
                        "blocking",
                        f"Room {row['room']} · {row['position']} is given to {len(group)} students.",
                        row["key"],
                    )
                )
    students = {
        s.registration.upper(): s
        for s in Student.objects.annotate(roll=Upper("registration"))
        .filter(roll__in=list(by_roll))
        .select_related("user")
    }
    unknown, inactive = [], []
    for row in active:
        student = students.get(row["roll"].upper())
        row["student"] = None
        if student is None:
            unknown.append(row)
            continue
        row["student"] = {
            "id": student.pk,
            "name": student.user.get_full_name() or student.user.username,
            "active": student.user.is_active,
        }
        if not student.user.is_active:
            inactive.append(row)
        if row["name"]:
            written = set(normal(row["name"]).split())
            roster = set(normal(row["student"]["name"]).split())
            if written and roster and not written & roster:
                found.append(
                    issue(
                        "name_differs",
                        "warning",
                        f"{row['roll']} is written as “{row['name']}” but the roster says “{row['student']['name']}”.",
                        row["key"],
                    )
                )
    if unknown:
        found.append(
            issue(
                "not_in_portal",
                "warning",
                f"{len(unknown)} roll numbers are not in the portal and will not be notified. Add them "
                "through the roster import, then read the document again.",
            )
        )
    if inactive:
        found.append(
            issue(
                "inactive",
                "warning",
                f"{len(inactive)} students have deactivated accounts and will not be notified.",
            )
        )
    context = document.context
    for field, label in (("date", "the exam date"), ("starts", "the start time"), ("ends", "the end time")):
        if not context.get(field):
            found.append(
                issue(f"missing_{field}", "blocking", f"Enter {label}; the seating plan does not say.")
            )
    if context.get("starts") and context.get("ends") and context["starts"] >= context["ends"]:
        found.append(issue("bad_times", "blocking", "The exam must end after it starts."))
    return found


def timetable_checks(document, active, mapping):
    found = []
    if not week_start(document):
        found.append(issue("missing_week", "blocking", "Enter the Monday of the week this timetable covers."))
    for key, value in mapping["batch"].items():
        if not value["id"]:
            found.append(
                issue(f"unmapped_batch_{key}", "blocking", f"Choose the portal batch for “{value['label']}”.")
            )
    for key, value in mapping["group"].items():
        if not value["id"]:
            found.append(
                issue(f"unmapped_group_{key}", "blocking", f"Choose the lab group for “{value['label']}”.")
            )
    unmatched = [v["label"] for v in mapping["subject"].values() if not v["id"]]
    if unmatched:
        found.append(
            issue(
                "unmatched_subjects",
                "note",
                f"Shown as written, without a subject link: {', '.join(sorted(unmatched))}.",
            )
        )
    for row in active:
        if not (TIME.match(row["start"]) and TIME.match(row["end"])) or row["start"] >= row["end"]:
            found.append(
                issue("bad_time", "blocking", f"{row['subject']}: check the start and end times.", row["key"])
            )
    checks = timetable.Issues()
    timetable._check(
        [{**r, "text": f"{r['subject']} {r['kind']}", "day_label": DAY_NAMES[r["day"]]} for r in active],
        checks,
    )
    for item in checks.items:
        found.append(issue(item["code"], item["level"], item["message"], item["row"]))
    stated, chosen = document.result.get("week_start"), document.context.get("week_start")
    if stated and chosen and stated != chosen:
        # Keyed by the chosen week, so acknowledging one change does not cover a later one.
        changed = issue(
            "week_changed",
            "warning",
            f"The document is for the week of {stated}, but the week was set to {chosen}. "
            "Every class will be dated in the chosen week.",
        )
        changed["id"] = f"d:week_changed:{chosen}"
        found.append(changed)
    return found


# Changes during review --------------------------------------------------------------------------


def _locked(actor, document):
    require_import(actor)
    document = DocumentImport.objects.select_for_update().get(pk=document.pk)
    if document.status != "review":
        raise ValidationError("Only a document under review can change.")
    return document


def _row_values(document, values, partial):
    fields = SEAT_FIELDS if document.kind == "seating" else SESSION_FIELDS
    if (
        not isinstance(values, dict)
        or set(values) - set(fields)
        or (not partial and set(values) != set(fields))
    ):
        raise ValidationError(f"Enter {', '.join(fields)}.")
    clean = {}
    for field, value in values.items():
        if field == "rooms":
            if not isinstance(value, list) or len(value) > 6:
                raise ValidationError("List up to six rooms.")
            clean[field] = [clean_text(v, "a room", 40) for v in value]
        elif field == "groups":
            known = {(r["batch"], r["group"]) for r in document.result.get("rows", [])}
            if not isinstance(value, list) or not value:
                raise ValidationError("Choose at least one sub-batch.")
            chosen = []
            for g in value:
                pair = (g.get("batch"), g.get("group")) if isinstance(g, dict) else None
                if pair not in known:
                    raise ValidationError("Choose sub-batches from the timetable's rows.")
                chosen.append({"batch": pair[0], "group": pair[1], "all": "all" in normal(pair[0]).split()})
            clean[field] = chosen
        elif field == "day":
            if value not in range(7):
                raise ValidationError("Choose a day of the week.")
            clean[field] = value
        elif field in {"start", "end"}:
            if not isinstance(value, str) or not TIME.match(value):
                raise ValidationError("Enter times as HH:MM.")
            clean[field] = value
        elif field == "roll":
            clean[field] = clean_text(value, "a roll number", 40).replace(" ", "").upper()
        elif field == "name" and value == "":
            clean[field] = ""
        else:
            clean[field] = clean_text(value, field, 200)
    return clean


@transaction.atomic
def edit_row(actor, document, key, values, reason):
    document = _locked(actor, document)
    reason = access.clean_reason(reason)
    known = {r["key"]: r for r in rows(document)}
    if key == "new":
        row = _row_values(document, values, partial=False)
        key = f"m{sum(1 for k in document.edits if k.startswith('m')) + 1}"
        row.update({"key": key, "source": None})
        if document.kind == "seating":
            row.update({"column": "", "row": "", "fill": None})
        else:
            row.update({"day_label": DAY_NAMES[row["day"]], "named_group": None, "text": row["subject"]})
        document.edits[key] = row
        before = None
    else:
        if key not in known:
            raise ValidationError("That row is not in this document.")
        changes = _row_values(document, values, partial=True)
        before = {f: known[key].get(f) for f in changes}
        if key.startswith("m"):
            document.edits[key].update(changes)
        else:
            document.edits[key] = {**document.edits.get(key, {}), **changes}
        row = changes
    if document.kind == "timetable" and "day" in row:
        target = document.edits[key]
        target["day_label"] = DAY_NAMES[row["day"]]
    document.save(update_fields=["edits"])
    access.audit(actor, "document.edit", document.pk, reason, {"row": key, "before": before, "after": row})
    return document


@transaction.atomic
def exclude_row(actor, document, key, reason):
    document = _locked(actor, document)
    if key not in {r["key"] for r in rows(document)}:
        raise ValidationError("That row is not in this document.")
    if reason is None:
        document.excluded.pop(key, None)
        access.audit(actor, "document.include", document.pk, details={"row": key})
    else:
        reason = access.clean_reason(reason)
        document.excluded[key] = {"reason": reason, "by": actor.get_full_name() or actor.username}
        access.audit(actor, "document.exclude", document.pk, reason, {"row": key})
    document.save(update_fields=["excluded"])
    return document


@transaction.atomic
def resolve_issue(actor, document, issue_id, reason):
    document = _locked(actor, document)
    current = {i["id"]: i for i in review(document)["issues"]}
    if issue_id not in current:
        raise ValidationError("That issue is no longer open.")
    level = current[issue_id]["level"]
    if reason is None:
        document.resolved.pop(issue_id, None)
    else:
        if level == "blocking":
            reason = access.clean_reason(reason)
        elif reason and len(reason) > 500:
            raise ValidationError("Keep the note to 500 characters.")
        document.resolved[issue_id] = {
            "reason": (reason or "").strip(),
            "by": actor.get_full_name() or actor.username,
            "at": timezone.now().isoformat(),
        }
    document.save(update_fields=["resolved"])
    access.audit(actor, "document.resolve", document.pk, reason or "", {"issue": issue_id, "level": level})
    return document


@transaction.atomic
def set_context(actor, document, values):
    document = _locked(actor, document)
    allowed = {
        "seating": {"title", "date", "starts", "ends"},
        "timetable": {"title", "week_start"},
    }
    if not isinstance(values, dict) or set(values) - allowed[document.kind]:
        raise ValidationError("Unexpected details.")
    context = dict(document.context)
    for field, value in values.items():
        if field == "title":
            document.title = clean_text(value, "a title", 200)
        elif value in (None, ""):
            context.pop(field, None)
        elif field in {"date", "week_start"}:
            try:
                day = datetime.date.fromisoformat(value)
            except (TypeError, ValueError) as error:
                raise ValidationError("Enter a date.") from error
            if field == "week_start" and day.weekday() != 0:
                raise ValidationError("The week must start on a Monday.")
            context[field] = day.isoformat()
        elif field in {"starts", "ends"}:
            if not isinstance(value, str) or not TIME.match(value):
                raise ValidationError("Enter times as HH:MM.")
            context[field] = value
    document.context = context
    document.save(update_fields=["context", "title"])
    access.audit(actor, "document.details", document.pk, details={"fields": sorted(values)})
    return document


@transaction.atomic
def map_label(actor, document, kind, label_key, target_id):
    document = _locked(actor, document)
    mapping = resolve_labels(document)
    if kind not in mapping or label_key not in mapping[kind]:
        raise ValidationError("That label is not in this document.")
    entry = mapping[kind][label_key]
    values = {"batch": None, "lab_group": None, "subject": None}
    if target_id is not None:
        if kind == "batch":
            batch = Batch.objects.get(pk=int(target_id))
            if batch not in candidate_batches(document):
                raise ValidationError("Choose a batch in the academic period of this week.")
            values["batch"] = batch
        elif kind == "group":
            group = LabGroup.objects.open().get(pk=int(target_id))
            if group.batch_id != entry["batch_id"]:
                raise ValidationError("Choose a lab group of the mapped batch.")
            values["lab_group"] = group
        else:
            subject = Subject.objects.get(pk=int(target_id))
            if subject not in offered_subjects(document):
                raise ValidationError("Choose a subject offered in the academic period of this week.")
            values["subject"] = subject
    if target_id is None:
        LabelAlias.objects.filter(kind=kind, label=label_key).delete()
    else:
        LabelAlias.objects.update_or_create(
            kind=kind, label=label_key, defaults={**values, "updated_by": actor}
        )
    access.audit(
        actor,
        "document.map",
        document.pk,
        details={"kind": kind, "label": entry["label"], "target": target_id},
    )
    return document


@transaction.atomic
def discard(actor, document, reason):
    document = _locked(actor, document)
    document.status = "discarded"
    document.save(update_fields=["status"])
    access.audit(actor, "document.discard", document.pk, access.clean_reason(reason))
    return document


# Publication ------------------------------------------------------------------------------------


def at(day, clock):
    hour, minute = map(int, clock.split(":"))
    return datetime.datetime.combine(day, datetime.time(hour, minute), tzinfo=zone())


def current_batches(student_ids, moment):
    return dict(
        Membership.objects.filter(
            student_id__in=student_ids, cancelled_at=None, starts__lte=moment, status__in=["active", "repeat"]
        )
        .filter(Q(ends__isnull=True) | Q(ends__gt=moment))
        .values_list("student_id", "batch_id")
    )


def plan(document, state=None):
    """Who publication will notify, compared with the version it replaces."""
    state = state or review(document)
    active = [r for r in state["rows"] if not r["excluded"]]
    if document.kind == "seating":
        seats = {r["student"]["id"]: r for r in active if r.get("student") and r["student"]["active"]}
        previous = {}
        if document.replaces_id:
            previous = {
                s.student_id: (s.room, s.position, s.starts.timestamp(), s.ends.timestamp())
                for s in document.replaces.seats.all()
            }
        times = _exam_times(document)
        changed = [
            sid
            for sid, r in seats.items()
            if not times
            or previous.get(sid) != (r["room"], r["position"], times[0].timestamp(), times[1].timestamp())
        ]
        removed = [sid for sid in previous if sid not in seats]
        return {
            "students": len(seats),
            "notify": len(changed) + len(removed),
            "changed": len(changed),
            "removed": len(removed),
            "not_in_portal": sum(1 for r in active if not r.get("student")),
        }
    mapping = state["mapping"]
    batches = _session_batches(active, mapping)
    changed = _changed_batches(document, active, mapping) if document.replaces_id else set(batches)
    return {"sessions": len(active), "batches": len(batches), "notify_batches": len(changed)}


def _exam_times(document):
    c = document.context
    if not (c.get("date") and c.get("starts") and c.get("ends")):
        return None
    day = datetime.date.fromisoformat(c["date"])
    return at(day, c["starts"]), at(day, c["ends"])


def _session_targets(row, mapping):
    """Batches and lab groups a session reaches."""
    batch_ids, group_ids = set(), set()
    for g in row["groups"]:
        if g.get("all"):
            batch_ids |= {v["id"] for v in mapping["batch"].values() if v["id"]}
            continue
        batch = mapping["batch"].get(normal(g["batch"]), {}).get("id")
        if g["group"]:
            group = mapping["group"].get(normal(g["batch"]) + "/" + normal(g["group"]), {}).get("id")
            if group:
                group_ids.add(group)
        elif batch:
            batch_ids.add(batch)
    return batch_ids, group_ids


def _session_batches(active, mapping):
    found = set()
    for row in active:
        batch_ids, group_ids = _session_targets(row, mapping)
        found |= batch_ids | set(LabGroup.objects.filter(pk__in=group_ids).values_list("batch_id", flat=True))
    return found


def _signature(starts, ends, subject, kind, rooms, groups):
    # instants, not ISO text: stored times come back in UTC, new ones are in the academic zone
    return (
        starts.timestamp(),
        ends.timestamp(),
        normal(subject),
        kind,
        tuple(sorted(rooms)),
        tuple(sorted(groups)),
    )


def _changed_batches(document, active, mapping):
    start = week_start(document)
    new = {}
    for row in active:
        batch_ids, group_ids = _session_targets(row, mapping)
        day = start + datetime.timedelta(days=row["day"]) if start else None
        if not day:
            continue
        groups = sorted(group_ids)
        sig = _signature(
            at(day, row["start"]), at(day, row["end"]), row["subject"], row["kind"], row["rooms"], groups
        )
        for batch in batch_ids | set(
            LabGroup.objects.filter(pk__in=group_ids).values_list("batch_id", flat=True)
        ):
            new.setdefault(batch, set()).add(sig)
    old = {}
    for session in document.replaces.sessions.prefetch_related("batches", "lab_groups"):
        groups = sorted(session.lab_groups.values_list("pk", flat=True))
        sig = _signature(
            session.starts, session.ends, session.subject_label, session.kind, session.rooms, groups
        )
        for batch in set(session.batches.values_list("pk", flat=True)) | set(
            session.lab_groups.values_list("batch_id", flat=True)
        ):
            old.setdefault(batch, set()).add(sig)
    return {b for b in set(new) | set(old) if new.get(b) != old.get(b)}


@transaction.atomic
def publish(actor, document, fingerprint):
    access.lock_portal()
    document = _locked(actor, document)
    state = review(document)
    if state["fingerprint"] != fingerprint:
        raise ValidationError(
            "The document changed after you reviewed it. Review it again before publishing."
        )
    if state["open_blocking"] or state["open_warnings"]:
        raise ValidationError("Resolve every blocking issue and acknowledge every warning first.")
    if document.replaces_id:
        previous = DocumentImport.objects.select_for_update().get(pk=document.replaces_id)
        if previous.replacements.filter(status="published").exists():
            raise ValidationError("Another version already replaced that document.")
    active = [r for r in state["rows"] if not r["excluded"]]
    if not active:
        raise ValidationError("There is nothing left to publish.")
    summary = plan(document, state)
    if document.kind == "seating":
        _publish_seating(actor, document, active)
    else:
        _publish_timetable(actor, document, active, state["mapping"])
    document.status = "published"
    document.published_at = timezone.now()
    document.published_by = actor
    document.save()
    access.audit(actor, "document.publish", document.pk, details={k: v for k, v in summary.items()})
    from . import google_calendar

    google_calendar.queue_document(document)
    return document


def _exam_audience(actor, student_ids, moment):
    """File an exam notice at the narrowest scope covering these students' batches.

    The actor must be allowed to publish exam notices to every one of those batches.
    """
    today = audiences.today()
    batches = (
        Batch.objects.open()
        .filter(
            pk__in=current_batches(student_ids, moment).values(),
            period__starts__lte=today,
            period__ends__gte=today,
        )
        .order_by("pk")
    )
    keys = [f"batch:{pk}" for pk in batches.values_list("pk", flat=True)] or ["college"]
    return audiences.plan(actor, "exam", keys, "publish")


def _publish_seating(actor, document, active):
    starts, ends = _exam_times(document)
    seated = {}
    for row in active:
        if row.get("student") and row["student"]["active"]:
            seated[row["student"]["id"]] = row
    previous = {}
    if document.replaces_id:
        previous = {s.student_id: s for s in document.replaces.seats.all()}
    for student_id, row in seated.items():
        Seat.objects.create(
            document=document,
            student_id=student_id,
            room=row["room"],
            position=row["position"],
            starts=starts,
            ends=ends,
        )
    notify = {
        sid
        for sid, row in seated.items()
        if (p := previous.get(sid)) is None
        or (p.room, p.position, p.starts, p.ends) != (row["room"], row["position"], starts, ends)
    } | {sid for sid in previous if sid not in seated}
    if not notify:
        return
    users = dict(Student.objects.filter(pk__in=notify).values_list("pk", "user_id"))
    now = timezone.now()
    batches = current_batches(notify, now)
    # Moved or removed students are notified too, so their batches need the same permission.
    _exam_audience(actor, set(seated) | notify, now)
    filed = _exam_audience(actor, seated, now)
    item = None
    if document.replaces_id:
        item = document.replaces.revisions.order_by("-pk").values_list("item", flat=True).first()
        item = ContentItem.objects.get(pk=item) if item else None
        if item and sorted(item.audience_keys) != sorted(filed.keys):
            item = None
    local = starts.astimezone(zone())
    when = f"{local:%A %d %B %Y}, {local:%H:%M}–{ends.astimezone(zone()):%H:%M}"
    body = (
        f"The seating plan for {document.title} ({when}) is published. Sign in to the portal to see your "
        "room and seat. Bring your ID card and arrive before the start time."
        if not document.replaces_id
        else f"The seating plan for {document.title} ({when}) has changed. Sign in to the portal to see "
        "your current room and seat."
    )
    revision = publishing.write_revision(
        actor,
        {
            "area": filed.area,
            "audience_keys": filed.keys,
            "kind": "exam",
            "audience_label": "Students seated in this plan",
            "title": f"Seating plan: {document.title}"[:200],
            "body": body,
            "summary": ("Updated seating plan" if document.replaces_id else "Exam seating plan")[:500],
        },
        item,
    )
    publishing.transition(actor, revision, "publish", targets={users[s]: batches.get(s) for s in notify})
    document.revisions.add(revision)


def _publish_timetable(actor, document, active, mapping):
    start = week_start(document)
    changed = _changed_batches(document, active, mapping) if document.replaces_id else None
    per_batch = {}
    for row in active:
        day = start + datetime.timedelta(days=row["day"])
        batch_ids, group_ids = _session_targets(row, mapping)
        session = ClassSession.objects.create(
            document=document,
            key=row["key"],
            starts=at(day, row["start"]),
            ends=at(day, row["end"]),
            subject_label=row["subject"][:120],
            subject_id=mapping["subject"].get(normal(row["subject"]), {}).get("id"),
            kind=row["kind"][:20],
            rooms=row["rooms"],
        )
        session.batches.set(batch_ids)
        session.lab_groups.set(group_ids)
        for batch in batch_ids | set(
            LabGroup.objects.filter(pk__in=group_ids).values_list("batch_id", flat=True)
        ):
            per_batch.setdefault(batch, []).append(session)
    week = f"{start:%d %b} – {start + datetime.timedelta(days=6):%d %b %Y}"
    for batch in Batch.objects.filter(pk__in=per_batch).select_related("year", "period"):
        if changed is not None and batch.pk not in changed:
            continue
        area = Area.objects.filter(scope__batch=batch, category__name="Timetable").first()
        if area is None:
            raise ValidationError(f"Batch {batch.name} has no Timetable area for class cards.")
        if not access.content_allowed(actor, "publish", area, "timetable"):
            raise PermissionDenied(f"You cannot publish class cards for batch {batch.name}.")
        lines = []
        for session in sorted(per_batch[batch.pk], key=lambda s: s.starts):
            local = session.starts.astimezone(zone())
            groups = (
                ", ".join(sorted(session.lab_groups.filter(batch=batch).values_list("name", flat=True)))
                or "Whole batch"
            )
            rooms = ", ".join(session.rooms) or "room to be announced"
            lines.append(
                f"{local:%a %d %b} {local:%H:%M}–{session.ends.astimezone(zone()):%H:%M} · {session.subject_label} "
                f"{session.kind} · {rooms} · {groups}"
            )
        item = (
            ContentItem.objects.filter(kind="timetable", area=area, withdrawn=False).order_by("-pk").first()
        )
        revision = publishing.write_revision(
            actor,
            {
                "area": area,
                "kind": "timetable",
                "title": f"Timetable · {week}"[:200],
                "body": "\n".join(lines),
                "summary": (
                    f"Updated timetable for {week}" if document.replaces_id else f"Timetable for {week}"
                )[:500],
            },
            item,
        )
        publishing.transition(actor, revision, "publish")
        document.revisions.add(revision)


# Reading for students ---------------------------------------------------------------------------


def live_documents(kind):
    """Published documents that no later published version replaces."""
    return DocumentImport.objects.filter(kind=kind, status="published").exclude(
        replacements__status="published"
    )


def my_seats(user):
    now = timezone.now()
    seats = (
        Seat.objects.filter(student__user=user, ends__gte=now - datetime.timedelta(days=1))
        .filter(document__in=live_documents("seating"))
        .select_related("document")
        .order_by("starts")
    )
    return [
        {
            "exam": seat.document.title,
            "room": seat.room,
            "position": seat.position,
            "starts": seat.starts.isoformat(),
            "ends": seat.ends.isoformat(),
        }
        for seat in seats
    ]


def classes(reach, start, days):
    """Classes from current timetables on these days, in the college's time zone."""
    begin = datetime.datetime.combine(start, datetime.time(), tzinfo=zone())
    end = datetime.datetime.combine(start + datetime.timedelta(days=days), datetime.time(), tzinfo=zone())
    return (
        ClassSession.objects.filter(reach, document__in=live_documents("timetable"))
        .filter(starts__gte=begin, starts__lt=end)
        .distinct()
        .order_by("starts", "ends", "pk")
    )


def class_row(session):
    return {
        "id": session.pk,
        "subject": session.subject_label,
        "kind": session.kind,
        "rooms": session.rooms,
        "starts": session.starts.isoformat(),
        "ends": session.ends.isoformat(),
    }


def my_sessions(user, week=None):
    membership = (
        Membership.objects.filter(
            student__user=user, cancelled_at=None, starts__lte=timezone.now(), status__in=["active", "repeat"]
        )
        .filter(Q(ends__isnull=True) | Q(ends__gt=timezone.now()))
        .order_by("-starts")
        .first()
    )
    if membership is None:
        return {"week_start": None, "sessions": []}
    today = timezone.localdate(timezone=zone())
    start = week or today - datetime.timedelta(days=today.weekday())
    reach = Q(batches=membership.batch_id)
    if membership.lab_group_id:
        reach |= Q(lab_groups=membership.lab_group_id)
    return {
        "week_start": start.isoformat(),
        "sessions": [class_row(session) for session in classes(reach, start, 7)],
    }


def personal_lines(revision, user):
    """The recipient's own seat or classes for a document notice, for the inbox and email."""
    document = revision.documents.first() if revision.pk else None
    if document is None:
        return []
    if document.kind == "seating":
        seat = Seat.objects.filter(
            document__in=live_documents("seating"),
            student__user=user,
            document__revisions__item=revision.item,
        ).first()
        if seat is None:
            return ["You do not have a seat in the current version of this plan."]
        local = seat.starts.astimezone(zone())
        return [
            f"Your seat: Room {seat.room} · {seat.position}",
            f"{local:%A %d %B %Y}, {local:%H:%M}–{seat.ends.astimezone(zone()):%H:%M}",
        ]
    start = week_start(document)
    found = my_sessions(user, start)["sessions"]
    lines = []
    for s in found:
        begin = datetime.datetime.fromisoformat(s["starts"]).astimezone(zone())
        end = datetime.datetime.fromisoformat(s["ends"]).astimezone(zone())
        lines.append(
            f"{begin:%a %d %b} {begin:%H:%M}–{end:%H:%M} · {s['subject']} {s['kind']} · "
            f"{', '.join(s['rooms']) or 'room to be announced'}"
        )
    return lines

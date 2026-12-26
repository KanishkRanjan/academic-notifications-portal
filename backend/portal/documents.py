"""Exam seating plans and class timetables: add, check, then publish.

Uploads are read exactly (see document_import). Staff then correct, exclude or resolve anything the
checks raise, map document labels to batches, lab groups and subjects, and publish. A timetable can
also be typed in: it has no files, and its classes name batches and lab groups by id.

A timetable runs between two dates and repeats weekly. For each batch and date the most recently
published timetable covering it is the one shown, so a one-week change sits on top of a longer one.
Publication is the only step that notifies students, and it reaches only those whose plan changed.
"""

import datetime
import hashlib
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.models import Max, Prefetch, Q
from django.db.models.functions import Upper
from django.utils import timezone
from django.utils.functional import cached_property

from . import access, audiences, files, publishing, upload_storage
from .dates import sensible
from .document_import import PARSER_VERSION, apart, seating, timetable
from .models import (
    Area,
    Batch,
    ClassSession,
    ContentItem,
    DocumentFile,
    DocumentImport,
    Holiday,
    LabelAlias,
    LabGroup,
    Membership,
    Revision,
    Seat,
    Student,
    Subject,
    TimetableCoverage,
    with_labs,
)

READING = 7301  # names the database lock of the one document that is being read
SEAT_FIELDS = ("roll", "name", "room", "position")
ROW_LIMITS = {"subject": 120, "kind": 20, "room": 40}
SESSION_FIELDS = ("day", "start", "end", "subject", "kind", "rooms", "groups")
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
FULL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def zone():
    return ZoneInfo(settings.ACADEMIC_TIME_ZONE)


normal = timetable.normal


def today():
    return timezone.localdate(timezone=zone())


def monday(day):
    return day - datetime.timedelta(days=day.weekday())


def batch_name(batch):
    return f"Year {batch.year.number} · Batch {batch.name}"


def spoken(day, year=False):
    return f"{day.day} {day:%b %Y}" if year else f"{day.day} {day:%b}"


def clean_text(value, field, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValidationError(f"Enter {field} of up to {limit} characters.")
    return re.sub(r"\s+", " ", value).strip()


def short_text(value, limit):
    """Optional text that keeps its line breaks."""
    if not isinstance(value or "", str) or len((value or "").strip()) > limit:
        raise ValidationError(f"Keep the text to {limit} characters.")
    return (value or "").strip()


# Who may work on what -------------------------------------------------------------------------


class TimetableRights:
    """The batches this person may write or publish timetables for, with a fixed number of queries."""

    def __init__(self, actor):
        self.actor, self.resolver = actor, access.Resolver(actor)
        self.areas = {
            area.scope.batch_id: area
            for area in Area.objects.filter(
                scope__batch__isnull=False, category__name="Timetable"
            ).select_related("scope__batch__year", "category")
        }

    @cached_property
    def known(self):
        """The batches that drafts can be for, loaded once for a whole list of them."""
        return open_batches(), batch_aliases()

    def may(self, action, batch_id):
        area = self.areas.get(batch_id)
        return area is not None and self.resolver.content_allowed(action, area, "timetable")

    def all(self, action, batch_ids):
        return all(self.may(action, batch_id) for batch_id in batch_ids)

    def any(self, action):
        return any(self.may(action, batch_id) for batch_id in self.areas)

    def open(self, document):
        """A draft is open to its author and to staff who may write timetables for all its batches."""
        batches = batch_ids(document, self.known)
        if document.status in {"published", "withdrawn"}:
            return any(self.may("write", b) or self.may("publish", b) for b in batches)
        if document.author_id == self.actor.pk:
            return self.any("write")
        return self.all("write", batches or self.areas) and self.any("write")


def require_open(actor, document):
    if document.kind == "seating":
        access.require_global(actor, "documents.import")
    elif not TimetableRights(actor).open(document):
        raise PermissionDenied("You cannot work on this timetable.")


def is_typed(document):
    return bool(document.result.get("typed"))


def batch_ids(document, known=None):
    """The batches a timetable is for. `known` holds the open batches and the saved names."""
    if document.status in {"published", "withdrawn"}:
        return {c.batch_id for c in document.coverages.all()}
    batches, aliases = known or (open_batches(), batch_aliases())
    if is_typed(document):
        return {b.pk for b in batches} & set(document.context.get("batches", []))
    if document.status != "review":
        return set()
    found = _map_batches(document, labels_of(document)[0], candidate_batches(document, batches), aliases)
    return {v["id"] for v in found.values() if v["id"]}


# Creating and reading -------------------------------------------------------------------------


def create(actor, kind, title, uploads, replaces=None, details=None):
    if kind == "seating":
        access.require_global(actor, "documents.import")
    elif kind != "timetable":
        raise ValidationError("Choose a seating plan or a timetable.")
    elif not TimetableRights(actor).any("write"):
        raise PermissionDenied("You cannot add timetables.")
    elif replaces is not None:
        raise ValidationError("Use Change on the published timetable instead.")
    if kind == "timetable" and not uploads:
        return _type_in(actor, title, details or {})
    if kind == "timetable" and not title and uploads:
        title = uploads[0].name.rsplit(".", 1)[0][:200]
    title = clean_text(title, "a title", 200)
    if not 1 <= len(uploads) <= 2:
        raise ValidationError("Upload the PDF export, the .xlsx sheet, or one of each.")
    suffixes = [u.name.lower().rsplit(".", 1)[-1] for u in uploads]
    if any(s not in {"pdf", "xlsx"} for s in suffixes) or len(set(suffixes)) != len(suffixes):
        raise ValidationError("Upload at most one PDF and one .xlsx file of the same document.")
    if replaces is not None:
        _may_replace(replaces, kind)
    document = DocumentImport(kind=kind, title=title, author=actor, replaces=replaces)
    if details:
        _set_context(document, details)
    stored = []
    try:
        # Each file is stored on its own, so that nobody waits for the storage behind the portal's lock.
        for upload in uploads:
            stored.append(files.store(actor, upload))
        with transaction.atomic():
            if replaces is not None:
                # Somebody else may have uploaded a new version while the files were stored.
                _may_replace(DocumentImport.objects.select_for_update().get(pk=replaces.pk), kind)
            document.save()
            DocumentFile.objects.bulk_create(DocumentFile(document=document, upload=file) for file in stored)
            access.audit(actor, "document.upload", document.pk, details={"kind": kind, "files": len(uploads)})
    except Exception:
        for file in stored:
            files.forget(file)
        raise
    refresh(document)
    return document


def _may_replace(replaces, kind):
    if replaces.kind != kind or replaces.status != "published":
        raise ValidationError("A new version can only replace a published document of the same type.")
    # A file that could not be read is no version, so another try may follow it.
    newer = replaces.replacements.exclude(status__in=["discarded", "failed"])
    if newer.filter(status="published").exists():
        raise ValidationError("That document already has a newer version. Replace the newest one.")
    if newer.exists():
        raise ValidationError(
            "A new version of that document is already uploaded. Publish or discard it first."
        )


def _default_title(batches):
    return ", ".join(batch_name(b) for b in batches)[:200]


def named_after(batch):
    """The timetables whose name is made of the names of their batches, with this one among them."""
    found = []
    for document in (
        DocumentImport.objects.filter(kind="timetable", title__contains=batch_name(batch))
        .exclude(status="discarded")
        .defer("edits", "excluded", "resolved")
        .prefetch_related("coverages")
    ):
        if document.title == _default_title(_named_batches(document)):
            found.append(document)
    return found


def _named_batches(document):
    """The batches that the usual name lists, also those that were removed since."""
    if document.status in {"published", "withdrawn"}:
        batches = Batch.objects.filter(timetables__document=document)
    else:
        batches = Batch.objects.filter(pk__in=document.context.get("batches", []))
    return batches.select_related("year").order_by("year__number", "name")


def rename(found):
    """Give these timetables the names that their batches have now."""
    for document in found:
        document.title = _default_title(_named_batches(document))
        document.save(update_fields=["title"])


@transaction.atomic
def _type_in(actor, title, details, replaces=None, edits=None):
    """Start a timetable whose classes staff type in."""
    document = DocumentImport(
        kind="timetable",
        title=title or "Timetable",
        author=actor,
        status="review",
        result={"typed": True},
        replaces=replaces,
        edits=edits or {},
    )
    if not details.get("batches"):
        raise ValidationError("Choose at least one batch.")
    _set_context(document, details, TimetableRights(actor))
    if not title:
        document.title = _default_title(_typed_batches(document))
    document.title = clean_text(document.title, "a title", 200)
    document.save()
    access.audit(actor, "document.type", document.pk, details={"batches": document.context["batches"]})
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
    with transaction.atomic():
        # Whoever asks while a document is being read is told that it is still scanning. One is read
        # at a time in the whole portal, because reading needs much memory.
        locked = DocumentImport.objects.select_for_update(skip_locked=True).filter(pk=document.pk).first()
        if not locked or not _reading_alone():
            return document
        if locked.status != "scanning":
            return locked
        try:
            result = read_files(locked, uploads)
        except upload_storage.Unavailable:
            return document  # the next look tries again
        except ValidationError as error:
            return _fail(document, " ".join(error.messages)[:300])
        locked.result = result
        locked.parser_version = PARSER_VERSION
        locked.status = "review"
        if document.kind == "timetable" and result.get("week_start") and not span(locked):
            first = datetime.date.fromisoformat(result["week_start"])
            last = first + datetime.timedelta(days=6)
            locked.context = {
                **locked.context,
                "starts_on": first.isoformat(),
                "ends_on": last.isoformat(),
            }
        locked.save()
    return locked


def _reading_alone():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [READING])
        return cursor.fetchone()[0]


def _fail(document, message):
    DocumentImport.objects.filter(pk=document.pk, status="scanning").update(status="failed", error=message)
    document.refresh_from_db()
    return document


def read_files(document, uploads):
    parsed = []
    for upload in sorted(uploads, key=lambda u: not u.filename.lower().endswith(".xlsx")):
        result = apart.parse(document.kind, files.verified_bytes(upload), upload.filename)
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


def open_batches():
    return list(Batch.objects.open().select_related("year", "period").order_by("year__number", "name"))


def batch_aliases():
    return {a.label: a for a in LabelAlias.objects.filter(kind="batch")}


def _typed_batches(document):
    return list(
        Batch.objects.open()
        .filter(pk__in=document.context.get("batches", []))
        .select_related("year", "period")
        .prefetch_related(with_labs())
        .order_by("year__number", "name")
    )


def class_groups(document):
    """The batches and lab groups a class in this timetable can be for."""
    if not is_typed(document):
        left_out = set(document.context.get("left_out", []))
        # A sheet repeats its label columns for each block of days.
        found = {(r["batch"], r["group"]): r for r in document.result.get("rows", [])}
        return [r for r in found.values() if normal(r["batch"]) not in left_out]
    return [
        {"batch": batch_name(b), "group": lab.name if lab else "", "batch_id": b.pk, "lab_id": lab and lab.pk}
        for b in _typed_batches(document)
        for lab in [None, *sorted(b.lab_groups.all(), key=lambda g: g.name)]
    ]


def rows(document):
    """The document's rows after corrections, with manual additions; excluded rows are marked.

    Classes only for batches that were left out are not listed.
    """
    base = document.result.get("seats" if document.kind == "seating" else "sessions", [])
    left_out = set(document.context.get("left_out", []))
    names = {(g["batch_id"], g["lab_id"]): g for g in class_groups(document)} if is_typed(document) else None
    found = []
    for row in base + [
        r for k, r in document.edits.items() if k.startswith("m") and isinstance(r, dict) and "key" in r
    ]:
        row = dict(row)
        changes = document.edits.get(row["key"], {}) if not row["key"].startswith("m") else {}
        row.update(changes)
        row["edited"] = sorted(changes) if changes else ([] if not row["key"].startswith("m") else ["added"])
        row["excluded"] = document.excluded.get(row["key"])
        if names is not None:
            row["groups"] = [
                {
                    **g,
                    **names.get(
                        (g["batch_id"], g["lab_id"]), {"batch": "Removed", "group": "", "gone": True}
                    ),
                }
                for g in row["groups"]
            ]
        elif left_out and "groups" in row:
            row["groups"] = [g for g in row["groups"] if g.get("all") or normal(g["batch"]) not in left_out]
            if not row["groups"]:
                continue
        found.append(row)
    return found


def span(document):
    """The first and last date a timetable runs, or None until both are chosen."""
    first, last = document.context.get("starts_on"), document.context.get("ends_on")
    if not (first and last):
        return None
    return datetime.date.fromisoformat(first), datetime.date.fromisoformat(last)


def days_off(document):
    return {datetime.date.fromisoformat(d) for d in document.context.get("days_off", [])}


def class_dates(document):
    """Every date with classes, which leaves out days off."""
    if not (dates := span(document)):
        return []
    off = days_off(document)
    every = (dates[0] + datetime.timedelta(days=n) for n in range((dates[1] - dates[0]).days + 1))
    return [d for d in every if d not in off]


def labels_of(document):
    batches, groups, subjects = {}, {}, {}
    if document.kind == "timetable" and not is_typed(document):
        # A batch in the sheet without any class counts too: its students have none on these dates.
        for g in class_groups(document):
            if normal(g["batch"]) and "all" not in normal(g["batch"]).split():
                batches.setdefault(normal(g["batch"]), g["batch"])
    for row in rows(document):
        if row["excluded"]:
            continue
        for g in row.get("groups", []):
            if g.get("all") or "batch_id" in g:
                continue
            batches.setdefault(normal(g["batch"]), g["batch"])
            if g["group"]:
                groups.setdefault(normal(g["batch"]) + "/" + normal(g["group"]), (g["batch"], g["group"]))
        subjects.setdefault(normal(row.get("subject", "")), row.get("subject", ""))
    return batches, groups, subjects


def candidate_batches(document, batches=None):
    """The batches of the academic year of its dates: this year until dates are chosen, or else the next."""
    if is_typed(document):
        return _typed_batches(document)
    batches = open_batches() if batches is None else batches
    start = document.context.get("starts_on")
    day = datetime.date.fromisoformat(start) if start else today()
    found = [b for b in batches if b.period.starts <= day <= b.period.ends]
    if found or start:
        return found
    coming = min((b.period.starts for b in batches if b.period.starts > day), default=None)
    return [b for b in batches if b.period.starts == coming]


def offered_subjects(document):
    """Subjects taught in the academic period of these dates, the only ones a class can link to."""
    periods = {b.period_id for b in candidate_batches(document)}
    return Subject.objects.filter(offering__period__in=periods).distinct().order_by("code")


def _map_batches(document, labels, options, aliases):
    """The batch that each label stands for. See resolve_labels."""
    chosen, found = document.context.get("mapped", {}).get("batch", {}), {}
    options_by_id = {b.pk: b for b in options}
    for key, label in labels.items():
        alias = aliases.get(key)
        match = options_by_id.get(chosen.get(key))
        if match is None and alias:
            match = options_by_id.get(alias.batch_id)
        if match is None:
            bare = re.sub(r"\b(batch|section)\b", "", key).strip()
            same = [b for b in options if normal(b.name) in {key, bare}]
            match = same[0] if len(same) == 1 else None
        found[key] = {"label": label, "id": match.pk if match else None, "alias": bool(alias)}
    return found


def resolve_labels(document):
    """Map each batch, sub-batch and subject label to a portal record.

    A choice made for this document comes first, then a saved alias, then an exact name. Publishing
    keeps the mapping, so later aliases never change what a published timetable says.
    """
    if document.status in {"published", "withdrawn"} and "mapping" in document.result:
        return document.result["mapping"]
    batches, groups, subjects = labels_of(document)
    options = candidate_batches(document)
    mapping = {"batch": _map_batches(document, batches, options, batch_aliases()), "group": {}, "subject": {}}
    offered = list(offered_subjects(document))
    aliases = {(a.kind, a.label): a for a in LabelAlias.objects.exclude(kind="batch")}
    chosen = document.context.get("mapped", {})
    open_labs = {g.pk: g for g in LabGroup.objects.open().filter(batch__in=options)}
    for key, (batch_label, label) in groups.items():
        batch_id = mapping["batch"].get(normal(batch_label), {}).get("id")
        alias = aliases.get(("group", key))
        match = next(
            (
                open_labs[pk]
                for pk in (chosen.get("group", {}).get(key), alias and alias.lab_group_id)
                if pk in open_labs and open_labs[pk].batch_id == batch_id
            ),
            None,
        )
        if match is None and batch_id:
            wanted = label.strip().casefold()
            same = [g for g in open_labs.values() if g.batch_id == batch_id and g.name.casefold() == wanted]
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
        picked = chosen.get("subject", {})
        # Somebody may have said that this one has no link.
        unlinked = key in picked and picked[key] is None
        match = next((s for s in offered if s.pk == picked.get(key)), None)
        if match is None and alias and not unlinked:
            match = next((s for s in offered if s.pk == alias.subject_id), None)
        if match is None and not unlinked:
            same = [s for s in offered if label.strip().casefold() in {s.code.casefold(), s.name.casefold()}]
            match = same[0] if len(same) == 1 else None
        mapping["subject"][key] = {"label": label, "id": match.pk if match else None, "alias": bool(alias)}
    return mapping


def issue(code, level, message, row=None, about=""):
    """A problem found again on every look. `about` tells apart two that read the same."""
    return {
        "id": f"d:{code}:{row or ''}",
        "level": level,
        "code": code,
        "message": message,
        "source": None,
        "row": row,
        "detail": "",
        "about": about,
    }


def _digest(values):
    return hashlib.sha256(json.dumps(sorted(values)).encode()).hexdigest()[:16]


def _wording(item):
    """What somebody accepts: the problem as it reads now, so that a later one is asked about again."""
    return " ".join(filter(None, [item["message"], item.get("about")]))


# These must be put right: a reason cannot take their place, because publishing needs the answer.
MUST_FIX = {
    "timetable": (
        "missing_dates",
        "outside_year",
        "unmapped_batch",
        "unmapped_group",
        "no_permission",
        "bad_time",
        "class_gone",
    ),
    "seating": (
        "missing_date",
        "missing_starts",
        "missing_ends",
        "bad_times",
        "duplicate_roll",
        "too_long",
    ),
}
RECOMPUTED = {"duplicate_roll", "duplicate_seat", "double_booked", "room_clash"}


def review(document, rights=None):
    """Rows, issues and readiness. Static issues on corrected or excluded rows are dropped.

    With somebody's timetable rights, batches they cannot write for are issues too.
    """
    current = rows(document)
    listed = {r["key"] for r in current}
    touched = {r["key"] for r in current if r["edited"] or r["excluded"]}
    issues = [
        i
        for i in document.result.get("issues", [])
        if not (i.get("row") in touched or i["code"] in RECOMPUTED)
        and (not i.get("row") or i["row"] in listed)
    ]
    active = [r for r in current if not r["excluded"]]
    mapping = None
    if document.kind == "seating":
        issues += seating_checks(document, current, active)
    else:
        mapping = resolve_labels(document)
        issues += timetable_checks(document, active, mapping, rights)
    for item in issues:
        item["must_fix"] = item["code"].startswith(MUST_FIX[document.kind])
        answer = document.resolved.get(item["id"])
        # What was accepted before publishing stays accepted, whatever the problem reads like now.
        stands = answer and (
            document.status != "review" or (not item["must_fix"] and answer.get("about") == _wording(item))
        )
        item["resolution"] = {k: v for k, v in answer.items() if k != "about"} if stands else None
    if document.status != "review":
        # Accounts and names go on changing, but nobody can settle that for a plan that went out.
        issues = [i for i in issues if i["resolution"] or i["level"] == "note"]
    open_blocking = [i for i in issues if i["level"] == "blocking" and not i["resolution"]]
    open_warnings = [i for i in issues if i["level"] == "warning" and not i["resolution"]]
    state = {
        "rows": current,
        "issues": issues,
        "mapping": mapping,
        "open_blocking": len(open_blocking),
        "open_warnings": len(open_warnings),
    }
    # A timetable that somebody publishes meanwhile would be replaced without a word.
    covers = state["covers"] = []
    if document.kind == "timetable" and document.status == "review" and (dates := span(document)):
        shown = Shown(*dates, _covered(document, mapping))
        covers += [[pk, str(c.document_id)] for pk in sorted(shown.by_batch) for c in shown.all(pk)]
    state["fingerprint"] = hashlib.sha256(
        json.dumps(
            [
                current,
                [(i["id"], i["resolution"]) for i in issues],
                mapping,
                document.context,
                document.title,
                covers,
            ],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    return state


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _name_words(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return normal(plain).split()


def same_name(one, two):
    """Whether two ways to write a name can be one person: words left out, moved or only initials."""
    one, two = sorted((_name_words(one), _name_words(two)), key=len)
    if not one or "".join(one) == "".join(two):
        return True
    left = list(two)
    for word in sorted(one, key=len, reverse=True):
        match = next((w for w in left if w == word), None) or next(
            (w for w in left if min(len(w), len(word)) == 1 and w[0] == word[0]), None
        )
        if match is None:
            return False
        left.remove(match)
    return True


def seating_checks(document, current, active):
    found = []
    pattern = seating.roll_pattern()
    by_roll, by_place = {}, {}
    for row in active:
        if not pattern.fullmatch(row["roll"].upper()):
            found.append(
                issue("bad_roll", "blocking", f"“{row['roll']}” is not a complete roll number.", row["key"])
            )
        for field, limit in (("room", 40), ("position", 200)):
            if len(row[field]) > limit:
                found.append(
                    issue(
                        f"too_long_{field}",
                        "blocking",
                        f"The {field} of {row['roll']} is longer than {limit} characters. Shorten it here, or "
                        "take long notes out of the sheet and upload it again.",
                        row["key"],
                    )
                )
        by_roll.setdefault(row["roll"].upper(), []).append(row)
        by_place.setdefault((normal(row["room"]), normal(row["position"])), []).append(row)
    for roll, group in by_roll.items():
        if len(group) > 1:
            for row in group:
                found.append(
                    issue(
                        "duplicate_roll",
                        "blocking",
                        f"{roll} is seated {len(group)} times. Correct or leave out the wrong rows.",
                        row["key"],
                    )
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
                        _digest(r["roll"].upper() for r in group),
                    )
                )
    students = {
        s.registration.upper(): s
        for s in Student.objects.annotate(roll=Upper("registration"))
        .filter(roll__in={r["roll"].upper() for r in current})
        .select_related("user")
    }
    for row in current:
        student = students.get(row["roll"].upper())
        row["student"] = student and {
            "id": student.pk,
            "name": student.user.get_full_name() or student.user.username,
            "active": student.user.is_active,
        }
    unknown, inactive = [], []
    for row in active:
        if row["student"] is None:
            unknown.append(row)
            continue
        if not row["student"]["active"]:
            inactive.append(row)
        if not same_name(row["name"], row["student"]["name"]):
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
                f"{_count(len(unknown), 'roll number is', 'roll numbers are')} not in the portal and will get "
                "no seat and no notice. Add missing students through the roster import before you publish. Whoever "
                "is added later needs a new version of this plan.",
                about=_digest(r["roll"].upper() for r in unknown),
            )
        )
    if inactive:
        found.append(
            issue(
                "inactive",
                "warning",
                f"{_count(len(inactive), 'student has a deactivated account', 'students have deactivated accounts')} "
                "and will not be notified. They see their seat once the account is active again.",
                about=_digest(r["roll"].upper() for r in inactive),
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
    elif document.status == "review" and (times := _exam_times(document)):
        found += _place_checks(active, times[0]) + _time_checks(document, active, *times)
    return found


def _place_checks(active, starts):
    """Students in no batch now or at the exam. They may still sit it, so somebody has to say."""
    rolls = {r["student"]["id"]: r["roll"].upper() for r in active if r["student"] and r["student"]["active"]}
    placed = {**current_batches(rolls, timezone.now()), **current_batches(rolls, starts)}
    without = sorted(roll for pk, roll in rolls.items() if pk not in placed)
    if not without:
        return []
    named = ", ".join(without[:3]) + (f" and {len(without) - 3} more" if len(without) > 3 else "")
    return [
        issue(
            "no_batch",
            "warning",
            f"{_count(len(without), 'student is', 'students are')} in no batch now, for example because they "
            f"left or are on leave: {named}. Leave out whoever does not sit this exam. The others are told.",
            about=_digest(without),
        )
    ]


def _time_checks(document, active, starts, ends):
    """What only matters before a plan goes out: an exam that is over, and students who sit another one."""
    found = []
    if ends <= timezone.now():
        found.append(
            issue(
                "exam_over",
                "warning",
                f"This exam was on {spoken(starts.astimezone(zone()).date(), True)}, so it is over already.",
            )
        )
    rolls = {r["student"]["id"]: r["roll"].upper() for r in active if r["student"] and r["student"]["active"]}
    others = {}
    for seat in (
        Seat.objects.filter(student__in=rolls, starts__lt=ends, ends__gt=starts, document__in=live_plans())
        .exclude(document=document.replaces_id)
        .select_related("document")
        .defer(*(f"document__{field}" for field in ("result", "edits", "excluded", "resolved")))
        .order_by("document__published_at", "student__registration")
    ):
        others.setdefault(seat.document, []).append(rolls[seat.student_id])
    for other, clash in others.items():
        named = ", ".join(clash[:3]) + (f" and {len(clash) - 3} more" if len(clash) > 3 else "")
        have = "student already has" if len(clash) == 1 else "students already have"
        found.append(
            issue(
                "other_exam",
                "warning",
                f"{len(clash)} {have} a seat in “{other.title}” at the same time: {named}.",
                str(other.pk),
                _digest(clash),
            )
            | {"row": None}
        )
    return found


def _date_checks(document, active, mapping):
    dates = span(document)
    if not dates:
        return [issue("missing_dates", "blocking", "Choose the first and last date of this timetable.")]
    found = []
    first, last = dates
    named = {v["id"] for v in mapping["batch"].values()} | set(document.context.get("batches", []))
    options = candidate_batches(document)
    periods = {b.period for b in options if b.pk in named} or {b.period for b in options}
    if not periods:
        found.append(issue("outside_year", "blocking", f"No academic year covers {spoken(first, True)}."))
    for period in periods:
        if first < period.starts or last > period.ends:
            found.append(
                issue(
                    "outside_year",
                    "blocking",
                    f"Choose dates inside {period.name}: {spoken(period.starts, True)} to "
                    f"{spoken(period.ends, True)}.",
                )
            )
    if document.status == "review" and last < today():
        found.append(
            issue(
                "dates_over",
                "warning",
                f"This timetable ended on {spoken(last, True)}, so it is over already.",
            )
        )
    elif document.status == "review" and document.replaces_id and first < monday(today()):
        found.append(
            issue(
                "past_start",
                "warning",
                f"This timetable starts on {spoken(first, True)}, so it also changes weeks that are over. "
                "To keep those as they were, choose a later first date.",
            )
        )
    held = {d.weekday() for d in class_dates(document)}
    for day in sorted({r["day"] for r in active} - held):
        # Keyed by the dates, so acknowledging one choice does not cover a later one.
        found.append(
            issue(
                "never_held",
                "warning",
                f"No {FULL_DAYS[day]} between these dates has classes, so {FULL_DAYS[day]}'s classes will not "
                "be shown.",
                f"{day}:{first}:{last}",
            )
            | {"row": None}
        )
    stated = document.result.get("week_start")
    if stated:
        week = datetime.date.fromisoformat(stated)
        if last < week or first > week + datetime.timedelta(days=6):
            found.append(
                issue(
                    "week_changed",
                    "warning",
                    f"The sheet is for the week of {spoken(week, True)}, but these dates do not include it.",
                    f"{first}:{last}",
                )
                | {"row": None}
            )
    return found


def _newer_checks(document):
    """Timetables that came out after the one this draft changes, whose classes it would take away again."""
    if document.status != "review" or not document.replaces_id or not (dates := span(document)):
        return []
    batches = {b.pk: batch_name(b) for b in _typed_batches(document)}
    shown, newer = Shown(*dates, list(batches)), {}
    for pk in batches:
        for coverage in shown.all(pk):
            if coverage.document.published_at > document.replaces.published_at:
                newer.setdefault(coverage.document, []).append(pk)
    return [
        issue(
            "newer_timetable",
            "warning",
            f"“{other.title}” was published {spoken(other.published_at.astimezone(zone()).date())} at "
            f"{other.published_at.astimezone(zone()):%H:%M}, after the timetable this draft started from. "
            f"Publishing this draft takes its classes away from {', '.join(batches[pk] for pk in found)}. "
            "To keep them, delete this draft and change that timetable instead.",
            str(other.pk),
            _digest(found),
        )
        | {"row": None}
        for other, found in newer.items()
    ]


def _permission_checks(document, mapping, rights):
    if is_typed(document):
        named = {str(b.pk): (batch_name(b), b.pk) for b in _typed_batches(document)}
    else:
        named = {key: (v["label"], v["id"]) for key, v in mapping["batch"].items() if v["id"]}
    return [
        issue(
            f"no_permission_{key}",
            "blocking",
            f"You cannot publish timetables for {label}. Leave this batch out, or ask someone who can.",
        )
        for key, (label, batch_id) in named.items()
        if not rights.may("write", batch_id)
    ]


def timetable_checks(document, active, mapping, rights=None):
    found = _date_checks(document, active, mapping) + _newer_checks(document)
    if rights is not None:
        found += _permission_checks(document, mapping, rights)
    covered = _covered(document, mapping)
    open_labs = _open_labs(covered)
    lab_batch = {lab: pk for pk, labs in open_labs.items() for lab in labs}
    reached = {r["key"]: _session_targets(r, mapping) for r in active}
    used = {g.get("batch_id") for r in active for g in r["groups"]}
    for whole, labs in reached.values():
        used |= whole | {lab_batch.get(lab) for lab in labs}
    if active and covered - used:
        for batch in candidate_batches(document):
            if batch.pk in covered - used:
                found.append(
                    issue(
                        f"no_classes_{batch.pk}",
                        "warning",
                        f"{batch_name(batch)} has no classes, so its students will see none on these dates.",
                    )
                )
    if is_typed(document):
        for row in active:
            if any(g.get("gone") for g in row["groups"]):
                found.append(
                    issue(
                        "class_gone",
                        "blocking",
                        f"{row['subject']} is for a batch or lab group that was removed. Edit or remove it.",
                        row["key"],
                    )
                )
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

    def everyone(row):
        # A class for a whole batch is also a class for each of its lab groups. Labels that stand for
        # the same batch are the same students, and one without a batch yet stands for itself.
        whole, labs = reached[row["key"]]
        found = {(pk, lab) for pk in whole for lab in (None, *open_labs.get(pk, ()))}
        found |= {(lab_batch.get(lab), lab) for lab in labs}
        found |= {(g["batch"], g["group"]) for g in row["groups"] if not g.get("gone")}
        return [{"batch": batch, "group": group} for batch, group in found]

    checks = timetable.Issues()
    timetable._check(
        [
            {
                **r,
                "groups": everyone(r),
                "text": class_title(r["subject"], r["kind"]),
                "day_label": DAY_NAMES[r["day"]],
            }
            for r in active
        ],
        checks,
    )
    for item in checks.items:
        pair = f"{item['row']}:{item['other']}"
        found.append(issue(item["code"], item["level"], item["message"], pair) | {"row": item["row"]})
    return found


# Changes during review --------------------------------------------------------------------------


def _locked(actor, document, states=("review",)):
    document = DocumentImport.objects.select_for_update().get(pk=document.pk)
    require_open(actor, document)
    if document.status not in states:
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
            typed = is_typed(document)
            fields = ("batch_id", "lab_id") if typed else ("batch", "group")
            known = {tuple(g[f] for f in fields) for g in class_groups(document)}
            if not isinstance(value, list) or not value:
                raise ValidationError("Choose who the class is for.")
            chosen = []
            for g in value:
                pair = tuple(g.get(f) for f in fields) if isinstance(g, dict) else None
                if pair not in known:
                    raise ValidationError("Choose batches and lab groups from the list.")
                if typed:
                    if (pair[0], None) not in {(c["batch_id"], c["lab_id"]) for c in chosen}:
                        chosen.append(dict(zip(fields, pair)))
                    continue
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
            clean[field] = clean_text(value, f"a {field}", ROW_LIMITS.get(field, 200))
    return clean


def _left_out_groups(document, key):
    """The batches of a class that are left out now, which somebody may still put back."""
    left_out = set(document.context.get("left_out", []))
    read = next((r for r in document.result.get("sessions", []) if r["key"] == key), {})
    groups = {**read, **document.edits.get(key, {})}["groups"]
    return [g for g in groups if not g.get("all") and normal(g["batch"]) in left_out]


@transaction.atomic
def edit_row(actor, document, key, values, reason=""):
    """Add or change a row. Changing what a sheet says needs a reason; a typed class does not."""
    document = _locked(actor, document)
    typed = document.kind == "timetable" and (key == "new" or key.startswith("m"))
    reason = short_text(reason, 500) if typed else access.clean_reason(reason)
    known = {r["key"]: r for r in rows(document)}
    if key == "new":
        row = _row_values(document, values, partial=False)
        key = f"m{max((int(k[1:]) for k in document.edits if k.startswith('m')), default=0) + 1}"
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
        if document.kind == "seating" and not changes:
            raise ValidationError("Change at least one value.")
        before = {f: known[key].get(f) for f in changes}
        if "groups" in changes and not is_typed(document):
            changes["groups"] += _left_out_groups(document, key)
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
    """Leave out a row that was read, or put it back. A class somebody typed is simply removed."""
    document = _locked(actor, document)
    if key not in {r["key"] for r in rows(document)}:
        raise ValidationError("That row is not in this document.")
    if document.kind == "timetable" and key.startswith("m"):
        removed = document.edits.pop(key)
        document.save(update_fields=["edits"])
        access.audit(actor, "document.remove", document.pk, short_text(reason, 500), {"row": removed})
        return document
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
    current = {i["id"]: i for i in review(document, _rights(actor, document))["issues"]}
    if issue_id not in current:
        raise ValidationError("That issue is no longer open.")
    if current[issue_id]["must_fix"]:
        raise ValidationError(current[issue_id]["message"])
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
            "about": _wording(current[issue_id]),
        }
    document.save(update_fields=["resolved"])
    access.audit(actor, "document.resolve", document.pk, reason or "", {"issue": issue_id, "level": level})
    return document


def _rights(actor, document):
    return TimetableRights(actor) if document.kind == "timetable" else None


def _date(value):
    try:
        found = datetime.date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValidationError("Enter a date.") from error
    return sensible(found)


def _choose_batches(document, value, rights):
    """Set a typed timetable's batches. Classes lose any batch that is no longer chosen."""
    if not isinstance(value, list) or not value or any(type(pk) is not int for pk in value):
        raise ValidationError("Choose at least one batch.")
    # A batch that was removed since cannot be chosen, but it does not stand in the way either. Classes
    # that only it had stay, until somebody says who has them now.
    held = set(document.context.get("batches", []))
    listed = held | {g["batch_id"] for row in document.edits.values() for g in row["groups"]}
    removed = listed - set(Batch.objects.open().filter(pk__in=listed).values_list("pk", flat=True))
    value = set(value) - removed
    chosen = list(
        Batch.objects.open().filter(pk__in=value).select_related("year").order_by("year__number", "name")
    )
    if len(chosen) != len(value) or len({b.period_id for b in chosen}) != 1:
        raise ValidationError("Choose batches of one academic year from the list.")
    for batch in chosen:
        if batch.pk not in held and not rights.may("write", batch.pk):
            raise PermissionDenied(f"You cannot add timetables for {batch_name(batch)}.")
    named = _default_title(_named_batches(document))
    ids = [b.pk for b in chosen]
    for key, row in list(document.edits.items()):
        groups = [g for g in row["groups"] if g["batch_id"] in ids or g["batch_id"] in removed]
        if groups:
            document.edits[key] = {**row, "groups": groups}
        else:
            del document.edits[key]
    if document.title == named:
        document.title = _default_title(chosen)
    return ids


def _set_context(document, values, rights=None):
    allowed = {"title", "date", "starts", "ends"}
    if document.kind == "timetable":
        allowed = {"title", "starts_on", "ends_on", "days_off", "note"}
        allowed.add("batches" if is_typed(document) else "left_out")
    if not isinstance(values, dict) or set(values) - allowed:
        raise ValidationError("Unexpected details.")
    context = dict(document.context)
    for field, value in values.items():
        if field == "title":
            document.title = clean_text(value, "a title", 200)
        elif field == "batches":
            context[field] = _choose_batches(document, value, rights)
        elif field == "note":
            context[field] = short_text(value, 1000)
        elif field == "days_off":
            if not isinstance(value, list) or len(value) > 200:
                raise ValidationError("List up to 200 days off.")
            context[field] = sorted({_date(d).isoformat() for d in value})
        elif field == "left_out":
            known = {normal(r["batch"]) for r in document.result.get("rows", [])}
            if not isinstance(value, list) or set(map(str, value)) - known:
                raise ValidationError("Choose batches from the timetable.")
            context[field] = sorted(set(value))
        elif value in (None, ""):
            context.pop(field, None)
        elif field in {"date", "starts_on", "ends_on"}:
            context[field] = _date(value).isoformat()
        elif field in {"starts", "ends"}:
            if not isinstance(value, str) or not TIME.match(value):
                raise ValidationError("Enter times as HH:MM.")
            context[field] = value
    first, last = context.get("starts_on"), context.get("ends_on")
    if first and last:
        if last < first:
            raise ValidationError("The last date must be on or after the first.")
        if values.get("days_off") and any(not first <= d <= last for d in context["days_off"]):
            raise ValidationError("Choose days off between the first and last date.")
        context["days_off"] = [d for d in context.get("days_off", []) if first <= d <= last]
    document.context = context


@transaction.atomic
def set_context(actor, document, values):
    document = _locked(actor, document)
    _set_context(document, values, _rights(actor, document))
    document.save(update_fields=["context", "title", "edits"])
    access.audit(actor, "document.details", document.pk, details={"fields": sorted(values)})
    return document


def _may_remember(actor, rights, alias, kind):
    """Whether a choice also becomes the college's saved alias, which others' uploads start from."""
    if alias is None or alias.updated_by_id == actor.pk:
        return True
    if kind == "subject":
        return rights.all("write", rights.areas)
    current = alias.batch_id if kind == "batch" else alias.lab_group and alias.lab_group.batch_id
    return current is None or rights.may("write", current)


@transaction.atomic
def map_label(actor, document, kind, label_key, target_id):
    document = _locked(actor, document)
    mapping = resolve_labels(document)
    if kind not in mapping or label_key not in mapping[kind]:
        raise ValidationError("That label is not in this document.")
    entry = mapping[kind][label_key]
    rights = TimetableRights(actor)
    values = {"batch": None, "lab_group": None, "subject": None}
    if target_id is not None:
        if kind == "batch":
            batch = Batch.objects.get(pk=int(target_id))
            if batch not in candidate_batches(document):
                raise ValidationError("Choose a batch in the academic year of these dates.")
            if not rights.may("write", batch.pk):
                raise PermissionDenied(f"You cannot add timetables for {batch_name(batch)}.")
            values["batch"] = batch
        elif kind == "group":
            group = LabGroup.objects.open().get(pk=int(target_id))
            if group.batch_id != entry["batch_id"]:
                raise ValidationError("Choose a lab group of the mapped batch.")
            values["lab_group"] = group
        else:
            subject = Subject.objects.get(pk=int(target_id))
            if subject not in offered_subjects(document):
                raise ValidationError("Choose a subject offered in the academic period of these dates.")
            values["subject"] = subject
    chosen = {k: dict(v) for k, v in document.context.get("mapped", {}).items()}
    chosen.setdefault(kind, {})[label_key] = int(target_id) if target_id is not None else None
    document.context = {**document.context, "mapped": chosen}
    document.save(update_fields=["context"])
    alias = LabelAlias.objects.filter(kind=kind, label=label_key).select_related("lab_group").first()
    if len(label_key) > LabelAlias._meta.get_field("label").max_length:
        pass  # Too long to be a name that comes back in the next sheet.
    elif not _may_remember(actor, rights, alias, kind):
        pass
    elif target_id is None:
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
    document = _locked(actor, document, ("scanning", "failed", "review"))
    document.status = "discarded"
    document.save(update_fields=["status"])
    reason = short_text(reason, 500) if document.kind == "timetable" else access.clean_reason(reason)
    access.audit(actor, "document.discard", document.pk, reason)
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
    """Who publication will notify, compared with what they see now. Afterwards, who has a seat."""
    state = state or review(document)
    active = [r for r in state["rows"] if not r["excluded"]]
    if document.kind == "timetable":
        return _timetable_plan(document, active, state["mapping"])
    if document.status != "review":
        given = _with_account(document.seats.select_related("student__user"))
        return {"students": len(given), "not_in_portal": len(active) - document.seats.count()}
    seats = {r["student"]["id"]: r for r in active if r.get("student") and r["student"]["active"]}
    changed, removed = _seat_changes(document, seats, _seats_before(document))
    return {
        "students": len(seats),
        "notify": len(changed) + len(removed),
        "changed": len(changed),
        "removed": len(removed),
        "not_in_portal": sum(1 for r in active if not r.get("student")),
    }


def _seats_before(document):
    """The seats that students see until this version is published, by student."""
    if not document.replaces_id or document.replaces.status == "withdrawn":
        return {}
    return {s.student_id: s for s in document.replaces.seats.select_related("student__user")}


def _with_account(seats):
    return {s.student_id for s in seats if s.student.user.is_active}


def _seat_changes(document, seats, before):
    """The students whose seat, time or exam name is new, and those who lose their seat."""
    times = _exam_times(document)
    renamed = bool(before) and document.title != document.replaces.title
    changed = {
        sid
        for sid, r in seats.items()
        if renamed
        or not times
        or (old := before.get(sid)) is None
        or (old.room, old.position, old.starts, old.ends) != (r["room"], r["position"], *times)
    }
    return changed, _with_account(before.values()) - set(seats)


def _exam_times(document):
    c = document.context
    if not (c.get("date") and c.get("starts") and c.get("ends")):
        return None
    day = datetime.date.fromisoformat(c["date"])
    return at(day, c["starts"]), at(day, c["ends"])


def _session_targets(row, mapping):
    """The whole batches and the lab groups a class is for, by id."""
    whole, labs = set(), set()
    for g in row["groups"]:
        if "batch_id" in g:
            if not g.get("gone"):
                (labs if g["lab_id"] else whole).add(g["lab_id"] or g["batch_id"])
            continue
        if g.get("all"):
            whole |= {v["id"] for v in mapping["batch"].values() if v["id"]}
            continue
        batch = mapping["batch"].get(normal(g["batch"]), {}).get("id")
        if g["group"]:
            lab = mapping["group"].get(normal(g["batch"]) + "/" + normal(g["group"]), {}).get("id")
            if lab:
                labs.add(lab)
        elif batch:
            whole.add(batch)
    return whole, labs


def _covered(document, mapping):
    if is_typed(document):
        return {b.pk for b in _typed_batches(document)}
    return {v["id"] for v in mapping["batch"].values() if v["id"]}


def _open_labs(batches):
    """Each batch's lab groups, as {batch id: {lab id: name}}."""
    found = {pk: {} for pk in batches}
    for lab in LabGroup.objects.open().filter(batch__in=batches).order_by("name"):
        found[lab.batch_id][lab.pk] = lab.name
    return found


def _part(batch_id, whole, labs, open_labs):
    """The lab groups of a batch that a class is for: none means everyone, None means nobody."""
    if batch_id in whole:
        return ()
    own = set(labs) & set(open_labs[batch_id])
    if not own:
        return None
    return () if own == set(open_labs[batch_id]) else tuple(sorted(own))


def class_title(subject, kind):
    """ "Data Structures Lecture", but "Systems Lab" rather than "Systems Lab Lab"."""
    return subject if f" {subject}".lower().endswith(f" {kind}".lower()) else f"{subject} {kind}".strip()


def _signature(starts, ends, subject, kind, rooms, part):
    # instants, not ISO text: stored times come back in UTC, new ones are in the academic zone
    return (starts.timestamp(), ends.timestamp(), normal(subject), kind, tuple(sorted(rooms)), part)


def _changed_batches(document, active, mapping):
    """The batches whose classes on these dates would differ from what their students see now."""
    batches = _covered(document, mapping)
    if not (dates := span(document)) or not batches:
        return batches
    open_labs = _open_labs(batches)
    new, old = {pk: set() for pk in batches}, {pk: set() for pk in batches}

    def note(found, batch_id, part, *details):
        if part is not None:
            found[batch_id].add(_signature(*details, part))

    parts = []
    for row in active:
        whole, labs = _session_targets(row, mapping)
        parts.append((row, {pk: _part(pk, whole, labs, open_labs) for pk in batches}))
    for day in class_dates(document):
        for row, reached in parts:
            if row["day"] != day.weekday():
                continue
            details = (at(day, row["start"]), at(day, row["end"]), row["subject"], row["kind"], row["rooms"])
            for pk, part in reached.items():
                note(new, pk, part, *details)
    every_lab = {pk for labs in open_labs.values() for pk in labs}
    for s in classes(dates[0], (dates[1] - dates[0]).days + 1, batches, every_lab, on_holidays=True):
        whole, labs = {b.pk for b in s.for_batches}, {g.pk for g in s.for_labs}
        for pk in batches:
            part = _part(pk, whole, labs, open_labs)
            note(old, pk, part, s.starts, s.ends, s.subject_label, s.kind, s.rooms)
    return {pk for pk in batches if new[pk] != old[pk]}


def _planned(batches):
    """The students planned into these batches of a year that has not begun, as {user id: batch id}."""
    return dict(
        Membership.objects.filter(
            batch__in=batches,
            batch__period__starts__gt=today(),
            cancelled_at=None,
            status__in=["active", "repeat"],
            student__user__is_active=True,
        ).values_list("student__user_id", "batch_id")
    )


def _timetable_plan(document, active, mapping):
    """What publishing a timetable does: its batches and students, and the timetables it covers up."""
    ids = _covered(document, mapping)
    batches = Batch.objects.filter(pk__in=ids).select_related("year").order_by("year__number", "name")
    changed = _changed_batches(document, active, mapping)
    students = {}
    for batch_id in [*audiences.recipients([f"batch:{pk}" for pk in ids]).values(), *_planned(ids).values()]:
        students[batch_id] = students.get(batch_id, 0) + 1
    replaces = {}
    if dates := span(document):
        shown = Shown(*dates, ids)
        for batch in batches:
            for coverage in shown.all(batch.pk):
                old = replaces.setdefault(coverage.document_id, {"coverage": coverage, "batches": []})
                old["batches"].append(batch_name(batch))
    return {
        "classes": len(active),
        "batches": [
            {
                "id": b.pk,
                "label": batch_name(b),
                "students": students.get(b.pk, 0),
                "changed": b.pk in changed,
            }
            for b in batches
        ],
        "notify": sum(count for pk, count in students.items() if pk in changed),
        "replaces": [
            {
                "title": old["coverage"].document.title,
                "starts_on": old["coverage"].starts.isoformat(),
                "ends_on": old["coverage"].ends.isoformat(),
                "batches": old["batches"],
            }
            for old in replaces.values()
        ],
    }


@transaction.atomic
def publish(actor, document, fingerprint):
    access.lock_portal()
    document = _locked(actor, document)
    rights = _rights(actor, document)
    state = review(document, rights)
    if state["fingerprint"] != fingerprint:
        raise ValidationError(
            "The document changed after you reviewed it. Review it again before publishing."
        )
    if state["open_blocking"] or state["open_warnings"]:
        raise ValidationError("Resolve every blocking issue and acknowledge every warning first.")
    if document.kind == "seating" and document.replaces_id:
        previous = DocumentImport.objects.select_for_update().get(pk=document.replaces_id)
        if previous.replacements.filter(status="published").exists():
            raise ValidationError("Another version already replaced that document.")
    active = [r for r in state["rows"] if not r["excluded"]]
    if not active:
        raise ValidationError(
            "There is nothing left to publish." if document.kind == "seating" else "Add at least one class."
        )
    if document.kind == "seating":
        summary = plan(document, state)
        _publish_seating(actor, document, active)
    else:
        summary = _publish_timetable(actor, document, active, state["mapping"], rights)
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


def _require_unplaced(actor, student_ids, moment):
    """A student in no batch belongs to nobody's batch, so only the whole college's publisher tells them."""
    if set(student_ids) - set(current_batches(student_ids, moment)):
        try:
            audiences.plan(actor, "exam", ["college"], "publish")
        except PermissionDenied as error:
            raise PermissionDenied(
                "This plan seats students who are in no batch now. Leave them out, or ask someone who may "
                "publish exam notices to the whole college."
            ) from error


def _earlier(document):
    """The versions that this one follows, newest first."""
    found, previous = [], document.replaces_id
    while previous:
        found.append(previous)
        previous = DocumentImport.objects.filter(pk=previous).values_list("replaces_id", flat=True).first()
    return found


def _notice_of(versions):
    """The post that told students about the newest of these versions of a seating plan."""
    last = Revision.objects.filter(documents__in=versions).order_by("-pk").first()
    return last and last.item


def _publish_seating(actor, document, active):
    starts, ends = _exam_times(document)
    known = {row["student"]["id"]: row for row in active if row.get("student")}
    # A deactivated student has a seat for when the account is back, but nobody is told or asked about it.
    seated = {pk: row for pk, row in known.items() if row["student"]["active"]}
    previous = _seats_before(document)
    Seat.objects.bulk_create(
        Seat(
            document=document,
            student_id=student_id,
            room=row["room"],
            position=row["position"],
            starts=starts,
            ends=ends,
        )
        for student_id, row in known.items()
    )
    changed, removed = _seat_changes(document, seated, previous)
    notify, now = changed | removed, timezone.now()
    # Whoever had a seat before counts too, also when nobody is told.
    if people := set(seated) | _with_account(previous.values()) or set(previous):
        _exam_audience(actor, people, now)
    _require_unplaced(actor, seated, now)
    if not notify:
        return
    users = dict(Student.objects.filter(pk__in=notify).values_list("pk", "user_id"))
    batches = current_batches(notify, now)
    filed = _exam_audience(actor, seated, now)
    item = None
    if document.replaces_id:
        # A version in which nobody's seat changed has no notice, so look further back.
        item = _notice_of(_earlier(document))
        if item and (item.withdrawn or sorted(item.audience_keys) != sorted(filed.keys)):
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
    if changed == set(seated):
        # Everybody has the new notice, so one for other batches would only repeat what is outdated.
        ContentItem.objects.filter(revisions__documents__in=_earlier(document)).exclude(
            pk=revision.item_id
        ).update(withdrawn=True)


def _publish_timetable(actor, document, active, mapping, rights):
    """Date every class, record which batches and dates this timetable decides, and tell students."""
    first, last = span(document)
    covered = _covered(document, mapping)
    batches = list(Batch.objects.filter(pk__in=covered).select_related("year", "period"))
    for batch in batches:
        if not rights.may("publish", batch.pk):
            raise PermissionDenied(f"You cannot publish timetables for {batch_name(batch)}.")
    changed = _changed_batches(document, active, mapping)
    dates = class_dates(document)
    open_labs = _open_labs(covered)
    sessions, targets = [], []
    for row in active:
        whole, labs = _session_targets(row, mapping)
        # A class for every lab group is for the whole batch, also for a student without a lab group
        # and for a lab group that is added later.
        whole |= {pk for pk in covered if _part(pk, whole, labs, open_labs) == ()}
        reached = whole, labs - {lab for pk in whole for lab in open_labs[pk]}
        subject_id = mapping["subject"].get(normal(row["subject"]), {}).get("id")
        for day in dates:
            if day.weekday() == row["day"]:
                sessions.append(
                    ClassSession(
                        document=document,
                        key=f"{row['key']}@{day:%y%m%d}",
                        starts=at(day, row["start"]),
                        ends=at(day, row["end"]),
                        subject_label=row["subject"][:120],
                        subject_id=subject_id,
                        kind=row["kind"][:20],
                        rooms=row["rooms"],
                    )
                )
                targets.append(reached)
    ClassSession.objects.bulk_create(sessions, batch_size=1000)
    for number, field in enumerate((ClassSession.batches, ClassSession.lab_groups)):
        name = "batch_id" if number == 0 else "labgroup_id"
        field.through.objects.bulk_create(
            (
                field.through(classsession_id=session.pk, **{name: pk})
                for session, reached in zip(sessions, targets)
                for pk in reached[number]
            ),
            batch_size=2000,
        )
    TimetableCoverage.objects.bulk_create(
        TimetableCoverage(document=document, batch=batch, starts=first, ends=last) for batch in batches
    )
    document.result = {**document.result, "mapping": mapping}
    notified = 0
    for batch in batches:
        if batch.pk in changed:
            notified += _notify_batch(actor, document, batch, active, mapping, rights.areas[batch.pk])
    return {"classes": len(sessions), "batches": len(batches), "changed": len(changed), "notified": notified}


def _notify_batch(actor, document, batch, active, mapping, area):
    """Send one batch its new weekly classes, under the staff note. Returns how many it reaches."""
    first, last = span(document)
    open_labs = _open_labs([batch.pk])
    dates = f"{spoken(first)} – {spoken(last, True)}"
    lines = []
    for row in sorted(active, key=lambda r: (r["day"], r["start"], r["end"])):
        part = _part(batch.pk, *_session_targets(row, mapping), open_labs)
        if part is None:
            continue
        who = ", ".join(open_labs[batch.pk][pk] for pk in part) or "Whole batch"
        lines.append(
            f"{DAY_NAMES[row['day']]} {row['start']}–{row['end']} · {class_title(row['subject'], row['kind'])} · "
            f"{', '.join(row['rooms']) or 'room to be announced'} · {who}"
        )
    off = ", ".join(spoken(d) for d in sorted(days_off(document)))
    coming = batch.period.starts > today()
    body = [
        document.context.get("note", ""),
        f"This is the timetable of {batch_name(batch)}. It counts from {spoken(first, True)}."
        if coming
        else "",
        "\n".join(lines) or "No classes on these dates.",
        f"No classes on {off}." if off else "",
    ]
    item = None
    if document.replaces_id:
        # A version that changed nothing for this batch sent it no notice, so look further back.
        told = (
            Revision.objects.filter(documents__in=_earlier(document), item__area=area, item__withdrawn=False)
            .order_by("-pk")
            .first()
        )
        item = told and told.item
    revision = publishing.write_revision(
        actor,
        {
            "area": area,
            "kind": "timetable",
            "title": f"Timetable · {dates}"[:200],
            "body": "\n\n".join(part for part in body if part),
            "summary": f"{'Updated timetable' if document.replaces_id else 'Timetable'} for {dates}",
        },
        item,
    )
    publishing.transition(actor, revision, "publish", targets=_planned([batch.pk]) if coming else None)
    document.revisions.add(revision)
    return revision.recipients.count()


# Changing and taking down a published timetable -------------------------------------------------


def _removed_labs(document, batches):
    """The lab groups removed since publication that each class was for, as (batch, lab), by row."""
    found = {}
    for key, batch, lab in (
        ClassSession.lab_groups.through.objects.filter(
            classsession__document=document, labgroup__batch__in=batches
        )
        .exclude(labgroup__archived_at=None)
        .order_by("labgroup_id")
        .values_list("classsession__key", "labgroup__batch_id", "labgroup_id")
        .distinct()
    ):
        labs = found.setdefault(key.rsplit("@", 1)[0], [])
        if (batch, lab) not in labs:
            labs.append((batch, lab))
    return found


@transaction.atomic
def copy(actor, document):
    """Open a copy of a published timetable as a draft, for the batches this person may write for.

    The published one stays until the copy is published over it.
    """
    document = DocumentImport.objects.select_for_update().get(pk=document.pk)
    rights = TimetableRights(actor)
    if document.kind != "timetable" or document.status not in {"published", "withdrawn"}:
        raise ValidationError("Only a published timetable can be changed.")
    covered = list(
        Batch.objects.open()
        .filter(timetables__document=document)
        .select_related("year")
        .order_by("year__number", "name")
    )
    batches = [b.pk for b in covered if rights.may("write", b.pk)]
    if not batches:
        raise PermissionDenied("You cannot change this timetable.")
    draft = DocumentImport.objects.filter(replaces=document, author=actor, status="review").first()
    if draft:
        return draft
    lab_batch = dict(LabGroup.objects.open().filter(batch__in=batches).values_list("pk", "batch_id"))
    removed = _removed_labs(document, batches)
    mapping = resolve_labels(document)
    edits = {}
    for row in rows(document):
        if row["excluded"]:
            continue
        whole, labs = _session_targets(row, mapping)
        groups = [{"batch_id": pk, "lab_id": None} for pk in sorted(whole & set(batches))]
        groups += [
            {"batch_id": lab_batch[pk], "lab_id": pk}
            for pk in sorted(labs & set(lab_batch))
            if lab_batch[pk] not in whole
        ]
        # A batch that had this class only in a lab since removed: somebody has to say who has it now.
        still = {g["batch_id"] for g in groups}
        groups += [
            {"batch_id": batch, "lab_id": lab}
            for batch, lab in removed.get(row["key"], [])
            if batch not in still
        ]
        if groups:
            key = f"m{len(edits) + 1}"
            edits[key] = {
                **{f: row[f] for f in SESSION_FIELDS if f != "groups"},
                "groups": groups,
                "key": key,
                "source": None,
                "day_label": DAY_NAMES[row["day"]],
                "named_group": None,
                "text": row["subject"],
            }
    first, last = span(document)
    if last >= today():
        first = max(first, today())
    return _type_in(
        actor,
        "" if document.title == _default_title(_named_batches(document)) else document.title,
        {
            "batches": batches,
            "starts_on": first.isoformat(),
            "ends_on": last.isoformat(),
            "days_off": [d.isoformat() for d in sorted(days_off(document)) if d >= first],
        },
        replaces=document,
        edits=edits,
    )


@transaction.atomic
def withdraw(actor, document, reason):
    """Take a timetable or a seating plan down.

    Any earlier timetable for the same batches and dates shows again. An exam has no earlier plan to
    go back to, so all versions of its plan go.
    """
    access.lock_portal()
    document = DocumentImport.objects.select_for_update().get(pk=document.pk)
    if document.status != "published":
        raise ValidationError("Only what is published can be taken down.")
    if document.kind == "seating":
        return _withdraw_seating(actor, document, access.clean_reason(reason))
    rights = TimetableRights(actor)
    if not rights.all("publish", batch_ids(document)):
        raise PermissionDenied("You can take down only a timetable whose batches you all publish to.")
    reason = access.clean_reason(reason)
    document.status = "withdrawn"
    document.save(update_fields=["status"])
    notices = ContentItem.objects.filter(
        pk__in=Revision.objects.filter(documents__in=[document.pk, *_earlier(document)]).values("item"),
        area__scope__batch__in=batch_ids(document),
        withdrawn=False,
    ).select_related("area__scope")
    if notices:
        family = _family(document)
        for item in notices:
            _correct_notice(actor, item, family)
    access.audit(actor, "document.withdraw", document.pk, reason)
    from . import google_calendar

    google_calendar.queue_document(document)
    return document


def notice(document, batch_id):
    """The post that told a batch about its classes in this version, or None.

    A version that changed nothing for the batch has none of its own, so this looks further back.
    """
    told = Revision.objects.filter(item__area__scope__batch=batch_id, state="published").order_by("-pk")
    version = document.pk
    while version:
        if found := told.filter(documents=version).first():
            return found
        version = DocumentImport.objects.filter(pk=version).values_list("replaces_id", flat=True).first()
    return None


def _family(document):
    """The published timetables that were changed from one another, newest first."""
    found = new = [document.pk, *_earlier(document)][-1:]
    while new:
        new = list(DocumentImport.objects.filter(replaces__in=new).values_list("pk", flat=True))
        found = found + new
    return list(
        DocumentImport.objects.filter(pk__in=found, status="published")
        .prefetch_related("coverages")
        .order_by("-published_at")
    )


def _correct_notice(actor, item, family):
    """After a timetable was taken down, a batch's notice lists the classes of the version that counts now.

    Without such a version it goes, and what was not sent yet does not go out.
    """
    batch, last = item.area.scope.batch_id, publishing.operative(item)
    current = next((d for d in family if batch in batch_ids(d)), None)
    told = current and notice(current, batch)
    if told and told == last:
        return
    if told and told.item_id == item.pk and span(current)[1] >= today():
        revision = publishing.show_again(actor, told, last)
        revision.documents.set(told.documents.all())
        return
    item.withdrawn = True
    item.save(update_fields=["withdrawn"])


def _withdraw_seating(actor, document, reason):
    """Take the seats of an exam away, and tell the students why unless the exam is over."""
    access.require_global(actor, "documents.import")
    if document.replacements.filter(status="published").exists():
        raise ValidationError("A newer version took the place of this plan. Take that one down.")
    now, seats = timezone.now(), list(document.seats.select_related("student__user"))
    versions = [document.pk, *_earlier(document)]
    if people := _with_account(seats) or {s.student_id for s in seats}:
        # Only somebody who may publish exam notices to all these students.
        _exam_audience(actor, people, now)
    item = _notice_of(versions)
    told = item if item and not item.withdrawn and any(s.ends > now for s in seats) else None
    if told:
        batches = current_batches([s.student_id for s in seats], now)
        revision = publishing.write_revision(
            actor,
            {
                "area": item.area,
                "kind": "exam",
                "title": f"Seating plan taken down: {document.title}"[:200],
                "body": f"{reason}\n\nYour seat in this plan does not count any more.",
                "summary": "This seating plan does not count any more.",
            },
            item,
        )
        targets = {s.student.user_id: batches.get(s.student_id) for s in seats if s.student.user.is_active}
        publishing.transition(actor, revision, "publish", targets=targets)
    # A notice that nobody replaces would still promise a seat.
    ContentItem.objects.filter(revisions__documents__in=versions).exclude(pk=told and told.pk).update(
        withdrawn=True
    )
    DocumentImport.objects.filter(pk__in=versions).update(status="withdrawn")
    document.status = "withdrawn"
    access.audit(actor, "document.withdraw", document.pk, reason)
    from . import google_calendar

    google_calendar.queue_document(document)
    return document


# Reading for students ---------------------------------------------------------------------------


def live_plans():
    """Published seating plans that no later published version replaces."""
    return DocumentImport.objects.filter(kind="seating", status="published").exclude(
        replacements__status="published"
    )


def my_seats(user, week=None):
    """The student's own seats: in one week, or all that are not over since more than a day."""
    if week:
        when = Q(starts__gte=at(week, "00:00"), starts__lt=at(week + datetime.timedelta(days=7), "00:00"))
    else:
        when = Q(ends__gte=timezone.now() - datetime.timedelta(days=1))
    seats = (
        Seat.objects.filter(when, student__user=user)
        .filter(document__in=live_plans())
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


class Shown:
    """Which published timetable each batch follows on each date: the newest one that covers it."""

    def __init__(self, first, last, batches=None):
        self.first, self.last = first, last
        found = TimetableCoverage.objects.filter(
            document__status="published", starts__lte=last, ends__gte=first
        )
        if batches is not None:
            found = found.filter(batch__in=batches)
        self.by_batch = {}
        for coverage in (
            found.select_related("document")
            .defer("document__result", "document__edits", "document__excluded", "document__resolved")
            .order_by("-document__published_at", "-pk")
        ):
            self.by_batch.setdefault(coverage.batch_id, []).append(coverage)

    def on(self, batch_id, day):
        return next((c for c in self.by_batch.get(batch_id, ()) if c.starts <= day <= c.ends), None)

    def all(self, batch_id):
        """Every timetable the batch follows on some of these dates, newest first."""
        days = (self.first + datetime.timedelta(days=n) for n in range((self.last - self.first).days + 1))
        used = {c.pk for day in days if (c := self.on(batch_id, day))}
        return [c for c in self.by_batch.get(batch_id, ()) if c.pk in used]


def holidays(first, last):
    """The college's holidays on these dates, by day."""
    return {
        holiday.starts + datetime.timedelta(days=n): holiday.name
        for holiday in Holiday.objects.filter(starts__lte=last, ends__gte=first)
        for n in range((holiday.ends - holiday.starts).days + 1)
        if first <= holiday.starts + datetime.timedelta(days=n) <= last
    }


def classes(first, days, batches, labs, shown=None, on_holidays=False):
    """The classes these batches and lab groups have on these days, in the college's time zone.

    Classes on a holiday are left out, unless `on_holidays` asks for them as well. Each class says in `for_batches` and `for_labs` which of them still follow the timetable it is in.
    """
    begin, end = at(first, "00:00"), at(first + datetime.timedelta(days=days), "00:00")
    batches, labs = set(batches), set(labs)
    off = {} if on_holidays else holidays(first, first + datetime.timedelta(days=days - 1))
    shown = shown or Shown(first, first + datetime.timedelta(days=days - 1))
    documents = {c.document_id for found in shown.by_batch.values() for c in found}
    found = []
    for session in (
        ClassSession.objects.filter(document__in=documents, starts__gte=begin, starts__lt=end)
        .filter(Q(batches__in=batches) | Q(lab_groups__in=labs))
        .distinct()
        .order_by("starts", "ends", "pk")
        .prefetch_related(
            Prefetch("batches", queryset=Batch.objects.filter(pk__in=batches)),
            Prefetch("lab_groups", queryset=LabGroup.objects.filter(pk__in=labs)),
        )
    ):
        day = session.starts.astimezone(zone()).date()
        if day in off:
            continue

        def follows(batch_id):
            current = shown.on(batch_id, day)
            return current is not None and current.document_id == session.document_id

        session.for_batches = [b for b in session.batches.all() if follows(b.pk)]
        session.for_labs = [g for g in session.lab_groups.all() if follows(g.batch_id)]
        if session.for_batches or session.for_labs:
            found.append(session)
    return found


def classes_only_for(batch, labs):
    """The weekly classes from today on that a batch has only through these lab groups, as text."""
    first, labs = today(), list(labs)
    last = batch.timetables.filter(document__status="published").aggregate(last=Max("ends"))["last"]
    if not labs or last is None or last < first:
        return []
    found = {s.pk: s for s in classes(first, (last - first).days + 1, [], labs, on_holidays=True)}
    kept = (
        ClassSession.batches.through.objects.filter(classsession__in=found, batch=batch),
        ClassSession.lab_groups.through.objects.filter(
            classsession__in=found, labgroup__batch=batch, labgroup__archived_at=None
        ).exclude(labgroup__in=labs),
    )
    for pk in {pk for links in kept for pk in links.values_list("classsession_id", flat=True)}:
        found.pop(pk)
    weekly = {}
    for session in found.values():
        begin, end = session.starts.astimezone(zone()), session.ends.astimezone(zone())
        title = class_title(session.subject_label, session.kind)
        text = f"{title}, {DAY_NAMES[begin.weekday()]} {begin:%H:%M}–{end:%H:%M}"
        weekly[text] = (begin.weekday(), begin.time(), text)
    return sorted(weekly, key=weekly.get)


def week_state(shown, batch_id):
    """Whether a timetable covers a batch in these dates, and the note staff left on the newest one."""
    current = next(iter(shown.all(batch_id)), None)
    off = [{"date": day.isoformat(), "name": name} for day, name in holidays(shown.first, shown.last).items()]
    if current is None:
        return {"covered": False, "note": None, "holidays": off}
    note = current.document.context.get("note")
    return {
        "covered": True,
        "note": {"text": note, "published_at": current.document.published_at.isoformat()} if note else None,
        "holidays": off,
    }


def class_row(session):
    return {
        "id": session.pk,
        "subject": session.subject_label,
        "kind": session.kind,
        "rooms": session.rooms,
        "starts": session.starts.isoformat(),
        "ends": session.ends.isoformat(),
    }


def my_sessions(user, week=None, batch=None):
    """A student's classes in one week, each day in the batch they are in on that day, or those of the
    `batch` they are planned into. Days gone by show the batch they are in now."""
    now = timezone.now()
    placements = list(
        Membership.objects.filter(student__user=user, cancelled_at=None, status__in=["active", "repeat"])
        .filter(Q(ends__isnull=True) | Q(ends__gt=now))
        .order_by("starts", "pk")
    )
    current = next((m for m in reversed(placements) if m.starts <= now), None)
    if batch and (current is None or current.batch_id != batch):
        current = next((m for m in placements if m.batch_id == batch), None)
        placements = [current]
    if current is None:
        return {"week_start": None, "sessions": [], "covered": False, "note": None, "holidays": []}
    start = week or monday(today())
    last = start + datetime.timedelta(days=6)
    begin, end = at(start, "00:00"), at(last + datetime.timedelta(days=1), "00:00")
    placed = [
        m
        for m in placements
        if m == current
        or (m.starts > current.starts and m.starts < end and (m.ends is None or m.ends > begin))
    ]
    if len(placed) > 1 and current.ends and current.ends <= begin:
        placed.remove(current)
    shown = Shown(start, last, [m.batch_id for m in placed])
    sessions, states = [], []
    for m in placed:
        labs = [m.lab_group_id] if m.lab_group_id else []
        sessions += [
            s
            for s in classes(start, 7, [m.batch_id], labs, shown)
            if (m == current or s.starts >= m.starts)
            and (len(placed) == 1 or m.ends is None or s.starts < m.ends)
        ]
        states.append(week_state(shown, m.batch_id))
    state = next((s for s in states if s["covered"]), states[0])
    return {
        "week_start": start.isoformat(),
        "sessions": [class_row(s) for s in sorted(sessions, key=lambda s: (s.starts, s.ends, s.pk))],
        **state,
    }


def plan_of(item):
    """The seating plan that this notice belongs to, as it is now, or None.

    A new version may have a notice of its own, or none when nobody's seat changed, so this follows
    the plans themselves.
    """
    plan = DocumentImport.objects.filter(revisions__item=item, kind="seating").first()
    while plan and (newer := plan.replacements.filter(status="published").first()):
        plan = newer
    return plan


def seat_in(revision, user):
    """This person's seat in the plan that this notice belongs to."""
    plan = plan_of(revision.item)
    if plan and plan.status == "withdrawn":
        return None
    return Seat.objects.filter(document=plan, student__user=user).first()


def personal_lines(revision, user):
    """The recipient's own seat or classes for a document notice, for its page and the inbox."""
    document = revision.documents.first() if revision.pk else None
    if document is None:
        return []
    if document.kind == "seating":
        seat = seat_in(revision, user)
        if seat is None:
            return ["You do not have a seat in the current version of this plan."]
        local = seat.starts.astimezone(zone())
        return [
            f"Your seat: Room {seat.room} · {seat.position}",
            f"{local:%A %d %B %Y}, {local:%H:%M}–{seat.ends.astimezone(zone()):%H:%M}",
        ]
    # One ordinary week stands for the rest: this one, or the first full week of a later timetable.
    first, last = span(document)
    start = monday(max(first, min(today(), last)))
    if start < first and start + datetime.timedelta(days=7) <= last:
        start += datetime.timedelta(days=7)
    found = my_sessions(user, start, revision.item.area.scope.batch_id)["sessions"]
    lines = []
    for s in found:
        begin = datetime.datetime.fromisoformat(s["starts"]).astimezone(zone())
        end = datetime.datetime.fromisoformat(s["ends"]).astimezone(zone())
        lines.append(
            f"{begin:%a %d %b} {begin:%H:%M}–{end:%H:%M} · {class_title(s['subject'], s['kind'])} · "
            f"{', '.join(s['rooms']) or 'room to be announced'}"
        )
    return lines

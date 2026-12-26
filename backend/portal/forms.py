from datetime import date
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Min, Q
from django.utils import timezone
from . import audiences
from .access import audit, lock_portal, require
from .account_recovery import allowed
from .dates import BORN, sensible
from .models import Submission, SubmissionRevision, Upload, FormVersion

LARGEST = 1e15  # beyond this a number loses digits, and a report cannot add it up
LONGEST = 10000  # characters of one written answer
CHANGES = 30  # times that one person may change the answers to one form in a day, after the first send
FIELD_TYPES = {"text", "textarea", "number", "date", "select", "radio", "checkbox", "multi", "upload"}


def repeated(words):
    """The first of these that says the same as an earlier one, whatever its spaces and capitals."""
    seen = set()
    for text in words:
        plain = " ".join(text.split()).casefold()
        if plain in seen:
            return text.strip()
        seen.add(plain)
    return ""


def validate_schema(schema):
    """The questions as they are saved: without spaces around a name or choice, and without empty choices."""
    if (
        not isinstance(schema, dict)
        or set(schema) != {"fields"}
        or not isinstance(schema["fields"], list)
        or not 1 <= len(schema["fields"]) <= 50
    ):
        raise ValidationError("A form requires 1–50 fields.")
    ids, fields = set(), []
    for place, field in enumerate(schema["fields"], 1):
        if not isinstance(field, dict) or set(field) - {"id", "type", "label", "required", "options"}:
            raise ValidationError("Unsupported field configuration.")
        if field.get("type") not in FIELD_TYPES or not isinstance(field.get("label"), str):
            raise ValidationError("Invalid field type or label.")
        field = {**field, "label": field["label"].strip()}
        if not field["label"]:
            raise ValidationError(f"Question {place} has no name.")
        if len(field["label"]) > 200:
            raise ValidationError(f"The name of question {place} is longer than 200 characters.")
        ident = field.get("id")
        if not isinstance(ident, str) or not ident.isidentifier() or ident in ids or len(ident) > 80:
            raise ValidationError("Field IDs must be unique identifiers.")
        ids.add(ident)
        if not isinstance(field.get("required", False), bool):
            raise ValidationError("Required must be a boolean.")
        if field["type"] in {"select", "radio", "multi"}:
            options = field.get("options")
            if not isinstance(options, list) or any(not isinstance(x, str) for x in options):
                raise ValidationError(f"“{field['label']}” needs 2 to 30 different options.")
            # A browser shows many spaces as one, so that is what a student reads and sends.
            options = field["options"] = [" ".join(x.split()) for x in options if x.strip()]
            if any(len(x) > 200 for x in options):
                raise ValidationError(f"An option of “{field['label']}” is longer than 200 characters.")
            if not 2 <= len(options) <= 30 or repeated(options):
                raise ValidationError(f"“{field['label']}” needs 2 to 30 different options.")
        fields.append(field)
    if again := repeated(field["label"] for field in fields):
        raise ValidationError(f"Two questions are called “{again}”. Give each one its own name.")
    return {"fields": fields}


@transaction.atomic
def publish(user, version):
    """Send a version to its students. Older drafts go, because nobody could publish them any more."""
    lock_portal()
    version = FormVersion.objects.select_for_update().select_related("form__area").get(pk=version.pk)
    require(user, "form.manage", version.form.area)
    if version.published:
        return
    if version.form.versions.filter(published=True, number__gt=version.number).exists():
        raise ValidationError(
            "A newer version of this form is already published, so students would not see this one. "
            "Delete this draft."
        )
    if version.deadline <= timezone.now():
        raise ValidationError("Choose a future deadline.")
    audiences.check_current(version.form.audience_keys)
    version.audience.set(audiences.recipients(version.form.audience_keys).keys())
    version.published = True
    version.save()
    audit(user, "form.publish", version.pk)
    for draft in version.form.versions.filter(published=False, number__lt=version.number):
        _delete(user, draft)


@transaction.atomic
def delete_draft(user, version):
    """Delete a version that was never published, and the form itself if it has no other version."""
    lock_portal()
    version = FormVersion.objects.select_for_update().select_related("form__area").get(pk=version.pk)
    require(user, "form.manage", version.form.area)
    if version.published:
        raise ValidationError("This form is published, so it cannot be deleted.")
    form = version.form
    _delete(user, version)
    if not form.versions.exists():
        form.delete()


def _delete(user, version):
    details = {"form": version.form_id, "number": version.number, "title": version.title}
    target = version.pk
    version.delete()
    audit(user, "form.delete", target, "", details)


def is_empty(field, value):
    """Whether this question was left without an answer. Spaces are none."""
    if isinstance(value, str):
        return not value.strip()
    return value is None or value == [] or (field["type"] == "checkbox" and value is False)


def validate_answers(version, data, user):
    if not isinstance(data, dict) or set(data) - {f["id"] for f in version.schema["fields"]}:
        raise ValidationError("Unexpected response fields.")
    for f in version.schema["fields"]:
        value = data.get(f["id"])
        if is_empty(f, value):
            if f.get("required"):
                raise ValidationError(f"{f['label']} is required.")
            continue
        kind = f["type"]
        valid = True
        if kind in {"text", "textarea"}:
            valid = isinstance(value, str)
            if valid and len(value) > LONGEST:
                raise ValidationError(f"{f['label']}: write {LONGEST:,} characters at most.")
        elif kind == "number":
            valid = type(value) in {int, float} and value == value
            if valid and abs(value) > LARGEST:
                raise ValidationError(f"{f['label']}: this number is too large.")
        elif kind == "date":
            try:
                sensible(date.fromisoformat(value), BORN)
            except (TypeError, ValueError):
                valid = False
            except ValidationError as error:
                raise ValidationError(f"{f['label']}: {error.message}") from None
        elif kind in {"select", "radio"}:
            valid = isinstance(value, str) and value in f["options"]
        elif kind == "multi":
            valid = (
                isinstance(value, list)
                and all(isinstance(x, str) and x in f["options"] for x in value)
                and len(value) == len(set(value))
            )
        elif kind == "checkbox":
            valid = isinstance(value, bool)
        elif kind == "upload":
            valid = (
                isinstance(value, str)
                and Upload.objects.filter(
                    Q(submission=None) | Q(submission__user=user, submission__version=version),
                    pk=value,
                    owner=user,
                    form_version=version,
                    scan="clean",
                ).exists()
            )
        if not valid:
            if kind == "upload":
                raise ValidationError(
                    f"{f['label']}: choose your file and wait for its scan to pass before submitting."
                )
            raise ValidationError(f"Invalid answer for {f['label']}.")
    return data


def latest(submissions):
    """The answers that count of each submission, with when it was first and last sent."""
    saved = SubmissionRevision.objects.filter(submission__in=submissions)
    first = dict(saved.values_list("submission").annotate(Min("at")))
    return [
        {**row, "first": first[row["submission_id"]]}
        for row in saved.order_by("submission", "-at", "-pk")
        .distinct("submission")
        .values("submission_id", "submission__user_id", "submission__version_id", "at", "data")
    ]


def _check(user, version, data, seen):
    """What this person sent before, if anything, and whether these very answers count already.

    Refuses answers that cannot be saved now, or that would replace some this page never showed.
    """
    previous = Submission.objects.filter(version=version, user=user).first()
    sent = latest([previous])[0] if previous else None
    # Sent again, such as after a lost reply. They are saved, so nothing can refuse them any more.
    if sent and sent["data"] == data:
        return previous, True
    if (
        not version.published
        or version.deadline <= timezone.now()
        or not version.audience.filter(pk=user.pk).exists()
    ):
        raise ValidationError("This form is closed or you are outside its audience.")
    if version.replaced:
        raise ValidationError("This version was replaced. Open the current form.")
    validate_answers(version, data, user)
    if previous and not version.editable:
        raise ValidationError(
            "You sent this form already, and it does not allow changes. "
            "Load the page again to see what you sent."
        )
    if seen is not None and seen != (sent["at"].isoformat() if sent else ""):
        raise ValidationError(
            "You sent other answers after you opened this form here, maybe on another device. "
            "Load the page again to see them."
        )
    return previous, False


def submit(user, version, data, seen=None):
    """Save the answers. `seen` is when the answers on the person's screen were sent, or "" for none."""
    from .files import verified_bytes

    previous, saved = _check(user, version, data, seen)
    if saved:
        return previous
    # Every send that gets this far counts, also a first one: it reads the files from the storage.
    if not allowed("form-changes", f"{user.pk}:{version.pk}", CHANGES + 1, 86400):
        raise ValidationError("You sent these answers many times today. Try again tomorrow.")
    files = [data[f["id"]] for f in version.schema["fields"] if f["type"] == "upload" and data.get(f["id"])]
    # Before the lock of the portal, because storage can take many seconds and everybody would wait.
    for upload in Upload.objects.filter(pk__in=files):
        verified_bytes(upload)
    with transaction.atomic():
        lock_portal()
        version = FormVersion.objects.get(pk=version.pk)
        previous, saved = _check(user, version, data, seen)
        if saved:
            return previous
        submission = previous or Submission.objects.create(version=version, user=user)
        SubmissionRevision.objects.create(submission=submission, data=data)
        Upload.objects.filter(pk__in=files, owner=user).update(submission=submission)
    return submission

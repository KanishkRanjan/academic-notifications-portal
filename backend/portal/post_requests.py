"""What a post asks its recipients to do, and who has done it.

A version can ask for any of these, at most one of each: open its link or its attached file, confirm
that it was read, reply to one question, and fill in a form or a poll. They are fields of the version,
so changing them needs a new version, and they count towards its approval.

The post's deadline applies to everything except a form or poll, which keeps its own. A form or poll
also keeps its own privacy: `Asks` leaves it out for staff who may not see who finished it, so every
status, total and filter built on it stays silent about that. Nobody is told when someone voted.
"""

from dataclasses import dataclass
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import BooleanField, Case, Exists, F, Min, OuterRef, Q, Value, When
from django.utils import timezone

from . import access
from .forms import repeated
from .models import (
    ContentItem,
    Form,
    FormVersion,
    Participation,
    Poll,
    Recipient,
    Reply,
    Submission,
)

KINDS = ("link", "file", "confirm", "reply", "form", "poll")
OWN = ("link", "file", "confirm", "reply")  # answered on the post itself, under its deadline
QUESTION_LENGTH, REPLY_LENGTH, OPTION_LENGTH, MAX_OPTIONS = 300, 500, 100, 10
MAY_SEE = {"form": ("form.responses",), "poll": ("poll.participation",)}
MAY_EXPORT = {"form": ("form.responses", "form.export"), "poll": ("poll.participation", "poll.export")}


def asked(revision):
    """Every kind of request this version makes, in the order students see them."""
    wanted = {
        "link": revision.open_link,
        "file": revision.open_file,
        "confirm": revision.acknowledgement,
        "reply": bool(revision.question),
        "form": revision.form_id is not None,
        "poll": revision.poll_id is not None,
    }
    return [kind for kind in KINDS if wanted[kind]]


def link(revision):
    """The link students are asked to open: the action, or the first one listed."""
    return revision.action_url or (revision.links[0] if revision.links else "")


# --- writing a request ---------------------------------------------------------------------------


def current_versions(form_ids):
    """The version of each form that can be answered now or was last, by form."""
    return {
        version.form_id: version
        for version in FormVersion.objects.filter(form__in=form_ids, published=True)
        .select_related("form")
        .order_by("form_id", "-number")
        .distinct("form_id")
    }


def _title(version):
    return version.title or version.form.title


def available(actor, keys):
    """Open forms and polls for exactly this audience that this person already works with."""
    wanted, now, resolver = sorted(set(keys)), timezone.now(), access.Resolver(actor)

    def usable(record, kind):
        return sorted(set(record.audience_keys)) == wanted and any(
            resolver.allows(capability, record.area) for capability in (f"{kind}.manage", *MAY_SEE[kind])
        )

    areas = ("area__scope__batch", "area__scope__offering", "area__category")
    found = {f.pk for f in Form.objects.select_related(*areas) if usable(f, "form")}
    versions = [v for v in current_versions(found).values() if v.deadline > now]
    open_polls = Poll.objects.filter(opened=True, deadline__gt=now).select_related(*areas)
    return {
        "forms": [
            {"id": v.form_id, "title": _title(v), "deadline": v.deadline.isoformat()}
            for v in sorted(versions, key=lambda v: v.deadline)
        ],
        "polls": [
            {"id": p.pk, "title": p.title, "deadline": p.deadline.isoformat()}
            for p in open_polls.order_by("deadline", "pk")
            if usable(p, "poll")
        ],
    }


def clean(actor, data, keys, has_link, kept=None):
    """The checked request fields for a version.

    The form or poll that the version `kept` asks for stays allowed, so that someone who does not work
    with it can still correct the text around it.
    """
    values = {
        "acknowledgement": data.get("acknowledgement", False),
        "open_link": data.get("open_link", False),
        "open_file": data.get("open_file", False),
    }
    if any(type(value) is not bool for value in values.values()):
        raise ValidationError("Flags must be boolean.")
    question, options = data.get("question", ""), data.get("options", [])
    if not isinstance(question, str) or len(question.strip()) > QUESTION_LENGTH:
        raise ValidationError(f"Ask one question of up to {QUESTION_LENGTH} characters.")
    if (
        not isinstance(options, list)
        or any(not isinstance(o, str) or not o.strip() or len(o.strip()) > OPTION_LENGTH for o in options)
        or repeated(options)
        or (options and not 2 <= len(options) <= MAX_OPTIONS)
    ):
        raise ValidationError(
            f"Offer 2 to {MAX_OPTIONS} different options of up to {OPTION_LENGTH} characters, or none."
        )
    if options and not question.strip():
        raise ValidationError("Write the question these options answer.")
    values["question"], values["options"] = question.strip(), [o.strip() for o in options]
    if values["open_link"] and values["open_file"]:
        raise ValidationError("Ask students to open the link or the file, not both.")
    if values["open_link"] and not has_link:
        raise ValidationError("Add the link that students should open.")
    chosen = {kind: data.get(f"{kind}_id") for kind in ("form", "poll")}
    if chosen["form"] is not None and chosen["poll"] is not None:
        raise ValidationError("Choose one form or poll.")
    if any(value is not None for value in chosen.values()):
        choices = available(actor, keys)
        for kind, value in chosen.items():
            if value is not None and value == getattr(kept, f"{kind}_id", None):
                continue
            if value is not None and (
                type(value) is not int or value not in {row["id"] for row in choices[f"{kind}s"]}
            ):
                raise ValidationError(f"Choose an open {kind} that was published for the same audience.")
    return {**values, "form_id": chosen["form"], "poll_id": chosen["poll"]}


def fingerprint(revision):
    """The requests an approval covers. Empty when nothing beyond a confirmation is asked."""
    value = {}
    if revision.question:
        value["question"] = [revision.question, *revision.options]
    for field in ("form_id", "poll_id", "open_link", "open_file"):
        if getattr(revision, field):
            value[field] = getattr(revision, field)
    return value


def check_ready(revision):
    """Refuse to send out a request that students could not act on."""
    from .publishing import operative

    if revision.open_file and not revision.attachments.filter(removed_at=None).exists():
        raise ValidationError("Attach the file that students should open.")
    if revision.open_link and not link(revision):
        raise ValidationError("Add the link that students should open.")
    now = timezone.now()
    shown = max(now, revision.effective_at or now)
    if revision.deadline and revision.deadline <= shown:
        # A correction may repeat the deadline that students already had.
        current = operative(revision.item)
        if not current or current.deadline != revision.deadline:
            raise ValidationError("The deadline is over before students could see this. Choose a later one.")
    for kind, record in (
        ("form", current_versions([revision.form_id]).get(revision.form_id)),
        ("poll", revision.poll),
    ):
        if getattr(revision, f"{kind}_id") and (record is None or record.deadline <= shown):
            raise ValidationError(f"The {kind} closes before students could answer it. Choose another one.")


# --- doing what was asked ------------------------------------------------------------------------


def _obligation(user, revision, kind):
    """The recipient record to change, locked, once everything about the request still holds."""
    from .publishing import operative

    access.lock_portal()
    item = ContentItem.objects.select_for_update().get(pk=revision.item_id)
    current = operative(item)
    if item.withdrawn or revision.state != "published" or not current or current.pk != revision.pk:
        raise ValidationError("This post was replaced or withdrawn. Open the current version.")
    if kind not in asked(revision):
        raise ValidationError("This post does not ask for that.")
    recipient = Recipient.objects.select_for_update().filter(revision=revision, user=user).first()
    if not recipient:
        raise ValidationError("This post was not sent to you.")
    if recipient.exempt_reason:
        raise ValidationError("You are excused from this post.")
    return recipient


def deadline(revision, recipient):
    """The post's deadline for this recipient. One that passed before they joined is not theirs."""
    if recipient.added_at and revision.deadline and revision.deadline <= recipient.added_at:
        return None
    return revision.deadline


# The same rule in SQL, on recipients.
NOT_THEIRS = Q(added_at__gte=F("revision__deadline"))


def opened(user, revision):
    """Record that this person opened a version they could see. Those it replaced are then read too."""
    from .publishing import after

    now = timezone.now()
    mine = Recipient.objects.filter(
        user=user,
        revision__item=revision.item_id,
        revision__state="published",
        revision__effective_at__lte=now,
    ).exclude(after(revision, prefix="revision__"))
    mine.update(read_at=now)
    mine.filter(revision=revision, opened_at=None).update(opened_at=now)


STAMPS = {"confirm": "acknowledged_at", "link": "link_opened_at", "file": "file_opened_at"}


@transaction.atomic
def stamp(user, revision, kind):
    """Record a confirmation, or that the link or file was opened. The first time is kept."""
    recipient, field = _obligation(user, revision, kind), STAMPS[kind]
    if not getattr(recipient, field):
        setattr(recipient, field, timezone.now())
        recipient.save(update_fields=[field])
    return recipient


@transaction.atomic
def reply(user, revision, data):
    """Answer the post's question. A reply can be corrected until the deadline, and sent late once."""
    recipient, now = _obligation(user, revision, "reply"), timezone.now()
    choice, text = None, ""
    if revision.options:
        choice = data.get("choice")
        if type(choice) is not int or not 0 <= choice < len(revision.options):
            raise ValidationError("Choose one of the options.")
    else:
        text = data.get("text")
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > REPLY_LENGTH:
            raise ValidationError(f"Write a reply of up to {REPLY_LENGTH} characters.")
        text = text.strip()
    previous = Reply.objects.filter(recipient=recipient).first()
    if previous is None:
        return Reply.objects.create(recipient=recipient, choice=choice, text=text, at=now)
    if (previous.choice, previous.text) == (choice, text):
        return previous
    due = deadline(revision, recipient)
    if due and due <= now:
        raise ValidationError("The deadline has passed, so your reply can no longer be changed.")
    previous.choice, previous.text, previous.changed_at = choice, text, now
    previous.save(update_fields=["choice", "text", "changed_at"])
    return previous


# --- who has done it -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One request, for one recipient."""

    kind: str
    due: datetime | None
    done: bool
    at: datetime | None  # never known for a poll
    now: datetime

    @property
    def closed(self):
        """A form or poll that can no longer be answered. Everything else can still be done late."""
        return self.kind not in OWN and self.due <= self.now

    @property
    def late(self):
        if self.due is None:
            return False
        return self.at is not None and self.at > self.due if self.done else self.due < self.now


class Asks:
    """The requests of these versions, limited to those one person may see.

    `annotate` answers in SQL for totals over many posts, `load` and `steps` in Python for the people
    in one list. The tests compare the two for every state.
    """

    def __init__(self, revisions, now, resolver=None, needs=MAY_SEE):
        self.now, self.revisions = now, {r.pk: r for r in revisions}
        areas = ("area__scope__batch", "area__scope__offering", "area__category")
        records = {
            "form": Form.objects.select_related(*areas).in_bulk({r.form_id for r in revisions if r.form_id}),
            "poll": Poll.objects.select_related(*areas).in_bulk({r.poll_id for r in revisions if r.poll_id}),
        }
        if resolver:
            for kind, found in records.items():
                records[kind] = {
                    pk: record
                    for pk, record in found.items()
                    if all(resolver.allows(capability, record.area) for capability in needs[kind])
                }
        self.polls = records["poll"]
        self.versions = current_versions(records["form"]) if records["form"] else {}
        self.progress, self.replies = {}, {}

    def kinds(self, revision):
        """What this version asks for, as far as this person may know who did it."""
        return [
            kind
            for kind in asked(revision)
            if kind in OWN
            or (kind == "form" and revision.form_id in self.versions)
            or (kind == "poll" and revision.poll_id in self.polls)
        ]

    def hidden(self, revision):
        return [kind for kind in asked(revision) if kind not in self.kinds(revision)]

    def due(self, revision, kind):
        if kind == "form":
            return self.versions[revision.form_id].deadline
        return self.polls[revision.poll_id].deadline if kind == "poll" else revision.deadline

    def title(self, revision, kind):
        if kind == "form":
            return _title(self.versions[revision.form_id])
        return self.polls[revision.poll_id].title if kind == "poll" else ""

    # In SQL

    def annotate(self, recipients):
        """Add `asks`, `left`, `left_open` and `left_late` to recipients of these versions."""
        user, form, poll = OuterRef("user"), OuterRef("revision__form"), OuterRef("revision__poll")
        versions = [v.pk for v in self.versions.values()]
        flags = {
            "asked_form": Exists(
                FormVersion.audience.through.objects.filter(
                    formversion__in=versions, formversion__form=form, user=user
                )
            )
            if versions
            else Value(False),
            "did_form": Exists(Submission.objects.filter(version__in=versions, version__form=form, user=user))
            if versions
            else Value(False),
            "asked_poll": Exists(
                Poll.audience.through.objects.filter(poll__in=list(self.polls), poll=poll, user=user)
            )
            if self.polls
            else Value(False),
            "did_poll": Exists(Participation.objects.filter(poll__in=list(self.polls), poll=poll, user=user))
            if self.polls
            else Value(False),
        }
        closed = Q(revision__form__in=[k for k, v in self.versions.items() if v.deadline <= self.now] or [0])
        ended = Q(revision__poll__in=[k for k, p in self.polls.items() if p.deadline <= self.now] or [0])
        own = self.left(OWN)
        late = Q(revision__deadline__lt=self.now) & (Q(added_at=None) | ~NOT_THEIRS)
        form, poll = self.left(["form"]), self.left(["poll"])

        def when(condition):
            return Case(When(condition, Value(True)), default=Value(False), output_field=BooleanField())

        return recipients.annotate(**flags).annotate(
            asks=when(
                Q(revision__open_link=True)
                | Q(revision__open_file=True)
                | Q(revision__acknowledgement=True)
                | Q(revision__question__gt="")
                | Q(asked_form=True)
                | Q(asked_poll=True)
            ),
            left=when(own | form | poll),
            left_open=when(own | (form & ~closed) | (poll & ~ended)),
            left_late=when((own & late) | (form & closed) | (poll & ended)),
        )

    @staticmethod
    def left(kinds):
        """Annotated recipients who still have to do one of these, excused or not."""
        found = Q()
        for kind in kinds:
            found |= {
                "link": Q(revision__open_link=True, link_opened_at=None),
                "file": Q(revision__open_file=True, file_opened_at=None),
                "confirm": Q(revision__acknowledgement=True, acknowledged_at=None),
                "reply": Q(revision__question__gt="", reply=None),
                "form": Q(asked_form=True, did_form=False),
                "poll": Q(asked_poll=True, did_poll=False),
            }[kind]
        return found

    # In Python

    def load(self, recipients):
        """Work out every step for these recipients, with a fixed number of queries."""
        recipients = list(recipients)
        users = {r.user_id for r in recipients}
        self.replies.update({r.recipient_id: r for r in Reply.objects.filter(recipient__in=recipients)})
        versions = [v.pk for v in self.versions.values()]
        may_fill = set(
            FormVersion.audience.through.objects.filter(formversion__in=versions, user__in=users).values_list(
                "formversion_id", "user_id"
            )
        )
        filled = {
            (version, user): at
            for version, user, at in Submission.objects.filter(version__in=versions, user__in=users)
            .annotate(first=Min("revisions__at"))
            .values_list("version_id", "user_id", "first")
        }
        polls = list(self.polls)
        may_vote = set(
            Poll.audience.through.objects.filter(poll__in=polls, user__in=users).values_list(
                "poll_id", "user_id"
            )
        )
        voted = set(
            Participation.objects.filter(poll__in=polls, user__in=users).values_list("poll_id", "user_id")
        )
        for r in recipients:
            revision, steps = self.revisions[r.revision_id], []
            for kind in self.kinds(revision):
                if kind in STAMPS:
                    at = getattr(r, STAMPS[kind])
                    done = at is not None
                elif kind == "reply":
                    at = self.replies[r.pk].at if r.pk in self.replies else None
                    done = at is not None
                elif kind == "form":
                    key = (self.versions[revision.form_id].pk, r.user_id)
                    if key not in may_fill:
                        continue  # joined after the form opened, so it cannot be asked of them
                    at, done = filled.get(key), key in filled
                else:
                    key = (revision.poll_id, r.user_id)
                    if key not in may_vote:
                        continue
                    at, done = None, key in voted
                due = deadline(revision, r) if kind in OWN else self.due(revision, kind)
                steps.append(Step(kind, due, done, at, self.now))
            self.progress[r.pk] = steps
        return self

    def steps(self, recipient):
        return self.progress[recipient.pk]

    def left_open(self, recipient):
        """Whether this recipient can still do something about the post."""
        steps = self.steps(recipient)
        return any(not s.done and not s.closed for s in steps) if steps else not recipient.opened_at

    def groups(self, recipient):
        """Every list this recipient belongs to. Everyone is in one of done, missing and excused."""
        steps = self.steps(recipient)
        left = [s for s in steps if not s.done]
        if steps and not left or not steps and recipient.opened_at:
            return ["done", *(["late"] if any(s.late for s in steps) else [])]
        if recipient.exempt_reason:
            return ["excused"]
        return [
            "missing",
            "opened_not_done" if recipient.opened_at else "not_opened",
            *(["late"] if any(s.late for s in left) else []),
            *(f"todo_{s.kind}" for s in left),
        ]

    def done_at(self, recipient):
        """When the last thing was done. Unknown once a poll is part of it."""
        steps = self.steps(recipient)
        if not steps or any(s.at is None for s in steps):
            return None
        return max(s.at for s in steps)


# --- for the reader ------------------------------------------------------------------------------


def _public(revision, kind):
    return {
        "kind": kind,
        "question": revision.question if kind == "reply" else "",
        "options": revision.options if kind == "reply" else [],
        "url": link(revision) if kind == "link" else "",
        "title": "",
        "target": None,
        "due": revision.deadline.isoformat() if kind in OWN and revision.deadline else None,
        "done": False,
        "at": None,
        "late": False,
        "closed": False,
        "reply": None,
    }


def for_reader(revisions, records, now):
    """What each post asks, with the signed-in recipient's own progress and nobody else's.

    Other readers see the request itself, but not which form or poll it is about.
    """
    asking = [r for r in revisions if asked(r)]
    if not asking:
        return {}
    asks = Asks(asking, now)
    mine = [records[r.pk] for r in asking if r.pk in records]
    if mine:
        asks.load(mine)
    found = {}
    for revision in asking:
        record = records.get(revision.pk)
        if record is None:
            found[revision.pk] = [_public(revision, kind) for kind in asked(revision)]
            continue
        rows = []
        for step in asks.steps(record):
            answer = asks.replies.get(record.pk) if step.kind == "reply" else None
            rows.append(
                {
                    **_public(revision, step.kind),
                    "title": asks.title(revision, step.kind),
                    "target": {
                        "form": asks.versions[revision.form_id].pk if step.kind == "form" else None,
                        "poll": revision.poll_id,
                    }.get(step.kind),
                    "due": step.due.isoformat() if step.due else None,
                    "done": step.done,
                    "at": step.at.isoformat() if step.at else None,
                    "late": step.late,
                    "closed": step.closed,
                    "reply": {"choice": answer.choice, "text": answer.text} if answer else None,
                }
            )
        found[revision.pk] = rows
    return found


def repeated_asks(revision, now):
    """The request fields for a version that corrects this one and is told, without what is over."""
    from . import files

    values = for_editor([revision], now)[revision.pk]
    del values["target_title"]
    values["open_file"] = revision.open_file and bool(files.kept_files(revision))
    asks = Asks([revision], now)
    for kind in ("form", "poll"):
        if values[f"{kind}_id"] and asks.due(revision, kind) <= now:
            values[f"{kind}_id"] = None
    ahead = revision.deadline and revision.deadline > now
    return {**values, "deadline": revision.deadline if ahead else None}


def for_editor(revisions, now):
    """The request fields as staff wrote them, to review or to start a new version from."""
    asks = Asks([r for r in revisions if asked(r)], now)
    return {
        revision.pk: {
            **{
                field: getattr(revision, field)
                for field in (
                    "acknowledgement",
                    "question",
                    "options",
                    "form_id",
                    "poll_id",
                    "open_link",
                    "open_file",
                )
            },
            "target_title": next(
                (asks.title(revision, k) for k in asked(revision) if k in ("form", "poll")), ""
            ),
        }
        for revision in revisions
    }

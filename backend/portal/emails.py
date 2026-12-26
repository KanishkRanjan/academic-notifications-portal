"""What the portal's emails say.

Plain text and few words: one short line, what to do and until when, and the address where to do it.
The rest is read in the portal.
"""

import re
import textwrap
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from . import documents, post_requests, reports
from .models import Recipient, Reminder

# What is left to do, and what a reminder says about it.
STEPS = {
    "link": ("Open the link", "You have not opened the link yet."),
    "file": ("Open the file", "You have not opened the file yet."),
    "confirm": ("Read and confirm", "You have not confirmed that you read this."),
    "reply": ("Reply", "You have not replied yet."),
    "form": ("Fill in the form", "You have not filled in the form yet."),
    "poll": ("Answer the poll", "You have not answered the poll yet."),
}


def address(path=""):
    return settings.ACCOUNT_PUBLIC_ORIGIN.rstrip("/") + path


def when(moment):
    """ "Tue 29 Dec, 18:00", with the year only when it is another one."""
    local = moment.astimezone(reports.zone())
    year = "" if local.year == timezone.localtime(timezone=reports.zone()).year else f" {local.year}"
    return f"{local:%a} {local.day} {local:%b}{year}, {local:%H:%M}"


def opening(body):
    """The start of a message without its headings, list marks and links."""
    # One line needs no more. Searching a long text of only line breaks or brackets takes seconds.
    text = re.sub(r"^\s*#+\s.*$", "", body[:4000], flags=re.M)
    # An address may have brackets of its own.
    text = re.sub(r"\[([^\]]+)\]\((?:[^()\s]|\([^()\s]*\)|\()*\)", r"\1", text)
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.M)
    return textwrap.shorten(text, 240, placeholder="…")


def _had(recipient, versions):
    """Whether this person could already read one of these versions before theirs."""
    revision = recipient.revision
    return versions.filter(
        state="published",
        recipients__user=recipient.user_id,
        number__lt=revision.number,
        effective_at__lt=reports.visible_from(revision),
    ).exists()


def line(recipient):
    """One line about a post. Only an announcement has a summary; the others have a summary of changes."""
    revision = recipient.revision
    summary = revision.summary.strip()
    if revision.item.kind == "general":
        return summary if summary and summary != revision.title.strip() else opening(revision.body)
    if _had(recipient, revision.item.revisions):
        # A quiet fix copies the time of the version that was told, whose email this still is. Its own
        # summary says only what was fixed.
        told = revision.item.revisions.filter(published_at=revision.published_at)
        if told.filter(number__lt=revision.number).exists():
            return f"This post has changed. It now says: {opening(revision.body) or summary}"
        return f"What changed: {summary}"
    return revision.description.strip() or opening(revision.body)


def todo(step):
    """ "Reply by Tue 29 Dec, 18:00", also when that has passed or there is no deadline."""
    words = STEPS[step.kind][0]
    if step.due is None:
        return words
    if step.due <= step.now:
        return f"{words}. It was due {when(step.due)}"
    return f"{words} by {when(step.due)}"


def _left(recipient, now):
    revision = recipient.revision
    if recipient.exempt_reason or not post_requests.asked(revision):
        return []
    asks = post_requests.Asks([revision], now).load([recipient])
    return [step for step in asks.steps(recipient) if not step.done and not step.closed]


def _where(recipient, left):
    """What to do, and the address of the post. It opens on its own page, whatever kind it is."""
    url = address(f"/?post={recipient.revision.item_id}")
    if len(left) == 1:
        return [f"{todo(left[0])}:\n{url}"]
    if left:
        return ["\n".join(f"- {todo(step)}" for step in left), f"Open it in Campus:\n{url}"]
    due = post_requests.deadline(recipient.revision, recipient)
    if due and not recipient.exempt_reason:
        return [f"Deadline: {when(due)}", f"Read it in Campus:\n{url}"]
    return [f"Read it in Campus:\n{url}"]


def _document(recipient):
    """A seating plan says only this student's seat, and a timetable where to see the classes."""
    revision = recipient.revision
    document = revision.documents.first() if revision.item.kind in {"exam", "timetable"} else None
    if document is None:
        return None
    changed = Recipient.objects.filter(
        user=recipient.user_id, revision__documents__in=documents._earlier(document)
    ).exists()
    if document.kind == "seating":
        seat = documents.seat_in(revision, recipient.user)
        if seat is None:
            own = "You do not have a seat in this plan any more."
        else:
            # "Column 2 · Seat 3" as "column 2, seat 3", but a seat called A12 keeps its name.
            place = re.sub(r"\b[A-Z][a-z]+\b", lambda word: word[0].lower(), seat.position)
            ends = timezone.localtime(seat.ends, reports.zone())
            own = f"Room {seat.room}, {place.replace(' · ', ', ')}\n{when(seat.starts)} to {ends:%H:%M}"
        corrected = document.revisions.filter(item=revision.item, number__lt=revision.number).exists()
        if corrected:
            news = [line(recipient)]  # Staff changed the words of the notice, not the plan.
        else:
            news = ["The seating plan has changed."] if changed and seat else []
        return [*news, own, f"See your exams:\n{address('/examinations')}"]
    note = document.context.get("note", "").strip()
    first = documents.span(document)[0]
    return [
        "Your timetable has changed." if changed else "Your timetable is ready.",
        *([f"It counts from {documents.spoken(first, True)}."] if first > documents.today() else []),
        *([note] if note else []),
        f"See your classes:\n{address('/class-card')}",
    ]


def _meeting(revision):
    """When the meeting is, or that it is called off and why."""
    found = revision.item.meeting
    url = f"Open it in Campus:\n{address(f'/meetings?meeting={found.pk}')}"
    if found.cancelled_at:
        return f"Cancelled: {found.title}", "\n\n".join(
            [f"The meeting on {when(found.starts)} is cancelled.", found.cancel_reason, url]
        )
    moved = revision.number > 1
    line = f"New time: {when(found.starts)}" if moved else when(found.starts)
    return f"New time: {found.title}" if moved else found.title, f"{line}\n\n{url}"


def post(recipient):
    """Subject and text for a student who gets this post."""
    revision = recipient.revision
    if revision.item.kind == "meeting":
        return _meeting(revision)
    parts = _document(recipient)
    if parts is None:
        parts = [line(recipient), *_where(recipient, _left(recipient, timezone.now()))]
    return revision.title, "\n\n".join(part for part in parts if part)


def reminder(row, prefix):
    """Subject and text of a queued reminder: the note staff wrote, or else what is missing."""
    recipient = row.recipient
    note = Reminder.objects.get(pk=int(row.reason.removeprefix(prefix))).note
    left = _left(recipient, timezone.now())
    if len(left) == 1:
        missing = STEPS[left[0].kind][1]
    else:
        missing = f"You still have {len(left)} things to do." if left else "You have not opened this yet."
    return (
        f"Reminder: {recipient.revision.title}",
        "\n\n".join([note or missing, *_where(recipient, left)]),
    )


def account(row, url):
    """Subject and text for an invitation, a forgotten password or a student's sign-in."""
    if row.purpose == "welcome":
        return "Sign in to Campus", f"Sign in with your college Google account:\n{address()}"
    if row.purpose == "recovery":
        return (
            "Connect your new Google account to Campus",
            f"Sign in with your new college Google account:\n{url}\n\n"
            f"The link works once, until {when(row.recovery.expires)}.",
        )
    minutes = timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT) // timedelta(minutes=1)
    invited = row.purpose == "invite"
    text = (
        f"Hello {row.user.first_name or row.user.username},\n\n"
        f"Choose {'your' if invited else 'a new'} password:\n{url}\n\n"
        f"Your username is {row.user.username}.\n"
        f"The link works once, for {minutes} minutes."
    )
    if invited:
        return "Set up your Campus account", text
    return "Reset your Campus password", f"{text}\nIf you did not ask for this, ignore this email."

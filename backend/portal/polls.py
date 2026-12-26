"""Voting, and correcting a poll that is still open."""

import hashlib
import json
from collections import Counter

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from . import audiences
from .access import audit, lock_portal, require
from .forms import repeated
from .models import AnonymousAnswer, IdentifiedAnswer, Participation, Poll


def version(poll):
    """Names what a voter reads: the question, the answers and whether the vote is anonymous."""
    shown = json.dumps([poll.title, poll.options, poll.mode])
    return hashlib.sha256(shown.encode()).hexdigest()[:16]


def clean(title, options, mode):
    if (
        mode not in {"identified", "anonymous"}
        or not isinstance(options, list)
        or not 2 <= len(options) <= 20
        or any(not isinstance(o, str) or not o.strip() for o in options)
        or repeated(options)
    ):
        raise ValidationError("Choose a mode and 2–20 different options.")
    if any(len(o.strip()) > 200 for o in options):
        raise ValidationError("An option is longer than 200 characters.")
    return {"title": title, "options": [o.strip() for o in options], "mode": mode}


def clean_deadline(deadline):
    if not deadline or deadline <= timezone.now():
        raise ValidationError("Choose a future deadline.")
    return deadline


@transaction.atomic
def create(user, words, deadline, audience, operation):
    """Open a poll. The same operation again, such as a second click, gives the poll it opened before."""
    lock_portal()
    chosen = audiences.plan(user, "poll", audience)
    details = {**words, "deadline": deadline, "audience_keys": chosen.keys, "author_id": user.pk}
    old = Poll.objects.filter(operation=operation).first()
    if old:
        if any(getattr(old, field) != value for field, value in details.items()):
            raise ValidationError("This operation was already used for different poll details.")
        return old
    poll = Poll.objects.create(
        **details,
        area=chosen.area,
        audience_label=chosen.label,
        opened=True,
        threshold=5,
        operation=operation,
    )
    poll.audience.set(audiences.recipients(chosen.keys).keys())
    audit(user, "poll.open", poll.pk)
    return poll


def _open_poll(user, poll):
    lock_portal()
    poll = Poll.objects.select_for_update().get(pk=poll.pk)
    require(user, "poll.manage", poll.area)
    if poll.deadline <= timezone.now():
        raise ValidationError("This poll is closed, and stays closed.")
    return poll


@transaction.atomic
def change(user, poll, deadline, words=None):
    """Correct an open poll. After the first vote only its deadline may change."""
    poll = _open_poll(user, poll)
    old = {"deadline": poll.deadline.isoformat()}
    if words is not None and words != {k: getattr(poll, k) for k in words}:
        if Participation.objects.filter(poll=poll).exists():
            raise ValidationError("Someone has already voted, so only the deadline can change.")
        old |= {k: getattr(poll, k) for k in words}
        for field, value in words.items():
            setattr(poll, field, value)
    poll.deadline = clean_deadline(deadline)
    poll.save()
    audit(user, "poll.change", poll.pk, details={"before": old})
    return poll


@transaction.atomic
def close(user, poll):
    poll = _open_poll(user, poll)
    before, poll.deadline = poll.deadline, timezone.now()
    poll.save(update_fields=["deadline"])
    audit(user, "poll.close", poll.pk, details={"deadline": before.isoformat()})
    return poll


@transaction.atomic
def vote(user, poll, choice, seen=None):
    """Record one vote. `seen` is the version on the voter's screen, which may have changed since."""
    lock_portal()
    poll = Poll.objects.get(pk=poll.pk)
    if not poll.opened or poll.deadline <= timezone.now() or not poll.audience.filter(pk=user.pk).exists():
        raise ValidationError("Poll closed or you are outside its audience.")
    if type(choice) is not int or not 0 <= choice < len(poll.options):
        raise ValidationError("Choose one available option.")
    if Participation.objects.filter(poll=poll, user=user).exists():
        raise ValidationError("You have already voted.")
    if seen is not None and seen != version(poll):
        raise ValidationError("This poll was corrected a moment ago. Load the page again before you vote.")
    participation = Participation.objects.create(poll=poll, user=user)
    if poll.mode == "identified":
        IdentifiedAnswer.objects.create(participation=participation, choice=choice)
    else:
        AnonymousAnswer.objects.create(poll=poll, choice=choice)


def aggregate(poll):
    return Tally([poll]).result(poll)


class Tally:
    """The votes of these polls, counted with a fixed number of queries."""

    def __init__(self, polls):
        self.votes, self.choices = Counter(), {}
        for pk, n in _count(Participation.objects.filter(poll__in=polls), "poll_id"):
            self.votes[pk] = n
        for answers, field in ((AnonymousAnswer, "poll"), (IdentifiedAnswer, "participation__poll")):
            for pk, choice, n in _count(answers.objects.filter(**{f"{field}__in": polls}), field, "choice"):
                self.choices.setdefault((answers, pk), {})[choice] = n

    def result(self, poll):
        """The result, or only the number of votes.

        An open anonymous poll shows no result to anybody: whoever reads it before and after one person
        voted would see what that person chose. A closed poll stays closed, so its result never moves.
        """
        count = self.votes[poll.pk]
        if poll.mode == "anonymous" and (count < poll.threshold or poll.deadline > timezone.now()):
            return {"total": count, "suppressed": True, "counts": []}
        answers = AnonymousAnswer if poll.mode == "anonymous" else IdentifiedAnswer
        values = self.choices.get((answers, poll.pk), {})
        return {
            "total": count,
            "suppressed": False,
            "counts": [values.get(i, 0) for i in range(len(poll.options))],
        }


def _count(rows, *fields):
    return rows.order_by().values_list(*fields).annotate(Count("pk"))

"""Policies for students who were not here when they were published.

Publication sends a post to the students of that moment. A policy stays in force, so a student who
joins later, comes back from leave or gets their account back is asked for the same as everyone else:
when they sign in, or by the daily job.
Moving to another batch is not joining, and still changes only what is published afterwards.
"""

from django.contrib.auth.models import User
from django.utils import timezone

from . import audiences, post_requests, reports
from .models import Audit, Membership, Preference, Recipient


class Presence:
    """When these students were current students, so that a post published then was sent to them."""

    def __init__(self, students):
        self.added, self.placed, self.switched = {}, {}, {}
        accounts = {}
        for pk, student, added in students.values_list("pk", "student", "date_joined"):
            self.added[pk], accounts[str(student)] = added, pk
        for pk, starts, ends in Membership.objects.filter(
            student__user__in=students, cancelled_at=None, status__in=["active", "repeat"]
        ).values_list("student__user", "starts", "ends"):
            self.placed.setdefault(pk, []).append((starts, ends))
        switches = Audit.objects.filter(action__in=["student.activate", "student.deactivate"])
        if len(accounts) == 1:
            switches = switches.filter(target__in=accounts)
        for target, action, at in switches.order_by("at", "pk").values_list("target", "action", "at"):
            if target in accounts:
                self.switched.setdefault(accounts[target], []).append((at, action))

    def at(self, pk, moment):
        if self.added[pk] > moment:
            return False
        # The first switch after this moment tells what the account was until then.
        after = next((action for at, action in self.switched.get(pk, ()) if at > moment), None)
        return after != "student.activate" and any(
            starts <= moment and (ends is None or ends > moment) for starts, ends in self.placed.get(pk, ())
        )


def ask(user=None):
    """Add this student, or every student, to the current policies published while they were away.

    Only policies that ask for something on the page itself count. A form or poll keeps the audience
    it opened with. No publication email goes out, so nobody starts with a pile of them.
    """
    now = timezone.now()
    policies = [
        revision
        for revision in reports.current_versions(now)
        if revision.item.kind == "policy" and set(post_requests.asked(revision)) & set(post_requests.OWN)
    ]
    if not policies:
        return 0
    students = User.objects.filter(is_active=True, student__isnull=False)
    if user is not None:
        students = students.filter(pk=user.pk)
    presence = Presence(students)
    have = set(
        Recipient.objects.filter(revision__in=policies, user__in=students).values_list(
            "revision_id", "user_id"
        )
    )
    rows = []
    for revision in policies:
        late = {
            pk
            for pk in presence.added
            if (revision.pk, pk) not in have and not presence.at(pk, revision.published_at)
        }
        if not late:
            continue
        hidden = set()
        if not reports.mandatory(revision):
            hidden = set(
                Preference.objects.filter(
                    category=revision.item.area.category_id, inbox=False, user__in=late
                ).values_list("user_id", flat=True)
            )
        rows += [
            Recipient(revision=revision, user_id=pk, batch_id=batch_id, inbox=pk not in hidden, added_at=now)
            for pk, batch_id in audiences.recipients(revision.item.audience_keys, now).items()
            if pk in late
        ]
    # Two sign-ins at once must not fail; the first one's rows stay.
    Recipient.objects.bulk_create(rows, ignore_conflicts=True, batch_size=1000)
    return len(rows)

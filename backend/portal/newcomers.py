"""Policies for students who joined after they were published.

Publication sends a post to the students of that moment. A policy stays in force, so a student who
joins later is asked for the same as everyone else: when they first sign in, or by the daily job.
Moving to another batch is not joining, and still changes only what is published afterwards.
"""

from django.contrib.auth.models import User
from django.db.models import Min, Q
from django.utils import timezone

from . import audiences, post_requests, reports
from .models import Preference, Recipient


def ask(user=None):
    """Add this student, or every student, to the current policies they joined too late for.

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
    # An account may be older than its first batch, or the other way round when a start is backdated.
    joined = {
        pk: max(added, first)
        for pk, added, first in students.annotate(
            first=Min("student__membership__starts", filter=Q(student__membership__cancelled_at=None))
        ).values_list("pk", "date_joined", "first")
        if first and first <= now
    }
    have = set(
        Recipient.objects.filter(revision__in=policies, user__in=joined).values_list("revision_id", "user_id")
    )
    rows = []
    for revision in policies:
        late = {
            pk for pk, at in joined.items() if at > revision.published_at and (revision.pk, pk) not in have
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

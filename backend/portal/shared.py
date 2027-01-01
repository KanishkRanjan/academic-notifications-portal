"""What everybody reads, worked out once for all of them and kept in the memory of each worker.

When a notice goes out, thousands of people open the portal within minutes, and all of them read the same
posts. Only what is the same for everybody belongs here. What one person may see, has done or still has to
do is read for that person each time.

Whatever staff change writes a line in the activity log, so a new line there makes the next reader work it
all out again. Posts that start by themselves are noticed by their time. Anything else, such as a change
made directly in the database, shows after settings.SHARED_SECONDS at the latest.
"""

import time
from collections import defaultdict
from threading import Lock

from django.conf import settings
from django.utils import timezone

from . import audiences, publishing
from .models import Audit, Revision


class Posts:
    """Every version that was published, of the posts that are not taken down. Nobody may change these."""

    def __init__(self):
        found = Revision.objects.filter(
            state="published", item__withdrawn=False, effective_at__isnull=False
        ).select_related(
            "item__area__scope__batch",
            "item__area__scope__offering",
            "item__area__category",
            "item__meeting",
            "author",
            "reminder_of",
        )
        self.versions = {revision.pk: revision for revision in found.order_by("item_id", "pk")}
        self.of_item = defaultdict(list)
        for revision in self.versions.values():
            self.of_item[revision.item_id].append(revision)
        for versions in self.of_item.values():
            versions.sort(key=publishing.place, reverse=True)
        self.lock, self.made = Lock(), {}

    def current(self, now=None):
        """The version of each post that counts now, by post. The same as `operative_revisions`."""
        now = now or timezone.now()
        found = {}
        for item, versions in self.of_item.items():
            for revision in versions:
                if revision.effective_at <= now:
                    found[item] = revision
                    break
        return found

    def once(self, name, make):
        """Something made from these posts that is the same for everybody."""
        with self.lock:
            if name not in self.made:
                self.made[name] = make(self)
            return self.made[name]


class Kept:
    """One value, made again when the activity log has a new line or the value is too old."""

    def __init__(self, make):
        self.make, self.lock = make, Lock()
        self.newest, self.until, self.value = None, 0, None

    def read(self):
        if not settings.SHARED_SECONDS:
            return self.make()
        # Looked up before the value is made, so a change in between makes the next reader try again.
        newest = Audit.objects.order_by("-pk").values_list("pk", flat=True).first()
        # Whoever comes while it is being made waits for it, and does not make it a second time.
        with self.lock:
            if self.value is None or self.newest != newest or time.monotonic() >= self.until:
                self.value = self.make()
                self.newest, self.until = newest, time.monotonic() + settings.SHARED_SECONDS
            return self.value


_posts, _audiences = Kept(Posts), Kept(audiences.reading_tree)


def posts():
    return _posts.read()


def reading_tree():
    return _audiences.read()

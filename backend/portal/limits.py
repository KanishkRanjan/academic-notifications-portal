"""How much one person, or one address, may ask of the portal. Everybody else keeps being answered.

Somebody signed in is counted as a person, because a whole college can share one address. Visitors are
counted by their address, so those limits are generous. The counts are in the memory of each worker: a
refusal costs next to nothing, and the true limit is up to the number of workers times the one below.
What has to be exact, such as wrong passwords, is counted in the database by `account_recovery.allowed`.
"""

import logging
import math
import time
from collections import Counter, OrderedDict
from threading import Lock

from django.conf import settings
from django.http import JsonResponse

from .account_recovery import client_address

log = logging.getLogger("portal.limits")
MOST = 20_000  # people and addresses remembered at a time; whoever asked longest ago is forgotten
GOOGLE = {"student-google/start", "student-google/redeem", "student-google/callback"}


class Allowance:
    """So many requests a minute for each key. A quarter of a minute's requests may come at once."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock = clock, Lock()
        self.left = OrderedDict()

    def wait(self, key, a_minute):
        """Count one request. Returns 0 when it may go on, or the seconds until the next one may."""
        most, now = max(10, a_minute / 4), self.clock()
        with self.lock:
            left, before = self.left.pop(key, (most, now))
            left = min(most, left + (now - before) * a_minute / 60)
            self.left[key] = (left - 1 if left >= 1 else left, now)
            if len(self.left) > MOST:
                self.left.popitem(last=False)
        return 0 if left >= 1 else math.ceil((1 - left) * 60 / a_minute)


def kind_of(request, person):
    """Which of settings.REQUEST_LIMITS counts this request."""
    route = request.path.removeprefix("/api/").strip("/")
    if route in GOOGLE:
        return "google"
    if person is None:
        return "visitor"
    if route.startswith("export/"):
        return "download"
    # Signing out always works, also right after too much was sent.
    return "read" if request.method in {"GET", "HEAD"} or route == "logout" else "save"


class LimitMiddleware:
    """Refuses a request before its message is read and before it reaches the portal's own code."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.allowance = Allowance()
        self.people = OrderedDict()
        self.downloading, self.lock = set(), Lock()
        self.refused, self.told = Counter(), -math.inf

    def __call__(self, request):
        # The gateway asks for this all the time, and so does a page that lost its connection.
        if request.path == "/api/health":
            return self.get_response(request)
        person = self.person(request)
        kind = kind_of(request, person)
        a_minute = settings.REQUEST_LIMITS.get(kind)
        if not a_minute:
            return self.get_response(request)
        by_address = kind in {"visitor", "google"}
        who = client_address(request) if by_address else person
        if seconds := self.allowance.wait((kind, who), a_minute):
            return self.refuse(kind, seconds, "Too many requests.")
        if kind != "download":
            return self.get_response(request)
        # A download can take a worker a while, so one person prepares one at a time.
        with self.lock:
            if who in self.downloading:
                return self.refuse(kind, 5, "Your last download is still being prepared.")
            self.downloading.add(who)
        try:
            return self.get_response(request)
        finally:
            with self.lock:
                self.downloading.discard(who)

    def person(self, request):
        """Whose request this is, or None for a visitor.

        Remembered for each session, so that refusing somebody does not even ask the database. This
        is only for counting: what a session may see is always looked up again.
        """
        session = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
        key = session and hash(session)
        with self.lock:
            if key in self.people:
                self.people.move_to_end(key)
                return self.people[key]
        person = request.user.pk if request.user.is_authenticated else None
        if key and person:
            with self.lock:
                self.people[key] = person
                if len(self.people) > MOST:
                    self.people.popitem(last=False)
        return person

    def refuse(self, kind, seconds, reason):
        self.note(kind)
        when = f"{seconds} second{'' if seconds == 1 else 's'}"
        response = JsonResponse({"detail": f"{reason} Try again in {when}."}, status=429)
        response["Retry-After"] = str(seconds)
        response["Cache-Control"] = "no-store"
        # Django would write a line for each one, and a flood would push everything else out of the log.
        response._has_been_logged = True
        return response

    def note(self, kind):
        """At most one line a minute, and never who it was: that could tell who answered a poll."""
        self.refused[kind] += 1
        now = time.monotonic()
        if now - self.told >= 60:
            self.told = now
            found = ", ".join(f"{name} {count}" for name, count in sorted(self.refused.items()))
            self.refused.clear()
            log.warning("Requests refused since the last line: %s", found)

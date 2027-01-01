"""How the portal holds up when one notice brings a whole college to it. Run it with scripts/load-check.

It fills a database of its own with an invented college, starts the web server with the settings of
deploy/backend.Dockerfile on this computer, and opens the portal as its students do. It measures this
computer, not the college's server: compare two runs on the same computer.
"""

import json
import os
import re
import secrets
import statistics
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from portal.models import (
    ContentItem,
    DocumentImport,
    Enrolment,
    FormVersion,
    Membership,
    Poll,
    Recipient,
    Revision,
    Student,
)

ROOT = Path(__file__).resolve().parents[4]
PORT = 8190
# What frontend/app/page.tsx asks for when a student opens a post from a notification. The lists are
# asked for together, and the rest (kept for reading offline) one after another, once in six hours.
LISTS = ("public/posts", "public/announcements", "public/audiences", "inbox", "forms", "polls")
OFFLINE = ("overview", "my-schedule", "meetings", "google/status", "preferences")
# One signed-in student asks for the most expensive page, 30 at a time, up to 300 times a second. The
# tenth of a second is the way to the server and back. Without it, this computer runs out of ports.
ABUSER = """
import collections, http.client, json, sys, threading, time
port, cookie, end = int(sys.argv[1]), sys.argv[2], time.monotonic() + float(sys.argv[3])
seen, headers = collections.Counter(), {"Host": "localhost", "Cookie": cookie, "X-Client-Address": "192.0.2.1"}
def ask():
    while time.monotonic() < end:
        try:
            link = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            link.request("GET", "/api/overview", headers=headers)
            answer = link.getresponse()
            answer.read()
            seen[str(answer.status)] += 1
            link.close()
        except (OSError, http.client.HTTPException):
            seen["0"] += 1
        time.sleep(0.1)
threads = [threading.Thread(target=ask) for _ in range(30)]
[t.start() for t in threads]
[t.join() for t in threads]
print(json.dumps(seen))
"""


class Command(BaseCommand):
    help = "Measure how the portal answers when a whole invented college opens it. Use scripts/load-check."

    def add_arguments(self, parser):
        parser.add_argument("--students", type=int, default=4000)
        parser.add_argument("--posts", type=int, default=500)
        parser.add_argument("--minutes", type=float, default=10, help="How fast they all open it.")
        parser.add_argument("--seconds", type=int, default=20, help="How long each part is measured.")
        parser.add_argument("--json", type=Path, help="Also write the results to this file.")

    def handle(self, *args, **options):
        database = connection.settings_dict
        if not settings.DEBUG or not database["NAME"].endswith("_load"):
            raise CommandError("This needs DEBUG=1 and a database whose name ends in _load.")
        if database["HOST"] not in {"localhost", "127.0.0.1", "::1", ""}:
            raise CommandError("This only runs against a database on this computer.")
        call_command("migrate", interactive=False, verbosity=0)
        if not ContentItem.objects.exists():
            self.stdout.write("Inventing a college. Only the first run does this.")
            call_command("seed_demo", no_credentials=True, verbosity=0)
            call_command("fill_demo", verbosity=0)
            with transaction.atomic():
                self.posts(options["posts"])
                self.people(options["students"])
            with connection.cursor() as cursor:
                cursor.execute("ANALYZE")
        size = f"{Student.objects.count()} students, {ContentItem.objects.count()} posts, "
        self.stdout.write(size + f"{Recipient.objects.count()} notices in inboxes")
        cookies = self.sign_in()
        post = self.newest_for_everybody()
        server = self.serve()
        try:
            results = self.measure(cookies, post, options)
        finally:
            server.terminate()
            server.wait(20)
        if options["json"]:
            options["json"].write_text(json.dumps(results, indent=2) + "\n")

    # --- the invented college ---------------------------------------------------------------------

    def posts(self, wanted):
        """Older copies of the demo's posts, for the same people."""
        imported = DocumentImport.revisions.through.objects.values("revision_id")
        models = list(
            Revision.objects.filter(
                state="published",
                item__withdrawn=False,
                item__kind__in=["general", "subject", "exam", "policy"],
            )
            .exclude(pk__in=imported)
            .select_related("item")
            .order_by("pk")
        )
        made = ContentItem.objects.count()
        pairs, turn = [], 0
        while made + len(pairs) < wanted:
            turn += 1
            for old in models[: wanted - made - len(pairs)]:
                item, revision = ContentItem.objects.get(pk=old.item_id), Revision.objects.get(pk=old.pk)
                item.pk = revision.pk = None
                item.save(force_insert=True)
                revision.item, revision.number, revision.base = item, 1, None
                revision.effective_at = old.effective_at - timedelta(days=5 * turn)
                revision.published_at = old.published_at and old.published_at - timedelta(days=5 * turn)
                revision.save(force_insert=True)
                pairs.append((old.pk, revision.pk))
        self.copy(Recipient, "revision_id", pairs)

    def people(self, wanted):
        """Every further student is a copy of an invented one: the same batch, posts, forms and polls."""
        templates = list(
            Student.objects.filter(user__is_active=True, membership__isnull=False)
            .select_related("user")
            .distinct()
            .order_by("pk")
        )
        count = max(0, wanted - Student.objects.count())
        old = [templates[i % len(templates)] for i in range(count)]
        users = User.objects.bulk_create(
            User(
                username=f"load-{i:05d}",
                email=f"load-{i:05d}@example.invalid",
                first_name=one.user.first_name,
                last_name=one.user.last_name,
                password="!" + secrets.token_hex(20),
            )
            for i, one in enumerate(old)
        )
        students = Student.objects.bulk_create(
            Student(user=user, registration=f"LOAD{i:05d}", admission_cohort_id=one.admission_cohort_id)
            for i, (user, one) in enumerate(zip(users, old))
        )
        as_users = [(one.user_id, user.pk) for one, user in zip(old, users)]
        as_students = [(one.pk, student.pk) for one, student in zip(old, students)]
        for model in (Membership, Enrolment):
            self.copy(model, "student_id", as_students)
        for model in (Recipient, FormVersion.audience.through, Poll.audience.through):
            self.copy(model, "user_id", as_users)

    @staticmethod
    def copy(model, column, pairs):
        """Copy the rows of each old id for its new one, inside the database."""
        columns = [f.column for f in model._meta.concrete_fields if not f.primary_key]
        chosen = ", ".join("pair.new" if name == column else f'kept."{name}"' for name in columns)
        names = ", ".join(f'"{name}"' for name in columns)
        with connection.cursor() as cursor:
            cursor.execute(
                f'INSERT INTO "{model._meta.db_table}" ({names}) SELECT {chosen} '
                f'FROM "{model._meta.db_table}" kept '
                f'JOIN unnest(%s::bigint[], %s::bigint[]) AS pair(old, new) ON kept."{column}" = pair.old',
                [[old for old, _ in pairs], [new for _, new in pairs]],
            )

    def sign_in(self):
        """A session for each student. Returns the cookies to send."""
        Session.objects.all().delete()
        store, until, rows = SessionStore(), timezone.now() + timedelta(days=1), []
        for user in User.objects.filter(username__startswith="load-").order_by("pk"):
            data = {
                SESSION_KEY: str(user.pk),
                BACKEND_SESSION_KEY: "django.contrib.auth.backends.ModelBackend",
                HASH_SESSION_KEY: user.get_session_auth_hash(),
                "portal_authentication": "google",
            }
            rows.append(
                Session(session_key=secrets.token_hex(16), session_data=store.encode(data), expire_date=until)
            )
        Session.objects.bulk_create(rows)
        return [f"sessionid={row.session_key}" for row in rows]

    @staticmethod
    def newest_for_everybody():
        """The notice that brings everybody here: the newest college-wide one."""
        return (
            Revision.objects.filter(
                state="published",
                item__kind="general",
                item__withdrawn=False,
                effective_at__lte=timezone.now(),
                item__area__scope__batch=None,
                item__area__scope__offering=None,
            )
            .order_by("-effective_at")
            .first()
        )

    # --- the server -------------------------------------------------------------------------------

    def serve(self):
        """The web server as the container starts it, but reachable only from this computer."""
        line = re.search(r'^CMD (\["gunicorn".*\])$', (ROOT / "deploy/backend.Dockerfile").read_text(), re.M)
        command = json.loads(line[1])
        command[command.index("--bind") + 1] = f"127.0.0.1:{PORT}"
        at = command.index("--worker-tmp-dir")
        del command[at : at + 2]
        log = (ROOT / ".runtime/load-check.log").open("w")
        environment = {
            **os.environ,
            "DEBUG": "0",
            "ALLOWED_HOSTS": "localhost",
            "SECURE_SSL_REDIRECT": "0",
            "TRUST_CLIENT_ADDRESS": "1",
            "OBJC_DISABLE_INITIALIZE_FORK_SAFETY": "YES",
        }
        server = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", *command[1:]],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=log,
        )
        for _ in range(100):
            if server.poll() is not None:
                raise CommandError("The server did not start. See .runtime/load-check.log.")
            if self.ask("health")[0] == 200:
                return server
            time.sleep(0.1)
        server.terminate()
        raise CommandError("The server does not answer. See .runtime/load-check.log.")

    @staticmethod
    def ask(path, cookie="", address="192.0.2.1", body=None):
        """One request. Returns its status (0 when nothing came back), its seconds and its size."""
        headers = {"Host": "localhost", "X-Client-Address": address, "Accept-Encoding": "identity"}
        if body is not None:
            token = "x" * 32
            cookie = f"{cookie}; csrftoken={token}"
            headers |= {"Content-Type": "application/json", "X-CSRFToken": token}
        if cookie:
            headers["Cookie"] = cookie
        started = time.monotonic()
        try:
            link = HTTPConnection("127.0.0.1", PORT, timeout=30)
            link.request("GET" if body is None else "POST", "/api/" + path, body, headers)
            response = link.getresponse()
            size = len(response.read())
            link.close()
            return response.status, time.monotonic() - started, size
        except (OSError, HTTPException):
            return 0, time.monotonic() - started, 0

    # --- the students -----------------------------------------------------------------------------

    def opening(self, pool, post, cookie, number, offline=True):
        """One student opens the notice. Returns every answer, and when the page was ready."""
        # Behind one college address, as on the campus network.
        mine = {"cookie": cookie, "address": "192.0.2.1"}
        answers, started = [self.ask("session", **mine)], time.monotonic()
        answers += pool.map(lambda path: self.ask(path, **mine), LISTS)
        answers.append(self.ask(f"public/posts/{post.item_id}", **mine))
        ready = time.monotonic() - started + answers[0][1]
        answers.append(self.ask("session", **mine))
        answers.append(self.ask(f"revisions/{post.pk}/open", body="{}", **mine))
        if offline:
            answers += [self.ask(path, **mine) for path in OFFLINE]
        return answers, ready

    def rush(self, cookies, post, rate, seconds):
        """New students open the portal at a steady rate, whether or not it keeps up."""
        with ThreadPoolExecutor(200) as lists, ThreadPoolExecutor(200) as people:
            waiting, started = [], time.monotonic()
            for number in range(int(rate * seconds)):
                time.sleep(max(0, started + number / rate - time.monotonic()))
                cookie = cookies[number % len(cookies)]
                waiting.append(people.submit(self.opening, lists, post, cookie, number))
            done = [one.result() for one in waiting]
        return self.summary(done, time.monotonic() - started)

    def busiest(self, cookies, post, seconds, together=24):
        """As many openings as the server can finish."""
        end, started, done = time.monotonic() + seconds, time.monotonic(), []
        with ThreadPoolExecutor(200) as lists, ThreadPoolExecutor(together) as people:

            def keep_opening(number):
                found = []
                while time.monotonic() < end:
                    found.append(self.opening(lists, post, cookies[number % len(cookies)], number))
                    number += together
                return found

            for found in people.map(keep_opening, range(together)):
                done += found
        return self.summary(done, time.monotonic() - started)

    @staticmethod
    def summary(openings, seconds):
        answers = [answer for found, _ in openings for answer in found]
        times = sorted(answer[1] for answer in answers)
        ready = sorted(when for _, when in openings)

        def near_all(values):
            return round(values[int(len(values) * 0.95)] * 1000)

        return {
            "openings": len(openings),
            "openings_per_second": round(len(openings) / seconds, 1),
            "requests_per_second": round(len(answers) / seconds),
            "answer_half_ms": round(statistics.median(times) * 1000),
            "answer_95_percent_ms": near_all(times),
            "page_ready_95_percent_ms": near_all(ready),
            "kb_per_opening": round(sum(answer[2] for answer in answers) / len(openings) / 1024),
            "statuses": dict(sorted(Counter(str(answer[0]) for answer in answers).items())),
        }

    def measure(self, cookies, post, options):
        seconds = options["seconds"]
        rate = len(cookies) / (options["minutes"] * 60)
        with ThreadPoolExecutor(40) as pool:
            for _ in range(2):  # Both workers load their code with the first requests.
                self.opening(pool, post, cookies[-1], 0)
        results = {"everybody_in_minutes": options["minutes"]}

        def show(name, title, found):
            results[name] = found
            self.stdout.write(f"\n{title}")
            for key, value in found.items():
                self.stdout.write(f"  {key.replace('_', ' '):26} {value}")

        show("rush", f"{rate:.1f} students a second open a notice", self.rush(cookies, post, rate, seconds))
        show("busiest", "As fast as the server can", self.busiest(cookies[2000:], post, seconds))

        # In a process of its own, so that it does not slow down the students who are measured here.
        abuser = subprocess.Popen(
            [sys.executable, "-c", ABUSER, str(PORT), cookies[-2], str(seconds)], stdout=subprocess.PIPE
        )
        found = self.rush(cookies[1000:], post, rate, seconds)
        seen = json.loads(abuser.communicate(timeout=60)[0])
        found["abuser_statuses"] = dict(sorted(seen.items()))
        show("abuse", "The same rush while one student asks without a pause, 30 at a time", found)
        return results

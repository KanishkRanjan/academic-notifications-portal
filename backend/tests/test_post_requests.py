"""What a post asks for: from the draft to the report, and who may know about it."""

import json
from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import audiences, polls, publishing, reminders, reports
from portal.models import (
    Area,
    ContentItem,
    Form,
    FormVersion,
    Outbox,
    Poll,
    Recipient,
    Reminder,
    Reply,
    Scope,
    Submission,
    Upload,
)

from test_reports import ReportData

FIELDS = {"fields": [{"id": "note", "type": "text", "label": "Note", "required": True}]}
OPTIONS = ["Monday", "Tuesday"]


class RequestData(ReportData):
    def make_form(self, title="Lab form", keys=("college",), days=3, audience=None):
        form = Form.objects.create(
            title=title,
            area=Area.objects.get(category__name="General", scope=Scope.objects.get(pk=1)),
            author=self.publisher,
            audience_keys=list(keys),
        )
        return self.version(form, 1, days, audience)

    def version(self, form, number, days=3, audience=None):
        version = FormVersion.objects.create(
            form=form,
            number=number,
            schema=FIELDS,
            published=True,
            deadline=self.now + timedelta(days=days),
        )
        version.audience.set(
            audience if audience is not None else audiences.recipients(form.audience_keys).keys()
        )
        return version

    def make_poll(self, mode="anonymous", keys=("college",), days=3):
        poll = Poll.objects.create(
            title="Workload",
            area=Area.objects.get(category__name="General", scope=Scope.objects.get(pk=1)),
            author=self.publisher,
            audience_keys=list(keys),
            mode=mode,
            options=["Fine", "Too much"],
            opened=True,
            deadline=self.now + timedelta(days=days),
        )
        poll.audience.set(audiences.recipients(list(keys)).keys())
        return poll

    def submit(self, version, name, at=None):
        submission = Submission.objects.create(version=version, user=self.people[name])
        submission.revisions.create(data={"note": "x"}, at=at or timezone.now())

    def ask(self, **asks):
        return self.publish(ack=asks.pop("ack", False), **asks)

    def do(self, name, post, action, body=None, status=200):
        response = self.client_for(self.people[name]).post(
            f"/api/revisions/{post.pk}/{action}", json.dumps(body or {}), content_type="application/json"
        )
        self.assertEqual(response.status_code, status, f"{action}: {response.content[:300]}")
        return response.json()

    def draft(self, user=None, status=201, **values):
        response = self.client_for(user or self.publisher).post(
            "/api/posts",
            json.dumps(
                {
                    "kind": "general",
                    "audience": ["college"],
                    "title": "Draft",
                    "body": "Body",
                    "summary": "Summary",
                    **values,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def seen(self, name, post):
        """The requests this student sees on the post, by kind."""
        body = self.read(self.people[name] if name else None, f"public/posts/{post.item_id}")
        return {row["kind"]: row for row in body["requests"]}

    def report(self, post, user=None):
        return self.read(user or self.owner, f"reports/posts/{post.item_id}")

    def groups(self, post, user=None):
        return {
            r["registration"].removeprefix("ROLL-").lower(): r["groups"]
            for r in self.report(post, user)["recipients"]
        }


@override_settings(DEBUG=True)
class WritingRequestTests(RequestData, TestCase):
    def test_bad_requests_are_refused_and_leave_nothing_behind(self):
        form, poll = self.make_form().form, self.make_poll()
        posts = ContentItem.objects.count()
        for values in (
            {"question": "x" * 301},
            {"question": 5},
            {"options": OPTIONS},
            {"question": "Which?", "options": ["Only one"]},
            {"question": "Which?", "options": ["Same", " same "]},
            {"question": "Which?", "options": ["A", ""]},
            {"question": "Which?", "options": [str(i) for i in range(11)]},
            {"question": "Which?", "options": "AB"},
            {"open_link": True},
            {"open_link": "yes", "links": ["https://example.com"]},
            {"open_link": True, "open_file": True, "links": ["https://example.com"]},
            {"form_id": form.pk, "poll_id": poll.pk},
            {"form_id": True},
            {"form_id": 999999},
            {"acknowledgement": 1},
        ):
            with self.subTest(values=values):
                self.draft(status=400, **values)
        self.assertEqual(ContentItem.objects.count(), posts)

    def test_a_form_or_poll_must_be_open_and_for_the_same_audience(self):
        batch = f"batch:{self.a.pk}"
        same, narrow = self.make_form(), self.make_form("Narrow", [batch])
        closed, poll = self.make_form("Closed", days=-1), self.make_poll()
        listed = self.read(self.publisher, "post-requests/choices?key=college")
        names = {row["title"] for row in listed["forms"]}
        self.assertIn("Lab form", names)
        self.assertFalse({"Narrow", "Closed"} & names)
        self.assertIn(poll.pk, {row["id"] for row in listed["polls"]})
        self.draft(form_id=same.form_id)
        self.draft(poll_id=poll.pk)
        self.draft(form_id=narrow.form_id, status=400)
        self.draft(form_id=closed.form_id, status=400)
        self.draft(form_id=narrow.form_id, audience=[batch])

    def test_only_forms_this_person_works_with_are_offered(self):
        form = self.make_form()
        writer = self.staff("writer", ["content.write", "content.publish"])
        self.assertEqual(self.read(writer, "post-requests/choices?key=college"), {"forms": [], "polls": []})
        self.draft(writer, status=400, form_id=form.form_id)
        self.assertEqual(
            self.read(self.people["a1"], "post-requests/choices?key=college"), {"forms": [], "polls": []}
        )

    def test_a_request_must_still_be_possible_when_published(self):
        form = self.make_form()
        ids = self.draft(form_id=form.form_id)
        draft = publishing.Revision.objects.get(pk=ids["revision_id"])
        FormVersion.objects.filter(pk=form.pk).update(deadline=timezone.now() - timedelta(hours=1))
        with self.assertRaisesMessage(ValidationError, "closes before students could answer"):
            publishing.transition(self.publisher, draft, "publish")
        draft = publishing.Revision.objects.get(pk=self.draft(open_file=True)["revision_id"])
        with self.assertRaisesMessage(ValidationError, "Attach the file"):
            publishing.transition(self.publisher, draft, "publish")
        Upload.objects.create(
            owner=self.publisher,
            filename="a.pdf",
            mime="application/pdf",
            size=1,
            scan="clean",
            revision=draft,
        )
        publishing.transition(self.publisher, draft, "publish")

    def test_requests_are_part_of_the_approval(self):
        def approved():
            policy = publishing.write_revision(
                self.publisher,
                {
                    "audience": ["college"],
                    "kind": "policy",
                    "title": "Policy",
                    "body": "Text",
                    "summary": "New",
                    "question": "Which day?",
                    "options": OPTIONS,
                    "links": ["https://example.com"],
                },
            )
            publishing.transition(self.publisher, policy, "review")
            publishing.transition(self.owner, policy, "approve")
            policy.refresh_from_db()
            return policy

        publishing.transition(self.publisher, approved(), "publish")
        poll, form = self.make_poll(), self.make_form()
        for change in (
            {"question": "Which week?"},
            {"options": ["Monday", "Friday"]},
            {"acknowledgement": True},
            {"open_link": True},
            {"poll": poll},
            {"form": form.form},
        ):
            with self.subTest(change=list(change)):
                policy = approved()
                publishing.Revision.objects.filter(pk=policy.pk).update(**change)
                with self.assertRaisesMessage(ValidationError, "exact policy revision"):
                    publishing.transition(self.publisher, policy, "publish")

    def test_the_editor_gets_the_requests_back(self):
        form = self.make_form()
        self.draft(form_id=form.form_id, question="Why?", acknowledgement=True)
        found = next(d for d in self.read(self.publisher, "workspace")["drafts"] if d["title"] == "Draft")
        self.assertEqual(
            found["asks"],
            {
                "acknowledgement": True,
                "question": "Why?",
                "options": [],
                "form_id": form.form_id,
                "poll_id": None,
                "open_link": False,
                "open_file": False,
                "target_title": "Lab form",
            },
        )


@override_settings(DEBUG=True)
class DoingRequestTests(RequestData, TestCase):
    def test_everything_from_asked_to_done(self):
        version = self.make_form()
        post = self.ask(
            ack=True,
            question="Which day?",
            options=OPTIONS,
            open_link=True,
            links=["https://example.com/a"],
            form_id=version.form_id,
        )
        self.assertEqual(list(self.seen("a1", post)), ["link", "confirm", "reply", "form"])
        self.do("a1", post, "open")
        self.assertEqual(
            self.groups(post)["a1"],
            ["missing", "opened_not_done", "todo_link", "todo_confirm", "todo_reply", "todo_form"],
        )
        self.do("a1", post, "open-link")
        self.do("a1", post, "confirm")
        self.do("a1", post, "reply", {"choice": 1})
        self.assertEqual(self.groups(post)["a1"], ["missing", "opened_not_done", "todo_form"])
        self.submit(version, "a1")
        self.assertEqual(self.groups(post)["a1"], ["done"])
        mine = self.seen("a1", post)
        self.assertTrue(all(row["done"] for row in mine.values()))
        self.assertEqual(mine["reply"]["reply"], {"choice": 1, "text": ""})
        self.assertEqual((mine["form"]["title"], mine["form"]["target"]), ("Lab form", version.pk))
        requests = {r["kind"]: r for r in self.report(post)["requests"]}
        self.assertEqual([(r["asked"], r["done"]) for r in requests.values()], [(10, 1)] * 4)
        self.assertEqual(
            requests["reply"]["options"], [{"label": "Monday", "count": 0}, {"label": "Tuesday", "count": 1}]
        )

    def test_opening_a_file_is_recorded_once_and_only_when_asked(self):
        plain = self.ask(links=["https://example.com"])
        self.do("a1", plain, "open-link", status=400)
        self.do("a1", plain, "open-file", status=400)
        self.assertFalse(
            Recipient.objects.filter(revision=plain)
            .exclude(link_opened_at=None, file_opened_at=None)
            .exists()
        )
        draft = publishing.Revision.objects.get(pk=self.draft(open_file=True)["revision_id"])
        Upload.objects.create(
            owner=self.publisher,
            filename="a.pdf",
            mime="application/pdf",
            size=1,
            scan="clean",
            revision=draft,
        )
        publishing.transition(self.publisher, draft, "publish")
        self.do("a1", draft, "open-file")
        first = Recipient.objects.get(revision=draft, user=self.people["a1"]).file_opened_at
        self.do("a1", draft, "open-file")
        self.assertEqual(Recipient.objects.get(revision=draft, user=self.people["a1"]).file_opened_at, first)
        self.assertTrue(self.seen("a1", draft)["file"]["done"])

    def test_replies_are_checked_and_can_be_corrected_until_the_deadline(self):
        choice = self.ask(title="Choice", question="Which?", options=OPTIONS, deadline=2)
        written = self.ask(title="Written", question="Why?")
        for body in (
            {},
            {"choice": 2},
            {"choice": -1},
            {"choice": True},
            {"choice": "0"},
            {"text": "Monday"},
        ):
            self.do("a1", choice, "reply", body, 400)
        for body in ({}, {"text": "  "}, {"text": "x" * 501}, {"text": 4}, {"choice": 0}):
            self.do("a1", written, "reply", body, 400)
        self.assertEqual(Reply.objects.filter(recipient__user=self.people["a1"]).count(), 0)
        self.do("a1", choice, "reply", {"choice": 0})
        first = Reply.objects.get(recipient__revision=choice)
        self.do("a1", choice, "reply", {"choice": 0})
        self.assertIsNone(Reply.objects.get(pk=first.pk).changed_at)
        self.do("a1", choice, "reply", {"choice": 1})
        changed = Reply.objects.get(pk=first.pk)
        self.assertEqual((changed.choice, changed.at), (1, first.at))
        self.assertIsNotNone(changed.changed_at)
        self.do("a1", written, "reply", {"text": "  Because  "})
        self.assertEqual(self.seen("a1", written)["reply"]["reply"], {"choice": None, "text": "Because"})

    def test_a_late_reply_counts_as_late_and_cannot_be_changed(self):
        post = self.ask(question="Which?", options=OPTIONS, deadline=-1)
        self.do("a1", post, "reply", {"choice": 0})
        self.do("a1", post, "reply", {"choice": 1}, 400)
        self.assertEqual(Reply.objects.get(recipient__revision=post).choice, 0)
        self.assertEqual(self.groups(post)["a1"], ["done", "late"])
        self.assertTrue(self.seen("a1", post)["reply"]["late"])

    def test_a_new_version_asks_again_but_a_finished_form_stays_finished(self):
        version = self.make_form()
        old = self.ask(question="Which?", options=OPTIONS, form_id=version.form_id)
        self.do("a1", old, "reply", {"choice": 0})
        self.submit(version, "a1")
        new = publishing.write_revision(
            self.publisher,
            {
                "title": "Notice",
                "body": "New",
                "summary": "New",
                "question": "Which week?",
                "form_id": version.form_id,
            },
            old.item,
        )
        publishing.transition(self.publisher, new, "publish")
        self.do("a1", old, "reply", {"choice": 1}, 400)
        self.assertEqual(self.groups(new)["a1"], ["missing", "not_opened", "todo_reply"])
        earlier = self.read(self.owner, f"reports/posts/{old.item_id}?version={old.pk}")
        self.assertEqual(next(r for r in earlier["recipients"] if r["reply"])["reply"]["choice"], 0)

    def test_only_recipients_who_are_not_excused_can_act(self):
        post = self.ask(ack=True, question="Why?", audience=[f"batch:{self.a.pk}"])
        self.do("b1", post, "confirm", status=400)
        self.do("b1", post, "reply", {"text": "Hello"}, 400)
        self.set(post, "a1", exempt_reason="On leave")
        self.do("a1", post, "confirm", status=400)
        self.assertTrue(self.read(self.people["a1"], f"public/posts/{post.item_id}")["excused"])
        ContentItem.objects.filter(pk=post.item_id).update(withdrawn=True)
        self.do("a2", post, "confirm", status=400)
        self.assertEqual(self.client_for().post(f"/api/revisions/{post.pk}/confirm").status_code, 403)
        self.assertFalse(Reply.objects.filter(recipient__revision=post).exists())

    def test_a_form_opened_before_someone_joined_is_not_asked_of_them(self):
        version = self.make_form(audience=[p for n, p in self.people.items() if n != "a1"])
        post = self.ask(form_id=version.form_id)
        self.assertEqual(self.seen("a1", post), {})
        self.assertEqual(self.groups(post)["a1"], ["missing", "not_opened"])
        self.do("a1", post, "open")
        self.assertEqual(self.groups(post)["a1"], ["done"])
        self.assertEqual(self.report(post)["requests"][0]["asked"], len(self.people) - 1)

    def test_a_new_form_version_is_the_one_that_counts(self):
        version = self.make_form()
        post = self.ask(form_id=version.form_id)
        self.submit(version, "a1")
        newer = self.version(version.form, 2, days=6)
        self.assertEqual(self.groups(post)["a1"], ["missing", "not_opened", "todo_form"])
        self.assertEqual(self.seen("a1", post)["form"]["target"], newer.pk)

    def test_others_see_the_request_but_no_progress_or_form_name(self):
        version = self.make_form()
        post = self.ask(question="Which?", options=OPTIONS, form_id=version.form_id)
        self.do("a1", post, "reply", {"choice": 1})
        for name in (None, "a2"):
            self.assertIsNone(self.seen(name, post)["reply"]["reply"])
        guest = self.seen(None, post)
        self.assertEqual(guest["reply"]["question"], "Which?")
        self.assertEqual((guest["form"]["title"], guest["form"]["target"]), ("", None))
        for route in ("public/posts", "public/announcements"):
            self.assertNotIn("Lab form", json.dumps(self.read(None, route)))
        self.assertNotIn('"asks"', json.dumps(self.read(self.people["a1"], f"public/posts/{post.item_id}")))

    def test_the_inbox_is_newest_first_and_knows_what_is_unread(self):
        Recipient.objects.filter(user=self.people["a1"]).update(inbox=False)
        first = self.publish(title="First", ack=False, days=3)
        second = self.publish(title="Second", ack=True, days=2)
        self.publish(title="Third", ack=False, days=1)
        client = self.client_for(self.people["a1"])

        def rows():
            return [(r["title"], r["unread"]) for r in self.read(self.people["a1"], "inbox")]

        def mark(revisions, status=200):
            response = client.post(
                "/api/inbox/read", json.dumps({"revisions": revisions}), content_type="application/json"
            )
            self.assertEqual(response.status_code, status, response.content)

        self.assertEqual(rows(), [("Third", True), ("Second", True), ("First", True)])
        self.do("a1", second, "open")
        self.assertEqual(rows(), [("Third", True), ("Second", False), ("First", True)])
        for wrong in (None, "all", ["1"], [True]):
            mark(wrong, 400)
        # Marking as read is not opening: reports still count the post as not opened, and nobody
        # else's inbox changes. What was not on the page stays unread.
        mark([first.pk])
        self.assertEqual(rows(), [("Third", True), ("Second", False), ("First", False)])
        mine = Recipient.objects.get(revision=first, user=self.people["a1"])
        self.assertEqual((mine.opened_at, mine.read_at is None), (None, False))
        self.assertFalse(Recipient.objects.filter(revision=first).exclude(pk=mine.pk).exclude(read_at=None))
        # A new version is new again, and takes the place of the old one.
        newer = publishing.write_revision(
            self.publisher, {"title": "First, changed", "body": "B", "summary": "S"}, first.item
        )
        publishing.transition(self.publisher, newer, "publish")
        self.assertEqual(rows(), [("First, changed", True), ("Third", True), ("Second", False)])
        self.assertEqual(Client().post("/api/inbox/read", {}).status_code, 403)

    def test_the_inbox_knows_what_is_left_and_by_when(self):
        Recipient.objects.filter(user=self.people["a1"]).update(inbox=False)
        poll = self.make_poll(days=1)
        self.ask(title="Nothing asked")
        self.ask(title="No deadline", ack=True)
        self.ask(title="In four days", question="Why?", deadline=4)
        voted = self.ask(title="Poll tomorrow", ack=True, poll_id=poll.pk, deadline=9)
        done = self.ask(title="Done already", ack=True, deadline=1)
        self.do("a1", done, "confirm")
        excused = self.ask(title="Excused", ack=True, deadline=1)
        self.set(excused, "a1", exempt_reason="On leave")
        replaced = self.ask(title="Replaced", ack=True, deadline=1)
        newer = publishing.write_revision(
            self.publisher, {"title": "Newer", "body": "B", "summary": "S"}, replaced.item
        )
        publishing.transition(self.publisher, newer, "publish")

        def todo():
            rows = [r for r in self.read(self.people["a1"], "inbox") if r["todo"]]
            return [r["title"] for r in sorted(rows, key=lambda r: r["due"] or "9999")]

        self.assertEqual(todo(), ["Poll tomorrow", "In four days", "No deadline"])
        polls.vote(self.people["a1"], poll, 0)
        self.assertEqual(todo(), ["In four days", "Poll tomorrow", "No deadline"])
        self.do("a1", voted, "confirm")
        self.assertEqual(todo(), ["In four days", "No deadline"])


@override_settings(DEBUG=True)
class RequestReportTests(RequestData, TestCase):
    def mixed(self):
        """Posts that together put recipients in every state a request can be in."""
        now = self.now
        form, poll = self.make_form(days=2), self.make_poll()
        partial = self.make_form("Partial", days=1, audience=[self.people["a1"], self.people["b1"]])
        posts = [
            self.ask(title="All", ack=True, question="Why?", open_link=True, links=["https://example.com"],
                     deadline=-1, form_id=form.form_id),
            self.ask(title="Reply", question="Which?", options=OPTIONS, deadline=2),
            self.ask(title="Poll", poll_id=poll.pk),
            self.ask(title="Partial", form_id=partial.form_id),
            self.ask(title="Plain"),
        ]  # fmt: skip
        everything = posts[0]
        for name, at in (("a1", now - timedelta(days=2)), ("a2", now)):
            self.set(everything, name, opened_at=at, acknowledged_at=at, link_opened_at=at)
            recipient = Recipient.objects.get(revision=everything, user=self.people[name])
            Reply.objects.create(recipient=recipient, text="Because", at=at)
            self.submit(form, name, at)
        self.set(everything, "a3", opened_at=now, acknowledged_at=now)
        self.set(everything, "a4", exempt_reason="On leave", acknowledged_at=now)
        self.submit(form, "b1")
        for name in ("a1", "b1"):
            polls.vote(self.people[name], poll, 0)
            self.set(posts[4], name, opened_at=now)
            self.set(posts[3], name, opened_at=now)
        self.set(posts[3], "a2", opened_at=now)
        self.submit(partial, "a1")
        # The form and poll closed since.
        FormVersion.objects.filter(pk=form.pk).update(deadline=now - timedelta(hours=1))
        return posts

    def test_totals_lists_and_downloads_agree_for_every_state_and_viewer(self):
        posts = self.mixed()
        viewers = {
            "owner": self.owner,
            "no forms": self.staff("reader", ["content.reports", "content.export"]),
            "own batch": self.staff(
                "mentor",
                ["content.reports", "content.export"],
                Scope.objects.get(batch=self.a, offering=None),
            ),
        }
        seen_states = set()
        for label, user in viewers.items():
            listed = {p["revision_id"]: p for p in self.read(user, "reports/posts?since=all")}
            for post in posts:
                with self.subTest(viewer=label, post=post.title):
                    report = self.report(post, user)
                    rows, totals = report["recipients"], report["totals"]
                    seen_states |= {g for r in rows for g in r["groups"]}
                    for state in reports.STATES:
                        self.assertEqual(totals[state], len([r for r in rows if state in r["groups"]]), state)
                    summary = listed[post.pk]
                    for key in ("sent", "opened", "done", "missing"):
                        self.assertEqual(summary[key], totals[key], key)
                    overdue = [r for r in rows if {"late", "missing"} <= set(r["groups"])]
                    self.assertEqual(summary["overdue"], len(overdue))
                    self.assertEqual(summary["asks"], bool(report["requests"]))
                    for request in report["requests"]:
                        shown = f"todo_{request['kind']}"
                        left = [r for r in rows if shown in r["groups"]]
                        waived = [
                            r for r in rows
                            if r["groups"] == ["excused"] and not r["steps"][request["kind"]]["done"]
                        ]  # fmt: skip
                        self.assertEqual(request["asked"] - request["done"], len(left) + len(waived), shown)
                        self.assertEqual(
                            len(self.rows(user, f"content/{post.pk}?show={shown}")), len(left), shown
                        ) if label == "owner" else None
        self.assertLessEqual(set(reports.STATES) | {"todo_form", "todo_poll", "todo_reply"}, seen_states)

    def test_completion_of_a_form_needs_its_own_permission_everywhere(self):
        version = self.make_form()
        post = self.ask(title="Form only", form_id=version.form_id)
        self.submit(version, "a1")
        self.set(post, "a2", opened_at=self.now)
        reader = self.staff("reader", ["content.reports", "content.export", "content.publish",
                                       "notification.retry"])  # fmt: skip
        full = self.staff("full", ["content.reports", "content.export", "form.responses"])
        self.assertIn("todo_form", self.groups(post, full)["a2"])
        report = self.report(post, reader)
        self.assertEqual((report["requests"], report["hidden_requests"]), ([], ["form"]))
        # Someone who finished the form without opening the post looks the same as anyone else.
        found = self.groups(post, reader)
        self.assertEqual((found["a1"], found["a2"], found["a3"]),
                         (["missing", "not_opened"], ["done"], ["missing", "not_opened"]))  # fmt: skip
        self.assertNotIn("Lab form", json.dumps(report))
        # A reminder about the form tells only those who may know.
        with patch("django.utils.timezone.now", return_value=self.now + timedelta(days=2, hours=1)):
            reminders.queue_automatic()
        self.assertTrue(Reminder.objects.filter(revision=post, kind="due").exists())
        report = self.report(post, reader)
        self.assertEqual(report["reminders"], [])
        self.assertEqual({r["reminded_at"] for r in report["recipients"]}, {None})
        self.assertEqual({r["blocked"] for r in report["recipients"]}, {None})
        self.assertEqual(len(self.report(post, full)["reminders"]), 1)
        listed = self.read(reader, "management")["deliveries"]
        self.assertTrue(listed)
        self.assertFalse([d for d in listed if d["title"] == "Form only" and "reminder" in d["reason"]])
        both = self.staff("both", ["notification.retry", "form.responses"])
        self.assertTrue([
            d for d in self.read(both, "management")["deliveries"]
            if d["title"] == "Form only" and "reminder" in d["reason"]
        ])  # fmt: skip
        # Downloading it needs the form's own export permission as well.
        client = self.client_for(full)
        self.assertEqual(client.get(f"/api/export/content/{post.pk}?show=todo_form").status_code, 403)
        self.assertNotIn("Finished the form", self.rows(full, f"content/{post.pk}")[0])
        self.assertIn("Finished the form", self.rows(self.owner, f"content/{post.pk}")[0])
        self.read(full, f"reports/students/{self.people['a2'].pk}")
        mine = self.read(reader, f"reports/students/{self.people['a1'].pk}")["posts"]
        self.assertEqual(next(p for p in mine if p["title"] == "Form only")["left"], [])

    def test_nobody_learns_when_someone_voted(self):
        for mode in ("anonymous", "identified"):
            poll = self.make_poll(mode)
            post = self.ask(title=mode, ack=True, poll_id=poll.pk)
            self.do("a1", post, "confirm")
            reminder = Reminder.objects.create(revision=post, kind="weekly", at=self.now - timedelta(hours=1))
            reminder.recipients.set(Recipient.objects.filter(revision=post))
            polls.vote(self.people["a1"], poll, 1)
            report = self.report(post)
            row = next(r for r in report["recipients"] if r["registration"] == "ROLL-A1")
            self.assertEqual(row["steps"]["poll"], {"done": True, "at": None, "late": False})
            self.assertIsNone(report["reminders"][0]["done_after"])
            cells = next(r for r in self.rows(self.owner, f"content/{post.pk}") if r["Username"] == "syn.a1")
            self.assertEqual(cells["Took part in the poll"], "Yes")
            student = self.read(self.owner, f"reports/students/{self.people['a1'].pk}")
            self.assertIsNone(next(p for p in student["posts"] if p["title"] == mode)["done_at"])
            self.assertIsNone(self.seen("a1", post)["poll"]["at"])

    def test_replies_reach_only_staff_who_may_see_the_report(self):
        post = self.ask(question="Why?")
        self.do("a1", post, "reply", {"text": "=SUM(1)"})
        self.do("b1", post, "reply", {"text": "Batch B secret"})
        mentor = self.staff("mentor", ["content.reports", "content.export"],
                            Scope.objects.get(batch=self.a, offering=None))  # fmt: skip
        mine = json.dumps(self.report(post, mentor))
        self.assertIn("=SUM(1)", mine)
        self.assertNotIn("Batch B secret", mine)
        self.assertNotIn("Batch B secret", json.dumps(self.rows(mentor, f"content/{post.pk}")))
        reply = next(r for r in self.rows(self.owner, f"content/{post.pk}") if r["Username"] == "syn.a1")[
            "Reply"
        ]
        self.assertEqual(reply, "'=SUM(1)")
        self.read(self.people["a1"], f"reports/posts/{post.item_id}", 403)

    def test_queries_do_not_grow_with_students_or_posts(self):
        self.mixed()

        def queries(user, route):
            with CaptureQueriesContext(
                connection,
            ) as found:
                self.read(user, route)
            return len(found)

        routes = [(self.owner, "reports/posts"), (self.owner, "reports/students"),
                  (self.people["a1"], "inbox"), (self.people["a1"], "public/posts")]  # fmt: skip
        before = [queries(*r) for r in routes]
        for n in range(3):
            self.ask(title=f"More {n}", question="Why?", form_id=self.make_form(f"F{n}").form_id)
        self.assertEqual([queries(*r) for r in routes], before)


@override_settings(DEBUG=True)
class RequestReminderTests(RequestData, TestCase):
    def setUp(self):
        noon = timezone.now().astimezone(reports.zone()).replace(hour=12, minute=0, second=0, microsecond=0)
        self.now = noon
        publishing.Revision.objects.filter(state="published").update(
            acknowledgement=False, question="", form=None, poll=None, open_link=False
        )

    def daily(self, days=0):
        with patch("django.utils.timezone.now", return_value=self.now + timedelta(days=days)):
            return reminders.queue_automatic()

    def kinds(self, post):
        return list(Reminder.objects.filter(revision=post).order_by("pk").values_list("kind", flat=True))

    def test_every_kind_is_reminded_about_until_it_is_done(self):
        version, poll = self.make_form(days=3), self.make_poll(days=3)
        asks = [
            {"question": "Why?"},
            {"open_link": True, "links": ["https://example.com"]},
            {"form_id": version.form_id},
            {"poll_id": poll.pk},
        ]
        posts = [self.ask(title=f"P{i}", deadline=3, **a) for i, a in enumerate(asks)]
        recipient = Recipient.objects.get(revision=posts[0], user=self.people["a1"])
        Reply.objects.create(recipient=recipient, text="Because")
        self.set(posts[1], "a1", link_opened_at=self.now)
        self.submit(version, "a1")
        polls.vote(self.people["a1"], poll, 0)
        self.assertEqual(self.daily(1), 0)
        self.assertEqual(self.daily(2), 9 * 4)
        self.assertEqual(self.daily(2), 0)
        self.assertFalse(Reminder.objects.filter(recipients__user=self.people["a1"]).exists())
        # A closed form or poll cannot be done late, so only the post's own requests are chased.
        self.assertEqual(self.daily(4), 9 * 2)
        self.assertEqual([self.kinds(p) for p in posts], [["due", "late"]] * 2 + [["due"]] * 2)
        self.assertEqual(self.daily(5), 0)

    def test_two_deadlines_on_one_post_each_get_their_reminder(self):
        version = self.make_form(days=2)
        post = self.ask(ack=True, deadline=6, form_id=version.form_id)
        self.assertEqual([self.daily(d) for d in (0, 1, 2, 3, 4, 5, 6, 7, 8)], [0, 10, 0, 0, 0, 10, 0, 10, 0])
        self.assertEqual(self.kinds(post), ["due", "due", "late"])

    def test_the_email_lists_what_is_left_for_that_student(self):
        version = self.make_form(days=1)
        post = self.ask(ack=True, question="Which day?", form_id=version.form_id)
        self.set(post, "a1", acknowledged_at=self.now)
        self.daily()
        row = Outbox.objects.get(recipient__revision=post, recipient__user=self.people["a1"],
                                 reason__startswith="reminder:")  # fmt: skip
        _, body = reminders.message(row)
        self.assertIn("- Reply to the question: Which day?", body)
        self.assertIn("- Fill in the form: Lab form (closes", body)
        self.assertNotIn("Confirm", body)

    def test_staff_cannot_remind_about_something_that_has_closed(self):
        version = self.make_form(days=1)
        post = self.ask(form_id=version.form_id)
        self.assertTrue(all(r["can_remind"] for r in self.report(post)["recipients"]))
        FormVersion.objects.filter(pk=version.pk).update(deadline=timezone.now() - timedelta(hours=1))
        row = self.report(post)["recipients"][0]
        self.assertEqual((row["can_remind"], row["blocked"]), (False, "What is left has closed"))
        with self.assertRaises(ValidationError):
            reminders.remind(self.publisher, post.pk, [row["id"]], "")
        recipient = Recipient.objects.get(pk=row["id"])
        self.assertFalse(reminders.still_needed(recipient, timezone.now()))
        with self.assertRaises(PermissionDenied):
            reminders.remind(self.people["a1"], post.pk, [row["id"]], "")

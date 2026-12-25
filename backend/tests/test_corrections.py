"""Correcting posts: editing and deleting drafts, quiet fixes, and taking a post down and back."""

import json
from datetime import timedelta

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from portal import files, publishing, reminders
from portal.models import (
    Audit,
    ContentItem,
    GuestViewDaily,
    Outbox,
    Recipient,
    Reminder,
    Revision,
    Upload,
)

from s3_test_support import mock_upload_bucket
from test_reports import ReportData

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


@override_settings(DEBUG=True, EMAIL_BACKEND=LOCMEM)
class CorrectionTests(ReportData, TestCase):
    def setUp(self):
        self.enterContext(mock_upload_bucket())
        Outbox.objects.all().delete()

    def send(self, user, route, data=None, status=200):
        response = self.client_for(user).post(
            f"/api/{route}", json.dumps(data or {}), content_type="application/json"
        )
        self.assertEqual(response.status_code, status, f"{route}: {response.content[:300]}")
        return response.json()

    def values(self, **extra):
        return {
            "kind": "general",
            "title": "Library hours",
            "body": "Closes at 18:00.",
            "summary": "New hours",
            "acknowledgement": True,
            "links": [],
            **extra,
        }

    def draft(self, user=None, **extra):
        saved = self.send(
            user or self.publisher, "posts", self.values(audience=["college"], **extra), status=201
        )
        return Revision.objects.get(pk=saved["revision_id"])

    def correct(self, post, status=201, **extra):
        """A new version that repeats the post, except for what is given here."""
        same = {
            "kind": post.item.kind,
            "title": post.title,
            "body": post.body,
            "summary": post.summary,
            "acknowledgement": post.acknowledgement,
            "question": post.question,
            "options": post.options,
            "open_link": post.open_link,
            "open_file": post.open_file,
            "links": post.links,
            "deadline": post.deadline.isoformat() if post.deadline else None,
        }
        saved = self.send(self.publisher, "posts", {**same, "item_id": post.item_id, **extra}, status=status)
        return Revision.objects.get(pk=saved["revision_id"]) if status == 201 else saved

    def attach(self, revision, name="rules.pdf", scan="clean"):
        file = SimpleUploadedFile(name, b"%PDF-1.4 " + name.encode())
        upload = files.store(self.publisher, file, revision=revision)
        Upload.objects.filter(pk=upload.pk).update(scan=scan, scanned_at=timezone.now())
        return upload

    def row(self, user, revision, group="drafts"):
        rows = self.read(user, "workspace")[group]
        return next((r for r in rows if r["revision_id"] == revision.pk), None)

    # Drafts

    def test_a_draft_is_changed_in_place_by_anyone_who_may_write_there(self):
        draft = self.draft(deadline=(self.now + timedelta(days=3)).isoformat())
        writer = self.staff("writer.two", ["content.general.write"])
        self.send(
            writer,
            "posts",
            self.values(revision_id=draft.pk, title="Library hours in January", audience=["college"]),
        )
        draft.refresh_from_db()
        self.assertEqual((draft.title, draft.number, draft.state), ("Library hours in January", 1, "draft"))
        self.assertEqual((draft.author, draft.deadline), (writer, None))
        self.assertEqual(draft.item.title, "Library hours in January")
        self.assertEqual(draft.item.revisions.count(), 1)
        entry = Audit.objects.get(action="revision.edit", target=str(draft.pk))
        self.assertEqual(entry.details, {"state": "draft", "author": self.publisher.pk})

    def test_a_post_does_not_go_out_when_its_deadline_is_over(self):
        draft = self.draft(deadline=(self.now - timedelta(hours=2)).isoformat())
        self.assertIn("deadline", str(self.send(self.publisher, f"revisions/{draft.pk}/publish", status=400)))
        later = self.draft(
            deadline=(self.now + timedelta(days=1)).isoformat(),
            effective_at=(self.now + timedelta(days=2)).isoformat(),
        )
        self.send(self.publisher, f"revisions/{later.pk}/publish", status=400)
        self.assertFalse(Recipient.objects.filter(revision__in=[draft, later]).exists())
        # What was sent in time can still be corrected when the deadline is over.
        post = self.draft(deadline=(self.now + timedelta(days=1)).isoformat())
        self.send(self.publisher, f"revisions/{post.pk}/publish")
        Revision.objects.filter(pk=post.pk).update(deadline=self.now - timedelta(hours=1))
        post.refresh_from_db()
        fixed = self.correct(post, body="Closes at 19:00.")
        self.send(self.publisher, f"revisions/{fixed.pk}/publish")
        moved = self.correct(post, deadline=(self.now - timedelta(minutes=5)).isoformat())
        self.send(self.publisher, f"revisions/{moved.pk}/publish", status=400)

    def test_only_writers_of_that_kind_and_those_students_change_or_delete_a_draft(self):
        draft = self.draft()
        others = [
            self.staff("reader", ["content.general.review", "content.general.publish"]),
            self.staff("policies", ["content.policy.write"]),
            self.people["a1"],
        ]
        for user in others:
            with self.subTest(user=user.username):
                self.send(user, "posts", self.values(revision_id=draft.pk), status=403)
                self.send(user, f"revisions/{draft.pk}/delete", status=403)
        draft.refresh_from_db()
        self.assertEqual(draft.author, self.publisher)

    def test_a_new_draft_may_change_who_receives_it_and_a_correction_may_not(self):
        draft = self.draft()
        batch = f"batch:{self.a.pk}"
        self.send(self.publisher, "posts", self.values(revision_id=draft.pk, audience=[batch]))
        draft.refresh_from_db()
        self.assertEqual(draft.item.audience_keys, [batch])
        publishing.transition(self.publisher, draft, "publish")
        self.assertEqual(draft.recipients.count(), 6)

        narrow = self.staff("own.batch", ["content.general.write"], draft.item.area.scope)
        correction = self.correct(draft, title="Corrected")
        answer = self.send(
            self.publisher,
            "posts",
            self.values(revision_id=correction.pk, audience=["college"]),
            status=400,
        )
        self.assertIn("cannot change the original post type or audience", json.dumps(answer))
        self.send(self.publisher, "posts", self.values(revision_id=correction.pk, audience=[batch]))
        self.assertEqual(self.row(narrow, correction)["title"], "Library hours")

    def test_a_reminder_keeps_its_post_and_its_students(self):
        post = self.publish("Fees")
        draft = self.draft(reminder_of=post.item_id)
        self.send(self.publisher, "posts", self.values(revision_id=draft.pk, title="Again"))
        draft.refresh_from_db()
        self.assertEqual((draft.title, draft.reminder_of_id), ("Again", post.item_id))
        self.send(
            self.publisher,
            "posts",
            self.values(revision_id=draft.pk, audience=[f"batch:{self.a.pk}"]),
            status=400,
        )

    def test_a_changed_policy_needs_approval_again_from_someone_else(self):
        draft = self.draft(kind="policy")
        change = lambda user, title: self.send(  # noqa: E731
            user, "posts", self.values(revision_id=draft.pk, kind="policy", title=title)
        )
        self.send(self.publisher, f"revisions/{draft.pk}/review")
        self.send(self.owner, f"revisions/{draft.pk}/approve")
        change(self.owner, "Library rules")
        draft.refresh_from_db()
        self.assertEqual(draft.state, "draft")
        self.send(self.owner, f"revisions/{draft.pk}/publish", status=400)
        self.send(self.owner, f"revisions/{draft.pk}/review")
        self.send(self.owner, f"revisions/{draft.pk}/approve", status=400)  # changed it last
        checker = self.staff("checker", ["content.policy.approve"])
        self.send(checker, f"revisions/{draft.pk}/approve")
        self.send(self.owner, f"revisions/{draft.pk}/publish")
        draft.refresh_from_db()
        self.assertEqual((draft.state, draft.title), ("published", "Library rules"))

    def test_files_leave_a_draft_when_it_is_saved_or_deleted(self):
        draft = self.draft()
        kept, dropped = self.attach(draft), self.attach(draft, "old.pdf")
        self.send(self.publisher, "posts", self.values(revision_id=draft.pk, remove_files=[str(dropped.pk)]))
        self.assertEqual([u.pk for u in draft.attachments.all()], [kept.pk])
        self.send(self.publisher, "posts", self.values(revision_id=draft.pk, remove_files="all"), status=400)

        self.send(self.publisher, f"revisions/{draft.pk}/delete")
        self.assertFalse(ContentItem.objects.filter(pk=draft.item_id).exists())
        for upload in (kept, dropped):
            upload.refresh_from_db()
            self.assertIsNotNone(upload.removed_at)
            self.assertIsNone(upload.revision_id)
        entry = Audit.objects.get(action="revision.delete", target=str(draft.pk))
        self.assertEqual((entry.actor, entry.details["title"]), (self.publisher, "Library hours"))

    def test_deleting_a_correction_leaves_the_published_post(self):
        policy = self.draft(kind="policy")
        for user, action in [(self.publisher, "review"), (self.owner, "approve"), (self.owner, "publish")]:
            self.send(user, f"revisions/{policy.pk}/{action}")
        policy.refresh_from_db()
        correction = self.correct(policy, title="Changed")
        self.send(self.publisher, f"revisions/{correction.pk}/review")
        self.send(self.owner, f"revisions/{correction.pk}/approve")
        self.send(self.publisher, f"revisions/{correction.pk}/delete")
        self.assertEqual(list(policy.item.revisions.all()), [policy])
        self.assertEqual(self.read(None, f"public/posts/{policy.item_id}")["title"], "Library hours")

    def test_a_published_version_is_never_edited_or_deleted(self):
        post = self.publish()
        for status in (
            self.send(self.publisher, "posts", self.values(revision_id=post.pk), status=400),
            self.send(self.publisher, f"revisions/{post.pk}/delete", status=400),
        ):
            self.assertIn("already published", json.dumps(status))
        post.refresh_from_db()
        self.assertEqual(post.title, "Notice")

    def test_a_form_somebody_else_works_with_stays_on_the_draft(self):
        from portal.models import Area, Form, FormVersion, Scope

        form = Form.objects.create(
            title="Lab form",
            area=Area.objects.get(category__name="General", scope=Scope.objects.get(pk=1)),
            author=self.publisher,
            audience_keys=["college"],
        )
        FormVersion.objects.create(
            form=form,
            number=1,
            schema={"fields": [{"id": "a", "label": "A", "type": "text"}]},
            published=True,
            deadline=self.now + timedelta(days=2),
        )
        draft = self.draft(form_id=form.pk)
        writer = self.staff("no.forms", ["content.general.write"])
        self.send(writer, "posts", self.values(revision_id=draft.pk, title="Typo", form_id=form.pk))
        draft.refresh_from_db()
        self.assertEqual((draft.title, draft.form_id), ("Typo", form.pk))
        self.send(
            writer, "posts", self.values(audience=["college"], title="New", form_id=form.pk), status=400
        )

    # Correcting a published post

    def test_a_quiet_fix_sends_nothing_and_keeps_what_students_did(self):
        post = self.publish("Library ours", question="Which day?", options=["Monday", "Friday"], deadline=4)
        student = self.people["a1"]
        self.send(student, f"revisions/{post.pk}/open")
        self.send(student, f"revisions/{post.pk}/confirm")
        self.send(student, f"revisions/{post.pk}/reply", {"choice": 1})
        a2 = Recipient.objects.get(revision=post, user=self.people["a2"])
        reminder = reminders._send(post, [a2], Reminder.Kind.STAFF, self.now, self.owner)
        self.assertEqual(reminder, [a2])
        GuestViewDaily.objects.create(revision=post, day=self.now.date(), views=7)
        Outbox.objects.exclude(recipient=a2).update(status="sent")
        before = self.read(self.owner, f"reports/posts/{post.item_id}")
        waiting = Outbox.objects.filter(status="queued").count()

        fixed = self.correct(post, title="Library hours")
        self.assertEqual(self.row(self.publisher, fixed)["correction"], {"students": 10, "problem": ""})
        self.send(self.publisher, f"revisions/{fixed.pk}/publish", {"tell": False})

        self.assertEqual(Outbox.objects.filter(status="queued").count(), waiting)
        after = self.read(self.owner, f"reports/posts/{post.item_id}")
        self.assertEqual((after["title"], after["number"]), ("Library hours", 2))
        for key in ("totals", "timeline", "batches", "visible_from", "guest_views", "requests"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(len(after["reminders"]), 1)
        self.assertEqual([v["number"] for v in after["versions"]], [2])
        mine = next(r for r in self.read(student, "inbox") if r["id"] == post.item_id)
        self.assertEqual((mine["title"], mine["unread"], mine["todo"]), ("Library hours", False, False))
        shown = self.read(student, f"public/posts/{post.item_id}")
        self.assertEqual(shown["published_at"], post.published_at.isoformat())
        self.assertTrue(all(r["done"] for r in shown["requests"]))
        entry = Audit.objects.get(action="revision.publish", target=str(fixed.pk))
        self.assertEqual(entry.details, {"quiet": True, "replaces": post.pk})

        # Emails that were still waiting go out with the corrected text.
        call_command("deliver_notifications", verbosity=0)
        self.assertTrue(mail.outbox)
        self.assertFalse([m for m in mail.outbox if "Library ours" in m.subject + m.body])

    def test_telling_again_stays_the_usual_choice(self):
        post = self.publish()
        self.set(post, "a1", acknowledged_at=self.now)
        again = self.correct(post, title="Notice again")
        self.send(self.publisher, f"revisions/{again.pk}/publish")
        self.assertEqual((post.recipients.count(), again.recipients.count()), (10, 10))
        self.assertFalse(again.recipients.exclude(acknowledged_at=None).exists())
        self.assertEqual(Outbox.objects.filter(recipient__revision=again).count(), 10)

    def test_a_quiet_fix_is_refused_when_students_have_to_know(self):
        link, other = "https://example.com/a", "https://example.com/b"
        post = self.publish(open_link=True, links=[link], deadline=4)
        later = (self.now + timedelta(days=9)).isoformat()
        for change, why in [
            ({"deadline": later}, "deadline"),
            ({"deadline": None}, "deadline"),
            ({"effective_at": later}, "start time"),
            ({"acknowledgement": False}, "something else"),
            ({"question": "Why?"}, "something else"),
            ({"links": [other]}, "link"),
        ]:
            with self.subTest(change=change):
                draft = self.correct(post, **change)
                self.assertIn(why, self.row(self.publisher, draft)["correction"]["problem"])
                answer = self.send(
                    self.publisher, f"revisions/{draft.pk}/publish", {"tell": False}, status=400
                )
                self.assertIn(why, json.dumps(answer))
                self.assertEqual(post.recipients.count(), 10)
        first = self.draft()
        self.assertIsNone(self.row(self.publisher, first)["correction"])
        self.send(self.publisher, f"revisions/{first.pk}/publish", {"tell": False}, status=400)
        self.send(self.publisher, f"revisions/{first.pk}/publish", {"tell": "no"}, status=400)

    def test_a_policy_always_tells_and_an_older_draft_cannot_replace_a_newer_version(self):
        policy = self.draft(kind="policy")
        for user, action in [(self.publisher, "review"), (self.owner, "approve"), (self.owner, "publish")]:
            self.send(user, f"revisions/{policy.pk}/{action}")
        policy.refresh_from_db()
        changed = self.correct(policy, body="Closes at 19:00.")
        self.send(self.publisher, f"revisions/{changed.pk}/review")
        self.send(self.owner, f"revisions/{changed.pk}/approve")
        self.assertIn(
            "policy",
            json.dumps(self.send(self.owner, f"revisions/{changed.pk}/publish", {"tell": False}, status=400)),
        )
        post = self.publish()
        older, newer = self.correct(post, title="Two"), self.correct(post, title="Three")
        self.send(self.publisher, f"revisions/{newer.pk}/publish", {"tell": False})
        self.assertIn("newer", self.row(self.publisher, older)["correction"]["problem"])

    def test_an_older_draft_is_not_sent_when_students_would_not_see_it(self):
        post = self.publish(days=3)
        older, newer = (self.correct(post, title=title) for title in ("Older", "Newer"))
        self.send(self.publisher, f"revisions/{newer.pk}/publish")
        told = Outbox.objects.count()
        refused = self.send(self.publisher, f"revisions/{older.pk}/publish", status=400)
        self.assertIn("another version of this post", refused["detail"][0])
        self.assertEqual(Outbox.objects.count(), told)
        self.assertEqual(publishing.operative(post.item).pk, newer.pk)
        # One that starts later than the newer version does reach students, so it may go out.
        later = (timezone.now() + timedelta(days=1)).isoformat()
        self.send(
            self.publisher,
            "posts",
            {**self.values(title="Older"), "revision_id": older.pk, "effective_at": later},
            status=200,
        )
        self.send(self.publisher, f"revisions/{older.pk}/publish")

    def test_a_correction_keeps_the_files_and_a_changed_file_is_told(self):
        draft = self.draft(open_file=True)
        rules, map_ = self.attach(draft), self.attach(draft, "map.pdf")
        self.send(self.publisher, f"revisions/{draft.pk}/publish")
        draft.refresh_from_db()
        same = self.correct(draft, title="Typo gone")
        self.assertEqual(
            {(u.filename, u.scan, u.digest) for u in same.attachments.all()},
            {(u.filename, "clean", u.digest) for u in (rules, map_)},
        )
        self.assertEqual(self.row(self.publisher, same)["correction"]["problem"], "")
        fewer = self.correct(draft, remove_files=[str(map_.pk)])
        self.assertEqual([u.filename for u in fewer.attachments.all()], ["rules.pdf"])
        self.assertIn("file", self.row(self.publisher, fewer)["correction"]["problem"])

        self.send(self.publisher, f"revisions/{same.pk}/publish", {"tell": False})
        copy = same.attachments.get(filename="rules.pdf")
        response = self.client_for().get(f"/api/files/{copy.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4 rules.pdf")

    def test_a_scheduled_post_is_listed_and_can_be_fixed_before_it_starts(self):
        starts = self.now + timedelta(days=2)
        draft = self.draft(effective_at=starts.isoformat())
        self.send(self.publisher, f"revisions/{draft.pk}/publish")
        draft.refresh_from_db()
        self.assertTrue(self.row(self.publisher, draft, "published")["upcoming"])
        fixed = self.correct(draft, title="Better", effective_at=starts.isoformat())
        self.send(self.publisher, f"revisions/{fixed.pk}/publish", {"tell": False})
        fixed.refresh_from_db()
        self.assertEqual((fixed.effective_at, fixed.recipients.count()), (draft.effective_at, 10))

    # Taking down and putting back

    def test_a_post_taken_down_is_gone_everywhere_and_comes_back(self):
        draft = self.draft(deadline=(self.now + timedelta(days=1)).isoformat())
        file = self.attach(draft)
        self.send(self.publisher, f"revisions/{draft.pk}/publish")
        student, item = self.people["a1"], draft.item_id
        sent = Outbox.objects.filter(recipient__user=self.people["b1"])
        sent.update(status="sent")

        def seen():
            listed = lambda who, route: item in [r["id"] for r in self.read(who, route)]  # noqa: E731
            opened = [
                self.client_for(user).get(f"/api/{route}").status_code
                for user in (None, student)
                for route in (f"public/posts/{item}", f"files/{file.pk}")
            ]
            return (
                listed(None, "public/posts"),
                listed(student, "inbox"),
                listed(self.owner, "reports/posts"),
                opened == [200, 200, 200, 200],
            )

        self.assertEqual(seen(), (True,) * 4)
        self.send(self.publisher, f"posts/{item}/take-down", {"reason": "  "}, status=400)
        self.send(self.publisher, f"posts/{item}/take-down", {"reason": "Wrong date"})
        self.assertEqual(seen(), (False,) * 4)
        self.assertEqual(Audit.objects.get(action="post.take_down").reason, "Wrong date")
        # Staff who may publish it still see what they took down, with its file.
        self.assertEqual(self.client_for(self.publisher).get(f"/api/files/{file.pk}").status_code, 200)
        self.assertTrue(self.row(self.publisher, draft, "published")["taken_down"])
        self.send(student, f"revisions/{draft.pk}/confirm", status=400)
        call_command("deliver_notifications", verbosity=0)
        call_command("queue_reminders", verbosity=0)
        self.assertEqual((len(mail.outbox), Reminder.objects.filter(revision=draft).count()), (0, 0))
        self.send(self.publisher, f"posts/{item}/take-down", {"reason": "Again"}, status=400)

        # Nobody hears about it when it comes back, except those whose email had not gone out yet.
        self.send(self.publisher, f"posts/{item}/put-back")
        self.assertEqual(seen(), (True,) * 4)
        call_command("deliver_notifications", verbosity=0)
        self.assertEqual(len(mail.outbox), 9)
        self.assertNotIn(self.people["b1"].email, [m.to[0] for m in mail.outbox])
        self.send(self.publisher, f"posts/{item}/put-back", status=400)

    def test_taking_down_needs_the_right_to_publish_there(self):
        post = self.publish()
        writer = self.staff("only.writer", ["content.general.write"])
        exams = self.staff("only.exams", ["content.exam.publish"])
        for user in (writer, exams, self.people["a1"]):
            with self.subTest(user=user.username):
                self.send(user, f"posts/{post.item_id}/take-down", {"reason": "No"}, status=403)
        chief = self.staff("only.publisher", ["content.general.publish"])
        self.assertIsNotNone(self.row(chief, post, "published"))
        self.send(chief, f"posts/{post.item_id}/take-down", {"reason": "Yes"})
        self.send(writer, f"posts/{post.item_id}/put-back", status=403)
        self.assertTrue(ContentItem.objects.get(pk=post.item_id).withdrawn)

    def test_a_post_taken_down_is_not_changed_until_it_is_back(self):
        post = self.publish()
        waiting = self.correct(post, title="Two")
        self.send(self.publisher, f"posts/{post.item_id}/take-down", {"reason": "Wrong"})
        self.correct(post, status=400)
        for tell in (True, False):
            self.send(self.publisher, f"revisions/{waiting.pk}/publish", {"tell": tell}, status=400)
        self.send(self.publisher, f"posts/{post.item_id}/put-back")
        self.send(self.publisher, f"revisions/{waiting.pk}/publish", {"tell": False})
        unpublished = self.draft()
        self.send(self.publisher, f"posts/{unpublished.item_id}/take-down", {"reason": "No"}, status=400)

    def test_the_notice_of_a_seating_plan_stays_with_its_seats(self):
        from portal.models import DocumentImport

        notice = self.publish("Seating plan", kind="exam", ack=False)
        plan = DocumentImport.objects.create(
            kind="seating", title="Plan", author=self.publisher, status="published"
        )
        plan.revisions.add(notice)
        self.assertTrue(self.row(self.publisher, notice, "published")["seating_plan"])
        answer = self.send(self.publisher, f"posts/{notice.item_id}/take-down", {"reason": "No"}, status=400)
        self.assertIn("Take down the plan", json.dumps(answer))

    # What was replaced

    def opened(self, user, post, file=None):
        """The version that this person gets at the address of `post`, the versions listed there, and
        the answer for `file`."""
        client = self.client_for(user)
        page = client.get(f"/api/public/posts/{post.item_id}?revision={post.pk}").json()
        listed = [version["number"] for version in page["history"]]
        return page["number"], listed, client.get(f"/api/files/{file.pk}").status_code if file else None

    def replaced(self, kind, tell):
        post = self.draft(kind=kind, acknowledgement=False, body="The secret was here.")
        file = self.attach(post)
        self.send(self.publisher, f"revisions/{post.pk}/publish")
        self.assertEqual(self.opened(None, post, file), (1, [1], 200))
        fixed = self.correct(post, body="Corrected.", remove_files=[str(file.pk)])
        self.send(self.publisher, f"revisions/{fixed.pk}/publish", {"tell": tell})
        return post, fixed, file

    def test_the_public_no_longer_reads_what_a_correction_replaced(self):
        for kind in ("general", "exam"):
            for tell in (True, False):
                with self.subTest(kind=kind, tell=tell):
                    post, fixed, file = self.replaced(kind, tell)
                    for user in (
                        None,
                        self.people["a1"],
                        self.staff(f"other.{kind}.{tell}", ["form.manage"]),
                    ):
                        self.assertEqual(self.opened(user, post, file), (2, [2], 403))
                    reader = self.staff(f"reports.{kind}.{tell}", [f"content.{kind}.reports"])
                    for user in (self.publisher, reader):
                        self.assertEqual(self.opened(user, post, file), (1, [2, 1], 200))
                    notices = [n["revision_id"] for n in self.read(None, "public/announcements")]
                    self.assertNotIn(post.pk, notices)
                    self.assertEqual(fixed.pk in notices, kind == "exam")
                    for version, status in ((post, 404), (fixed, 200)):
                        self.send(None, f"public/revisions/{version.pk}/view", {}, status)

    def test_a_correction_that_starts_later_replaces_nothing_yet(self):
        post = self.draft(kind="exam", acknowledgement=False)
        file = self.attach(post)
        self.send(self.publisher, f"revisions/{post.pk}/publish")
        later = self.correct(post, effective_at=(self.now + timedelta(days=2)).isoformat())
        self.send(self.publisher, f"revisions/{later.pk}/publish")
        self.assertEqual(self.opened(None, post, file), (1, [1], 200))
        notices = {n["revision_id"] for n in self.read(None, "public/announcements")}
        self.assertLessEqual({post.pk, later.pk}, notices)

    def test_every_version_of_a_policy_stays_public(self):
        def publish(policy):
            for user, step in (
                (self.publisher, "review"),
                (self.owner, "approve"),
                (self.publisher, "publish"),
            ):
                self.send(user, f"revisions/{policy.pk}/{step}")

        post = self.draft(kind="policy")
        file = self.attach(post)
        publish(post)
        publish(self.correct(post, body="Closes at 19:00."))
        self.assertEqual(self.opened(None, post, file), (1, [2, 1], 200))
        notices = [n["revision_id"] for n in self.read(None, "public/announcements")]
        self.assertIn(post.pk, notices)
        self.send(None, f"public/revisions/{post.pk}/view")

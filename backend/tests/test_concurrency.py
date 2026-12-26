from concurrent.futures import ThreadPoolExecutor
from functools import partial
from unittest.mock import patch
import threading
import time
from threading import Event
from time import sleep
import uuid
from django.utils import timezone
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import close_old_connections, connection, transaction
from django.test import Client, TransactionTestCase, override_settings
from portal.models import Poll, Participation, AnonymousAnswer, Revision, Recipient, Outbox, Area, ContentItem
from portal import (
    access,
    academic,
    batches,
    documents,
    polls,
    post_requests,
    publishing,
    roster,
    student_groups,
    account_recovery,
    year_change,
)
from portal.models import Assignment, Audit, Membership, Batch, AccountMail, AuthRateLimit, DocumentImport
from portal.models import Overwrite, Role, Student, Subject


def audience(area_id):
    """The audience keys of an area's scope, as the publishing API now expects."""
    from portal.audiences import key_for_scope
    from portal.models import Area

    return [key_for_scope(Area.objects.get(pk=area_id).scope)]


@override_settings(DEBUG=True)
class PostgreSQLConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def worker(self, work):
        close_old_connections()
        try:
            return work()
        finally:
            close_old_connections()

    def test_simultaneous_duplicate_votes_record_once(self):
        def cast():
            try:
                polls.vote(User.objects.get(username="student"), Poll.objects.get(mode="anonymous"), 1)
                return "recorded"
            except ValidationError:
                return "duplicate"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [cast, cast]))
        self.assertCountEqual(results, ["recorded", "duplicate"])
        self.assertEqual(Participation.objects.count(), 1)
        self.assertEqual(AnonymousAnswer.objects.count(), 1)

    def test_a_poll_never_changes_under_a_vote(self):
        """A change and a first vote at one moment: whichever comes second is refused."""
        for turn in range(4):
            poll = Poll.objects.get(mode="anonymous")
            Participation.objects.filter(poll=poll).delete()
            AnonymousAnswer.objects.filter(poll=poll).delete()
            seen, words = polls.version(poll), polls.clean(f"Question {turn}", ["Yes", "No"], "anonymous")

            def vote():
                polls.vote(User.objects.get(username="student"), poll, 1, seen)
                return "vote"

            def change():
                polls.change(User.objects.get(username="owner"), poll, poll.deadline, words)
                return "change"

            def attempt(work):
                try:
                    return work()
                except ValidationError:
                    return "refused"

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(self.worker, [lambda: attempt(vote), lambda: attempt(change)]))
            self.assertEqual(results.count("refused"), 1, results)
            poll.refresh_from_db()
            self.assertEqual(poll.title == words["title"], "change" in results)
            self.assertEqual(AnonymousAnswer.objects.filter(poll=poll).count(), int("vote" in results))

    def test_simultaneous_publication_retry_has_unique_obligations(self):
        publishing.write_revision(
            User.objects.get(username="publisher"),
            {
                "area": Area.objects.get(name="General", scope_id=1),
                "kind": "general",
                "title": "Concurrent publication",
                "body": "Concurrent body",
                "summary": "Concurrency test",
            },
        )

        def publish():
            user = User.objects.get(username="publisher")
            revision = Revision.objects.get(title="Concurrent publication")
            publishing.transition(user, revision, "publish")
            return revision.pk

        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(self.worker, [publish, publish]))
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(Recipient.objects.filter(revision_id=ids[0]).count(), 2)
        self.assertEqual(Outbox.objects.filter(recipient__revision_id=ids[0]).count(), 2)

    def test_a_draft_is_published_changed_or_deleted_but_never_half_of_each(self):
        publisher = User.objects.get(username="publisher")
        values = {"kind": "general", "body": "Body", "summary": "Summary"}
        area = Area.objects.get(name="General", scope_id=1)
        for turn in range(4):
            draft = publishing.write_revision(publisher, {**values, "area": area, "title": f"Draft {turn}"})

            def attempt(work):
                try:
                    work()
                    return True
                except (ValidationError, Revision.DoesNotExist):
                    return False

            def publish():
                return attempt(lambda: publishing.transition(publisher, draft, "publish"))

            def edit():
                return attempt(
                    lambda: publishing.edit_draft(publisher, draft, {**values, "title": f"Edited {turn}"})
                )

            def delete():
                return attempt(lambda: publishing.delete_draft(publisher, draft))

            with ThreadPoolExecutor(max_workers=3) as pool:
                published, edited, deleted = pool.map(self.worker, [publish, edit, delete])
            self.assertNotEqual(published, deleted)
            left = Revision.objects.filter(pk=draft.pk).first()
            if deleted:
                self.assertIsNone(left)
                self.assertFalse(Recipient.objects.filter(revision_id=draft.pk).exists())
            else:
                self.assertEqual(
                    (left.state, left.title), ("published", f"{'Edited' if edited else 'Draft'} {turn}")
                )
                self.assertEqual(left.recipients.count(), 2)

    def test_simultaneous_quiet_fixes_move_the_students_once(self):
        publisher = User.objects.get(username="publisher")
        values = {"body": "Body", "summary": "Summary"}
        area = Area.objects.get(name="General", scope_id=1)
        post = publishing.write_revision(
            publisher, {**values, "area": area, "kind": "general", "title": "One"}
        )
        publishing.transition(publisher, post, "publish")
        drafts = [
            publishing.write_revision(publisher, {**values, "title": title}, post.item)
            for title in ("Two", "Three")
        ]

        def fix(draft):
            try:
                publishing.transition(publisher, draft, "publish", tell=False)
                return draft
            except ValidationError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            done = list(pool.map(self.worker, [lambda: fix(drafts[0]), lambda: fix(drafts[1])]))
        # Whoever comes second is told about the first one, and undoes nothing without looking.
        [first] = [draft for draft in done if draft]
        self.assertEqual(Recipient.objects.filter(revision__item=post.item).count(), 2)
        self.assertEqual(first.recipients.count(), 2)
        self.assertEqual(publishing.operative(post.item), first)

    def test_simultaneous_year_confirmation_moves_everyone_once(self):
        draft = year_change.start(User.objects.get(username="owner"))
        reviewed = year_change.Plan(draft).fingerprints()

        def confirm():
            done = year_change.confirm(User.objects.get(username="owner"), draft.pk, reviewed, "Synthetic")
            return str(done.operation_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [confirm, confirm]))
        self.assertEqual(results[0], results[1])
        student = User.objects.get(username="student").student
        self.assertEqual(Membership.objects.filter(student=student).count(), 2)
        self.assertEqual(Batch.objects.exclude(period=draft.source).count(), 12)

    def test_simultaneous_timetable_publication_happens_once(self):
        publisher = User.objects.get(username="publisher")
        copy = documents.copy(publisher, DocumentImport.objects.get(kind="timetable"))
        documents.edit_row(publisher, copy, "m1", {"rooms": ["303"]})
        copy.refresh_from_db()
        reviewed = documents.review(copy)["fingerprint"]

        def publish():
            try:
                documents.publish(User.objects.get(username="publisher"), copy, reviewed)
                return "published"
            except ValidationError:
                return "refused"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [publish, publish]))
        self.assertCountEqual(results, ["published", "refused"])
        self.assertEqual(copy.coverages.count(), 2)
        self.assertEqual(Recipient.objects.filter(revision__documents=copy).count(), 2)

    def test_simultaneous_lab_splits_save_once(self):
        batch = Membership.objects.get(student__user__username="student").batch
        data = {
            "batch": batch,
            "labs": [{"id": None, "name": "One"}, {"id": None, "name": "Two"}],
            "removed": [],
            "split": "everyone",
        }
        reviewed = batches.LabPlan(batch, data).reviewed()

        def save():
            try:
                batches.save_labs(User.objects.get(username="owner"), {**data, "reviewed": reviewed})
                return "saved"
            except ValidationError:
                return "refused"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [save, save]))
        self.assertCountEqual(results, ["saved", "refused"])
        self.assertEqual(batch.lab_groups.count(), 2)

    def test_nobody_lands_in_a_batch_that_is_removed_at_that_moment(self):
        """The move waits for the removal, then sees that the batch is gone."""
        owner, student = User.objects.get(username="owner"), Student.objects.get(user__username="student")
        old = roster.current_membership(student, timezone.now())
        spare = batches.add(
            owner,
            {"period": old.batch.period, "year": 2, "name": "Spare", "capacity": None, "labs": ["Kept"]},
        )
        subject = Subject.objects.create(code="SPARE", name="Spare")
        academic.create_offering(
            owner, {"subject": subject, "period": old.batch.period, "batches": [spare]}
        )  # In use, so it is archived and not deleted.
        removed = Event()

        def remove():
            with transaction.atomic():
                batches.remove(owner, spare, "Synthetic")
                removed.set()
                sleep(0.5)

        def move():
            removed.wait(20)
            data = {"students": [student.pk], "status": "active", "batch": spare.pk, "acknowledged": True}
            client = Client()
            client.force_login(owner)
            return client.post(
                "/api/roster/move",
                {**data, "operation_id": str(uuid.uuid4()), "reason": "Synthetic"},
                content_type="application/json",
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            gone, moved = pool.submit(self.worker, remove), pool.submit(self.worker, move)
            gone.result()
            self.assertIn("Somebody removed this batch", moved.result().content.decode())
        self.assertEqual(roster.current_membership(student, timezone.now()), old)

    def test_simultaneous_undo_restores_a_student_once(self):
        owner = User.objects.get(username="owner")
        student = User.objects.get(username="student").student
        prior = Membership.objects.get(student=student)
        batch = Batch.objects.filter(period=prior.batch.period, year=prior.batch.year).exclude(
            pk=prior.batch_id
        )
        moved = roster.move(
            owner,
            uuid.uuid4(),
            {
                "students": [student.pk],
                "status": "active",
                "batch": batch.first(),
                "reason": "Synthetic move",
            },
        )

        def undo():
            try:
                roster.undo(User.objects.get(username="owner"), uuid.uuid4(), moved.pk, "Concurrent undo")
                return "undone"
            except ValidationError:
                return "nothing left"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [undo, undo]))
        self.assertCountEqual(results, ["undone", "nothing left"])
        self.assertEqual(Membership.objects.filter(student=student).count(), 3)
        self.assertEqual(roster.current_membership(student, timezone.now()).batch_id, prior.batch_id)

    def test_simultaneous_import_confirmation_creates_accounts_once(self):
        owner = User.objects.get(username="owner")
        student = User.objects.get(username="student").student
        batch = Membership.objects.get(student=student).batch
        inputs = student_groups.PreviewInput(
            data={
                "file": "Name,Email,Roll No.\nAya Sen,concurrent@example.invalid,CONCURRENT-1\n",
                "period": batch.period_id,
                "year": batch.year.number,
                "cohort": student.admission_cohort_id,
                "batches": [{"name": batch.name, "labs": ["One", "Two"]}],
                "strategy": "balanced",
            }
        )
        inputs.is_valid(raise_exception=True)
        preview = student_groups.preview(owner, inputs.validated_data)

        def confirm():
            return student_groups.confirm(
                User.objects.get(username="owner"), preview["id"], "Concurrent confirmation"
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [confirm, confirm]))
        self.assertTrue(all(result["count"] == 1 for result in results))
        self.assertEqual(User.objects.filter(email="concurrent@example.invalid").count(), 1)
        self.assertEqual(AccountMail.objects.count(), 0)

    def test_reset_token_can_be_consumed_once_under_concurrency(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        user = User.objects.get(username="publisher")
        data = {
            "uid": urlsafe_base64_encode(force_bytes(user.pk)),
            "token": default_token_generator.make_token(user),
            "password": "Concurrent-Campus#3827",
            "confirmation": "Concurrent-Campus#3827",
        }

        def reset():
            try:
                account_recovery.confirm(data)
                return "saved"
            except ValidationError:
                return "invalid"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [reset, reset]))
        self.assertCountEqual(results, ["saved", "invalid"])

    def test_request_limits_apply_across_concurrent_workers(self):
        def attempt():
            return account_recovery.allowed("synthetic-test", "same-key", 1, 3600)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, [attempt, attempt]))
        self.assertCountEqual(results, [True, False])
        self.assertEqual(AuthRateLimit.objects.get().count, 1)

    def test_wrong_passwords_have_a_limit_among_right_ones_at_the_same_moment(self):
        user = User.objects.get(username="publisher")
        user.set_password("Synthetic-Now#4417")
        user.save()

        def change(old):
            client = Client()
            client.force_login(user)
            sent = {"current_password": old, "new_password": "password1234"}
            return client.post("/api/password", sent, content_type="application/json").json()["detail"][0]

        tries = [partial(change, old) for old in ("wrong", "Synthetic-Now#4417") * 16]
        with ThreadPoolExecutor(max_workers=6) as pool:
            answers = list(pool.map(self.worker, tries))
        wrong = sum("incorrect" in answer for answer in answers)
        # A right one counts while it is looked at, so a wrong one beside it may be refused early, never late.
        self.assertTrue(10 - 5 <= wrong <= 10, wrong)
        self.assertEqual(AuthRateLimit.objects.get().count, wrong)
        for _ in range(10 - wrong):
            self.assertIn("incorrect", change("wrong"))
        self.assertIn("Too many attempts", change("Synthetic-Now#4417"))

    def test_simultaneous_guest_events_do_not_lose_increments(self):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory
        from portal import view_analytics
        from portal.models import GuestViewDaily

        revision = Revision.objects.filter(state="published").first()

        def record():
            request = RequestFactory().post("/api/public/revisions/view")
            request.user = AnonymousUser()
            view_analytics.record_guest_view(request, revision.pk)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(self.worker, [record] * 12))
        self.assertEqual(GuestViewDaily.objects.count(), 1)
        self.assertEqual(GuestViewDaily.objects.get().views, 12)

    def test_simultaneous_meeting_creation_retry_captures_one_audience(self):
        from portal import meetings
        from portal.models import Meeting

        values = {
            "operation": uuid.uuid4(),
            "title": "Concurrent meeting",
            "audience": ["college"],
            "starts": timezone.now(),
            "mode": "link",
            "join_uri": "https://meet.google.com/abc-defg-hij",
        }

        def create():
            return meetings.create(User.objects.get(username="owner"), values).pk

        with ThreadPoolExecutor(max_workers=3) as pool:
            ids = list(pool.map(self.worker, [create] * 3))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(Meeting.objects.count(), 1)
        self.assertEqual(Meeting.objects.get().audience.count(), 2)

    def test_concurrent_scan_workers_claim_each_upload_once(self):
        import tempfile
        import sys
        from pathlib import Path
        from django.core.files.uploadedfile import SimpleUploadedFile
        from portal import files, upload_scanning
        from portal.models import FormVersion, Upload

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scanner = root / "scanner"
            scanner.write_text(
                "#!" + sys.executable + "\nimport time\ntime.sleep(0.2)\nraise SystemExit(0)\n"
            )
            scanner.chmod(0o700)
            from s3_test_support import mock_upload_bucket

            with mock_upload_bucket(), override_settings(UPLOAD_SCAN_COMMAND=str(scanner)):
                files.store(
                    User.objects.get(username="student"),
                    SimpleUploadedFile("scan.pdf", b"%PDF-1.4\nsynthetic"),
                    form_version=FormVersion.objects.first(),
                )
                with ThreadPoolExecutor(max_workers=3) as pool:
                    result = list(pool.map(self.worker, [upload_scanning.process_one] * 3))
                self.assertEqual(result.count(True), 1)
                upload = Upload.objects.get()
                self.assertEqual(upload.scan_attempts, 1)
                self.assertEqual(upload.scan, "clean")

    def test_nobody_waits_while_a_file_is_stored_or_read(self):
        """While a file is on its way, another connection can still take the lock of the portal."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        from portal import files, forms, upload_storage
        from portal.models import FormVersion, PortalState, Upload
        from s3_test_support import mock_upload_bucket

        def lock():
            with transaction.atomic():
                PortalState.objects.select_for_update(nowait=True).get(pk=1)
            return True

        def pdf():
            return SimpleUploadedFile("file.pdf", b"%PDF-1.4 text")

        used = []

        def watched(name, work):
            def run(*args):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(self.worker, lock).result()
                used.append(name)
                return work(*args)

            return patch.object(upload_storage, name, run)

        student, publisher = (User.objects.get(username=name) for name in ("student", "publisher"))
        version = FormVersion.objects.first()
        FormVersion.objects.filter(pk=version.pk).update(
            schema={"fields": [{"id": "proof", "type": "upload", "label": "Proof", "required": True}]}
        )
        version.refresh_from_db()
        post = {"kind": "general", "title": "T", "body": "B", "summary": "S", "effective_at": timezone.now()}
        with (
            mock_upload_bucket(),
            watched("put", upload_storage.put),
            watched("read", upload_storage.read),
        ):
            proof = files.store(student, pdf(), form_version=version)
            Upload.objects.filter(pk=proof.pk).update(scan="clean")
            forms.submit(student, version, {"proof": str(proof.pk)})
            self.assertEqual(used, ["put", "read"])
            draft = publishing.write_revision(publisher, {**post, "audience": ["college"]})
            for _ in range(2):
                files.store(publisher, pdf(), revision=draft)
            Upload.objects.filter(revision=draft).update(scan="clean")
            publishing.transition(publisher, draft, "publish")
            used.clear()
            correction = publishing.new_version(publisher, post, draft.item)
            self.assertEqual((used, correction.attachments.count()), (["read", "put"] * 2, 2))
            used.clear()
            documents.create(User.objects.get(username="owner"), "seating", "Plan", [pdf()])
            self.assertEqual(used, ["put"])

    def while_waiting(self, change, *requests):
        """What requests answer that arrive while somebody else makes a change."""

        def send(request):
            client = Client(raise_request_exception=False)
            client.force_login(User.objects.get(username="owner"))
            return client.post("/api/" + request[0], request[1], content_type="application/json").status_code

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            with transaction.atomic():
                access.lock_portal()
                answers = [pool.submit(self.worker, lambda r=r: send(r)) for r in requests]
                time.sleep(2)
                change()
            return [answer.result() for answer in answers]

    def test_roles_and_overrides_that_change_while_somebody_waits(self):
        owner, area = User.objects.get(username="owner"), Area.objects.get(name="General", scope_id=1)
        role = Role.objects.create(name="Held", rank=1)
        held = Assignment.objects.create(user=owner, role=role, scope_id=1, assigned_by=owner, reason="x")
        revoke = ("assignments/revoke", {"id": held.pk, "reason": "x"})
        self.assertEqual(self.while_waiting(lambda: None, revoke, revoke), [200, 200])
        self.assertEqual(Audit.objects.filter(action="role.revoke", target=str(held.pk)).count(), 1)
        move = (f"roles/{role.pk}/move", {"direction": "up", "reason": "x"})
        self.assertEqual(self.while_waiting(lambda: access.delete_role(owner, role, "x"), move), [400])
        # An override for a section that just became independent stays in that section.
        denies = ["content.general.write"]
        save = ("overwrites", {"area_id": area.pk, "allows": [], "denies": denies, "reason": "x"})
        self.assertEqual(
            self.while_waiting(lambda: access.set_area_sync(owner, area, False, "x"), save), [200]
        )
        saved = Overwrite.objects.get(role=None, member=None, denies=denies)
        self.assertEqual((saved.area, saved.category), (area, None))

    def asking(self, title):
        actor = User.objects.get(username="publisher")
        fields = {"kind": "general", "audience": ["college"], "body": "B", "summary": "S"}
        revision = publishing.write_revision(
            actor, {**fields, "title": title, "acknowledgement": True, "effective_at": timezone.now()}
        )
        return publishing.transition(actor, revision, "publish")

    def test_nobody_waits_for_a_slow_mail_service(self):
        """While an email is on its way, students confirm that post and others, and other emails go out."""
        first, second = (self.asking(title) for title in ("First", "Second"))
        Outbox.objects.all().delete()
        rows = [Outbox.objects.create(recipient=r) for r in first.recipients.order_by("pk")[:2]]
        self.assertEqual(len(rows), 2)
        sending, answer = threading.Event(), threading.Event()

        def slow(message, *args, **kwargs):
            sending.set()
            self.assertTrue(answer.wait(20))
            return 1

        def confirm(revision):
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '3s'")
            recipient = revision.recipients.order_by("pk").first()
            return post_requests.stamp(recipient.user, revision, "confirm").acknowledged_at

        def deliver():
            call_command("deliver_notifications", verbosity=0)

        with patch("django.core.mail.EmailMessage.send", slow), ThreadPoolExecutor(max_workers=3) as pool:
            try:
                worker = pool.submit(self.worker, deliver)
                self.assertTrue(sending.wait(20))
                for revision in (first, second):
                    self.assertTrue(pool.submit(self.worker, lambda r=revision: confirm(r)).result(10))
                sending.clear()
                another = pool.submit(self.worker, deliver)
                # It takes the next email, not the one that is already on its way.
                self.assertTrue(sending.wait(10))
            finally:
                answer.set()
            worker.result(20)
            another.result(20)
        found = Outbox.objects.filter(pk__in=[row.pk for row in rows]).values_list("status", "attempts")
        self.assertEqual(list(found), [("sent", 1)] * 2)

    def test_mail_goes_out_while_a_student_answers(self):
        """The post is locked by an answer for a moment. That is no reason to end the round."""
        revision = self.asking("Answered")
        Outbox.objects.all().delete()
        Outbox.objects.create(recipient=revision.recipients.first())
        with transaction.atomic():
            ContentItem.objects.select_for_update().get(pk=revision.item_id)
            with ThreadPoolExecutor(max_workers=1) as pool:
                work = lambda: call_command("deliver_notifications", verbosity=0)  # noqa: E731
                pool.submit(self.worker, work).result(20)
        self.assertEqual(Outbox.objects.get().status, "sent")

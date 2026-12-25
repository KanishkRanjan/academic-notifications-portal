"""What each email says: one short line, what to do and until when, and one address."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from portal import emails, onboarding, polls, publishing, reminders
from portal.models import AccountMail, Outbox, Recipient, Reminder, StudentRecovery

from test_post_requests import RequestData


@override_settings(
    DEBUG=True,
    ACCOUNT_PUBLIC_ORIGIN="https://campus.example.edu",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class EmailTests(RequestData, TestCase):
    def body(self, post, name="a1"):
        subject, body = emails.post(Recipient.objects.get(revision=post, user=self.people[name]))
        self.assertEqual(subject, post.title)
        return body.replace(f"https://campus.example.edu/?post={post.item_id}", "LINK")

    def reminder(self, post, note="", name="a1"):
        sent = Reminder.objects.create(
            revision=post, kind="staff", sent_by=self.owner, note=note, at=timezone.now()
        )
        recipient = Recipient.objects.get(revision=post, user=self.people[name])
        row = Outbox(recipient=recipient, reason=f"{reminders.PREFIX}{sent.pk}")
        subject, body = emails.reminder(row, reminders.PREFIX)
        self.assertEqual(subject, f"Reminder: {post.title}")
        return body.replace(f"https://campus.example.edu/?post={post.item_id}", "LINK")

    def test_a_post_says_its_short_line_and_what_to_do(self):
        due = emails.when(self.now + timedelta(days=3))
        for asks, expected in (
            ({}, "Synthetic\n\nRead it in Campus:\nLINK"),
            ({"deadline": 3}, f"Synthetic\n\nDeadline: {due}\n\nRead it in Campus:\nLINK"),
            ({"question": "Stay?"}, "Synthetic\n\nReply:\nLINK"),
            ({"question": "Stay?", "deadline": 3}, f"Synthetic\n\nReply by {due}:\nLINK"),
            (
                {"question": "Stay?", "ack": True, "deadline": 3},
                f"Synthetic\n\n- Read and confirm by {due}\n- Reply by {due}\n\nOpen it in Campus:\nLINK",
            ),
        ):
            with self.subTest(asks=asks):
                self.assertEqual(self.body(self.ask(**asks)), expected)

    def test_the_line_never_repeats_the_title_or_says_first_version(self):
        text = "# Heading\n\n- Bring your [college card](https://example.edu/card).\n- Come early."
        for values, expected in (
            ({"summary": "Notice", "body": text}, "Bring your college card. Come early."),
            ({"summary": "Notice", "body": "word " * 100}, None),
            ({"kind": "exam", "summary": "First version"}, "Synthetic body."),
            ({"kind": "policy", "description": "Your own work only."}, "Your own work only."),
        ):
            post = self.ask(**values) if values.get("kind") != "policy" else self.policy(**values)
            line = self.body(post).split("\n\n")[0]
            if expected:
                self.assertEqual(line, expected)
            else:
                self.assertTrue(line.endswith("word…") and len(line) <= 240, line)

    def policy(self, item=None, **values):
        policy = publishing.write_revision(
            self.publisher,
            {
                "audience": ["college"],
                "title": "Rules",
                "body": "Body.",
                "summary": "First version",
                "topics": ["academic-integrity"],
                **values,
                "kind": "policy",
            },
            item,
        )
        for actor, action in (
            (self.publisher, "review"),
            (self.owner, "approve"),
            (self.publisher, "publish"),
        ):
            publishing.transition(actor, policy, action)
        policy.refresh_from_db()
        return policy

    def test_a_changed_policy_says_what_changed(self):
        first = self.policy()
        self.assertTrue(self.body(first).startswith("Body."))
        again = self.policy(item=first.item, summary="Labs are included")
        self.assertTrue(self.body(again).startswith("What changed: Labs are included\n\n"))

    def test_the_start_of_a_message_has_no_marks(self):
        body = "# Trip\n* First\n- Second\nSee [Set](https://example.com/Set_(maths)) and [b](https://b.example)."
        self.assertEqual(emails.opening(body), "First Second See Set and b.")

    def test_a_reminder_says_what_is_missing_or_the_note(self):
        due = emails.when(self.now + timedelta(days=3))
        post = self.ask(question="Stay?", deadline=3)
        self.assertEqual(self.reminder(post), f"You have not replied yet.\n\nReply by {due}:\nLINK")
        self.assertEqual(self.reminder(post, "Today, please."), f"Today, please.\n\nReply by {due}:\nLINK")
        self.assertEqual(
            self.reminder(self.ask()), "You have not opened this yet.\n\nRead it in Campus:\nLINK"
        )
        late = self.ask(ack=True, deadline=-1)
        was = emails.when(late.deadline)
        self.assertEqual(
            self.reminder(late),
            f"You have not confirmed that you read this.\n\nRead and confirm. It was due {was}:\nLINK",
        )

    def test_only_what_is_left_for_this_student_is_named(self):
        poll = self.make_poll()
        post = self.ask(ack=True, poll_id=poll.pk)
        self.set(post, "a1", acknowledged_at=timezone.now())
        self.assertTrue(self.reminder(post).startswith("You have not answered the poll yet."))
        self.assertIn("- Answer the poll by", self.reminder(post, name="a2"))
        polls.vote(self.people["a1"], poll, 0)
        self.assertEqual(self.body(post), "Synthetic\n\nRead it in Campus:\nLINK")

    def test_the_year_is_named_only_when_it_is_another_one(self):
        now = timezone.now().replace(month=6, day=5, hour=6, minute=0)
        self.assertRegex(emails.when(now), r"^[A-Z][a-z]{2} 5 Jun, 11:30$")
        self.assertRegex(emails.when(now.replace(year=now.year + 1)), rf"^\w+ 5 Jun {now.year + 1}, 11:30$")

    def test_account_emails(self):
        staff = User.objects.create_user("sam.rivera", "sam@example.invalid", "x" * 20, first_name="Sam")
        stamp = onboarding.stamp(staff)
        row = AccountMail(user=staff, purpose="invite", credential_stamp=stamp)
        self.assertEqual(
            emails.account(row, "LINK"),
            (
                "Set up your Campus account",
                "Hello Sam,\n\nChoose your password:\nLINK\n\n"
                "Your username is sam.rivera.\nThe link works once, for 60 minutes.",
            ),
        )
        row.purpose = "reset"
        subject, body = emails.account(row, "LINK")
        self.assertEqual(subject, "Reset your Campus password")
        self.assertIn("Choose a new password:\nLINK\n", body)
        self.assertTrue(body.endswith("If you did not ask for this, ignore this email."))
        row = AccountMail(user=self.people["a1"], purpose="welcome")
        self.assertEqual(
            emails.account(row, None),
            ("Sign in to Campus", "Sign in with your college Google account:\nhttps://campus.example.edu"),
        )
        row = AccountMail(user=self.people["a1"], purpose="recovery")
        row.recovery = StudentRecovery(expires=self.now + timedelta(minutes=30))
        self.assertIn(f"until {emails.when(row.recovery.expires)}.", emails.account(row, "LINK")[1])

    def test_a_line_break_in_a_title_does_not_stop_the_email(self):
        post = self.publish("Fees\nBcc: other@example.edu")
        Outbox.objects.filter(recipient__user=self.people["a1"]).update(next_attempt=self.now)
        call_command("deliver_notifications", verbosity=0)
        sent = [m for m in mail.outbox if m.to == [self.people["a1"].email]]
        self.assertEqual([m.subject for m in sent], ["Fees Bcc: other@example.edu"], post.pk)

    def test_only_the_newest_version_that_somebody_has_is_sent(self):
        first = self.publish("Fee is 500", days=1)
        only_first = self.people["b1"]
        newer = publishing.write_revision(
            self.publisher,
            {
                "kind": "general",
                "title": "Fee is 600",
                "body": "Synthetic body.",
                "summary": "Synthetic",
                "effective_at": self.now,
            },
            first.item,
        )
        publishing.transition(self.publisher, newer, "publish")
        Outbox.objects.filter(recipient__revision=newer, recipient__user=only_first).delete()
        Recipient.objects.filter(revision=newer, user=only_first).delete()
        call_command("deliver_notifications", verbosity=0)
        subjects = {m.to[0]: [] for m in mail.outbox}
        for message in mail.outbox:
            subjects[message.to[0]].append(message.subject)
        self.assertEqual(subjects[self.people["a1"].email], ["Fee is 600"])
        self.assertEqual(subjects[only_first.email], ["Fee is 500"])
        old = Outbox.objects.filter(recipient__revision=first).exclude(recipient__user=only_first)
        self.assertEqual(set(old.values_list("status", flat=True)), {"skipped"})

    def test_what_is_delivered_is_plain_text_with_one_address(self):
        self.ask(question="Stay?", deadline=3)
        call_command("deliver_notifications", verbosity=0)
        self.assertTrue(mail.outbox)
        for message in mail.outbox:
            self.assertEqual((message.content_subtype, message.alternatives), ("plain", []))
            links = [word for word in message.body.split() if word.startswith("http")]
            self.assertEqual(len(links), 1)

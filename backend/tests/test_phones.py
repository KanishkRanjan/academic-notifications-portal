"""Phone notifications: who gets them, what they say, and when they stop."""

import base64
import json
import os
import re
import uuid
from datetime import timedelta
from unittest.mock import patch

import http_ece
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from py_vapid import Vapid
from urllib3.exceptions import MaxRetryError

from portal import meetings, phones, reminders
from portal.models import DeliveryAttempt, Outbox, Phone, Recipient

from test_reports import ReportData

ON = override_settings(
    DEBUG=True,
    PUSH_PRIVATE_KEY=phones.new_key(),
    PUSH_CONTACT="mailto:portal@example.invalid",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)


class Browser:
    """What a phone keeps to itself: the keys that open its notifications."""

    def __init__(self, name, host="fcm.googleapis.com"):
        self.endpoint = f"https://{host}/send/{name}"
        self.key, self.auth = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
        self.point = self.key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

    def subscription(self, **changes):
        return {
            "endpoint": self.endpoint,
            "p256dh": phones.encode(self.point),
            "auth": phones.encode(self.auth),
            **changes,
        }

    def read(self, body):
        return json.loads(http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth))


class Service:
    """Stands in for the push services. It records what arrives and answers as told."""

    def __init__(self):
        self.calls, self.answers = [], {}

    def __call__(self, session, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.answers.get(url), Exception):
            raise self.answers[url]
        answer = requests.Response()
        answer.status_code = self.answers.get(url, 201)
        if answer.status_code == 0:
            raise requests.ConnectionError(url)
        return answer


@ON
class PhoneTests(ReportData, TestCase):
    def setUp(self):
        Outbox.objects.all().delete()
        self.service = Service()
        patcher = patch("requests.Session.post", autospec=True, side_effect=self.service)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.a1, self.a2 = self.people["a1"], self.people["a2"]

    def post(self, user, path, data, status=200):
        response = self.client_for(user).post(f"/api/{path}", data, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def turn_on(self, user, name=None, **kwargs):
        browser = Browser(name or user.username, **kwargs)
        self.post(user, "phones", browser.subscription())
        return browser

    def queued(self, post, **filters):
        return Outbox.objects.filter(recipient__revision=post, channel="phone", **filters)

    def deliver(self):
        call_command("deliver_notifications", verbosity=0)

    # --- turning it on and off ----------------------------------------------------------------

    def test_only_known_services_with_real_keys_are_accepted(self):
        for host in (
            "fcm.googleapis.com",
            "web.push.apple.com",
            "updates.push.services.mozilla.com",
            "db5p.notify.windows.com",
        ):
            self.turn_on(self.a1, "ok", host=host)
        self.assertEqual(Phone.objects.count(), 4)
        good = Browser("x")
        bad = [
            f"{scheme}://{host}/x"
            for scheme, host in (
                ("http", "fcm.googleapis.com"),
                ("https", "127.0.0.1"),
                ("https", "fcm.googleapis.com.example.com"),
                ("https", "fcm.googleapis.com:8443"),
                ("https", "user@fcm.googleapis.com"),
                ("https", "evil-push.apple.com"),
                ("https", "[::1"),
            )
        ]
        for endpoint in [*bad, "", None, 5, "https://fcm.googleapis.com/" + "x" * 1000]:
            self.post(self.a1, "phones", good.subscription(endpoint=endpoint), 400)
        wrong_point = phones.encode(b"\x04" + b"\x01" * 64)
        for change in ({"p256dh": wrong_point}, {"p256dh": "?"}, {"p256dh": None}, {"auth": "AAAA"}):
            self.post(self.a1, "phones", good.subscription(**change), 400)
        self.assertEqual(Phone.objects.count(), 4)

    def test_a_phone_belongs_to_the_last_person_and_tells_nobody_else(self):
        browser = self.turn_on(self.a1)
        where = {"endpoint": browser.endpoint}
        self.assertEqual(self.post(self.a1, "phones/check", where), {"on": True})
        self.post(self.a2, "phones", browser.subscription())
        self.assertEqual(Phone.objects.get().user, self.a2)
        # Somebody else signs in on this phone without turning anything on.
        self.assertEqual(self.post(self.a1, "phones/check", where), {"on": False})
        self.assertFalse(Phone.objects.exists())
        self.turn_on(self.a1)
        self.post(self.a1, "phones/remove", where)
        self.assertFalse(Phone.objects.exists())

    def test_visitors_cannot_use_it_and_old_phones_make_room(self):
        response = self.client.post(
            "/api/phones", Browser("v").subscription(), content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)
        for number in range(12):
            self.turn_on(self.a1, f"phone-{number}")
        left = {p.endpoint.rsplit("-", 1)[1] for p in Phone.objects.all()}
        self.assertEqual(left, {str(n) for n in range(2, 12)})

    # --- who gets one ----------------------------------------------------------------------------

    def test_whatever_reaches_the_inbox_reaches_the_phone(self):
        for name in ("a1", "a2", "a3", "a4"):
            self.turn_on(self.people[name])
        category = self.publish("First").item.area.category
        choice = {"category_id": category.pk, "inbox": True, "email": False}
        self.post(self.a1, "preferences", choice)
        self.post(self.a2, "preferences", {**choice, "inbox": False})
        User.objects.filter(pk=self.people["a3"].pk).update(is_active=False)
        post = self.publish("Second")
        # a1 chose the inbox only, a2 chose nothing, a3 left, a5 has no phone.
        self.assertEqual({r.recipient.user for r in self.queued(post)}, {self.a1, self.people["a4"]})
        required = self.publish("Required", mandatory=True, mandatory_reason="Safety")
        self.assertEqual(
            {r.recipient.user for r in self.queued(required)}, {self.a1, self.a2, self.people["a4"]}
        )

    def test_choices_made_before_a_planned_post_starts_count(self):
        a3, category = self.people["a3"], self.publish("First").item.area.category_id
        Outbox.objects.all().delete()
        self.turn_on(self.a1)
        self.post(a3, "preferences", {"category_id": category, "inbox": False, "email": False})
        planned = self.publish("On Monday", days=-3)
        required = self.publish("Required", days=-3, mandatory=True, mandatory_reason="Safety")
        self.post(self.a1, "preferences", {"category_id": category, "inbox": False, "email": False})
        self.turn_on(self.a2)
        self.turn_on(a3)
        self.post(a3, "preferences", {"category_id": category, "inbox": True, "email": True})
        with patch("django.utils.timezone.now", return_value=self.now + timedelta(days=4)):
            self.deliver()
            sent = Outbox.objects.filter(status="sent")
            for post, inbox in ((planned, False), (required, True)):
                got = {
                    (r.recipient.user_id, r.channel)
                    for r in sent.filter(recipient__revision=post).select_related("recipient")
                }
                for user, wanted in ((self.a1, inbox), (self.a2, True), (a3, True)):
                    channels = {channel for pk, channel in got if pk == user.pk}
                    self.assertEqual(channels, {"email", "phone"} if wanted else set(), (post, user))
                titles = [p["title"] for p in self.read(self.a1, "inbox")]
                self.assertEqual(post.title in titles, inbox)

    def test_turning_messages_off_stops_those_that_still_wait(self):
        self.turn_on(self.a1)
        post = self.publish()
        choice = {"category_id": post.item.area.category_id, "inbox": True, "email": False}
        self.post(self.a1, "preferences", choice)
        self.deliver()
        rows = Outbox.objects.filter(recipient__revision=post, recipient__user=self.a1)
        self.assertEqual(dict(rows.values_list("channel", "status")), {"email": "skipped", "phone": "sent"})

    # --- what arrives ----------------------------------------------------------------------------

    def test_a_notice_is_encrypted_signed_and_says_only_the_title_and_kind(self):
        browser = self.turn_on(self.a1)
        post = self.publish("Bring your laptop")
        self.deliver()
        ((url, sent),) = self.service.calls
        self.assertEqual((url, sent["allow_redirects"]), (browser.endpoint, False))
        self.assertNotIn(b"laptop", sent["data"])
        self.assertEqual(
            browser.read(sent["data"]),
            {
                "title": "Bring your laptop",
                "body": phones.KINDS[post.item.kind],
                "url": f"/?post={post.item_id}",
                "tag": f"post-{post.item_id}",
            },
        )
        headers = {k.lower(): v for k, v in sent["headers"].items()}
        self.assertTrue(Vapid.verify(headers["authorization"]))
        claims = headers["authorization"].split("t=")[1].split(",")[0].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(claims + "=="))
        self.assertEqual(claims["aud"], "https://fcm.googleapis.com")
        self.assertEqual(self.queued(post).get().status, "sent")
        self.deliver()
        self.assertEqual(len(self.service.calls), 1)

    def test_the_open_portal_accepts_the_address_of_every_notice(self):
        """`onNotification` in the browser opens only the addresses that it knows."""
        source = (settings.BASE_DIR.parent / "frontend/lib/phone.ts").read_text()
        known = re.search(r"/(\^.+\$)/\.test\(data\.open\)", source)[1].replace(r"\/", "/")
        post = self.publish("Read this")
        starts = timezone.now() + timedelta(days=1)
        meeting = meetings.create(
            self.owner,
            {
                "title": "Mentor hour",
                "starts": starts,
                "audience": [f"batch:{self.a.pk}"],
                "operation": uuid.uuid4(),
                "mode": "link",
                "join_uri": "https://meet.google.com/abc-defg-hij",
            },
        )
        for revision in (post, meeting.notice.revisions.get()):
            row = Outbox(recipient=revision.recipients.first())
            self.assertRegex(phones.notice(row, False)["url"], known)
        for other in (
            "https://example.invalid/",
            "//example.invalid",
            "/api/logout",
            "/meetings?meeting=1&x=/",
        ):
            self.assertNotRegex(other, known)

    def test_a_closed_account_gets_no_waiting_message(self):
        self.turn_on(self.a1)
        post = self.publish("Later")
        User.objects.filter(pk=self.a1.pk).update(is_active=False)
        self.deliver()
        self.assertEqual(self.service.calls, [])
        reached = {address for message in mail.outbox for address in message.to}
        self.assertNotIn(self.a1.email, reached)
        self.assertIn(self.a2.email, reached)
        rows = Outbox.objects.filter(recipient__revision=post, recipient__user=self.a1)
        self.assertEqual(
            set(rows.values_list("channel", "status", "error")),
            {(channel, "skipped", "The account is inactive.") for channel in ("email", "phone")},
        )
        self.assertEqual(DeliveryAttempt.objects.filter(outbox__in=rows, outcome="skipped").count(), 2)

    def test_a_reminder_rings_once_and_stops_when_it_is_done(self):
        one, two = self.turn_on(self.a1), self.turn_on(self.a2)
        post = self.publish("Confirm this")
        Outbox.objects.all().delete()
        ids = Recipient.objects.filter(revision=post, user__in=[self.a1, self.a2])
        reminders.remind(self.owner, post.pk, list(ids.values_list("pk", flat=True)), "Seat 14")
        ids.filter(user=self.a2).update(opened_at=timezone.now(), acknowledged_at=timezone.now())
        self.deliver()
        self.assertEqual([url for url, _ in self.service.calls], [one.endpoint])
        said = one.read(self.service.calls[0][1]["data"])
        self.assertTrue(said["body"].startswith("Reminder: "))
        self.assertNotIn("Seat 14", json.dumps(said))
        self.assertEqual(self.queued(post, status="skipped").get().recipient.user, self.a2)
        self.assertNotEqual(one.endpoint, two.endpoint)

    # --- when sending goes wrong -----------------------------------------------------------------

    def test_a_removed_phone_is_forgotten_and_others_still_ring(self):
        gone, here = self.turn_on(self.a1, "gone"), self.turn_on(self.a1, "here")
        self.service.answers[gone.endpoint] = 410
        post = self.publish()
        self.deliver()
        self.assertEqual([p.endpoint for p in Phone.objects.all()], [here.endpoint])
        self.assertEqual(self.queued(post).get().status, "sent")
        self.service.answers[here.endpoint] = 404
        last = self.publish("Last")
        self.deliver()
        self.assertEqual(self.queued(last).get().status, "skipped")
        self.assertFalse(Phone.objects.exists())

    def test_a_failure_is_retried_later_without_naming_the_phone(self):
        browser = self.turn_on(self.a1)
        post = self.publish()
        for answer in (500, 0, 302, 429):
            self.service.answers[browser.endpoint] = answer
            self.queued(post).update(next_attempt=timezone.now())
            self.deliver()
            row = self.queued(post).get()
            self.assertEqual(row.status, "retry")
            self.assertGreater(row.next_attempt, timezone.now())
        self.queued(post).update(next_attempt=timezone.now())
        self.deliver()
        row = self.queued(post).get()
        self.assertEqual((row.status, row.attempts), ("failed", 5))
        kept = row.error + "".join(
            DeliveryAttempt.objects.filter(outbox=row).values_list("detail", flat=True)
        )
        self.assertNotIn("googleapis", kept)
        self.assertTrue(Phone.objects.exists())

    def test_a_service_that_cannot_be_reached_uses_up_no_tries_and_is_asked_once(self):
        google = [self.turn_on(self.people[n]) for n in ("a1", "a2")]
        apple = self.turn_on(self.people["a3"], host="web.push.apple.com")
        post = self.publish()
        for browser in google:
            gone = requests.ConnectionError(MaxRetryError(None, "/", "No route"))
            self.service.answers[browser.endpoint] = gone
        self.deliver()
        asked = [url for url, _ in self.service.calls]
        # One of the two students at Google, whoever comes first, and the one at Apple.
        self.assertEqual((len(asked), len({b.endpoint for b in google} & {*asked})), (2, 1))
        self.assertIn(apple.endpoint, asked)
        waiting = self.queued(post, status="queued")
        self.assertEqual(set(waiting.values_list("attempts", flat=True)), {0})
        self.assertEqual(waiting.count(), 2)
        waiting.update(next_attempt=timezone.now())
        self.service.answers.clear()
        self.service.calls.clear()
        self.deliver()
        self.assertCountEqual([url for url, _ in self.service.calls], [b.endpoint for b in google])

    def test_without_keys_everything_is_off(self):
        browser = self.turn_on(self.a1)
        waiting = self.publish("Waiting")
        with override_settings(PUSH_PRIVATE_KEY=""):
            self.assertEqual(self.read(self.a1, "session")["integrations"]["phone"], "")
            self.post(self.a1, "phones", browser.subscription(), 400)
            self.assertFalse(self.queued(self.publish("Quiet")).exists())
            self.deliver()
        self.assertEqual(self.queued(waiting).get().status, "skipped")
        self.assertEqual(self.service.calls, [])
        self.assertEqual(self.read(self.a1, "session")["integrations"]["phone"], phones.public_key())
        self.assertEqual(len(phones.decode(phones.public_key())), 65)

    # --- reports ---------------------------------------------------------------------------------

    def test_reports_count_email_and_phone_apart(self):
        browser = self.turn_on(self.a1)
        self.service.answers[browser.endpoint] = 500
        post = self.publish()
        self.deliver()
        self.queued(post).update(status="failed")
        rows = {r["user_id"]: r for r in self.read(self.owner, f"reports/posts/{post.item_id}")["recipients"]}
        self.assertEqual((rows[self.a1.pk]["email"], rows[self.a1.pk]["phone"]), ("sent", "failed"))
        self.assertEqual((rows[self.a2.pk]["email"], rows[self.a2.pk]["phone"]), ("sent", "off"))
        self.assertIn("a1@example.invalid", [m.to[0] for m in mail.outbox])
        listed = self.read(self.owner, "management/deliveries")["rows"]
        self.assertEqual({d["channel"] for d in listed}, {"email", "phone"})
        failed = [r for r in self.read(self.owner, "overview")["staff"]["waiting"] if r["type"] == "email"]
        self.assertEqual(failed, [])

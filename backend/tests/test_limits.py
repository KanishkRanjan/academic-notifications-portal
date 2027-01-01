"""Limits on how much one person or one address may ask for."""

import json
from threading import Event, Thread

from django.contrib.auth.models import AnonymousUser, User
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings

from portal import limits
from portal.models import AuthRateLimit

LIMITS = {"read": 80, "save": 40, "download": 10, "visitor": 120, "google": 60}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class AllowanceTests(SimpleTestCase):
    def setUp(self):
        self.clock = Clock()
        self.allowance = limits.Allowance(self.clock)

    def used(self, key="a", a_minute=60):
        count = 0
        while not self.allowance.wait(key, a_minute):
            count += 1
        return count

    def test_a_quarter_of_a_minute_at_once_and_then_a_steady_rate(self):
        self.assertEqual(self.used(), 15)
        self.assertEqual(self.allowance.wait("a", 60), 1)
        self.clock.now += 5
        self.assertEqual(self.used(), 5)
        self.clock.now += 3600
        self.assertEqual(self.used(), 15)  # waiting for longer never saves up more

    def test_the_wait_is_long_enough(self):
        self.used(a_minute=10)
        self.clock.now += self.allowance.wait("a", 10)
        self.assertEqual(self.allowance.wait("a", 10), 0)

    def test_asking_again_while_refused_does_not_make_it_longer(self):
        self.used()
        for _ in range(100):
            self.allowance.wait("a", 60)
        self.clock.now += 1
        self.assertEqual(self.allowance.wait("a", 60), 0)

    def test_each_key_has_its_own_and_only_so_many_are_remembered(self):
        self.used("a")
        self.assertEqual(self.used("b"), 15)
        for number in range(limits.MOST + 50):
            self.allowance.wait(number, 60)
        self.assertEqual(len(self.allowance.left), limits.MOST)


@override_settings(REQUEST_LIMITS=LIMITS)
class LimitMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.reached = 0
        self.portal = limits.LimitMiddleware(self.answer)
        self.portal.allowance = limits.Allowance(Clock())
        self.one, self.other = User(pk=71, username="one"), User(pk=72, username="other")

    def answer(self, request):
        self.reached += 1
        return HttpResponse("ok")

    def ask(self, path="/api/inbox", user=None, method="get", **meta):
        request = getattr(RequestFactory(), method)(path, **meta)
        request.user = user or AnonymousUser()
        return self.portal(request)

    def many(self, count, *args, **kwargs):
        return [self.ask(*args, **kwargs).status_code for _ in range(count)]

    def test_people_behind_one_address_are_counted_apart(self):
        self.assertEqual(self.many(21, user=self.one), [200] * 20 + [429])
        self.assertEqual(self.many(20, user=self.other), [200] * 20)
        # A visitor at the same address has a count of their own too.
        self.assertEqual(self.ask("/api/public/posts").status_code, 200)

    def test_another_address_does_not_help_somebody_signed_in(self):
        self.many(20, user=self.one)
        self.assertEqual(self.ask(user=self.one, REMOTE_ADDR="10.9.9.9").status_code, 429)

    def test_the_refusal_says_when_to_try_again_and_never_reaches_the_portal(self):
        self.many(20, user=self.one)
        response = self.ask(user=self.one)
        self.assertEqual((response.status_code, response["Cache-Control"]), (429, "no-store"))
        self.assertGreaterEqual(int(response["Retry-After"]), 1)
        self.assertRegex(json.loads(response.content)["detail"], r"^Too many requests\. Try again in \d+ sec")
        self.assertEqual(self.reached, 20)

    def test_saving_reading_and_downloading_are_counted_apart(self):
        self.assertEqual(self.many(11, user=self.one, method="post"), [200] * 10 + [429])
        self.assertEqual(self.ask(user=self.one).status_code, 200)
        self.assertEqual(self.many(11, "/api/export/students", self.one), [200] * 10 + [429])

    def test_signing_out_works_after_too_much_was_sent(self):
        self.many(11, user=self.one, method="post")
        self.assertEqual(self.ask("/api/logout", self.one, "post").status_code, 200)

    def test_visitors_are_counted_by_address_and_cannot_invent_one(self):
        self.assertEqual(self.many(31, "/api/public/posts"), [200] * 30 + [429])
        forged = {"HTTP_X_FORWARDED_FOR": "192.0.2.9", "HTTP_X_CLIENT_ADDRESS": "192.0.2.9"}
        self.assertEqual(self.ask("/api/public/posts", **forged).status_code, 429)
        self.assertEqual(self.ask("/api/public/posts", REMOTE_ADDR="10.0.0.2").status_code, 200)
        with override_settings(TRUST_CLIENT_ADDRESS=True):
            # The gateway writes this one itself.
            self.assertEqual(self.ask("/api/public/posts", **forged).status_code, 200)

    def test_starting_google_sign_in_has_its_own_limit(self):
        path = "/api/student-google/start"
        self.assertEqual(self.many(16, path, method="post"), [200] * 15 + [429])
        self.assertEqual(self.ask("/api/public/posts").status_code, 200)

    def test_the_health_check_is_never_refused(self):
        self.assertEqual(set(self.many(200, "/api/health")), {200})

    def test_one_download_at_a_time(self):
        inside, go_on = Event(), Event()

        def slow(request):
            inside.set()
            go_on.wait(5)
            return HttpResponse("ok")

        self.portal.get_response = slow
        first = Thread(target=self.ask, args=("/api/export/students", self.one))
        first.start()
        self.assertTrue(inside.wait(5))
        refused = self.ask("/api/export/students", self.one)
        self.assertContains(refused, "still being prepared", status_code=429)
        go_on.set()
        first.join(5)
        self.assertEqual(self.ask("/api/export/students", self.other).status_code, 200)
        self.assertEqual(self.ask("/api/export/students", self.one).status_code, 200)

    def test_a_download_that_fails_does_not_block_the_next(self):
        def broken(request):
            raise RuntimeError

        self.portal.get_response = broken
        with self.assertRaises(RuntimeError):
            self.ask("/api/export/students", self.one)
        self.portal.get_response = self.answer
        self.assertEqual(self.ask("/api/export/students", self.one).status_code, 200)

    def test_the_log_gets_one_line_without_anybody_in_it(self):
        with self.assertLogs("portal.limits") as found:
            self.many(60, user=self.one, REMOTE_ADDR="10.7.7.7")
        self.assertEqual(len(found.output), 1)
        for private in ("71", "one", "10.7.7.7", "inbox"):
            self.assertNotIn(private, found.output[0].split("line:")[1])

    def test_a_limit_can_be_turned_off(self):
        with override_settings(REQUEST_LIMITS={**LIMITS, "read": 0}):
            self.assertEqual(set(self.many(100, user=self.one)), {200})


class PortalLimitTests(TestCase):
    """The same through the whole portal."""

    @override_settings(REQUEST_LIMITS={"visitor": 1})
    def test_a_visitor_who_asks_without_end_is_refused(self):
        client = Client()
        with self.assertNoLogs("django.request"):
            found = [client.get("/api/public/audiences") for _ in range(11)]
        self.assertEqual([r.status_code for r in found], [200] * 10 + [429])
        self.assertEqual(found[-1]["Cache-Control"], "no-store")

    @override_settings(REQUEST_LIMITS={"save": 1})
    def test_a_refused_message_changes_nothing(self):
        user = User.objects.create_user("saver")
        client = Client()
        client.force_login(user)
        sent = [client.post("/api/inbox/read", {"revisions": []}, "application/json") for _ in range(11)]
        self.assertEqual([r.status_code for r in sent], [200] * 10 + [429])

    @override_settings(REQUEST_LIMITS={"read": 1, "visitor": 1})
    def test_refusing_somebody_signed_in_asks_the_database_nothing(self):
        client = Client()
        client.force_login(User.objects.create_user("reader"))
        found = [client.get("/api/preferences").status_code for _ in range(11)]
        self.assertEqual(found, [200] * 10 + [429])
        with self.assertNumQueries(0):
            self.assertEqual(client.get("/api/preferences").status_code, 429)
        # Being remembered for the count lets nobody in once the session is over.
        Session.objects.all().delete()
        with override_settings(REQUEST_LIMITS={}):
            self.assertEqual(client.get("/api/preferences").status_code, 403)

    def test_reset_links_cannot_be_guessed_without_end(self):
        client = Client()
        guess = {"uid": "MQ", "token": "wrong"}
        with override_settings(ACCOUNT_RESET_LINK_LIMIT=3):
            found = [
                client.post("/api/password-reset/check", guess, "application/json").status_code
                for _ in range(4)
            ]
            self.assertEqual(found, [200, 200, 200, 400])
            # Checking and using a link share the count, which all workers see.
            new = {**guess, "password": "Synthetic-Now#4417", "confirmation": "Synthetic-Now#4417"}
            refused = client.post("/api/password-reset/confirm", new, "application/json")
            self.assertContains(refused, "Too many attempts", status_code=400)
        self.assertEqual(AuthRateLimit.objects.get().count, 3)

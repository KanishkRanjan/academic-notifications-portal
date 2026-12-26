"""Email through Amazon SES, against botocore's own description of the service. Nothing is sent."""

import socket
from email import message_from_bytes, policy
from unittest.mock import patch

import boto3
from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError
from botocore.stub import ANY, Stubber
from django.core.mail import send_mail
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from portal import ses_mail
from portal.models import AccountMail, DeliveryAttempt, Outbox

from test_reports import ReportData

ON = override_settings(
    DEBUG=True,
    EMAIL_BACKEND="portal.ses_mail.EmailBackend",
    EMAIL_SES_REGION="ap-southeast-2",
    DEFAULT_FROM_EMAIL="Campus <portal@example.invalid>",
)


class Fake:
    """Stands in for SES: takes `room` emails, then answers with `refusal`."""

    def __init__(self, room=1000, refusal="TooManyRequestsException"):
        self.room, self.refusal, self.sent = room, refusal, []

    def get_account(self):
        return {"SendQuota": {"MaxSendRate": 1000.0}}

    def send_email(self, **request):
        if len(self.sent) >= self.room:
            raise ClientError({"Error": {"Code": self.refusal, "Message": "a1@example.invalid"}}, "SendEmail")
        self.sent.append(request["Destination"]["ToAddresses"][0])


def using(service):
    ses_mail._rates.clear()
    return patch.object(ses_mail, "client", return_value=service)


@ON
class SesBackendTests(SimpleTestCase):
    def tearDown(self):
        ses_mail._rates.clear()

    def test_the_request_fits_the_service_and_holds_the_whole_message(self):
        real = boto3.client(
            "sesv2", region_name="ap-southeast-2", aws_access_key_id="x", aws_secret_access_key="x"
        )
        with (
            Stubber(real) as stub,
            using(real),
            patch.object(real, "send_email", wraps=real.send_email) as sent,
        ):
            stub.add_response("get_account", {"SendQuota": {"MaxSendRate": 14.0}})
            stub.add_response(
                "send_email",
                {"MessageId": "1"},
                {
                    "FromEmailAddress": "Campus <portal@example.invalid>",
                    "Destination": {"ToAddresses": ["a1@example.invalid"]},
                    "Content": {"Raw": {"Data": ANY}},
                },
            )
            self.assertEqual(send_mail("Prüfung", "Room 4 – bring ID", None, ["a1@example.invalid"]), 1)
            stub.assert_no_pending_responses()
        message = message_from_bytes(sent.call_args.kwargs["Content"]["Raw"]["Data"], policy=policy.default)
        self.assertEqual((message["Subject"], message["To"]), ("Prüfung", "a1@example.invalid"))
        self.assertEqual(message.get_content().strip(), "Room 4 – bring ID")

    def test_it_never_sends_faster_than_the_account_may(self):
        service, now = Fake(), [100.0]
        service.get_account = lambda: {"SendQuota": {"MaxSendRate": 2.0}}
        with (
            using(service),
            patch.object(ses_mail, "_next", 0.0),
            patch.object(ses_mail.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(ses_mail.time, "sleep", side_effect=lambda s: now.__setitem__(0, now[0] + s)),
        ):
            for _ in range(5):
                send_mail("Hello", "Body", None, ["a1@example.invalid"])
        self.assertEqual((len(service.sent), now[0]), (5, 102.0))

    def test_a_rate_that_ses_did_not_tell_is_asked_for_again(self):
        service, now, answers = Fake(), [100.0], []

        def account():
            if (answer := answers.pop(0)) is None:
                raise ClientError({"Error": {"Code": "ServiceUnavailable"}}, "GetAccount")
            return {"SendQuota": {"MaxSendRate": answer}}

        service.get_account = account
        with using(service), patch.object(ses_mail.time, "monotonic", side_effect=lambda: now[0]):
            for first, wait, rates in ((None, 60, [1, 28.0]), (14.0, 3600, [14.0, 14.0])):
                with self.subTest(first), self.assertLogs("portal.ses_mail"):
                    ses_mail._rates.clear()
                    answers[:] = [None, 28.0] if first is None else [first, None]
                    found = [ses_mail.rate("r"), ses_mail.rate("r")]
                    self.assertEqual((found, len(answers)), ([rates[0]] * 2, 1))
                    now[0] += wait
                    self.assertEqual((ses_mail.rate("r"), answers), (rates[1], []))

    def test_a_refusal_is_logged_without_the_address(self):
        for code, error in (("MessageRejected", ClientError), ("LimitExceededException", ses_mail.Postponed)):
            with self.subTest(code), using(Fake(0, code)), self.assertLogs("portal.ses_mail") as log:
                with self.assertRaises(error):
                    send_mail("Hello", "Body", None, ["a1@example.invalid"])
                self.assertIn(code, log.output[0])
                self.assertNotIn("a1@", log.output[0])


@ON
class SesDeliveryTests(ReportData, TestCase):
    def setUp(self):
        Outbox.objects.all().delete()
        self.addCleanup(ses_mail._rates.clear)

    def states(self):
        return sorted(Outbox.objects.filter(channel="email").values_list("status", "attempts"))

    def test_emails_wait_when_the_limit_is_reached_and_go_out_later(self):
        self.publish()
        people = Outbox.objects.count()
        self.assertGreater(people, 2)
        phone = Outbox.objects.create(recipient=Outbox.objects.last().recipient, channel="phone")
        with using(Fake(room=2)), self.assertLogs("portal.ses_mail"):
            call_command("deliver_notifications", verbosity=0)
        phone.refresh_from_db()
        # A phone does not wait for the emails. This one is skipped because phones are off here.
        self.assertEqual(phone.status, "skipped")
        self.assertEqual(self.states(), [("queued", 0)] * (people - 2) + [("sent", 1)] * 2)
        self.assertEqual(DeliveryAttempt.objects.filter(outcome="sent").count(), 2)
        later = Fake()
        with using(later):
            call_command("deliver_notifications", verbosity=0)
        self.assertEqual((len(later.sent), self.states()), (people - 2, [("sent", 1)] * people))

    def test_a_refused_address_counts_as_a_failed_try(self):
        self.publish()
        with using(Fake(0, "MessageRejected")), self.assertLogs("portal.ses_mail"):
            call_command("deliver_notifications", verbosity=0)
        self.assertEqual(set(self.states()), {("retry", 1)})

    def test_a_service_that_cannot_be_reached_uses_up_no_tries(self):
        self.publish()
        people, where = Outbox.objects.count(), {"endpoint_url": "https://ses.invalid"}
        for error in (EndpointConnectionError(**where), ConnectTimeoutError(**where)):
            service = Fake()
            with (
                self.subTest(type(error).__name__),
                using(service),
                patch.object(service, "send_email", side_effect=error) as asked,
                self.assertLogs("portal.ses_mail"),
            ):
                call_command("deliver_notifications", verbosity=0)
                self.assertEqual(asked.call_count, 1)
                self.assertEqual(self.states(), [("queued", 0)] * people)

    def test_after_a_lost_answer_only_that_email_uses_a_try(self):
        """SES may have taken it, so it must not be sent again without end."""
        self.publish()
        people = Outbox.objects.count()
        lost = ReadTimeoutError(endpoint_url="https://ses.invalid")
        broken = ClientError(
            {"Error": {"Code": "InternalFailure"}, "ResponseMetadata": {"HTTPStatusCode": 500}}, "SendEmail"
        )
        for tries, error in enumerate((lost, broken), 1):
            service = Fake()
            with (
                using(service),
                patch.object(service, "send_email", side_effect=error),
                self.assertLogs("portal.ses_mail"),
            ):
                call_command("deliver_notifications", verbosity=0)
            self.assertEqual(self.states(), [("queued", 0)] * (people - tries) + [("retry", 1)] * tries)

    def test_another_mail_server_that_is_down_uses_up_no_tries_either(self):
        self.publish()
        people = Outbox.objects.count()
        student = self.people["a1"]
        student.email = "a1@adypu.edu.in"
        student.save()
        AccountMail.objects.create(user=student, purpose="welcome", credential_stamp="")
        commands = "portal.management.commands."
        for error, tries in ((ConnectionRefusedError(), 0), (socket.gaierror(), 0), (TimeoutError(), 1)):
            with (
                self.subTest(type(error).__name__),
                patch(f"{commands}deliver_notifications.send_mail", side_effect=error),
                patch(f"{commands}deliver_account_mail.send_mail", side_effect=error),
            ):
                call_command("deliver_notifications", verbosity=0)
                call_command("deliver_account_mail", verbosity=0)
                self.assertEqual(self.states(), [("queued", 0)] * (people - tries) + [("retry", 1)] * tries)
                self.assertEqual(AccountMail.objects.get().attempts, tries)

    def test_account_mail_waits_too(self):
        student = self.people["a1"]
        student.email = "a1@adypu.edu.in"
        student.save()
        mail = AccountMail.objects.create(user=student, purpose="welcome", credential_stamp="")
        with using(Fake(0)), self.assertLogs("portal.ses_mail"):
            call_command("deliver_account_mail", verbosity=0)
        mail.refresh_from_db()
        self.assertEqual((mail.status, mail.attempts), ("queued", 0))
        with using(Fake()) as service:
            call_command("deliver_account_mail", verbosity=0)
        mail.refresh_from_db()
        self.assertEqual((mail.status, service.return_value.sent), ("sent", ["a1@adypu.edu.in"]))

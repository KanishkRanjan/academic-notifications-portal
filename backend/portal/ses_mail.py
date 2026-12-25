"""Email through Amazon SES, signed in like the file storage, so there is no mail password to keep.

Turn it on with EMAIL_BACKEND=portal.ses_mail.EmailBackend. It never sends faster than the account
may. When the account may not send now, because of its rate or its limit for a day, it raises
Postponed: the emails stay queued and do not count as failed.
"""

import logging
import time
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

from .upload_storage import reason

logger = logging.getLogger(__name__)

LATER = {
    "TooManyRequestsException",
    "LimitExceededException",
    "SendingPausedException",
    "AccountSuspendedException",
    "Throttling",
    "ThrottlingException",
}
ASK_AGAIN = 3600  # seconds, because SES can raise or lower the rate
AFTER_FAILURE = 60
_next = 0.0
_rates = {}  # region: the rate, and until when it holds


class Postponed(Exception):
    """The account may not send more emails now. Try the same ones again later."""


@lru_cache(maxsize=1)
def client(region):
    return boto3.session.Session().client(
        "sesv2",
        region_name=region,
        config=Config(
            connect_timeout=3,
            read_timeout=10,
            # A repeat after a lost answer could send the same email twice. The outbox decides on it.
            retries={"mode": "standard", "total_max_attempts": 1},
            ignore_configured_endpoint_urls=True,
        ),
    )


def rate(region):
    """How many emails a second the account may send."""
    now = time.monotonic()
    known, until = _rates.get(region, (1, None))
    if until is None or now >= until:
        try:
            known, until = max(client(region).get_account()["SendQuota"]["MaxSendRate"], 0.1), now + ASK_AGAIN
        except (BotoCoreError, ClientError) as error:
            logger.warning(
                "SES did not tell its sending rate, so %g a second for now: %s", known, reason(error)
            )
            until = now + AFTER_FAILURE
        _rates[region] = known, until
    return known


def _pace(region):
    global _next
    time.sleep(max(0, _next - time.monotonic()))
    _next = time.monotonic() + 1 / rate(region)


class EmailBackend(BaseEmailBackend):
    def send_messages(self, messages):
        region, sent = settings.EMAIL_SES_REGION, 0
        for message in messages:
            if not message.recipients():
                continue
            _pace(region)
            try:
                client(region).send_email(
                    FromEmailAddress=message.from_email,
                    Destination={"ToAddresses": message.recipients()},
                    Content={"Raw": {"Data": message.message().as_bytes(linesep="\r\n")}},
                )
                sent += 1
            except (BotoCoreError, ClientError) as error:
                # Only the kind of error: its text can name the address.
                logger.warning("SES did not take an email: %s", reason(error))
                if isinstance(error, ClientError) and error.response["Error"]["Code"] in LATER:
                    raise Postponed("The email service asks to wait.") from None
                if not self.fail_silently:
                    raise
        return sent

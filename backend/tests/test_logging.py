"""What a page that failed leaves in the log."""

import io
import logging
from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase, override_settings


class CrashLogTests(TestCase):
    def crash(self, path, error):
        handler = next(h for h in logging.getLogger("django.request").handlers if h.name == "crash")
        out = io.StringIO()
        before = handler.setStream(out)
        self.client.raise_request_exception = False
        try:
            with patch("portal.api.handle", side_effect=error):
                answer = self.client.post(path, {"answer": "typed-answer"}, content_type="application/json")
        finally:
            handler.setStream(before)
        return answer.status_code, out.getvalue()

    def test_one_line_says_where_and_nothing_that_anybody_typed(self):
        error = RuntimeError("Key (email)=(a1@example.invalid) typed-answer secret-token")
        error.__cause__ = IntegrityError("DETAIL: a1@example.invalid")
        status, line = self.crash("/api/polls/7/vote/a1@example.invalid?token=secret-token", error)
        self.assertEqual((status, line.count("\n")), (500, 1))
        self.assertTrue(
            line.startswith("ERROR POST /api/polls/7/vote/? 500 RuntimeError at portal/api.py:"), line
        )
        self.assertIn(" dispatch", line)
        for private in ("a1", "example.invalid", "typed", "secret", "token"):
            self.assertNotIn(private, line)

    def test_a_refusal_is_no_crash_and_development_keeps_its_own_page(self):
        self.assertEqual(self.crash("/api/polls", ValueError("typed-answer")), (400, ""))
        [handler] = logging.getLogger("django.request").handlers
        with override_settings(DEBUG=True):
            self.assertFalse(handler.filter(logging.makeLogRecord({})))

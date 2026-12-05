"""Keep OAuth authorization codes and state out of Django's console access log."""

import logging
import re


class GoogleCallbackFilter(logging.Filter):
    def filter(self, record):
        record.msg = re.sub(r"(/api/google/callback)\?[^\s\"]*", r"\1?[redacted]", record.getMessage())
        record.args = ()
        return True

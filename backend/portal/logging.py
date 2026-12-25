"""What Django writes to its log, without the codes, answers and addresses of the people who use the portal."""

import logging
import re
import traceback

from django.conf import settings


class GoogleCallbackFilter(logging.Filter):
    """Keeps OAuth authorization codes and state out of the console access log."""

    def filter(self, record):
        record.msg = re.sub(
            r"(/api/(?:student-)?google/callback)\?[^\s\"]*", r"\1?[redacted]", record.getMessage()
        )
        record.args = ()
        return True


class CrashFormatter(logging.Formatter):
    """One line about a request that failed: its address, the kind of error and where in the code it was.

    The text of an error can repeat what somebody typed, such as an answer or an email address, so it
    is left out. So are the query, and every part of the address that is not a plain word or number.
    """

    def format(self, record):
        request = getattr(record, "request", None)
        words = [record.levelname]
        if request is not None:
            parts = request.path.split("/")
            words += [
                request.method if request.method in {"GET", "HEAD", "POST"} else "?",
                "/".join(p if re.fullmatch(r"[A-Za-z0-9_-]{0,40}", p) else "?" for p in parts)[:200],
            ]
        words.append(str(getattr(record, "status_code", "")) or "Request failed")
        error, trace = record.exc_info[::2] if record.exc_info else (None, None)
        if error:
            places = [
                (frame.f_code.co_filename, f":{line} {frame.f_code.co_name}")
                for frame, line in traceback.walk_tb(trace)
            ]
            own = f"{settings.BASE_DIR}/"
            ours = [name.removeprefix(own) + rest for name, rest in places if name.startswith(own)]
            places = ours or ["/".join(name.split("/")[-2:]) + rest for name, rest in places]
            words += [error.__name__, "at", " < ".join(reversed(places[-4:]))]
        return " ".join(words)

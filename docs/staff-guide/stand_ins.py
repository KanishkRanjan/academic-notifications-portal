"""Django's commands for the staff guide's demo only, with nothing that leaves this computer.

Uploads stay in a folder here, and Google Meet is replaced by invented links.
"""

import base64
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ROOT / ".runtime" / "staff-guide" / "files"
sys.path.insert(0, str(ROOT / "backend"))
os.environ["UPLOAD_S3_BUCKET"] = "staff-guide-demo"  # Never contacted: every call to it is replaced below.
# The only files here are the invented sheets that sample_sheets.py has just made, so none is scanned.
os.environ["UPLOAD_SCAN_COMMAND"] = "/usr/bin/true"
# A key that protects nothing: the permission it seals is invented too.
os.environ["MEET_TOKEN_KEY"] = base64.urlsafe_b64encode(b"staff guide, no real permission.").decode()
os.environ["MEET_CLIENT_ID"] = os.environ["MEET_CLIENT_SECRET"] = "guide"
os.environ["MEET_REDIRECT_URI"] = "http://127.0.0.1/api/google/callback"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.utils import timezone  # noqa: E402

from portal import google_meet, upload_storage  # noqa: E402
from portal.models import MeetAccount, PortalState  # noqa: E402

FILES.mkdir(parents=True, exist_ok=True)
upload_storage.client = None
upload_storage.put = lambda upload, data: (FILES / str(upload.pk)).write_bytes(data)
upload_storage.read = lambda upload, limit: (FILES / str(upload.pk)).read_bytes()[:limit]
upload_storage.delete = lambda upload: (FILES / str(upload.pk)).unlink(missing_ok=True) is None


def google(account, method, resource, **values):
    """What Google answers when it makes a link. Everything else just succeeds."""
    if resource != "spaces":
        return {}
    code = "-".join("".join(random.choices("abcdefghijkmnopqrstuvwxyz", k=size)) for size in (3, 4, 3))
    return {"name": f"spaces/{code}", "meetingUri": f"https://meet.google.com/{code}", **values["json"]}


google_meet.api = google


def connect():
    """An account that takes only 30 people, so that the small demo has a meeting to divide."""
    permission = {"access_token": "guide", "refresh_token": "guide", "expires_at": 4102444800}
    MeetAccount.objects.update_or_create(
        subject="staff-guide",
        defaults={
            "email": "meetings@example.edu",
            "token_ciphertext": google_meet.seal(permission),
            "capacity": 30,
            "current": True,
            "connected_by": PortalState.objects.get().owner,
            "connected_at": timezone.now(),
        },
    )


if __name__ == "__main__":
    from django.core.management import execute_from_command_line

    if "runserver" in sys.argv:
        connect()

    execute_from_command_line(sys.argv)

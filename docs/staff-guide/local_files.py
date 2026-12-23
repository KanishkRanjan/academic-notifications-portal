"""Django's commands with uploads kept in a folder on this computer, for the staff guide's demo only."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ROOT / ".runtime" / "staff-guide" / "files"
sys.path.insert(0, str(ROOT / "backend"))
os.environ["UPLOAD_S3_BUCKET"] = "staff-guide-demo"  # Never contacted: every call to it is replaced below.
# The only files here are the invented sheets that sample_sheets.py has just made, so none is scanned.
os.environ["UPLOAD_SCAN_COMMAND"] = "/usr/bin/true"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from portal import upload_storage  # noqa: E402

FILES.mkdir(parents=True, exist_ok=True)
upload_storage.client = None
upload_storage.put = lambda upload, data: (FILES / str(upload.pk)).write_bytes(data)
upload_storage.read = lambda upload, limit: (FILES / str(upload.pk)).read_bytes()[:limit]
upload_storage.clean_up_uncommitted = lambda upload: (FILES / str(upload.pk)).unlink(missing_ok=True)

if __name__ == "__main__":
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)

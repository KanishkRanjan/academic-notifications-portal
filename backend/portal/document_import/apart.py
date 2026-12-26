"""Read an uploaded document in a process of its own.

A few kilobytes can describe millions of cells or an endless drawing. Whatever a file makes the reader
do, this process stops at its limits, holds none of the portal's secrets, and leaves the website alone.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.core.exceptions import ValidationError

SECONDS = 30
MEMORY = 512 * 1024 * 1024
ANSWER = 20 * 1024 * 1024
UNREADABLE = "This file could not be read. Export it again, or remove what is not part of the table."


def parse(kind, raw, filename):
    with tempfile.TemporaryFile() as answer:
        try:
            done = subprocess.run(
                [sys.executable, "-m", __name__, kind, filename],
                input=raw,
                stdout=answer,
                stderr=subprocess.DEVNULL,
                cwd=Path(__file__).resolve().parents[2],
                env={name: os.environ[name] for name in ("PATH", "TMPDIR", "LANG") if name in os.environ},
                timeout=SECONDS,
            )
        except subprocess.TimeoutExpired as error:
            raise ValidationError(UNREADABLE) from error
        if done.returncode:
            raise ValidationError(UNREADABLE)
        answer.seek(0)
        found = json.load(answer)
    if "problem" in found:
        raise ValidationError(found["problem"])
    return found["result"]


def _limit():
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (ANSWER, ANSWER))
    if sys.platform == "linux":  # macOS does not limit memory
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def main(kind, filename):
    _limit()
    from . import grid, seating, timetable

    try:
        cells = grid.read(sys.stdin.buffer.read(), filename)
        result = seating.parse(cells) if kind == "seating" else timetable.parse(cells, filename)
    except ValidationError as error:
        answer = {"problem": " ".join(error.messages)}
    else:
        result["issues"] += grid.doubts(cells, result)
        answer = {"result": {**result, "format": cells.format, "pages": cells.pages}}
    json.dump(answer, sys.stdout)


if __name__ == "__main__":
    main(*sys.argv[1:])

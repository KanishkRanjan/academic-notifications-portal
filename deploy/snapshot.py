#!/usr/bin/env python3
"""Offline backup and fresh-target restore for the Compose deployment."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

COMPOSE = ["docker", "compose", "-f", str(Path(__file__).with_name("compose.yml"))]
UPLOAD_NAME = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
FILES = ("database.dump", "uploads.tar")


def compose(*args, **kwargs):
    return subprocess.run([*COMPOSE, *args], check=True, **kwargs)


def database(*args, **kwargs):
    return compose("exec", "-T", "db", *args, **kwargs)


def storage(*args, **kwargs):
    return compose("run", "--rm", "--no-deps", "-T", "backend", *args, **kwargs)


def require_offline():
    running = compose("ps", "--status", "running", "--services", capture_output=True, text=True)
    writers = {"backend", "init", "scanner"}.intersection(running.stdout.splitlines())
    if writers:
        raise SystemExit("Stop application writers first: " + ", ".join(sorted(writers)))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_upload_archive(path):
    seen = set()
    with tarfile.open(path, "r:") as archive:
        for member in archive:
            name = member.name.removeprefix("./")
            if member.isdir() and name in {"", "."}:
                continue
            if not member.isreg() or not UPLOAD_NAME.fullmatch(name) or name in seen:
                raise SystemExit("Invalid or unexpected upload archive member.")
            seen.add(name)


def backup(destination):
    if destination.exists():
        raise SystemExit("Choose a new backup directory.")
    with tempfile.TemporaryDirectory(prefix=".portal-snapshot-", dir=destination.parent) as temp:
        staging = Path(temp) / "bundle"
        staging.mkdir(mode=0o700)
        with (staging / FILES[0]).open("wb") as output:
            database("pg_dump", "-U", "portal", "-Fc", "academic_portal", stdout=output)
        with (staging / FILES[1]).open("wb") as output:
            storage("tar", "-C", "/app/.runtime/private", "-cf", "-", ".", stdout=output)
        validate_upload_archive(staging / FILES[1])
        (staging / "manifest.json").write_text(
            json.dumps({name: digest(staging / name) for name in FILES}) + "\n"
        )
        # Reserve the requested path without ever overwriting a prior backup.
        destination.mkdir(mode=0o700)
        for name in (*FILES, "manifest.json"):
            (staging / name).rename(destination / name)
    print(f"Backup written to {destination}")


def restore(source):
    expected = json.loads((source / "manifest.json").read_text())
    if expected != {name: digest(source / name) for name in FILES}:
        raise SystemExit("Snapshot checksum mismatch. No restore was attempted.")
    validate_upload_archive(source / FILES[1])
    result = database(
        "psql",
        "-U",
        "portal",
        "-d",
        "academic_portal",
        "-At",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%'",
        capture_output=True,
        text=True,
    )
    if result.stdout.strip() != "0":
        raise SystemExit("Restore requires an empty database. Use a fresh Compose project and data root.")
    storage("sh", "-ec", 'test -z "$(ls -A /app/.runtime/private)" && test -w /app/.runtime/private')
    # Restore only to a dedicated, offline target. Discard it if either step fails.
    with (source / FILES[0]).open("rb") as input_file:
        database(
            "pg_restore",
            "-U",
            "portal",
            "-d",
            "academic_portal",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            stdin=input_file,
        )
    with (source / FILES[1]).open("rb") as input_file:
        storage(
            "sh",
            "-ec",
            "umask 077; tar -C /app/.runtime/private --no-same-owner --no-same-permissions -xf -",
            stdin=input_file,
        )
    print("Database and upload files restored. Run the application verification before reopening access.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    require_offline()
    if args.operation == "backup":
        backup(args.directory.resolve())
    else:
        restore(args.directory.resolve())


if __name__ == "__main__":
    main()

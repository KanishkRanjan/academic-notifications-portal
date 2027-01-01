#!/usr/bin/env python3
"""Backup, and restore into an empty database, for the Compose deployment."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

COMPOSE = ["docker", "compose", "-f", str(Path(__file__).with_name("compose.yml"))]
FILES = ("database.dump",)


def compose(*args, **kwargs):
    return subprocess.run([*COMPOSE, *args], check=True, **kwargs)


def database(*args, **kwargs):
    return compose("exec", "-T", "db", *args, **kwargs)


def require_offline():
    running = compose("ps", "--status", "running", "--services", capture_output=True, text=True)
    writers = {"backend", "init", "jobs", "scanner"}.intersection(running.stdout.splitlines())
    if writers:
        raise SystemExit("Stop application writers first: " + ", ".join(sorted(writers)))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def backup(destination):
    if destination.exists():
        raise SystemExit("Choose a new backup directory.")
    with tempfile.TemporaryDirectory(prefix=".portal-snapshot-", dir=destination.parent) as temp:
        staging = Path(temp) / "bundle"
        staging.mkdir(mode=0o700)
        with (staging / FILES[0]).open("wb") as output:
            database("pg_dump", "-U", "portal", "-Fc", "academic_portal", stdout=output)
        (staging / "manifest.json").write_text(
            json.dumps({name: digest(staging / name) for name in FILES}) + "\n"
        )
        # Reserve the requested path without ever overwriting a prior backup.
        destination.mkdir(mode=0o700)
        for name in (*FILES, "manifest.json"):
            (staging / name).rename(destination / name)
    print(f"Backup written to {destination}")


def check(source):
    expected = json.loads((source / "manifest.json").read_text())
    if expected != {name: digest(source / name) for name in FILES}:
        raise SystemExit("Snapshot checksum mismatch. No restore was attempted.")


def restore(source):
    check(source)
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
    print("Database restored. Verify that the configured S3 bucket holds the matching upload objects.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "check", "restore"])
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--running",
        action="store_true",
        help="Back up while the portal runs. The copy is the database as it was at one moment.",
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.operation == "check":
        return check(args.directory.resolve())
    if args.operation == "restore" or not args.running:
        require_offline()
    if args.operation == "backup":
        backup(args.directory.resolve())
    else:
        restore(args.directory.resolve())


if __name__ == "__main__":
    main()

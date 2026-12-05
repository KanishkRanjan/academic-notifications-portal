# Operations

## Local PostgreSQL

On this Mac the verified PostgreSQL binaries are in `/Applications/Postgres.app/Contents/Versions/18/bin`. Substitute the bin directory for your installation on another system. The database name below is local development data only.

```sh
cd /Volumes/Shared/academic-notifications-portal
export PATH="/Applications/Postgres.app/Contents/Versions/18/bin:$PATH"
mkdir -p .runtime/tmp
initdb -D .runtime/postgres -A trust
pg_ctl -D .runtime/postgres -l .runtime/postgres.log \
  -o '-p 55482 -h 127.0.0.1 -k /Volumes/Shared' start
createdb -h 127.0.0.1 -p 55482 academic_portal
```

Run `initdb` only for a new directory. For an existing cluster, start it with `pg_ctl`; never initialize over it. Trust authentication is limited to this loopback development cluster. Production needs credentials and network isolation. Stop the local cluster with `pg_ctl -D .runtime/postgres stop` when you are finished.

The PostgreSQL role defaults to your OS username when the development URL omits a username. Set `DATABASE_URL` for your own installation. Environment variables take precedence over `.env`.

## Initialize an empty college

Run migrations against a new database, then initialize it without demo accounts or content:

```sh
./scripts/manage migrate
./scripts/manage bootstrap_college --owner-username college.owner --owner-email owner@example.edu
```

The command writes a random initial password to `.runtime/owner-credentials.txt` with owner-only permissions. It refuses to overwrite that file or initialize an existing college. Keep credentials in private storage. The owner must change the initial password through the portal before using private APIs or the data inspector. Public reading remains available. Student accounts created through Academic administration have the same first-sign-in requirement.

After signing in, create the academic year, batches, intake cohort and subject offerings, then add students. `academic.manage`, `accounts.provision` and `roster.manage` are separate college-wide permissions that can be assigned through custom bundles. A publishing permission alone does not grant account administration.

Before the next academic year, create its batches and use **Transfers & promotions → Annual rollover**. Check suggested destinations, record repeat-year or changed-batch exceptions, and schedule the plan. No promotion cron job is needed: effective-dated memberships select the scheduled placement at the boundary. This covers the reviewed students only. Newly added students need a separate plan. Use Scheduled changes to replace a pending destination or outcome, or cancel it with a reason. To change its date, cancel and create a new individual change. Correct later dependent schedules first. Effective or historical placements cannot be corrected through this workflow. Preserve audit and membership history during any privileged maintenance.

Migration `0007_scheduled_corrections` links existing confirmed roster operations to matching memberships. It preserves the original operation payloads. Test the migration on a restored database before a production upgrade; the local upgrade and empty test-database migration paths have been exercised. Pending initial placements created by account provisioning have no roster operation and are not listed as editable transfers.

## Configuration

Start from `.env.example`. Do not commit `.env` or place secrets in frontend variables.

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Random Django secret; bootstrap generates one for local development |
| `ACADEMIC_TIME_ZONE` | IANA college timezone, default `Asia/Kolkata`; annual rollover uses midnight here |
| `DATABASE_URL` | PostgreSQL URL, with optional `sslmode`, `sslrootcert`, `connect_timeout` |
| `DEBUG` | `1` for local development; `0` for deployment |
| `ALLOWED_HOSTS` | Exact hostnames accepted by Django |
| `CSRF_TRUSTED_ORIGINS` | Full frontend origins including scheme |
| `SECURE_SSL_REDIRECT` | Set `1` behind a correctly configured HTTPS proxy |
| `PRIVATE_STORAGE` | Private/quarantined upload directory |
| `UPLOAD_SCAN_COMMAND` | Trusted scanner executable path; zero exit means clean |
| `EMAIL_BACKEND` | Defaults to file transport; use Django SMTP backend deliberately |
| `EMAIL_HOST`, `EMAIL_PORT` | SMTP transport |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` | Provider credentials and TLS |
| `DEFAULT_FROM_EMAIL` | Authorized sender address |
| `DJANGO_ORIGIN` | Next.js server-side backend destination; default loopback port 8100 |

`MEET_*` settings are reserved. Setting them does not enable an implemented OAuth or attendance flow yet.

Do not put real student email addresses in a demo database configured to use SMTP. File transport is the tested default. Live SMTP delivery has not been verified.

## Background work

Schedule these commands using your deployment scheduler. No scheduler is automatically installed.

```sh
./scripts/manage queue_reminders
./scripts/manage deliver_notifications
```

Run delivery about once a minute and reminders daily. Reminder keys prevent more than one reminder per recipient per day. Observe `Outbox` and `DeliveryAttempt` in the owner data inspector or secured reports. Email failures retain a generic diagnostic to avoid storing credentials or provider payloads. Inspect provider logs separately without logging message bodies.

Uploads remain unavailable without a scanner. A ClamAV `clamscan` executable is compatible with the one-file, zero-exit contract. Installation and live scanner operation have not been verified here. Do not use `/bin/true` or another bypass as a production scanner.

## Production containers

The supplied `deploy/compose.yml`, Dockerfiles and Caddyfile are configuration artifacts, not a verified deployment. They have not been built or run in this environment. On this Mac, verify Docker's engine storage and build cache are on mounted `/Volumes/Shared` before any container build. Do not fall back to the system volume.

Set `POSTGRES_PASSWORD` and `PORTAL_DATA_ROOT` in the calling environment. Use an absolute mounted storage directory, with private/static/mail directories writable by backend UID 10001. The Compose gateway binds loopback port 8080. Provide TLS at the deployment edge and set the Django host/origin variables accordingly. The trusted proxy must overwrite `X-Forwarded-Proto` and direct backend access must remain blocked.

```sh
docker compose -f deploy/compose.yml build
docker compose -f deploy/compose.yml up -d db
docker compose -f deploy/compose.yml run --rm backend python backend/manage.py migrate
docker compose -f deploy/compose.yml run --rm backend python backend/manage.py bootstrap_college \
  --owner-username college.owner --owner-email owner@example.edu \
  --credentials-file /app/.runtime/private/owner-credentials.txt
docker compose -f deploy/compose.yml run --rm backend python backend/manage.py collectstatic --noinput
docker compose -f deploy/compose.yml up -d
```

The command examples assume configuration and volume ownership have been prepared. Demo seeding intentionally refuses to run with `DEBUG=0`. Manual student provisioning and empty-college bootstrap are implemented. Bulk import, staff-account onboarding and reset flows remain unfinished; do not deploy demo accounts as a college service. See STATUS.md for remaining production work, including login throttling, monitoring and the Google connector.

## Backup and restore

Back up PostgreSQL and private upload storage together. Database backups alone cannot restore attachments. Treat backup files as private student data.

```sh
mkdir -p .runtime/backups
pg_dump -h 127.0.0.1 -p 55482 -Fc academic_portal \
  -f .runtime/backups/portal.dump
tar -czf .runtime/backups/private.tar.gz .runtime/private
```

For a restore rehearsal, use a **new empty database**, never a live database:

```sh
createdb -h 127.0.0.1 -p 55482 portal_restore_check
pg_restore -h 127.0.0.1 -p 55482 -d portal_restore_check \
  .runtime/backups/portal.dump
```

Restore files to a separate private directory and set the rehearsal `PRIVATE_STORAGE` there. Run Django checks, compare row counts and test public/private download authorization. The local database restore rehearsal and its exact validation are recorded in STATUS.md. Full production disaster recovery has not been exercised.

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

The command writes a random initial password to `.runtime/owner-credentials.txt` with owner-only permissions. It refuses to overwrite that file or initialize an existing college. Keep credentials in private storage. The owner must change the initial password through the portal before using private APIs or the data inspector. Public reading remains available. Student accounts created through Academic administration use Google sign-in.

After signing in, create the academic year, batches, intake cohort and subject offerings, then add students. `academic.manage`, `accounts.provision` and `roster.manage` are separate college-wide permissions that can be assigned through custom bundles. A publishing permission alone does not grant account administration.

Before the next academic year, use **Batches → Start new year**. Confirming needs both `roster.manage` and `academic.manage`. It creates the period, batches, lab groups and chosen subjects, and schedules every student's placement. No cron job is needed: effective-dated memberships take over at the start date. A subject whose batch or lab group does not exist next year is listed for you to add by hand. Batches, lab groups and subjects that next year already has stay, and the set-up names them. Students added after confirming are not in the plan. The Batches page lists them under **Next year → Not in the plan**, and those who graduate or withdraw under **Leaving before it**; both can be given a place in next year's batches there. If the year change is started late, students move from the moment it is confirmed. Batches, sizes and lab groups are managed from the same page with `academic.manage`; changing students' labs also needs `roster.manage`. A size is a warning, not a limit. Removing a batch or lab that was ever used archives it, so reports and history stay complete, and its name can be used again. Class calendars in Google follow a new name of a batch or lab group within a minute or so. A year change, or any other move, can be undone from Batches until 14 days after it takes effect. Preserve audit and membership history during any privileged maintenance.

## Configuration

Start from `.env.example`. Do not commit `.env` or place secrets in frontend variables.

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Random Django secret; bootstrap generates one for local development |
| `ACADEMIC_TIME_ZONE` | IANA college timezone, default `Asia/Kolkata`; a new academic year starts at midnight here |
| `DATABASE_URL` | PostgreSQL URL, with optional `sslmode`, `sslrootcert`, `connect_timeout` |
| `DEBUG` | `1` for local development; `0` for deployment |
| `ALLOWED_HOSTS` | Exact hostnames accepted by Django |
| `CSRF_TRUSTED_ORIGINS` | Full frontend origins including scheme |
| `SECURE_SSL_REDIRECT` | Set `1` behind a correctly configured HTTPS proxy |
| `UPLOAD_S3_BUCKET`, `UPLOAD_S3_REGION` | Private S3 upload bucket and AWS region |
| `UPLOAD_SCAN_COMMAND` | Trusted scanner executable path; zero exit means clean |
| `EMAIL_BACKEND` | Defaults to file transport. `portal.ses_mail.EmailBackend` sends through Amazon SES; Django's SMTP backend works with other providers |
| `EMAIL_SES_REGION` | SES region; defaults to the one for uploads |
| `EMAIL_HOST`, `EMAIL_PORT` | SMTP transport |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` | Provider credentials and TLS |
| `DEFAULT_FROM_EMAIL` | Authorized sender address |
| `DJANGO_ORIGIN` | Next.js server-side backend destination; default loopback port 8100 |

The optional `MEET_*` settings let Campus make Google Meet links with one college account; see [Google Meet](MEET.md) for the setup and what is still unverified.

Do not put real student email addresses in a demo database configured to use SES or SMTP. File transport is the tested default. See [email through Amazon SES](#email-through-amazon-ses).

## Background work

```sh
./scripts/manage run_jobs --watch
```

This runs every job on time until it is stopped: account mail, notifications, Calendar and Meet jobs every minute; reminders and the cleanup of old limits once a day, from seven in the morning at the college. A daily job that fails is tried again every minute until midnight. The production containers start it as the `jobs` service. Each job can also be run alone, such as `./scripts/manage deliver_notifications`. A job with a problem is logged by its name and does not hold up the others.

Account mail goes out every 20 seconds or so, also while a long job is under way, because somebody waits for a sign-in link. When the service is stopped, the running job ends the email or call that it is at; the rest waits for the next start. Compose gives it 60 seconds for that. A mail server that does not answer is given up after 15 seconds, and the email is tried again.

`queue_reminders` first asks students who joined after a policy was published for the current policies; signing in does the same for one student at once. `queue_reminders` finds posts that ask students for something: to open a link or file, confirm reading, reply, or fill in a form or poll. It reminds the students who have not done it the day before the deadline and once after it, or weekly without a deadline. A form or poll is reminded by its own deadline and only the day before, because it cannot be answered late. A missed day is caught up on the next run. A student is never reminded about the same post twice in a day, whether staff or the portal sent it. Staff reminders use the same delivery command. Observe `Outbox` and `DeliveryAttempt` in the owner data inspector or secured reports. Email failures retain a generic diagnostic to avoid storing credentials or provider payloads. Inspect provider logs separately without logging message bodies. A post with a problem is named in the log by its version, and the other posts still get their reminders.

Uploads remain unavailable without a scanner. Run `scan_uploads --watch` under supervision and schedule official ClamAV signature updates. The adapter distinguishes clean, rejected and operational-error outcomes. Local real-engine verification passed; production scanner service deployment remains separate. See [upload operations](UPLOADS.md).

## Email through Amazon SES

```dotenv
EMAIL_BACKEND=portal.ses_mail.EmailBackend
EMAIL_SES_REGION=ap-southeast-2
DEFAULT_FROM_EMAIL=Campus <notices@college.example>
```

SES uses the same AWS sign-in as the file storage, so there is no mail password. The server's role needs `ses:SendEmail`, `ses:SendRawEmail` and `ses:GetAccount`. SES must have confirmed the sender, an address or preferably the college's domain, in the same region.

A new SES account is in the sandbox: 200 emails in 24 hours, one a second, and only to confirmed addresses. That cannot serve a college. An operator asks for production access in the SES console, after confirming the domain, and AWS decides on the limits. Count one email for each student, post and reminder: 1,000 students and three posts a day are 3,000 emails.

`deliver_notifications` and `deliver_account_mail` read the allowed rate from SES and keep to it. They ask for it again every hour, and a minute after SES did not answer; without an answer they send one email a second. When SES asks to wait, because of the rate or the limit for a day, they stop sending emails for that run. The emails stay queued and do not count as failed; the next run goes on. The same happens when SES cannot be reached. When SES took the request but its answer was lost, it may have sent the email, so that one email counts as a try and the others wait. Other mail servers are treated the same way. Device notifications do not wait. An address that SES refuses counts as a failed try. Keep SES's suppression list on for bounces and complaints, so that it stops mailing addresses that bounced. The portal does not read bounces itself: “Sent” means that SES accepted the email.

Try it with `./scripts/manage sendtestemail name@college.example`.

## Device notifications

Notifications go through the push service of each device's browser: Google, Apple, Mozilla or Microsoft. No account with them is needed. The portal signs every message with its own key and encrypts the text for the device, so the service cannot read it. The service does see the device's address, the time and the portal's contact.

```sh
./scripts/manage push_key
```

Put the printed `PUSH_PRIVATE_KEY` line in the private `.env`, and set `PUSH_CONTACT` to a `mailto:` or `https:` address where those services can reach the operator. Both are needed; without them the feature is off. Keep the key: after a change every device has to be turned on again. The portal must be served over HTTPS, and the server must be able to reach `fcm.googleapis.com`, `*.push.apple.com`, `updates.push.services.mozilla.com` and `*.notify.windows.com`. No other address is accepted or called, and redirects are not followed.

`deliver_notifications` sends them together with the emails. A service that refuses is tried again up to five times. One that cannot be reached is tried again until it can, and is asked only once in a run. A device that its service no longer knows is removed. “Sent” means that a service accepted the message, not that the device showed it. A service keeps a message for two days while a device is switched off. A device's address and keys are private: anyone who has them can send to that device. The data inspector leaves them out.

## Account invitations and recovery

`accounts.provision` controls student roster import and Management invitations and status. Students have unusable passwords and no Management role assignments. The owner bootstraps Management roles and may delegate role management within the assigned hierarchy and scope. Only the Super Admin edits the separate Student and Management email-domain lists. They default to `adypu.edu.in` and `newtonschool.co`.

Set `GOOGLE_SIGNIN_CLIENT_ID`, `GOOGLE_SIGNIN_CLIENT_SECRET` and `GOOGLE_SIGNIN_REDIRECT_URI` to enable Google login. Register the exact portal callback `https://your-college-origin/api/student-google/callback` in the Google OAuth web client. This login flow uses OpenID and email claims. Google Meet uses its own configuration. Register real test users and verify the Workspace consent configuration before the pilot.

Students are found by verified college email on first sign-in, then bound to Google's stable account ID. For a lost Google account, grant selected Management users `accounts.recover`. They can issue or cancel a one-use link from **Academic administration → Account access**. Enter the approved replacement Workspace email and an audit reason. Completing the 30-minute flow updates the Google binding and ends older student sessions. Confirm SMTP connectivity and delivery to a test inbox before giving access to students.

Use a trusted configured origin for recovery links. `ACCOUNT_PUBLIC_ORIGIN` must contain only an origin, without credentials, path, query or fragment. HTTPS is required when `DEBUG=0`; production mail is rejected if the origin is unsafe. The incoming Host header is never used to build the link.

| Setting | Default | Scope |
| --- | --- | --- |
| `ACCOUNT_PUBLIC_ORIGIN` | `http://127.0.0.1:3100` | Development only; use the college's HTTPS origin in production |
| `PASSWORD_RESET_TIMEOUT` | 3600 seconds | Invitation and recovery token lifetime |
| `ACCOUNT_RESET_EMAIL_LIMIT` | 3 per hour | Recovery requests per email address |
| `ACCOUNT_RESET_IP_LIMIT` | 100 per hour | Recovery requests per connection IP |
| `ACCOUNT_LOGIN_USER_LIMIT` | 10 per 15 minutes | Wrong passwords per username from one address, and per username from one known device |
| `ACCOUNT_LOGIN_NAME_LIMIT` | 50 per 15 minutes | Wrong passwords per username from all addresses together |
| `ACCOUNT_LOGIN_IP_LIMIT` | 200 per 15 minutes | Wrong passwords per address, whatever the username |
| `TRUST_CLIENT_ADDRESS` | `0` | Set to `1` by Compose only. Take the address from the gateway's `X-Client-Address` header |

Limits use hashed identifiers and PostgreSQL transactions across workers. Recovery limits count every request. Login limits count only wrong passwords. A whole college can share one address, so a device that has signed in to an account before carries a signed cookie and has its own limit for that account: somebody who guesses passwords on the campus network does not lock staff out on their usual device. An IPv6 address counts as its /64 network.

The application uses `REMOTE_ADDR`. Behind the supplied gateway that would be the gateway for everybody, so the gateway writes the real address into `X-Client-Address`, replacing whatever a visitor sent. Never set `TRUST_CLIENT_ADDRESS=1` where Django can be reached without that gateway. If another proxy is put in front of the gateway, such as Cloudflare's, name its addresses in Caddy's `trusted_proxies` first, or all its visitors count as one. Django Admin and infrastructure-level login protection remain separate deployment responsibilities.

`run_jobs` includes the account-mail worker and the daily pruning of expired rate counters, ended sessions, form files that can no longer be sent and previews of uploaded student lists. To run them alone:

```sh
./scripts/manage deliver_account_mail
./scripts/manage prune_auth_limits
```

This worker is separate from announcement delivery. It generates Django reset tokens only when sending and never stores raw tokens or links in the account-mail table. Mail fails with backoff and eventually marks the request failed. The Invitations screen can queue a new invitation while an account awaits setup, limited to three requests per hour. A new invitation skips older queued/retrying invitations. Accounts that became inactive or changed credentials skip stale queued mail.

The local file-mail directory is restricted to the process owner. It contains credential-bearing links: never publish it, attach it to issues or expose it through the web server. The UI shows delivery status without links, and does not expose public recovery requests in the staff invitation list. Treat mail archives and database backups as private. SMTP acceptance does not prove inbox arrival.

Roster previews store identity data and the proposed group assignments. Each preview is tied to its author, placement selections and cohort, expires for confirmation after 30 minutes, and creates every account in one transaction. Duplicate or malformed input blocks confirmation; a new conflict at confirmation rolls back the entire import. Completed imports remain idempotent on retry. Account deactivation retains memberships, submissions, permissions and audit history. Owner and self-deactivation are protected.

## Protection against misuse

| What | Limit | Where |
| --- | --- | --- |
| Reading, signed in | 240 requests a minute for each person | `REQUEST_LIMITS` in `backend/config/settings.py`, or `LIMIT_READ` and the like in the environment |
| Saving or sending, signed in | 60 a minute for each person | the same |
| Downloads under `export/` | 10 a minute for each person, one at a time | the same |
| Requests of visitors | 3,000 a minute for each address | the same |
| Steps of the Google sign-in | 600 a minute for each address | the same |
| Opening or using a link for a new password | 200 in 15 minutes for each address, counted exactly | `ACCOUNT_RESET_LINK_LIMIT` |
| Message from a visitor | 64 KB | `MESSAGE_LIMITS` in `backend/config/settings.py` |
| Message from somebody signed in | 2 MB, or 22 MB with files | the same |
| Any message, and one that arrives slowly | 24 MB; 10 seconds for its head, 3 minutes for the rest | `deploy/Caddyfile.rules` and the server options of both Caddyfiles |
| Large messages that arrive at the same time | 8 per worker, 3 per person. More are asked to try again | `backend/portal/middleware.py` |
| Files for a form | 10 not yet sent per person and form, 30 a day per person | `backend/portal/files.py` |
| Changed answers to a form | 30 a day per person and form | `CHANGES` in `backend/portal/forms.py` |
| Guesses of the current password in an open session | 10 in 15 minutes | the `password` route in `backend/portal/api.py` |
| Signing in at `/admin` | not possible. The data inspector opens for the owner after signing in to the portal, which limits wrong passwords | `backend/portal/admin.py` |
| Reading one uploaded seating plan or timetable | 30 seconds and 512 MB, in a process without the portal's secrets, one at a time | `backend/portal/document_import/apart.py` |
| Form files that were never sent | deleted after 15 days, once the form is closed or replaced, or the scan rejected the file | `prune_uploads` |
| Signed-out views counted | 300 an hour per address | `backend/portal/view_analytics.py` |

The first five come from `backend/portal/limits.py`. A quarter of a minute's requests may come at once, but always ten. People who are signed in are counted one by one, because a whole hostel can share one address. Each of the two workers counts in its own memory, so up to twice as much can get through, and a restart starts the count again. Whoever asks too much gets status 429 with the time to wait, and the page keeps what was typed. The log says once a minute how many requests of which kind were refused, never of whom: together with the time that could tell who answered an anonymous poll.

If a college reports "Too many requests" without misuse, raise the limit in the environment and restart. If all visitors seem to share one limit, the gateway does not set `X-Client-Address`.

A worker has 12 threads, and those that wait for a large message are never more than 8. Change `AT_A_TIME` together with `--threads` in `deploy/backend.Dockerfile`.

The gateway tells the browser that a page may load code, pictures and frames only from the portal itself, and may not use the camera, the microphone or the location. The rule is in `deploy/Caddyfile.rules`; something new from another address has to be added there. A gateway of your own needs the same rules and must set `X-Client-Address`.

Compose gives each container a memory limit, a limit for its log and no extra rights. The database and the page server cannot reach the internet.

`scripts/library-check` compares the locked libraries with the public lists of known problems. GitHub runs it every Monday and when a library changes, and emails the owner when it fails. Update the library, run every check and update the server. If no fix exists and the portal cannot be affected, list the problem in the script with the reason.

These limits stop one person or a few. They do not stop a flood from very many computers: that needs protection in front of the server, such as Cloudflare's proxy.

`backend/tests/test_security.py` asks every address of the portal as a visitor, a student, another student and a staff member without a role. A new address fails the test until it is listed there with the people who may use it. `backend/tests/test_misuse.py` holds one test for each way in which staff or students once reached more than their rights allowed.

## Production containers

Compose starts PostgreSQL first. The `init` service runs migrations and collects static assets before Django starts. The loopback gateway serves HTTPS on port 8443 once both web services are healthy. Its default Caddy configuration uses a local CA. For the college deployment, set `PORTAL_HOST`, `PORTAL_ORIGIN` and `PORTAL_PORT` and supply `PORTAL_CADDYFILE` with the certificate and routing for that environment. Keep direct Django and PostgreSQL access private. Verify proxy behavior before opening access.

Set `POSTGRES_PASSWORD` to a random URL-safe value, `PORTAL_DATA_ROOT` to an absolute mounted storage directory and `PORTAL_ENV_FILE` to a private environment file containing `SECRET_KEY` and any configured provider credentials. Create `postgres`, `static` and `mail` subdirectories. Allow the PostgreSQL process to traverse the `postgres` mount root, for example with mode `0711`. The image protects its own database subdirectory. Give UID 10001 access to `static` and `mail`, restrict the mail directory, and make static assets readable by Caddy. Run on a host with container storage provisioned for builds and data. On the owner's Mac, container builds require engine storage and cache on `/Volumes/Shared`.

```sh
docker compose -f deploy/compose.yml up -d --build --wait
docker compose -f deploy/compose.yml run --rm backend python backend/manage.py bootstrap_college \
  --owner-username college.owner --owner-email owner@example.edu \
  --credentials-file /app/.runtime/mail/initial-owner.txt
```

Retrieve the private initial credentials from the mail volume and change the password through the portal. Keep operator credentials outside the upload directory. With the supplied local gateway, export the CA from `gateway:/data/caddy/pki/authorities/local/root.crt` and trust it only in the rehearsal client. Use a trusted certificate for the college origin. `GET /api/health` checks the connection and access to the portal state table. It does not check every worker or external provider. A page that fails leaves one line in the log of `backend`, with its address, the kind of error and where in the code it was. The text of the error is left out, because it can repeat an answer or an email address.

Enable `--profile scanning` with `up -d --build` to add the scan worker, ClamAV and the FreshClam updater. The worker reads uploads from S3. ClamAV gets each file over a socket, mounts the signatures read-only and has no network and no secrets. Failed scans keep files in quarantine. Monitor signature age, queue depth and scan errors. The `jobs` service runs the email, reminder, account mail, Calendar and Meet jobs. Keep the demo seed and test credentials confined to isolated rehearsal environments.

### One server on AWS

**For a college of your own**, follow [Campus on your own AWS account](../deploy/aws/README.md). It needs one file and one form on the AWS website, and sets up nightly backups and alarms. Nobody has created a real stack with it yet.

The rest of this part is about `deploy/aws-server`, which runs the owner's demonstration. It makes a small public server for a demonstration: the portal, its database, the file scanner and the jobs, with an HTTPS certificate that renews itself. It has no SSH; use Session Manager. The server gets its rights from its own role, so no AWS key is stored on it. It may use only its own bucket and send only from one address. `portal-rights.service` runs `deploy/guard-rights`, so that only the containers of the application can ask for that role; the gateway, ClamAV and the signature updater cannot.

1. In SES, in the same region, confirm the domain or address of the sender.
2. Put the provider settings, one `NAME=value` on each line, in the encrypted parameter `/campus/env`: `GOOGLE_SIGNIN_CLIENT_ID`, `GOOGLE_SIGNIN_CLIENT_SECRET`, and if wanted `MEET_CLIENT_ID`, `MEET_CLIENT_SECRET`, `MEET_TOKEN_KEY`, `PUSH_PRIVATE_KEY`, `PUSH_CONTACT`. Never put them in the repository.
3. Create the server:

   ```sh
   AWS_REGION=ap-southeast-2 deploy/aws-server create campus.college.example notices@campus.college.example --demo
   ```

4. Point the name to the address that the command prints, with an A record. Register `https://HOST/api/student-google/callback` and `https://HOST/api/google/callback` with Google.

The first start takes a while, because the server builds the images itself. Its log is `/var/log/portal-setup.log`. `--demo` fills the database with invented people once and leaves the sign-ins of the demo staff in the encrypted parameter `/campus/logins`. Leave it out for a real college and create the owner with `bootstrap_college`.

To update, run `git -C /opt/portal pull` and `deploy/server-setup` with the same values in a session on the server. The gateway starts anew each time, because it reads its rules only then. The site asks search engines to stay away, and `/admin` is closed from outside; both are in `deploy/Caddyfile.public`.

#### A database from another version

While the portal is in development it has one database migration, which is made anew whenever the tables change. `migrate` does not notice that, so an older database stays as it was. The `init` service therefore runs `check_tables` after `migrate`. When the tables are not the ones that this version needs, the start stops and nothing is changed. `deploy/server-setup` runs this check before it touches the running portal, so the old version stays up. It names the tables that differ.

There is no way to keep the data of such a database. The owner of the portal decides what happens to it. Until then, stay on the version that made it. Portals with real students need real migrations first.

A demonstration can be made again. This **erases everything in its database**: people, posts, answers and sign-ins. Run it as root on the server, after `deploy/server-setup` has built the new version and stopped:

```sh
cd /opt/portal
umask 077
portal() { docker compose --env-file /srv/portal/compose.env -f deploy/compose.yml -f deploy/compose.public.yml --profile scanning "$@"; }
portal stop backend jobs scanner
portal run --rm --no-deps -T -e DEBUG=1 backend sh -ec 'python backend/manage.py seed_demo --reset >&2 && python backend/manage.py fill_demo >&2 && cat .runtime/demo-credentials.txt' > /srv/portal/logins
aws ssm put-parameter --region REGION --name /campus/logins --type SecureString --overwrite --value file:///srv/portal/logins
rm /srv/portal/logins
```

Then run `deploy/server-setup` again. The new sign-ins of the demo staff are in `/campus/logins`. Files of the old demonstration stay in the bucket.

On your own computer, `./scripts/manage check_tables` tells whether the database fits, and `./scripts/manage seed_demo --reset` makes it again.

`deploy/aws-server remove` deletes the server with its database, its address and its role. The bucket stays. This setup makes no automatic backups. The template in `deploy/aws` does.

## Backup and restore

A server from `deploy/aws/campus.yml` does this by itself every night, and [its guide](../deploy/aws/README.md#backups) says how to put a copy back. It uses `deploy/snapshot.py backup --running`, which copies the database while the portal runs: PostgreSQL gives one consistent moment, and files uploaded after it are simply not in the copy.

For any other server, use a maintenance window. Stop the gateway, backend and scanner, and suspend external jobs and other database writers. Leave PostgreSQL running. Run the commands from the repository root with the same Compose environment and project name as the source deployment.

```sh
docker compose -f deploy/compose.yml --profile scanning stop gateway backend jobs scanner clamav
python3 deploy/snapshot.py backup /absolute/private/backups/portal-2026-12-07
```

The bundle contains a custom-format PostgreSQL dump and a SHA-256 checksum. S3 stores upload objects separately. Keep bucket versioning and retention aligned with the database backup window. Schedule encrypted storage outside the application node and set a retention policy. Keep the deployment environment, Django secret and encryption keys protected separately. Static assets are regenerated and the mail spool stays separate from this bundle. Checksums detect damage. Backup provenance and access controls protect against intentional modification.

Restore into a **new Compose project and new data root** with an empty PostgreSQL database. Configure the target to read the S3 objects that match the backup. Start only PostgreSQL and preserve the old deployment until verification succeeds.

```sh
docker compose -f deploy/compose.yml up -d --wait db
python3 deploy/snapshot.py restore /absolute/private/backups/portal-2026-12-07
docker compose -f deploy/compose.yml up -d --wait
```

If restoration fails partway, keep the target offline and start again with a fresh project and data root. Verify the restored site, public and private downloads, a student response and worker configuration before changing traffic routing. Record recovery duration and backup age. The `deployment` GitHub Actions job boots isolated containers and exercises database snapshot and restore with synthetic records. Verify S3 object recovery separately against the college bucket. See [STATUS.md](STATUS.md) for the recorded result and remaining college-environment checks.

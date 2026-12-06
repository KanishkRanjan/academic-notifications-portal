# Campus · Academic Notifications Portal

A Django and Next.js application for B.Tech CSIM announcements, policies, student acknowledgements, forms and polls. Published information is public. Responding and viewing personal information require a college account.

This repository is developed directly. The software factory has been disabled for this project and its hooks have been removed. No factory service, subscription or orchestration UI is needed to run it.

**Current state:** a working local demonstration with persistent PostgreSQL data. See [feature status and verification](docs/STATUS.md) for the exact implemented scope and remaining work. This is not yet a production release of the entire specification.

## Run locally

Requirements: Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22.13 or newer in the 22.x series and PostgreSQL 18. The Python and npm dependencies are locked. On the owner's Mac, the checkout, dependencies, database and build caches must be on mounted `/Volumes/Shared`.

```sh
cd /Volumes/Shared/academic-notifications-portal
./scripts/bootstrap
```

The bootstrap creates `.env` with a random local secret if needed, installs dependencies and applies migrations. PostgreSQL must already be running at the `DATABASE_URL` in `.env`. The checked-in default is port **55482**. See [local database setup](docs/OPERATIONS.md#local-postgresql) if you need to start one.

```sh
./scripts/manage seed_demo
./scripts/dev
```

Open **[http://127.0.0.1:3100](http://127.0.0.1:3100)**. Use the same hostname throughout; do not alternate between `localhost` and `127.0.0.1` during sign-in.

The demo command creates synthetic accounts named `owner`, `publisher`, `student` and `student2`. It writes randomly generated passwords to `.runtime/demo-credentials.txt`, readable only by the local owner. It preserves existing data on repeat runs. Never use demo accounts or `DEBUG=1` in production.

- `student`: acknowledge policies, respond to forms, vote and set notification preferences.
- `publisher`: write announcements, manage forms and polls, and review authorized reports.
- `owner`: manage permissions and the academic roster; inspect records in [Django Admin](http://127.0.0.1:3100/admin/).

These are example permission assignments, not hard-coded institutional roles. One person can hold several scoped roles.

To run the servers separately:

```sh
# Terminal 1, repository root
./scripts/manage runserver 127.0.0.1:8100 --noreload

# Terminal 2
cd frontend
npm run dev
```

The Next.js development server forwards `/api/` and `/admin/` to Django. Django's direct port is intended for local development. Next.js owns no authentication or database records.

## What works

- Public, searchable general, subject and exam announcements, policies and a native class card.
- Stable policy links, deliberate historical navigation, superseded warnings, scheduled effective dates, review and exact-version approval, version-specific acknowledgements.
- Mandatory notification rules and optional student preferences, recipient snapshots, personal inboxes, authenticated-open and acknowledgement reports. Separate signed-out view reports show daily aggregate counts and CSV exports without visitor identities.
- Visual form editing with add, reorder, remove, field properties and preview; database-backed draft versions, publication, audience eligibility, deadlines, server validation, response receipts and CSV exports.
- Identified and anonymous-answer polls, tracked participation, duplicate-vote protection, aggregate privacy thresholds and permission-protected participation exports.
- Configurable permission bundles, scoped assignments, permission resolution and inspection, effective-dated roster changes with preview and retry-safe confirmation.
- Protected file storage with file validation and quarantine, public published attachments, inline images and locally bundled PDF.js previews. Word and Excel documents download.
- Authenticated Google Meet link sharing, organizer OAuth, queued space creation/association, conference imports and private duration reports. Real Google-account verification remains pending. Calls run on Google, never on this server.

Some administration is currently available through the secured API or commands rather than a finished UI. The complete feature-by-feature distinction is in [STATUS.md](docs/STATUS.md).

Deploy and rehearse recovery using the [operations guide](docs/OPERATIONS.md#production-containers).

## Verification

```sh
./scripts/check
```

This runs Ruff, formatting checks, Django checks, migration drift checks, the PostgreSQL application tests, TypeScript checks and the production frontend build. It creates and destroys a separate test database. The database user needs permission to create test databases. Tests use synthetic identities and temporary private file/mail storage.

Browser validation is separate from these checks. [The demo walkthrough](docs/DEMO.md) describes the real interactions to exercise. [STATUS.md](docs/STATUS.md) records what was actually run. GitHub Actions is configured; local results must not be represented as a passing hosted CI run.

## Academic administration

Open **Academic administration** as the owner or an authorized user. Create academic years, their batches, admission cohorts, subjects and offerings. Creating an offering enrols its matching current and scheduled students. Add student accounts with an initial password that must be replaced at first sign-in.

Individual changes follow **student → academic year → study year → batch**. Batch choices are filtered by the selected year. Annual rollover suggests advancement by one study year and a matching batch name. Set repeat-year, changed-batch, leave or graduation exceptions, review the plan, then schedule it once. Placements switch automatically at midnight on the new year's first day in `ACADEMIC_TIME_ZONE`. Existing scheduled changes are excluded and missing destinations require a choice. This application does not infer exam results.

Use **Scheduled changes** to replace or cancel a pending roster placement. Record a reason and review the correction. Replacements retain the effective time; changing the date uses cancellation followed by a new individual change. Cancelled schedules remain visible in membership history. Changes that have taken effect cannot be edited, and later dependent schedules must be corrected first.

For a college without demo data, run the empty-college setup in [Operations](docs/OPERATIONS.md#initialize-an-empty-college). CSV import, staff-account onboarding and recovery are available under Onboarding. College SSO remains follow-up work.

## Account onboarding and recovery

Use **Academic administration → Onboarding** to import students, create staff accounts and inspect invitation delivery. Import one batch at a time: select academic year, study year, batch and intake cohort, then upload or paste a UTF-8 CSV with exactly these headers:

```csv
username,email,first_name,last_name,registration
aya.sen,aya@example.edu,Aya,Sen,CSIM-2027-001
```

Files support up to 500 students and 250 KB. The preview creates no accounts. Fix every reported error, then confirm with a reason within 30 minutes. Confirmation is atomic and retry-safe; it rechecks duplicates. Imported and staff accounts start with no usable password and receive an invitation to establish one. Staff creation grants no responsibilities or Django administrator access.

**Forgot password?** on sign-in, or `/#recover`, requests a new link. Responses do not disclose whether an active account exists. Django checks password strength, expiry and one-time use, and resetting invalidates old sessions. Recovery secrets use a URL fragment, cleared on opening; they are not sent in a normal page request. Passwords and reset links are never shown in the staff screens.

Run the separate account-mail worker to process invitations and recovery requests:

```sh
./scripts/manage deliver_account_mail
```

The default transport writes private local mail files, not real email. Configure `ACCOUNT_PUBLIC_ORIGIN` and verified SMTP before deployment. See [account operations](docs/OPERATIONS.md#account-invitations-and-recovery) for limits, workers and security details.

## Reports and management controls

Authorized staff use **Reports & controls** for version-specific recipient history, student reports, exemptions and restoration, poll reporting, and failed email retries. Separate permissions govern report access and exports. Anonymous poll participation is visible without revealing individual answers; small-group results remain withheld.

**Rules & permissions** configures category delivery rules and scoped permission overrides. Overrides support Allow, Deny, Inherit and optional expiry. Making an area independent copies its category restrictions. Returning to synchronization uses the category rules. Public announcements remain public. Every mutation requires a reason, and Django enforces delegation limits.

Use **Refresh reports** after a delivery worker runs. A retry queues a delivery; transport acceptance does not prove inbox arrival or reading. The worker skips obsolete reminder obligations. These management screens complete the management phase in [STATUS.md](docs/STATUS.md).

## Email, uploads and meetings

The default email transport writes files under `.runtime/mail`. Run `./scripts/manage deliver_notifications` to process due records. No real student email is sent. `./scripts/manage queue_reminders` creates one daily reminder per pending current policy obligation. Transport acceptance does not prove inbox arrival or reading.

Uploads enter quarantine and the scanner worker checks them before publication, response submission or download. `scripts/dev` starts that worker; production must supervise `./scripts/manage scan_uploads --watch` separately. Configure the supplied ClamAV adapter and official signature updates using [upload scanning operations](docs/UPLOADS.md). Missing configuration and scanner errors keep files blocked. The local scanner was exercised with official databases and the harmless EICAR test file. PDF.js renders PDFs in the page; images display inline and Office files download.

Meet link sharing works without API configuration. The optional connector adds organizer OAuth, encrypted refresh tokens, queued space creation/association, exact-conference attendance imports and private reports. Run `./scripts/manage process_meet_jobs` to process queued work. Missing configuration disables API controls explicitly. See [Google Meet setup and limitations](docs/MEET.md). Connector behavior was tested with a loopback HTTP fixture, not a real Google account.

## Project map

```text
backend/config/               Django settings and URL entry point
backend/portal/models.py      Database records and constraints
backend/portal/access.py      Permission resolution and delegation guards
backend/portal/publishing.py  Policy lifecycle, targeting and acknowledgements
backend/portal/roster.py      Annual rollover planning and scheduled membership changes
backend/portal/academic.py    Academic setup, student provisioning and enrolments
backend/portal/onboarding.py  CSV previews, account creation and invitations
backend/portal/account_recovery.py  Django reset tokens and request limits
backend/portal/forms.py       Schema and response validation
backend/portal/polls.py       Participation, answers and aggregate protection
backend/portal/files.py       Validation, quarantine and downloads
backend/portal/api.py         HTTP boundary and secured endpoints
backend/portal/management/    Demo seed and notification commands
backend/tests/               PostgreSQL application tests
frontend/app/                Student interface and styling
frontend/components/         Form editor, responses and management interfaces
frontend/lib/api.ts          Zod boundary schemas, session and CSRF client
scripts/                     Setup, development, verification and license inventory
docs/                        Architecture, operations, status and research
```

Documentation lives in [`docs/`](docs/). Start with [architecture](docs/ARCHITECTURE.md), [operations](docs/OPERATIONS.md), [feature status](docs/STATUS.md) and the [implementation contract](docs/SPECIFICATION.md). Research reports are retained under [docs/reference](docs/reference/). Earlier Bootstrap and Form.io proposals are superseded. The first interface uses custom CSS rather than Bootstrap, Tailwind or shadcn components; the design is independent of the Django admin.

Agents should start with [AGENTS.md](AGENTS.md). More focused instructions live in [backend/AGENTS.md](backend/AGENTS.md), [frontend/AGENTS.md](frontend/AGENTS.md) and [.agents/README.md](.agents/README.md). Keep status and validation evidence current when handing work to another agent.

## Licenses and privacy

The application source is publicly available in this repository. No open-source license has been selected for the original application code; third-party components retain their own licenses. BuzzForm builder-core is MIT; its limited tree operations are reused rather than copying its hosted application. Its renderer is not embedded: the portal renders the restricted schema in React and validates it independently in Python. See [license notes](docs/LICENSES.md), [dependency inventory](docs/licenses/inventory.json) and [third-party notices](docs/licenses/THIRD_PARTY_NOTICES.txt). No OpnForm or Form.io code is included.

Published text and post attachments are public even when labeled for a batch. Personal inboxes, responses, poll participation, reports and response uploads require authorization. Audience targeting is not private access control for public content.

## Signed-out view analytics

Open **Reports & controls**, then choose a published version. Signed-out views have a separate total, a 30-day UTC chart and daily table. The export uses the separate content export permission. Counts belong to the exact version, including deliberately opened historical versions.

The browser records a version once during its current page lifecycle. Reloads can add another view. These are view events, not unique people or evidence that students read the content. Feeds and search do not count. Collection respects Do Not Track and Global Privacy Control request headers. No earlier views are backfilled.

`ANONYMOUS_VIEWS_ENABLED=0` stops new counts after restarting Django and retains existing reports. The counter stores only a version, UTC date and total. It stores no visitor identifier, IP address, fingerprint or per-event timestamp. This does not configure reverse-proxy or server log retention. Bots and repeated loads can inflate counts; blocked or failed requests can reduce them.

# Campus · Academic Notifications Portal

A Django and Next.js application for B.Tech CSIM announcements, policies, student responses, forms and polls. Published announcements and policies are public. A college account is required for class cards, responses and personal information.

This repository is developed directly. The software factory has been disabled for this project and its hooks have been removed. No factory service, subscription or orchestration UI is needed to run it.

**Current state:** a working local demonstration with persistent PostgreSQL data. The portal runs locally in development mode. See [feature status and verification](docs/STATUS.md) for the exact implemented scope and remaining work. This is not yet a production release of the entire specification.

**For staff:** the [Campus staff guide](<docs/staff-guide/Campus staff guide.pdf>) explains every task with pictures, from setting up the first year to starting the next one. `scripts/staff-guide` makes it again.

## Run locally

Requirements: Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22.13 or newer in the 22.x series and PostgreSQL 18. The Python and npm dependencies are locked. On the owner's Mac, the checkout, dependencies, database and build caches must be on mounted `/Volumes/Shared`.

```sh
cd /Volumes/Shared/academic-notifications-portal
./scripts/bootstrap
```

The bootstrap creates `.env` with a random local secret if needed, installs dependencies and applies migrations. PostgreSQL must already be running at the `DATABASE_URL` in `.env`. The checked-in default is port **55482**. See [local database setup](docs/OPERATIONS.md#local-postgresql) if you need to start one.

```sh
./scripts/manage seed_demo
./scripts/manage fill_demo  # Optional: a whole invented college for showing the portal.
./scripts/dev
```

Open **[http://127.0.0.1:3100](http://127.0.0.1:3100)**. Use the same hostname throughout; do not alternate between `localhost` and `127.0.0.1` during sign-in.

The demo command creates synthetic accounts named `owner`, `publisher`, `student` and `student2`. It writes randomly generated Management passwords to `.runtime/demo-credentials.txt`, readable only by the local owner. It preserves existing data on repeat runs. Never use demo accounts or `DEBUG=1` in production.

Everyone starts on the overview. It shows students what needs their response, where they have to be today, which exams and meetings are coming up, and what is new. On a phone it is one screen that leads to each of these pages. Staff see what waits for them, posts students are missing, and today at college, as far as their roles allow.

- `student`: do what posts ask for, respond to forms, vote and set notification preferences.
- `publisher`: write announcements, manage forms and polls, and review authorized reports.
- `owner`: manage permissions and the academic roster; after signing in, inspect records in [Django Admin](http://127.0.0.1:3100/admin/).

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

- Public, searchable general, subject and exam announcements and policies. The Examinations page starts with the signed-in student’s own exams, rooms and seats, with today’s exam in blue, then the exam notices. The Class card page is a calendar of the signed-in student’s classes and exams for last week, this week and the next, from 08:00 to 20:00. Staff can view any batch's week, or one day across the whole college by time or by room.
- Policies that still need the student at the top of the Policies page, up to three with **See all** for the rest. Students who join later are asked for the current policies too.
- Illustrated policy categories, with a short description under each policy that staff can write. Staff choose whether each category is for announcements, policies or both.
- Stable policy links, deliberate historical navigation, superseded warnings, scheduled effective dates, review and exact-version approval, version-specific confirmations and replies.
- Mandatory notification rules and optional student preferences, recipient snapshots, personal inboxes, reminders, and reports on who opened, responded to or missed each post. Separate signed-out view reports show daily aggregate counts and CSV exports without visitor identities.
- Visual form editing with add, reorder, remove, field properties and preview; database-backed draft versions, publication, audience eligibility, deadlines, server validation, response receipts and CSV exports.
- Identified and anonymous-answer polls, tracked participation, duplicate-vote protection, aggregate privacy thresholds and permission-protected participation exports.
- Configurable permission bundles, scoped assignments, permission resolution and inspection, effective-dated roster changes with preview and retry-safe confirmation.
- Private AWS S3 file storage with file validation and quarantine, public published attachments, inline images and locally bundled PDF.js previews. Word and Excel documents download.
- Google Meet meetings: one college Google account makes the links, large meetings are divided into calls, and students see only their own. Guest lists, conference imports and private duration reports. The new flow still has to be tried with a real Google account. Calls run on Google, never on this server.

Some administration is currently available through the secured API or commands rather than a finished UI. The complete feature-by-feature distinction is in [STATUS.md](docs/STATUS.md).

To run Campus on your own Amazon Web Services account, follow [this guide](deploy/aws/README.md): one file to upload and one form to fill in. For another server, deploy and rehearse recovery using the [operations guide](docs/OPERATIONS.md#production-containers).

## Verification

```sh
./scripts/check
```

This runs Ruff, formatting checks, Django checks, migration drift checks, the PostgreSQL application tests, TypeScript checks and the production frontend build. It creates and destroys a separate test database. The database user needs permission to create test databases. Tests use synthetic identities and temporary private file/mail storage.

Browser validation is separate from these checks. [The demo walkthrough](docs/DEMO.md) describes the real interactions to exercise. [STATUS.md](docs/STATUS.md) records what was actually run. GitHub Actions is configured; local results must not be represented as a passing hosted CI run.

## Install Campus and read without a connection

Campus can be installed on a phone or a computer. Choose **Install Campus** in **Preferences** or in the menu, which is behind **More** on a phone. Both disappear once it is installed; Safari cannot tell, so there they stay outside the app. Chrome and Edge ask to install it. Safari on an iPhone, iPad or Mac (version 17 or later) shows the steps, because Apple has no install button, and keeps the installed app apart from the browser, so sign in once more there. A computer browser that cannot install it, such as Firefox, does not offer it.

Everything a student saw last opens without a connection: the overview, this and next week's class card, exams and seats, posts, the inbox, and the lists of forms, polls and meetings. A grey line says so and gives the time of the content. After seven days it also says to reconnect before relying on it. Sending answers needs a connection, and so do files. The page updates by itself when the portal can be reached again. Staff can read public posts without a connection; everything else they use needs one.

The content is kept in the browser's storage on that device, for one person. It is removed when that person signs out, and the next time Campus opens for somebody else, after the sign-in has ended, or after 14 days. Answers, files, sign-in keys and staff pages are never kept.

This works only in a production build (`npm run build`, `npm run start`), not with `scripts/dev`. Phones need HTTPS. Loopback addresses such as `127.0.0.1` work for testing on the same computer.

## Device notifications

On a phone or computer, open **Preferences** and set **Notifications on this device** to **On**. The browser then asks once. Each device is turned on by itself. An iPhone offers this only after Campus is on its Home Screen. Whatever reaches the inbox then also shows up on the device, reminders too, with its title and what kind of post it is. Pressing one opens the post. A category that is **Off** stays quiet on the device as well.

Signing out turns notifications off on that device, and so does somebody else signing in on it. A sign-in that ends by itself does not. The portal needs a key for this, see [device notifications](docs/OPERATIONS.md#device-notifications). Without one it is off and the row is not shown. It works only in a production build.

## Academic administration

Open **Academic administration** as the owner or an authorized user. Create academic periods, their batches, admission cohorts, subjects and offerings. Creating an offering enrols its matching current and scheduled students. Add Student accounts with a college email. Students use Google to sign in.

**Batches** lists each batch with its students and lab groups. Tick students and choose **Move…**. A move within a study year needs a batch, a lab group if the batch has them, and a reason. Changing one student's year, or recording a repeat, leave, deferral, withdrawal or graduation, shows a warning and asks again. **Recent moves** undoes a move until 14 days after it takes effect; earlier records are kept. **Add a batch** and **Manage Batch** set names, an optional size and lab groups. New labs can be filled by an even split in roll-number order. A batch without students can be removed; if it was ever used, it is hidden and its history is kept.

Once a year, **Batches → Start new year** prepares the next academic year in a draft that any authorized colleague can continue. It copies batches, lab groups and subjects from this year, moves each student up with their batch and lab, and graduates Year 4. Review it by batch, change the exceptions, then confirm once with a reason. Placements switch at midnight in `ACADEMIC_TIME_ZONE` on the start date. Until 14 days after that, one action undoes it for everyone. This application does not infer exam results.

For a college without demo data, run the empty-college setup in [Operations](docs/OPERATIONS.md#initialize-an-empty-college). CSV import, staff-account onboarding and recovery are available under Onboarding. Configure Google sign-in and account mail before a student pilot.

## Account onboarding and recovery

Open **Academic administration → Onboarding → Groups & roster**. Choose an admission year, academic period, and study year. Add the classroom batches and their lab groups, if they have any, then select existing students or upload an Excel workbook or CSV. Set a later placement date when classes start after admissions.

```csv
Name,Email,Roll No.,Batch,Lab group,Minor,Minor group
Example Student,student@example.invalid,000247,Hopper,Lambda,Entrepreneurship,E2
```

The first three columns are required. “Roll No” and “Roll Number” work too. Enter roll numbers as text in Excel to preserve leading zeros. Staff can use the file’s batch and lab assignments or ask the portal to balance them. Existing students keep their placements unless staff explicitly select them for a change. The preview shows before and after assignments, group counts, and row errors. Confirmation applies the reviewed plan in a transaction and records the reason.

Use **Minor allocations** to set up minors and optional groups or assign them to existing students in Year 2 or later. Students become eligible when their new Year 2 placement takes effect. During setup, staff can optionally queue Google sign-in instructions for new students.

Student accounts belong to the Student category and get academic access from enrolment. Management accounts get capabilities through assignable roles. The Super Admin controls Management role delegation and the two email-domain lists under **Account access**.

A Student signs in with an active, pre-provisioned Google Workspace email. An authorized Management user can issue or cancel a 30-minute, one-use link to verify a replacement Google account. **Forgot password?** applies to Management accounts using passwords.

Run the separate account-mail worker to process invitations and recovery requests:

```sh
./scripts/manage deliver_account_mail
```

The default transport writes private local mail files, not real email. Configure `ACCOUNT_PUBLIC_ORIGIN` and [Amazon SES](docs/OPERATIONS.md#email-through-amazon-ses) or another mail service before deployment. See [account operations](docs/OPERATIONS.md#account-invitations-and-recovery) for limits, workers and security details.

## Asking students for something

In the post editor, **What should students do?** can ask students to open the post's link or attached file, confirm they read it, reply to one question, and fill in a form or poll. A reply is one of 2 to 10 options or up to 500 characters. The form or poll must be open and published for exactly the same audience, and keeps its own deadline. Changing what a post asks needs a new version.

A saved draft can be edited or deleted. A new version of a published post either tells students again or, for a small correction, replaces it quietly and keeps their answers. **Take down** hides a published post from everyone until it is put back.

Students see a checklist on the post. The overview lists what they still have to do, soonest deadline first, and their inbox lists every notification, newest first, with its due date and a dot until it is opened. **Mark all as read** only clears the dots: reports still count the post as not opened. The checklist says what staff can see. Opening a link or file is recorded only when the post asks for it, and shows only that it was opened. A reply can be changed until the deadline.

## Reports and management controls

**Reports & controls** shows staff who has missed something:

- **Needs attention:** important posts with students missing, overdue first, with batches compared and the students furthest behind. An important post is mandatory, asks students to do something or has a deadline.
- **Posts:** one post's totals, opens over time, batches and students. Lists cover not opened, opened but not done, late, done and excused. Each thing the post asks for has its own column and, when there are several, its own list of students who have not done it. Replies show a total per option, or the written text with names. Each missing student has a possible reason, such as never having signed in or an email that failed.
- **Students:** what each student is missing, first.
- **Forms & polls:** who finished, answers to each question, how many left it blank, and each response.

Someone with the report permission for a post's own area sees all its recipients. Staff whose role covers a batch see only that batch's students, also in college-wide and year-wide posts. Forms and polls keep their own permissions. Downloads need a separate permission and are recorded in the audit log. Anonymous polls show who took part, never when or what they chose. Their results appear when the poll closes, and small groups stay hidden.

**Remind** emails the students in the list and brings the post back to the top of their inbox as unread. It needs both the report and publish permissions for those students, and reaches each student at most once a day per post. The portal also reminds students by itself about posts that ask for something: the day before the deadline and once after it, or weekly when there is no deadline.

**Rules & permissions** configures category delivery rules and scoped permission overrides. Overrides support Allow, Deny, Inherit and optional expiry. Making an area independent copies its category restrictions. Returning to synchronization uses the category rules. Public announcements remain public. Every mutation requires a reason, and Django enforces delegation limits.

Use **Refresh** after a delivery worker runs. A retry queues a delivery; transport acceptance does not prove inbox arrival or reading. The worker skips obsolete reminder obligations. These management screens complete the management phase in [STATUS.md](docs/STATUS.md).

## Timetables

Under **Workspace → Timetables**, or from a batch on the **Class card** page, staff who may write timetables add one for their batches with **Add timetable**. They type the classes in, or upload the sheet's PDF export, the original .xlsx, or both. A timetable runs between two dates, repeats every week and can list days off. The draft is saved and can be reopened. The last step shows which batches and students are affected and what it replaces; **Publish and notify** tells only the batches whose classes changed, with an optional short note.

For each batch and date, the most recently published timetable that covers it is shown. To change one week, publish a timetable for that week. **Change** opens a copy as a draft, and **Take down** shows the earlier timetable again.

## Seating plans

Under **Academic administration → Seating plans**, a user with `documents.import` uploads an exam seating plan as the sheet's PDF export, the original .xlsx, or both. Scanned pages are refused. The review screen shows every seat beside the source PDF with its cell outlined, and the checks to settle. After the exam details are entered and every check is settled, **Publish and notify** sends each matched student their own room and seat, also shown on **Your class card**. Roll numbers not in the portal are never notified; add them through roster import. Uploading a corrected file as a replacement notifies only what changed. Optional Google Calendar sync is described in [Calendar sync](docs/CALENDAR.md); run `./scripts/manage process_calendar_jobs` when it is configured. It was tested against a fake Calendar API, not a real Google account.

## Email, uploads and meetings

The default email transport writes files under `.runtime/mail`. Run `./scripts/manage deliver_notifications` to process due records. No real student email is sent. `./scripts/manage queue_reminders` asks students who joined later for the current policies and queues the automatic reminders that are due; run it once a day. Transport acceptance does not prove inbox arrival or reading.

Configure the private S3 bucket and AWS credentials as described in [Upload operations](docs/UPLOADS.md). Uploads enter quarantine in S3 and the scanner worker checks them before publication, response submission or download. `scripts/dev` starts that worker; production must supervise `./scripts/manage scan_uploads --watch` separately. Configure the supplied ClamAV adapter and official signature updates using [upload scanning operations](docs/UPLOADS.md). Missing configuration and scanner errors keep files blocked. The local scanner was exercised with official databases and the harmless EICAR test file. PDF.js renders PDFs in the page; images display inline and Office files download.

Staff can always paste a Google Meet link. With the optional connector, one college Google account makes the links of all meetings: they create a meeting in Campus and never see Google. The minute job (`./scripts/manage process_meet_jobs`) makes links that Google did not return at once, fills guest lists and imports attendance. Missing configuration disables this explicitly. See [Google Meet](docs/MEET.md). The new flow was tested with a stand-in for Google, not yet with a real account.

## Project map

```text
backend/config/               Django settings and URL entry point
backend/portal/models.py      Database records and constraints
backend/portal/access.py      Permission resolution and delegation guards
backend/portal/publishing.py  Policy lifecycle and targeting
backend/portal/post_requests.py  What posts ask of students, and who has done it
backend/portal/roster.py      Student moves and undo
backend/portal/batches.py     Batch names, sizes, lab groups and removal
backend/portal/year_change.py Starting a new academic year
backend/portal/academic.py    Academic setup, student provisioning and enrolments
backend/portal/student_groups.py  Roster previews, group setup and minor allocation
backend/portal/onboarding.py      Management accounts and invitations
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

Published announcements and policy attachments are public even when labeled for a batch. Published timetables and their attachments require a staff account or current membership of that batch. Personal inboxes, responses, poll participation, reports and response uploads require authorization.

## Signed-out view analytics

Open **Reports & controls → Posts**, choose a post and open **Signed-out views** at the bottom. It has its own total, a 30-day UTC chart and a daily table. The export uses the separate content export permission. Counts belong to the exact version, including deliberately opened historical versions.

The browser records a version once during its current page lifecycle. Reloads can add another view. These are view events, not unique people or evidence that students read the content. Feeds and search do not count. Collection respects Do Not Track and Global Privacy Control request headers. No earlier views are backfilled.

`ANONYMOUS_VIEWS_ENABLED=0` stops new counts after restarting Django and retains existing reports. The counter stores only a version, UTC date and total. It stores no visitor identifier, IP address, fingerprint or per-event timestamp. This does not configure reverse-proxy or server log retention. Bots and repeated loads can inflate counts; blocked or failed requests can reduce them.

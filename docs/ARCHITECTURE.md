# Architecture

## Runtime boundaries

Next.js serves a client application and forwards development API requests to Django. Published content is fetched from public endpoints. Private requests use the same Django session cookie, explicit CSRF headers and `cache: no-store`. The static frontend shell contains no private data. There is no Next.js database or second identity system.

Django owns PostgreSQL, permissions, publication, recipients, form validation and private downloads. The HTTP boundary parses dates, choices, field schemas and identifiers. Services enforce permissions and transaction rules even when called independently of the frontend. Django Admin is an owner-only, read-only data inspector. Stock user/group editors are removed to prevent them becoming a delegation bypass.

Production configuration puts Caddy in front of both servers and serves collected Django static assets. PostgreSQL and Django have no public port in the supplied Compose file. Compose runs migrations and static collection before serving traffic. See [Operations](OPERATIONS.md) for portable deployment and recovery commands and [Status](STATUS.md) for verification.

Portal sections use stable paths. Tabs, filters, post versions, and staff editor and draft selections use URL parameters. Workspace paths identify the content type and publication state. Saved drafts and form versions are restored from the authorized API. Announcements and policies use one catalogue of optional categories. Each category is available for announcements, policies, or both. Policy Library cards come from the catalogue, including categories with no effective policies. Category selections are stored on each revision, and a category is shown only on content it is available for, so changing its use never edits a post. Automatic policy notices show shared labels in Announcements. Examinations use their notice type and a single list. A category is independent of the publishing area, recipient snapshot, and notification rules.

## Size and limits

Campus is made for one college with up to 4,000 people, on one server. Its hardest moment is a notice that reaches every phone, when everybody opens Campus within ten minutes: 7 openings or about 100 requests a second. There is no cache server, message queue or second web server, because the numbers below do not need one.

- `portal/shared.py` works out the published posts once for everybody and keeps them in the memory of each worker. The newest line of the activity log is part of the key, so a change by staff shows at once. Anything else shows after 15 seconds at most. Only what is the same for everybody is there. Each person's requests, deadlines, seats and rights are read for that person every time.
- `portal/limits.py` refuses whoever asks too much before the request reaches the database. See [Protection against misuse](OPERATIONS.md#protection-against-misuse).
- The browser keeps the answers of pages visited since it was opened (`frontend/lib/visited.ts`), shows them at once and then asks again. Saving anything, signing out or another person signing in empties that memory.
- Pages for staff are separate downloads (`frontend/components/staff.tsx`). Pages for students are in the first one, which the service worker keeps for reading without a connection.

`scripts/load-check` invents 4,000 students, 500 posts and 1.2 million delivery records in a database of its own and plays that moment. On the owner's Mac, 1 January 2027, with two workers:

| | Before these measures | With them |
| --- | --- | --- |
| The rush: 95% of answers within | 222 ms | 39 ms |
| The rush: 95% of pages ready within | 801 ms | 85 ms |
| The most openings a second | 8.3 | 18.8 |
| The rush while one student floods it: 95% of pages ready within | 6,608 ms | 561 ms |

These numbers compare two versions on one computer. They do not tell how fast a server of a college is. Run the check there, before it has real people, to find out. The reports for a whole college take about 2 seconds at this size, because they count all delivery records. Only staff open them.

## Identity and audiences

`Student` is a stable identity. `AdmissionCohort` is the intake. `StudyYear` is the current curricular year. `AcademicPeriod` is the teaching period. `Batch` belongs to a study year and period. `Membership` records effective intervals and exceptions. Subject offerings and effective-dated enrolments are separate records.

The College calendar uses inclusive dates in the configured academic timezone. Staff create dated periods in the calendar or let Start new year create the next one. Period creation rejects overlapping dates. Academic metadata supplies the current period for student setup, standard batch creation, and subject offerings. The records filter can show past batches and offerings independently of the creation form.

Student group setup reuses the existing admission, batch, and effective membership records. Two named lab groups can belong to each configured batch. A dated membership can reference one lab group in that batch. Minor placement has separate dated records and optional groups. Moving a student between batches does not change their minor.

The setup operation stores its normalized input and exact preview. Confirmation takes the portal lock, recalculates the preview, and checks for changes before creating groups or applying placements. The year change uses dated membership records. All roster files use the same group setup workflow.

Publication records a deduplicated `Recipient` snapshot with the batch at that moment. Forms and polls snapshot eligible people when opened. Moving a student changes future targeting and preserves old denominators, responses and obligations. `newcomers.py` makes the one exception, for policies: a student who was not a current student when a policy was published becomes a recipient of its current version, with `Recipient.added_at`, on Google sign-in or in the daily `queue_reminders` job. `Presence` works that out from the date of the account, the student's active placements and the times the account was turned off and on in the activity log, so moving to another batch does not count. Only requests on the policy itself count, because a form or poll keeps the audience it opened with. No publication email is queued. `post_requests.deadline` and `NOT_THEIRS` drop a deadline that passed before they joined, in Python and SQL, so they are never late for it and are reminded weekly. Roster preview includes the old membership ID and end time; confirmation checks for changes and is idempotent by operation UUID.

`academic.py` owns setup, student provisioning and enrolment synchronization. Offering eligibility matches the student’s effective placement against the offering’s academic period and its selected study years, batches, or labs. A study year includes batches added later in the same period. A batch selection includes students without a lab assignment. A lab selection requires an exact lab match. Offering announcements also require active enrolment. Published recipients retain their original selection. Provisioned accounts have `AccountSecurity.must_change_password`; private APIs, the data inspector and private files enforce it. Password changes preserve the current Django session and invalidate other sessions through Django's authentication hash.

`batches.py` manages a batch itself. `Batch` and `LabGroup` rows with `archived_at` set exist only for history; every list and lookup goes through `.open()`, and prefetches through `with_labs()`. Content stores its audience's name in `audience_label`, so `audiences.relabel` refreshes the labels that match their keys when a batch or lab is renamed and leaves labels written by an import alone. A lab split is one `RosterOperation`, so undo works as for any move; labs in a year that has not started are corrected in the plan itself, so undoing the year change still covers those students.

`year_change.py` moves the college into its next academic year. One `YearChange` draft is open at a time. It stores next year's dates, batches (by key, since they do not exist yet), the subjects not to copy and only the exceptions; `Plan` works out everyone's outcome from the current placements on each request. Batches and labs follow the students, so next year's Year 3 A copies this year's Year 2 A, while subjects stay with their study year. Confirming takes the portal lock, recalculates the plan and compares it with the marks the reviewer saw, naming the batches that changed. It then creates the year and writes placements and enrolments in bulk. Future rows are stored at once and become current at their start time.

The Batches page moves students through `roster.move`, which applies the same rules as its preview `check_move` and then writes through `prepare` and `confirm`. A change of study year or status is refused unless the request acknowledges it, one student at a time. A placement already planned for later is kept, and the new one ends when it starts; only leaving the college cancels it. `roster.undo` cancels a move that has not started. For 14 days after it starts, undo adds a placement from now that returns the student to the earlier batch and lab; if that academic year has ended, it uses the same study year and batch name in the current one. Records of what happened are never rewritten, and students changed since are skipped and named. Each `RosterOperation` stores its kind, reason and the operation it undoes.

Moves, undo and the year change share the portal transaction lock, and repeated requests change nothing more. Changing a planned placement, or leaving before it, cancels it and records the replacement in `cancelled_by`, so undoing the change brings the plan back. Undoing a year change returns everybody to the batch they were in before it, also after the new year began, so the same change can be prepared again. `rebuild_enrolments` makes future subject enrolments match the placements that remain; elapsed intervals stay stored. Cancelled memberships and enrolments are excluded from current identity, targeting and offering setup. Published recipient snapshots remain unchanged.

Most mutation services currently lock the singleton `PortalState` row. This simple approach serializes conflicting operations in the first version. It is intentionally conservative and must be profiled before a large rollout.

### Choosing a place or an audience

Every hierarchy in the interface uses the shared `Picker` with a tree built by `portal/audiences.py`, so names and behaviour match everywhere:

- `tree` lists who a person may publish to, for one kind of content.
- `reading_tree` (`/api/public/audiences`) lists every current audience by name, without counts, for the public feed filter. A post matches a choice when it is addressed to that audience, to something that contains it, or to something inside it.
- `scope_tree` lists permission scopes for role assignments, the permission checker and overrides, each with the sections (categories) that apply there.

Picking a parent covers everything inside it. With several choices the children are ticked and locked; with a single choice they are marked Included and stay pickable. Django derives the category from the kind of content, including seating plans (Examinations) and timetables (Timetable), so nobody chooses it.

## Permission evaluation

The initial interface uses custom CSS and bundled fonts. No Bootstrap or hosted form service is required.

An account with a `Student` record has the Student category. Membership dates, batch and subject enrolment govern its academic access. The resolver discards Management roles and overwrites for students, and the write APIs reject students as role or override targets.

Management roles are created by operators. Assignments add scope and effective dates, and one Management account can have several assignments. `access.resolve` aggregates applicable role permissions, applies scoped role overwrites, then applies member overwrites. Allow wins within the same aggregated role stage. `content.<action>` stands for that action on every type of post: `access.spread` and `access.settle` keep it equal to the permissions of all types, so checks read only the permission of one type. Within one overwrite, a rule for one type goes before the rule for any type. Synced areas use category overwrites. Rank controls delegation and the actor's own scope and grantable capabilities constrain mutations.

The single portal owner is the Super Admin. The owner can delegate role management and is the only account that can change domain lists or switch category inheritance. Domain invariants still apply to the owner. When an applicable role requires Google, a Management member needs a Google-authenticated session to use the portal.

## Policies and notifications

`ContentItem` is the stable identity. `Revision` is the version. Public links use `/?post=<item-id>`; deliberate history links add `revision=<revision-id>`. `publishing.replaced` and `reads_old` decide who may still read a replaced version; for everyone else that link shows the current one. Policies keep theirs public. `publishing.operative` selects the latest published version whose effective time has arrived. Drafts and future versions are excluded from public reads and search. Historical pages show a superseded warning and current-policy link.

Policy publication requires an independent approver and a fingerprint of the exact revision, links and file digests. `publishing.contributors` reads from the audit log who wrote a version or added or removed its files; none of them may approve it. The page sends the `version` it showed with an approval or publication, which is refused when somebody changed the post since. Published content is never updated through a content edit endpoint; edits create a new revision. Admin mutations are disabled. Direct database maintenance can still change records and must be treated as privileged operational access.

Mandatory delivery overrides optional preferences within the posting audience. Category configuration is resolved through inheritance and captured on publication. Existing obligations do not change when configuration later changes.

Outbox records are unique by recipient, delivery reason and channel, email or phone. The delivery command locks only the record it is sending, so nobody who answers the post waits for a slow service. It records attempts, backs off failures and supports explicit retry. A crash after a provider accepts an email but before the database commits can cause a duplicate email on retry. This is at-least-once delivery, not exactly-once email. An authenticated open is not proof of reading. Responses record the exact version.

`post_requests.py` owns what a post asks for. The requests are fields on `Revision`, at most one of each kind, so versions, approval fingerprints and copies treat them like the text. `Recipient` stores when a link or file was opened and when reading was confirmed; `Reply` stores the answer. Form and poll completion is never copied: `Asks` reads it from the responses and participation of the latest published form version or the poll, in SQL for totals and in memory for rows, so both always agree. `Asks.hidden` holds the requests a viewer may not see, which drops them from every total, list and download. Poll steps carry no time.

Reading without a connection has two parts. `public/sw.js` keeps the portal's page and its files. Every address of the portal is the same static page and holds nothing personal, so one copy serves all of them. It is used when the server does not answer within three seconds, and it is replaced only when every file of a new release is there, so a release needs no version number. The service worker never touches `/api` or `/admin`, and is registered only in production builds.

`lib/saved.ts` keeps the content. `api()` saves each successful read from a fixed list of addresses, and shows the copy when the portal cannot be reached. Students keep their own reads, visitors and staff only public ones. Every copy carries its owner and time. The answer of `session` decides whose copies may stay: another person, or nobody, removes them all, and so does signing out. Request keys, sent form answers and replies are taken out before saving. Answers to a form that is not sent yet are kept separately on the device for the person who typed them, under the same rules, and are removed once the form is sent. While the portal is unreachable the page asks `/api/health` until it answers, then reads everything again without losing what someone is typing.

## Forms

BuzzForm builder-core supplies immutable field insertion, removal and ordering. The portal supplies the UI, restricted field adapter and renderer. It does not embed the full BuzzForm hosted builder or execute its expression system.

The stored portal schema has `fields`, each containing `id`, `type`, `label`, `required` and optional `options`. The server rejects unknown keys/types and unexpected response fields. It validates choices, finite numbers, dates, checkbox values, required answers and file ownership. Published versions retain their schema, eligibility and responses. Default policy allows one response; the backend also supports editable responses with revisions. Each version also has an optional `description`, an icon from the same set as posts, and `published_at`, which is set once when it is published.

Uploads use UUID storage names outside web roots. Public post files and private response files use different authorization paths. Uploaded files are validated and quarantined. Only a configured scanner can mark them clean. `upload_scanning.py` claims pending uploads with PostgreSQL locks and performs size/digest checks before and after the external scan. Downloads serve those verified bytes. Storage is never read or written under `access.lock_portal`: `files.store`, `files.copy_files` and `forms.submit` do that first and check again under the lock. Scanner errors retry with backoff while blocking access; rejection cannot be manually overridden. Draft removal retains the upload record and bytes. See [upload operations](UPLOADS.md). PDF.js now renders public post PDFs using locally bundled worker/font/CMap/codec assets. The component renders one bounded canvas page at a time, supplies readable page text and retains a direct-file fallback.

## Poll privacy

Identified polls link an answer to a participation record. Anonymous-answer polls store participation and answers in separate tables without shared person IDs, tokens or timestamps. Anonymous answer-level records are not exported. Mode is set when opened and has no edit endpoint. Aggregates are withheld until the poll has closed and the threshold is reached, from staff as well: whoever reads an open result before and after one person voted would see what that person chose. A closed poll cannot be opened again. `GET polls` gives a student the aggregate only after voting or once the poll closed, so earlier votes cannot sway theirs, and gives other staff the aggregate only with `poll.answers`.

This is application-level separation. Database administrators, transaction observers and people monitoring a very small group may infer answers. So may whoever reads the rows of a backup, which are roughly in the order of the votes. Django Admin does not show the answers. It is not cryptographic anonymity. Keep request-body logging off, and do not add timestamps or transaction-level analytics that join participation to anonymous answers.

## Meetings

A meeting stores one Google Meet link. Students never get it in the listing, only through an authenticated, audience-checked join action; staff who may join also see it on the meeting's page. The server does not carry video, audio or recordings.

`google_meet.py` holds the OAuth connection: session-bound expiring state, PKCE and encrypted tokens. It serves two purposes. `host` connects a `MeetAccount`, the one account that makes all links; earlier accounts stay, so that attendance of their meetings can still be imported. `identity` binds a person's own Google account, by which attendance finds them.

`meetings.py` captures the audience and asks Google. Each call of a divided meeting is a `Meeting` of its own with the same `group`, so the private link, messages, changes and attendance work for each one alone. `audiences.split` divides an audience, and `divide` adds the times; `POST /api/meetings/plan` shows the result and `create` works it out again, saving all calls or none. After the commit, `create` asks Google at once for up to four seconds. What is left, `MeetJob` does within the minute: links (8 a minute), the guest list (80 a minute, one `MeetGuest` for each person), finding calls and importing attendance. Workers claim jobs with row locks. A lost answer is asked for again, because an extra unused link does no harm. Imports fetch all pages before an atomic replacement. API controls are disabled without valid configuration. See [Google Meet](MEET.md) for the setup and for what has been checked with real Google.

## Seating plans and timetables

`portal/document_import/` reads exam seating plans and weekly timetables from the spreadsheet's PDF export (pdfplumber) or the original .xlsx (openpyxl) into one grid model: cells with page and box, or sheet reference, fill colour and text. PDFs without a text layer are refused; there is no OCR. In the PDF reader, neighbouring cells merge only when no visible border separates them, they share a fill and at most one holds text. That rebuilds blocks a sheet paints row by row without splitting blocks of different colours. Text runs that cross a border are kept whole and reported as overflow. The seating parser follows room headings, carries a room across pages, rebuilds roll numbers broken across lines and checks its seat count against an independent count of roll numbers in each page's raw text. The timetable parser takes time slots from the header row, sub-batches from the label columns and one session per block; a block edge off a slot boundary blocks publication. When both files are uploaded, every value is compared and any difference blocks.

`documents.py` owns review: corrections and exclusions keep the original value, issues need an acknowledgement (blocking ones a reason), batch and sub-batch names map to the roster through saved `LabelAlias` rows, and publishing requires the reviewer's fingerprint of exactly what they saw. Seating publishes one exam notice whose recipients are the matched students only; the public body names nobody and each recipient's seat is added for them alone (`personal_lines`, used by the inbox, detail and email). A replacement version notifies only students whose rows changed. Seating needs the college-wide `documents.import` permission, and publishing also needs publish rights in each target area.

A timetable uses the same review, typed in or read from a sheet. Typed rows name batches and lab groups by id and need no reason to change; rows read from a sheet do. `TimetableRights` checks `content.timetable.write` and `content.timetable.publish` for every batch. Publishing repeats the weekly rows between the two dates into dated `ClassSession` rows, records one `TimetableCoverage` (batch, first and last date) per batch, and writes a private notice for each batch whose classes changed. `documents.classes` is the one place that decides which classes count: for each batch and date, those of the newest published timetable covering it. The student schedule, notices, staff pages and calendar sync all use it, so taking a timetable down needs no other change.

`timetables.py` serves the staff Class card page: one batch's week, or one day across the college with rooms, overlaps and the batches that have no timetable that day. The same class listed separately for two batches is one shared class, not an overlap. It lists open batches of the current academic year only. `access.can_read_class_card` lets staff read any timetable notice and a student only their current batch's.

`google_calendar.py` pushes sessions to one read-only calendar per lab group and exam seats to each student's own calendar through a domain-delegated service account. Jobs are rows (`CalendarShare`, `CalendarEvent`) claimed with row locks and retried with backoff; events carry the portal id so a lost create is found, not repeated. It is off without configuration; see [Calendar sync](CALENDAR.md).

## Granular content capabilities

Broad capabilities such as `content.write` are conveniences for a publishing bundle. Narrow capabilities such as `content.timetable.write` and `content.policy.approve` apply only to that content kind. The same distinction applies to publication, reports and export. `require_content` enforces it at the service boundary. An assignment can be revoked without deleting its history. Resolver queries exclude revoked assignments immediately.


## Management reporting

`reports.py` answers every report, download, exemption check and reminder check through one `Viewer`. Its `scope` for a post is either everyone or a set of batches, taken from the viewer's roles, and it filters recipients before anything is counted. `counts` (SQL) and `groups` (Python) define the same states, so totals always match their lists; tests compare them for every state. Each retained version keeps its own recipient snapshot. Forms and polls check their own permissions and are never opened by batch.

`ses_mail.py` is the email transport for Amazon SES. It keeps to the rate that SES allows, and raises `Postponed` when SES asks to wait. The delivery commands then leave the emails queued without counting a try.

`phones.py` owns device notifications. A `Phone` is one browser, on a phone or a computer, that a person turned them on in: its address at the push service and two keys. An address belongs to one person at a time. Whatever reaches a person's inbox at publication or as a reminder also gets one phone row in `Outbox`, if they have a phone turned on. There is no separate choice for phones. A row is sent once a service accepted it for any of the person's phones, so that a second phone with a problem does not make the first ring again. The message holds the title, the kind of post and its address, never the text, a seat or an answer. `lib/phone.ts` turns a phone on and off, and `public/sw.js` shows a message and opens its post.

`reminders.py` sends staff and automatic reminders. A `Reminder` records the version, sender, note, time and recipients, and queues one `Outbox` row for each recipient who wants email, and one for each who has the post in the inbox and a phone turned on. It runs under the portal lock, so two people reminding at once reach each student once. The delivery worker checks again that a reminder is still needed before sending.

`overview.py` answers `GET /api/overview` and stores nothing. It collects from the modules that own each rule: `Asks` for what a student still has to do, `documents` and `timetables` for classes and seats, `reports.urgent` for missing students, and one `Resolver` for everything staff can act on. `next_step` mirrors the permission and state checks of `publishing.transition`; change both together. The inbox uses the same `overview.inbox` records, so the two always agree on what is left and what is unread. `Recipient.read_at` belongs to the inbox alone: opening a post sets it together with `opened_at`, and **Mark all as read** sets only `read_at`, so reports never count a post as opened when nobody opened it. A reminder sent after `read_at` makes the post unread again. The number of queries does not depend on how many posts, forms, meetings or students there are.

`management_views.py` supplies the delivery, rule and override read models and the transactional rule, exemption and retry services.

Rules and permission overrides use the existing category and scope resolver. The interface edits the selected area's scope and shows broader inherited rows for context. Synchronization copies restrictions when becoming independent; synchronizing again uses category rules. Mutations validate reasons before persistence and record audit events. Reporting uses actual recorded opens and transport statuses, with no guaranteed-read or guaranteed-delivery claims.


## Account onboarding and recovery

`onboarding.py` owns Management account creation and invitations. `student_groups.py` owns roster previews and confirmation, and creates Student accounts with unusable passwords. Management password invitations and optional Student welcome notices have separate mail purposes.

`student_signin.py` uses session-bound OAuth state, PKCE and an OpenID nonce. It checks Google's signed ID token, verified email, hosted domain and the account category's allowlist. First login links a pre-provisioned active account to the Google subject. A time-limited recovery grant is scoped to one student and replacement email. The restricted session can only complete matching Google verification. Successful recovery replaces the binding and invalidates old Django sessions.

`account_recovery.py` uses Django's default token generator and SetPasswordForm. Tokens are bound to account credentials, email and login state, expire according to Django's timeout and are invalidated by resetting. Confirmation locks the user row so two requests cannot consume the same token successfully. Existing Django sessions become invalid through their authentication hash. Recovery does not automatically sign the user in. It also forgets the linked Google account, so that a replaced one can link again at the next Google sign-in with the same verified address.

`AccountMail` stores purpose, status and an HMAC credential stamp, not raw links or tokens. The worker generates a link at delivery, checks for inactive/stale accounts and records generic failures. Recovery uses a configured trusted origin and URL fragments that are cleared before normal navigation; the server does not receive tokens in page URLs. Public recovery requests are generic and queued asynchronously. PostgreSQL rate counters store only hashed identifiers. They use the address of the connection. Behind the supplied gateway they use the one that the gateway writes into `X-Client-Address`, which replaces whatever a visitor sent.


## Signed-out view aggregates

`view_analytics.py` records explicit CSRF-protected guest detail-view POSTs. Empty payloads prevent caller-supplied visitor data. Authenticated requests, DNT/GPC opt-outs and disabled collection do not increment. Only published, effective versions of nonwithdrawn items qualify.

`GuestViewDaily` has one unique revision/date bucket. PostgreSQL atomic increments preserve concurrent events without the portal-wide transaction lock. The frontend uses an in-memory version set to suppress repeated openings within one mounted page. It does not persist a visitor ID. Feed/detail GETs have no counter side effect.

Permission-protected version reports expose a lifetime total and zero-filled last 30 UTC days; separate export permission exposes daily aggregates. Counts never enter recipient denominators, per-person reports or named opened-at timestamps. Historic versions retain independent buckets. Disabling collection preserves history. No unique-visitor or bot-detection guarantee is made.

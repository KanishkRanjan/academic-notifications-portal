# Implementation contract

## Outcome
Deliver the complete Academic Notifications Portal described by findings version 1.7, with the modern interface direction. The manager report is a findings document, not a runtime implementation. All features below need functioning vertical slices, tests and accurate documentation. No mock data backend, hardcoded successful requests or empty controls may stand in for functionality.

## Architecture and UI
Next.js/React with Tailwind and shadcn/ui, Python/Django + Django REST framework + Django Admin, PostgreSQL. One origin via proxy, one Django session authority, explicit CSRF on mutations and login, no second Next.js database/permission/auth system. Public endpoints expose only published content. Private server-rendered responses must not enter shared caches. Django Admin is internal; students see a polished responsive UI with consistent typography, spacing, navigation, required-action cards, semantic badges and excellent error/empty/loading states. Professional light theme first; optional dark theme if complete. UI quality is part of v1.

## Academic identity and permissions
One degree B.Tech CSIM. Academic periods, study years, batches (3–4 per year), subject offerings, student identity and admission cohort are separate records. Effective-dated memberships and enrolments preserve history. Implement manual transfers, bulk promotion preview/confirm, repeat/defer/leave/withdraw/graduate exceptions and retry-safe operation IDs.

Accounts have one category, Student or Management. Effective-dated student enrolment determines academic access. Students have zero Management roles and permission overrides. Management supports named roles, multiple assignments, academic scopes, expiry, and scoped Allow/Deny/Inherit overrides. The Super Admin has unrestricted portal permissions and can delegate role management within the actor's rank, scope and grantable capabilities. Public published reads remain open.

Authorized staff can import several batches from a roster with Year, Batch, Name, Email and Roll No. Student sign-in requires an active, pre-provisioned Google Workspace account. Each category has a configurable email-domain list. Authorized Management users can issue a time-limited, one-use Student recovery link to bind a replacement Google account. A Management role may require Google sign-in after affected members link their accounts.

## Publishing and policies
General, subject and exam announcements plus policies. Search, filters, current/latest homepage banner, timetable/class-card native content. Post text, safe links and attachments. Images inline; PDFs preview with PDF.js and fallback; Word/Excel download only. Private AWS S3 storage with separate authorization for public and private file responses. Validate size/type, quarantine and configurable scanning workflow; never mark unscanned files as scanned.

The full announcement card opens the post. Each card exposes one keyboard focus stop, a visible focus outline, and a link to the post's stable URL.

Class cards require a batch audience. The student page shows the latest effective revision of each class card for the student's current batch. Students can open prior revisions in that batch's history. Direct links and attachments require the same current membership or staff publishing access for that area. Older campus-wide class cards are available to authorized staff.

Native immutable published revisions with author/approver/change summary, retained version files, stable URL to operative policy, separate explicit historical URLs, superseded warnings, current-policy link and historical revisions excluded from default search. Future-effective policies must not replace current text early. Policy draft/review/approval/publication remain product features; no fixed academic-board job-role assignments. Editing invalidates exact-revision approval; author cannot self-approve, including Administrator. Explicit version acknowledgement, deadlines, reminders and pending/exempt reporting. No GitHub content integration.

## Audience, notifications and analytics
Snapshot deduplicated targets at publication/opening. Batch changes affect future targeting without rewriting old denominators. Authenticated opens are distinct from aggregate anonymous views, email attempts and acknowledgements. Never label signed-out reading as a named student read or treat missing authenticated events as certain unread status.

Category policy supports forced mandatory, poster choice, optional-only, most-specific configuration wins. Authorized mandatory override has a reason and cannot broaden posting scope. Student optional-category/channel preferences survive transfers. Mandatory per-user inbox obligations cannot be disabled by preference. Database outbox, retries, unique obligations, visible failures and SMTP test transport. Do not claim guaranteed email arrival or reading. Private reports/exports require scoped permissions.

## Forms and polls
Embedded end-user visual form creator with live preview, schema save/load/version/publish, authenticated audience-targeted submissions, deadlines, server-side Python validation, receipts, one-response/edit policy, private response uploads and safe CSV export. Basic fields: text, paragraph, number, date, radio/single-choice, multi-choice, select, required checkbox and upload. No branching/anonymous feedback/quiz/payments initially. Reuse BuzzForm MIT code if its editor/runtime integration passes; do not adopt a developer-only code generator as the product. Hide unsupported schema controls, reject executable expressions/remote sources and extra fields. Original OpnForm is visual inspiration, not permissively licensed code to copy.

Poll creation chooses identified or anonymous answers with tracked participation. Mode is visible and locked when opened. Login, eligibility and duplicate-vote protection are mandatory. Identified answers link to person; anonymous answers must have no shared answer/token/user ID or precise correlating timestamps/logs with participation. Keep voter/non-voter lists separate from aggregates. No anonymous answer retrieval/edit initially. Aggregate privacy threshold and small-group explanation. Document limits against privileged real-time observers; no claims of cryptographic anonymity.

## Meet connector
Google hosts calls. Create or associate Meet spaces, authenticated join redirects, organizer OAuth token protection, private join URIs and attendance reports, conference-specific participant/session imports, verified Google identity matching, unmatched guests, interval merging across devices/rejoins, idempotent retries and explicit unavailable/failure states. Google conference records expire: import promptly. No audio/video relay, self-hosted meetings, recording storage, Calendar or other college-platform integrations. Real Google account access is external configuration; build/test connector adapters locally but do not fabricate real API results.

## Demonstration and operations
Seed synthetic years/batches/students, sample configurable roles and announcements/policies/forms/polls. No committed production credentials. Provide runnable local dev and production containers/config, migration and backup/restore instructions, test transport for SMTP and optional Meet credentials instructions, license inventory/notices, documented feature status, screenshots and a demo script. CI must run real checks and an integration test database where required. Fresh installation, API authorization, crafted requests, public/private file access, publication transaction retries, roster transitions, private caching, form lifecycle, both poll modes and responsive keyboard navigation require meaningful tests.

## Autonomy and scope
The user authorizes direct development to implement and validate the entire application, with minimal human input. Make reversible implementation choices and document them. Use synthetic test data and locally provisioned dependencies rather than requesting production credentials prematurely. Never buy services or expose production data. No fake feature completion. If an external credential is unavailable, implement a safe disabled connector and report the exact remaining live verification separately. A functioning limited demo is not evidence that the full software is done.

# Architecture

## Runtime boundaries

Next.js serves a client application and forwards development API requests to Django. Published content is fetched from public endpoints. Private requests use the same Django session cookie, explicit CSRF headers and `cache: no-store`. The static frontend shell contains no private data. There is no Next.js database or second identity system.

Django owns PostgreSQL, permissions, publication, recipients, form validation and private downloads. The HTTP boundary parses dates, choices, field schemas and identifiers. Services enforce permissions and transaction rules even when called independently of the frontend. Django Admin is an owner-only, read-only data inspector. Stock user/group editors are removed to prevent them becoming a delegation bypass.

Production configuration puts Caddy in front of both servers and serves collected Django static assets. PostgreSQL and Django have no public port in the supplied Compose file. Compose runs migrations and static collection before serving traffic. See [Operations](OPERATIONS.md) for portable deployment and recovery commands and [Status](STATUS.md) for verification.

## Identity and audiences

`Student` is a stable identity. `AdmissionCohort` is the intake. `StudyYear` is the current curricular year. `AcademicPeriod` is the teaching period. `Batch` belongs to a study year and period. `Membership` records effective intervals and exceptions. Subject offerings and effective-dated enrolments are separate records.

Publication records a deduplicated `Recipient` snapshot with the batch at that moment. Forms and polls snapshot eligible people when opened. Moving a student changes future targeting and preserves old denominators, responses and obligations. Roster preview includes the old membership ID and end time; confirmation checks for changes and is idempotent by operation UUID.

`academic.py` owns setup, student provisioning and enrolment synchronization. Offering eligibility includes the offering's batches and the student's effective membership. Provisioned accounts have `AccountSecurity.must_change_password`; private APIs, the data inspector and private files enforce it. Password changes preserve the current Django session and invalidate other sessions through Django's authentication hash.

Annual rollover reads the cohort just before the target year's midnight in the configured college timezone. It suggests the next study year and an exact matching batch name, with graduation for Year 4. Missing batches require an explicit destination. Staff select exceptions before scheduling through the existing preview/confirm service. Future rows are stored immediately but become current only at their effective timestamp. No cron task or exam-platform integration is involved. Existing scheduled transfers are excluded from the suggestion. Pending roster changes can be cancelled or replaced. A reasoned `RosterCorrection` preserves its source membership and records the actor, request and replacement operation. Cancellation marks the planned membership rather than deleting it, and restores the predecessor end date from the original confirmed operation. Replacing a placement creates a new operation at the same timestamp. Date changes use cancellation followed by a separate new transfer. Corrections reject effective placements and later dependent schedules.

Correction and confirmation share the portal transaction lock. Correction UUIDs make identical retries safe, and mismatched retries are rejected. Future enrolment intervals are rebuilt from the surviving membership plan; elapsed intervals remain stored. Cancelled memberships and enrolments are excluded from current identity, targeting and offering setup. Published recipient snapshots remain unchanged. Original confirmed operations stay confirmed so retrying one cannot reactivate a cancelled schedule.

Most mutation services currently lock the singleton `PortalState` row. This simple approach serializes conflicting operations in the first version. It is intentionally conservative and must be profiled before a large rollout.

## Permission evaluation

The initial interface uses custom CSS and bundled fonts. No Bootstrap or hosted form service is required.

There are no hard-coded academic board or operations manager roles. Named roles carry capabilities. Assignments add scope and effective dates. One user may have several assignments.

`access.resolve` combines baseline signed-in and applicable role permissions, then applies baseline overwrites, aggregated role overwrites and member overwrites. Allow wins within the same aggregated role stage. Member overwrites run last. Synced areas use category overwrites; independent areas use their own. Rank limits delegation rather than determining content overwrite precedence. Category synchronization changes currently require college-wide Administrator authority because removing inheritance can otherwise escalate a delegated manager. Unsync copies the category restrictions rather than silently dropping them.

The portal owner and a college-wide Administrator bypass capability checks. Domain invariants still apply. Authors cannot approve their own policy revisions, and anonymous answers do not gain identity joins for administrators. Delegation guards prevent non-owners from changing their own authority, editing equal/higher roles or granting capabilities and scope they do not possess.

## Policies and notifications

`ContentItem` is the stable identity. `Revision` is the version. Public links use `/?post=<item-id>`; deliberate history links add `revision=<revision-id>`. `publishing.operative` selects the latest published version whose effective time has arrived. Drafts and future versions are excluded from public reads and search. Historical pages show a superseded warning and current-policy link.

Policy publication requires an independent approver and a fingerprint of the exact revision, links and file digests. Published content is never updated through a content edit endpoint; edits create a new revision. Admin mutations are disabled. Direct database maintenance can still change records and must be treated as privileged operational access.

Mandatory delivery overrides optional preferences within the posting audience. Category configuration is resolved through inheritance and captured on publication. Existing obligations do not change when configuration later changes.

Outbox records are unique by recipient and delivery reason. The delivery command locks records, records attempts, backs off failures and supports explicit retry. A crash after a provider accepts an email but before the database commits can cause a duplicate email on retry. This is at-least-once delivery, not exactly-once email. An authenticated open is not proof of reading. Acknowledgement records the exact policy version.

## Forms

BuzzForm builder-core supplies immutable field insertion, removal and ordering. The portal supplies the UI, restricted field adapter and renderer. It does not embed the full BuzzForm hosted builder or execute its expression system.

The stored portal schema has `fields`, each containing `id`, `type`, `label`, `required` and optional `options`. The server rejects unknown keys/types and unexpected response fields. It validates choices, finite numbers, dates, checkbox values, required answers and file ownership. Published versions retain their schema, eligibility and responses. Default policy allows one response; the backend also supports editable responses with revisions.

Uploads use UUID storage names outside web roots. Public post files and private response files use different authorization paths. Uploaded files are validated and quarantined. Only a configured scanner can mark them clean. `upload_scanning.py` claims pending uploads with PostgreSQL locks and performs size/digest checks before and after the external scan. Downloads serve those verified bytes. Scanner errors retry with backoff while blocking access; rejection cannot be manually overridden. Draft removal retains the upload record and bytes. See [upload operations](UPLOADS.md). PDF.js now renders public post PDFs using locally bundled worker/font/CMap/codec assets. The component renders one bounded canvas page at a time, supplies readable page text and retains a direct-file fallback.

## Poll privacy

Identified polls link an answer to a participation record. Anonymous-answer polls store participation and answers in separate tables without shared person IDs, tokens or timestamps. Anonymous answer-level records are not exported. Mode is set when opened and has no edit endpoint. Aggregates are withheld until the threshold is reached.

This is application-level separation. Database administrators, transaction observers and people monitoring a very small group may infer answers. It is not cryptographic anonymity. Keep request-body logging off, and do not add timestamps or transaction-level analytics that join participation to anonymous answers.

## Meetings

Meeting notices store a Google Meet link. It is excluded from the listing and returned only through an authenticated, audience-checked join action. The server does not carry video, audio or recordings. `google_meet.py` implements OAuth with session-bound expiring state, PKCE, verified self-identity binding and encrypted organizer token refresh. `meetings.py` captures new meeting audiences, queues space creation/association, discovers conferences and imports exact-conference participant sessions. `MeetJob` records attempts, status and failure details. Workers claim with row locks; imports fetch all pages before an atomic replacement. Creation with an uncertain remote outcome is not automatically repeated. Reports merge overlapping sessions and retain unmatched participants separately. API controls are disabled without valid configuration. Real Google-account access remains unverified; see [Meet operations](MEET.md).

## Granular content capabilities

Broad capabilities such as `content.write` are conveniences for a publishing bundle. Narrow capabilities such as `content.timetable.write` and `content.policy.approve` apply only to that content kind. The same distinction applies to publication, reports and export. `require_content` enforces it at the service boundary. An assignment can be revoked without deleting its history. Resolver queries exclude revoked assignments immediately.


## Management reporting

`management_views.py` supplies permission-filtered management read models and transactional rule, exemption and retry services. The content report retains each version's recipient snapshot; the per-person view combines only records whose content type and area the viewer may report on. Export permissions are independent. Poll participation and identified answers retain their separate permissions, and anonymous reports never expose answer-level records.

Rules and permission overrides use the existing category and scope resolver. The interface edits the selected area's scope and shows broader inherited rows for context. Synchronization copies restrictions when becoming independent; synchronizing again uses category rules. Mutations validate reasons before persistence and record audit events. The outbox worker rechecks reminder obligations before sending. Reporting uses actual recorded opens and transport statuses, with no guaranteed-read or guaranteed-delivery claims.


## Account onboarding and recovery

`onboarding.py` owns CSV preview/confirm, unprivileged staff creation and invitation management. `StudentImport` stores a private immutable row snapshot with its author, batch and cohort. The portal lock makes confirmation and duplicate checks atomic across workers; confirmed retries reuse existing users. Accounts receive unusable passwords and an `AccountSecurity` activation requirement. Account creation never assigns roles or Django staff privileges.

`account_recovery.py` uses Django's default token generator and SetPasswordForm. Tokens are bound to account credentials, email and login state, expire according to Django's timeout and are invalidated by resetting. Confirmation locks the user row so two requests cannot consume the same token successfully. Existing Django sessions become invalid through their authentication hash. Recovery does not automatically sign the user in.

`AccountMail` stores purpose, status and an HMAC credential stamp, not raw links or tokens. The worker generates a link at delivery, checks for inactive/stale accounts and records generic failures. Recovery uses a configured trusted origin and URL fragments that are cleared before normal navigation; the server does not receive tokens in page URLs. Public recovery requests are generic and queued asynchronously. PostgreSQL rate counters store only hashed identifiers. They use the actual connection IP rather than trusting forwarding headers.


## Signed-out view aggregates

`view_analytics.py` records explicit CSRF-protected guest detail-view POSTs. Empty payloads prevent caller-supplied visitor data. Authenticated requests, DNT/GPC opt-outs and disabled collection do not increment. Only published, effective versions of nonwithdrawn items qualify.

`GuestViewDaily` has one unique revision/date bucket. PostgreSQL atomic increments preserve concurrent events without the portal-wide transaction lock. The frontend uses an in-memory version set to suppress repeated openings within one mounted page. It does not persist a visitor ID. Feed/detail GETs have no counter side effect.

Permission-protected version reports expose a lifetime total and zero-filled last 30 UTC days; separate export permission exposes daily aggregates. Counts never enter recipient denominators, per-person reports or named opened-at timestamps. Historic versions retain independent buckets. Disabling collection preserves history. No unique-visitor or bot-detection guarantee is made.

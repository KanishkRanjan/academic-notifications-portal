# Implementation status

Updated 5 December 2026. This is the first direct implementation after disabling the software factory. The code is a persistent local demo, not a completed production implementation of every item in SPECIFICATION.md.

## Implemented locally

| Area | Current behavior |
| --- | --- |
| Student interface | Responsive Next.js interface with local fonts, overview, latest-update banner, category navigation, search and area filters |
| Public access | Published current content reads without login; private activity and reports require a Django session |
| Policies | Stable item URLs; immutable-through-API revisions; author/change summary; review and independent exact-revision approval; future-effective selection; deliberate version history with warnings |
| Acknowledgements | Exact current-version acknowledgements; audience checks; duplicate-safe storage; pending/exempt reports |
| Notifications | Snapshotted recipients, mandatory vs optional preferences, category rules, inbox, authenticated opens, CSV reports, email outbox/backoff/retry and daily reminder commands |
| Academic identity | Periods, study years, batches, admission cohort and effective-dated memberships; roster preview/confirm, transfers, promotion/repeat/leave/defer/withdraw/graduate outcomes |
| Permissions | Custom role bundles; multiple scoped assignments; type-specific content capabilities; role editing/revocation; rank/delegation guards; scoped overwrite resolver and effective-permissions inspector |
| Forms | Visual field creator, properties, reorder/remove, preview, version save/load/publish; typed restricted schema; targeted login-required responses, deadlines, receipts and CSV export; replaced versions reject new responses |
| Polls | Identified and anonymous-answer modes, audience snapshots, duplicate protection, tracked participation, threshold-protected aggregates and separate staff reports |
| Files | UUID storage names, size/extension/signature validation, image verification, quarantine, optional scanner contract, guarded downloads, inline images and native PDF preview |
| Meetings | Protected Google Meet link sharing and authenticated audience-checked join; no audio/video hosting |
| Operations | Locked dependencies, migrations, synthetic seed, verification commands, agent instructions, local backup/restore instructions, license inventory and notices |

Some controls remain API/command-only: category notification rules, category sync/independent overwrites, recipient exemptions, retrying failed deliveries, per-user reports and poll participation detail. The backend supports timed assignments and editable form responses; the initial UI does not expose their full configuration. Core role editing, scoped assignment and revocation are available in the UI.

Subject/offering administration is now available in Academic administration. Google connector records still do not imply completed OAuth or attendance workflows.

## Verification evidence

- Local PostgreSQL 18 application suite: 32 tests passed on the final code, including the concurrent request cases. Tests exercise the real Django application and database, including concurrent voting/publication requests. They are not browser tests.
- Clean source installation: exported the staged source into `/Volumes/Shared/academic-portal-install-check`, ran `scripts/bootstrap` with a new virtual environment, new node_modules and a separate empty PostgreSQL database, then seeded data. Type generation, TypeScript and the production build passed there. Live HTTP checks on that separate application passed for public reading, guest denial, CSRF login, acknowledgement and a persistent form response. Dependency downloads reused local caches. This does not validate a fresh operating system, Docker or a full fresh-install browser walkthrough.
- Restore rehearsal: `pg_dump` and `pg_restore` succeeded into `portal_restore_check`. Restored database check passed; five content items and one real browser-submitted form response were present. File restore and full disaster recovery were not exercised.
- Browser execution: guest overview/searchable feed and policy detail, current vs previous policy warning, student sign-in, current-version acknowledgement, form submission with a persisted receipt, anonymous-answer poll submission and small-group result suppression were exercised in the live local application.
- The sign-in-from-policy path exposed stale eligibility state. The code refreshes detail after authentication. Its final rerun is recorded below.
- TypeScript and Next.js production build passed during development. The final revision must pass again before commit.
- Ruff passes during development. `scripts/check` consolidates the final revision's checks.
- CI workflow is configured. A hosted CI result is separate evidence and must be reported as such.

## Remaining work

1. Implement and test Google organizer OAuth, encrypted token lifecycle, automatic Meet space creation, conference/session imports, verified identity matching and attendance interval merging. The current UI explicitly states that attendance import is not configured. Setting `MEET_*` environment variables alone does not implement it.
2. Finish management screens for category rules, overwrite/sync editing, per-person reports/exemptions, failed-delivery retries and poll participation/identified-answer reporting. Policy editing now starts from the current item and delegated lifecycle controls reflect their separate permissions.
3. Extend manual provisioning with CSV import, nonstudent staff-account onboarding, password reset and college SSO. Academic year/batch/subject setup, student accounts, empty-college initialization and batch-targeted timetable creation are implemented. Pending future roster transfers now support reasoned cancellation and replacement. Do not deploy demo accounts.
4. Add anonymous aggregate view counters and surface them distinctly from named authenticated opens. Current analytics expose recipient-account opens and acknowledgements only.
5. Exercise a real scanner and clean public/private upload lifecycle. Quarantine and authorization were tested; a simulated clean status in an authorization test is not scanner integration evidence. PDFs currently use native browser preview; PDF.js remains a possible follow-up.
6. Exercise live SMTP with a controlled recipient, Google account access, container startup, HTTPS/session behavior, deployment monitoring and an end-to-end file/database restore. Add login rate limiting and operational backup/retention policies before production.
7. Expand mobile and keyboard verification, error recovery and accessibility checks across management screens. The initial frontend uses custom CSS, not Bootstrap, Tailwind or shadcn UI. BuzzForm's core operations are reused with a portal-specific adapter; its complete upstream builder/renderer application is not embedded.
8. Optimize public feed queries and permission evaluation against representative college data. No capacity, latency or cluster-load benchmark has been run.

Keep this list current. Do not describe the complete specification as delivered while these workflows remain unfinished.

## Final direct-development validation

- `scripts/check` passed: Ruff, Ruff format, Django checks, migration drift, **32 PostgreSQL tests**, TypeScript and Next.js production build.
- The policy sign-in regression was retested with `student2`: the acknowledgement button became eligible immediately after login, without a reload.
- A publisher created a new announcement through the browser, saved a draft and published it. The draft disappeared from the unpublished list.
- A publisher created a new visual form, renamed a required field, added a paragraph field, reordered the fields, previewed, saved and published it. A student opened that saved schema, submitted it and received a persisted response receipt.
- The first real form save exposed a date-input event issue. The deadline now commits through the input event as well as the change event. The same interaction was rerun successfully through save, publication and student submission after the fix.
- A 390-pixel viewport check showed no horizontal overflow on the student overview. Mobile navigation opened and closed through a selection. Keyboard Tab moved from the mobile navigation control to the inbox control. This is a representative check, not a complete accessibility audit.
- Container builds, production boot, live scanner/SMTP/Google access and full file restore remain unexecuted. No hosted CI result is implied by the local pass.

A final permission regression reproduced a category-unsync bypass with a real request: the new test failed with HTTP 200 instead of the required 403 before the fix. Synchronization changes now require the college-wide Administrator capability. Unsync copies existing restrictions before becoming independent. The same PostgreSQL-backed request test passed after the fix and verified that restrictions remain in effect.


## Academic administration and progression update

This update adds academic year, study year, batch, cohort, subject and offering creation, manual student provisioning, account activation, initial password replacement and an empty-college bootstrap command. New batch publishing areas and effective-dated subject enrolments are created together. Three separate permissions control academic setup, account provisioning and roster changes.

The individual transfer matrix is replaced by student-first dropdowns: academic year, study year, then batch. The same filtered selector is used for initial student placement. Annual rollover suggests next-year advancement and matching batch names, supports per-student repeat-year and batch exceptions, and requires an explicit destination when no matching batch exists. Staff schedule the reviewed plan once; memberships activate automatically at midnight in the college timezone. Final-year graduation retains the prior batch for history and ends active enrolments. Leave/defer/withdrawn/graduate records are omitted from advancement suggestions. Existing future changes are excluded. New students added after scheduling require another plan. There is no exam result import or inferred pass/fail decision.

Policy editing now opens from the published item with content filled in. Revisions retain the original content type and audience. Draft review exposes full content, and separate lifecycle permissions control the available buttons. Forced-category notification delivery preserves the exact approved content fingerprint.

### Current verification

- `scripts/check` passed on the updated code: Ruff, formatting, Django checks, migration drift, **54 PostgreSQL tests**, TypeScript and Next.js production build. Earlier 32-test evidence above describes the preceding milestone.
- Live HTTP contract checks passed against Django using the exact frontend Zod schemas for session, public posts/history, workspace, academic metadata, forms and polls.
- Desktop browser execution covered batch/cohort/student/subject/offering creation, a published batch class card, policy revision editing and review, self-approval prevention, initial-password dialog/sign-out, student-first transfer review/confirmation and refreshed history.
- Annual rollover was scheduled through the real browser with one advancement and one repeat-year exception. The existing scheduled student was excluded. Current membership remained unchanged and the repeat placement appeared as scheduled in history. A PostgreSQL test checks exact midnight activation, subject enrolment closure, graduation and retry-safe confirmation.
- At a 390-pixel viewport, the individual dropdown flow worked, changing study year cleared the batch and page width equalled viewport width. This is a representative responsive check, not a complete accessibility audit or a mobile annual-rollover execution.
- Two earlier regressions were reproduced before their fixes and passed afterwards: offering changes after a transfer preview, and forced delivery mutating the approved policy fingerprint.
- The browser password dialog was inspected but password submission was not performed through browser automation. Password replacement and its private-access gates are covered by real Django requests and the fresh-database HTTP check.
- Fresh database check: applied migrations to a separate empty PostgreSQL database, ran `bootstrap_college` with `DEBUG=0`, verified private initial credentials and no demo content, then exercised first-login password replacement and academic setup over loopback HTTP with development cookie settings. This validates new-database initialization, not a fresh dependency installation, production HTTPS or Docker.
- No new dependency was introduced. Existing third-party notices still apply. Docker, production TLS, real SMTP/scanner/Google access, capacity and full accessibility checks remain unexecuted.


## Scheduled progression corrections

Scheduled changes now lists pending roster placements and supports replacement or cancellation with a required reason and an explicit review. Replacements use a new operation at the original effective time. Date changes use cancellation and a new individual transfer. Cancelled plans remain in membership history with their cancellation time and reason. Original operations, publication recipients, acknowledgements and submitted responses are retained.

Corrections use the same roster permission and transaction lock as scheduling. They reject placements already in effect, stale requests and schedules with later dependencies. Identical correction UUID retries return the recorded result; conflicting reuse is rejected. The interface retains its correction UUID across a failed submission retry. Future subject enrolments follow the corrected membership plan; elapsed enrolment intervals remain stored.

### Validation for this round

- Full application checks passed with **64 PostgreSQL tests**, including simultaneous conflicting corrections, cancellation/replacement, repeat-year exceptions, exact effective boundaries, invalid-request rollback, UUID retries, expired previews, dependent transfers and stale unconfirmed previews. Ruff, migration drift, Django checks, TypeScript and the production build passed.
- The publication-targeting regression test failed at the intended assertion when the cancelled-membership filter was temporarily removed, then passed after restoration.
- Live HTTP contracts include the exact scheduled-progression schema used by the UI, alongside the existing session/content/academic/form/poll checks.
- Real desktop browser execution replaced an existing repeat-year schedule, cancelled the replacement, and inspected the preserved cancelled records and unchanged current placement. The existing schedules came from the preceding version and were linked by the actual migration.
- At 390-pixel width, a pending transfer was cancelled through review and confirmation with no horizontal overflow. A new transfer was then saved at a different date through the desktop individual-change flow. These are specific browser slices, not a full accessibility audit.
- Migration `0007` ran against the existing local database and the empty PostgreSQL test database. An additional database test exercises linking a legacy confirmed membership to its operation. Dependencies were unchanged; a full clean installation, production upgrade, Docker and external providers were not rerun in this round.

Initial placements from student provisioning are not editable roster transfers. Historical changes remain immutable through this correction workflow. Bulk account import, staff onboarding, password reset/SSO, remaining reporting/rule controls and the production work listed above remain outstanding.

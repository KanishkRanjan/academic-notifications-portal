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

Subject/offering and Google connector database records exist. This does not mean subject administration, Google OAuth or attendance workflows are finished.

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
2. Finish management screens for category rules, overwrite/sync editing, per-person reports/exemptions, failed-delivery retries and poll participation/identified-answer reporting. Add a better policy-edit entry point instead of entering an existing item ID. Make all delegated review-only/publish-only controls match effective permissions precisely.
3. Finish production account provisioning, student/batch/period/subject administration and batch-targeted subject/timetable setup. Demo seed creates the academic records, but there is no production onboarding or college SSO flow yet. Do not deploy the demo accounts.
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

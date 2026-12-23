# Implementation status

Updated 23 December 2026. This is the first direct implementation after disabling the software factory. The code is a persistent local demo, not a completed production implementation of every item in SPECIFICATION.md.

## Implemented locally

| Area | Current behavior |
| --- | --- |
| Student interface | Responsive Next.js interface with Grauity design tokens, local Mona Sans, category navigation, search and area filters |
| Overview | Students: what is left to do, today's or the next classes, newest notices. Staff: what they can act on, posts students are missing, shortcuts, today at college, as far as their role allows. Guests: public notices, exam notices and policy categories |
| Installable app | Campus manifest, app icons and a read-only offline policy library. Saved policy text includes the version and last successful check, with a stronger warning after seven days. |
| Public access | Published announcements and policies read without login. Class cards, private activity, and reports require a Django session. |
| Policies | Stable item URLs; immutable-through-API revisions; author/change summary; review and independent exact-revision approval; future-effective selection; deliberate version history with warnings |
| Requests to students | A post version can ask to open its link or file, confirm reading, reply to a question, and fill in a form or poll; recipient checks; duplicate-safe storage; student checklist and To do list; missing, late, done and excused reports |
| Notifications | Snapshotted recipients, mandatory vs optional preferences, category rules, inbox, authenticated opens, reports on who missed what with CSV downloads, staff and automatic reminders, email outbox/backoff/retry |
| Academic identity | College calendar with automatic current-period selection and historical records, study years, batches, admission cohort and effective-dated memberships; roster preview/confirm, transfers, promotion/repeat/leave/defer/withdraw/graduate outcomes |
| Student group setup | One batch and lab setup with Excel and CSV preview, balanced allocation or file assignments, and explicit redistribution. Separate minor allocations begin at Year 2. |
| Account access | Student and Management categories; Google-only Student sign-in with an active imported roster record; configurable domain lists; multi-batch CSV preview and confirm; scoped one-use account recovery |
| Permissions | Discord-style custom role bundles over one labelled permission catalogue; multiple scoped assignments; type-specific content capabilities; owner-granted Administrator; grantable audit log, category sync, signed-in baseline and email-domain permissions; role list with rank order, members, impact preview, reasons, delete/archive; assignment history; stage-by-stage permission checker; rank/delegation guards and scoped overwrite resolver |
| Forms | Visual field creator, properties, reorder/remove, preview, version save/load/publish; typed restricted schema; targeted login-required responses, deadlines, receipts and CSV export; replaced versions reject new responses |
| Polls | Identified and anonymous-answer modes, audience snapshots, duplicate protection, tracked participation, threshold-protected aggregates and separate staff reports |
| Files | Private UUID storage, queued scans, real ClamAV integration, retries, integrity checks, guarded downloads, inline images and local PDF.js previews |
| Meetings | Protected links, organizer OAuth, encrypted token refresh, queued space creation/association, exact-conference imports and private duration reports; one real organizer account verified end to end (T-004), college Workspace rollout unverified |
| Seating plans and timetables | PDF export and .xlsx import with source-located cells, independent counts, cross-format comparison, review with corrections, exclusions, label mapping and acknowledgements, fingerprinted publishing to matched students or changed batches only, personal seat/class lines in inbox, notice and email, student week view; Google Calendar sync off until configured, real Google access unverified |
| Operations | Locked dependencies, migrations, synthetic seed, verification commands, agent instructions, local backup/restore instructions, license inventory and notices |

Category rules, scope overrides and synchronization, recipient exemptions/restoration, per-person reports, delivery retries and poll reporting now have management screens. Role assignments can be given a start and end in Permissions, and the assignment history shows scheduled, active, ended and removed states, entered in the college timezone (T-001). Form authors can allow edits until the deadline (T-002).

Subject/offering administration is available in Academic administration. Google Meet was verified once with a real organizer account and a guest (T-004). Google Calendar sync and the college Workspace rollout remain unverified.

## Verification evidence

- Lane tasks folded in on 21 December 2026. Full evidence is in each task file under `agents/tasks/`.
  - T-001 (#6): role assignments take start and end times in the college timezone, with field-level errors and a "not counted right now" note in the permission checker. 213 PostgreSQL tests; browser at 1280 and 390 px.
  - T-002 (#5): form authors can allow edits until the deadline; students see and change their latest answers, and the export lists only the latest answers. 210 PostgreSQL tests; browser at 1280 and 390 px.
  - T-003 (#9): the college-wide permission "Receive scan override alerts" emails holders when an announcement is published with an attachment that skipped the scan. 216 PostgreSQL tests; delivered through the **local file transport** only, not college SMTP.
  - T-004 (#12): Google Meet verified with one real organizer account. A space was created after enabling the Meet REST API in the OAuth project; join, leave, rejoin and two identical imports of the same ended conference were matched; a guest was reported as unmatched.
  - T-005 (#13): `scripts/agent` reads multi-line task lists or rejects them with the file and line, and `check` includes uncommitted work. Eight unit tests run in `scripts/check` and CI.
- Lane tasks folded in on 22 December 2026.
  - T-006 (#20): feeds, inbox, workspace and reports run a fixed number of queries. With 565 synthetic items the owner's workspace went from over 8,900 queries to 20. Responses kept the same rows and values. 237 PostgreSQL tests.
  - T-007 (#16): staff choose who receives content from one audience tree per kind, and subject updates target a subject, batch or lab group. 226 PostgreSQL tests; browser at desktop width and 390 px.
  - T-008 (#19): role scopes, the permission checker, overrides, feed filters and document imports use the same tree and names. Imported seating plans and timetables file themselves. 234 PostgreSQL tests; browser as owner and publisher. Publishing a timetable was tested in Django only.
  - T-009 (#18): one regenerated `0001_initial.py` while in development, and `seed_demo --reset` to rebuild a demo database. The schema matched the one built by the 25 earlier migrations. Migration numbers mentioned below are historical.
  - T-010 (#22): the Batches page lists each batch's students, moves them from the list and undoes a move for 14 days. Changing one student's year or status needs a second confirmation. 255 PostgreSQL tests; browser at desktop width and 390 px.
  - T-011 (#23): Start new year prepares, reviews and confirms the next academic year from one saved draft, and can undo it for everyone. It replaces Annual rollover and Scheduled changes, described below. 1,010 of 1,022 synthetic students were moved in 0.7 s and restored exactly. 259 PostgreSQL tests. Undoing after the new year has started was tested only with a patched clock.
  - T-012 (#25): batches can be added, renamed, given a size, split into lab groups and removed from the Batches page. A rename shows on content already sent, and a batch that was used is archived so its history stays. 277 PostgreSQL tests; browser at desktop width and 390 px. Class calendars already created in Google keep their old names.
  - T-013 (#27): Policies opens with illustrated category cards. Each category is used for announcements, policies or both, set in Workspace and recorded in the audit log; narrowing one hides it without editing posts. Examinations have no categories. 279 PostgreSQL tests; browser at desktop width and 390 px.
  - T-014 (#29): staff can view any batch's week, or one day across the college by time and by room, with overlapping rooms marked. Any active staff account can read published class cards; students still see only their own batch. 287 PostgreSQL tests; browser at desktop width and 390 px.
  - T-015 (#31): staff add, check and publish a timetable from Workspace → Timetables, by uploading a sheet or typing it in. It covers a range of dates and repeats weekly; the newest one published for a batch and date is shown, and taking it down brings back the earlier one. 297 PostgreSQL tests; browser as publisher, owner and student at desktop width and 390 px. A real upload through file storage and the scanner, and Google Calendar with a real account, were not checked for this task.
  - T-016 (#33): Reports & controls opens on what needs attention. Staff see who missed each post, a possible reason, batches compared, and each student's record; forms and polls have their own reports. Staff remind the students who are missing something, and the portal reminds the day before a deadline and once after it, or weekly without one. Staff whose role covers one batch see only their own students. 332 PostgreSQL tests; browser as publisher, one-batch staff and student, with every report page at 390 px. Reminder email was read from the **local file transport** only.
  - T-017 (#34): a post can ask students to open its link or attached file, confirm reading, reply to one question, and fill in a form or poll. Students get a checklist and a To do list; reports show each request separately and reminders cover all of them. Who answered a form or poll needs that form's or poll's own permission, and a poll never shows when someone took part. 357 PostgreSQL tests; browser as publisher, one-batch staff, student and signed out at 1280 and 390 px. Opening an attached file was checked by tests only, and no reminder email was sent for this task.
  - T-019 (#38): the overview shows each person what they have to do and what happens today, replacing four shortcut cards. Django decides the sections, using the permission, report and timetable rules that already exist, and reading it records nothing. 379 PostgreSQL tests; browser as guest, student, publisher, owner and one-batch staff at 1280 px, and as student and owner at 390 px. No screen reader was used.
  - T-020 (#40): the open seating plan is part of the page's address, so the overview opens the exact plan, and reload and Back work. A plan that cannot be opened shows a plain message and a way back to the list. 379 PostgreSQL tests; browser as owner at 1280 and 390 px and as staff without the permission. Opening a plan after an upload was checked with a **simulated** server reply, because the lane could not reach S3 (T-021).
  - T-021 (#42): file uploads work in every checkout made with `scripts/bootstrap`. The package that local AWS sign-in needs is now a development dependency, and the log names the kind of storage error without private details. 380 PostgreSQL tests. One synthetic seating sheet was uploaded to the **real S3 bucket** in the browser, scanned, read and downloaded unchanged. Sign-in with an execution role was not checked, because there is no deployment.
  - T-022 (#44), T-023 (#45), T-024 (#46): one consistent interface, with the rules in [`DESIGN.md`](../DESIGN.md). Six text sizes, one style for buttons, tabs, dropdowns and file pickers, equal sizes within a group, tables that become labelled rows on phones, and plain words instead of code words. 380 PostgreSQL tests; 38 owner pages and tabs measured from 320 to 1440 px, with student, visitor, publisher and one-batch staff at fewer widths; each part had an independent design review. **Not seen:** a real phone, browsers other than Chromium, a seating plan that holds seats, and connected Google or email states.
  - T-025 (#48): checkboxes and radio buttons use Grauity's design everywhere, the permission table has even columns and keeps its headings in view on phones, and the saved policies page follows `DESIGN.md` with the year in its dates. 380 PostgreSQL tests; 47 addresses measured at 390 and 1440 px; the saved page was opened with the server stopped, and saved policies survived the update. No independent design review.
  - Direct change, 23 December 2026: deactivating or reactivating a student asks first and needs a reason, which the activity log keeps. An unknown address shows a portal page with a way back instead of the framework's own. 380 PostgreSQL tests; both tried in the browser at 390 and 1280 px, including that a deactivated student is signed out at once.
  - Direct change, 23 December 2026, from the owner trying the demo: Workspace rows put their buttons on the right; the class card week has its arrows and **Add timetable** in one line; choosing who has a class, version history, minors and adding an academic period have new layouts; paired dropdowns have the same height; a group setup takes batches and labs from the file by default. **Move…** offers only the years, batches and labs that fit the change, and Django refuses repeating a later year. Categories that are always sent, also by inheritance, show as locked in Preferences, and Django refuses turning them off. 382 PostgreSQL tests, 2 skipped without ClamAV; 12 addresses measured at 320, 768 and 1200 px; moves checked in the browser for this year and for a next-year plan
  - Direct change, 23 December 2026: the top bar no longer repeats **Sign in** and the initial of the signed-in person. Both are at the bottom of the menu, which closes on a phone after signing in. Checked in the browser at 390 and 1280 px, as a visitor and signed in
  - Direct change, 23 December 2026, design chosen by the owner: Preferences has one choice per category, **Inbox and email**, **Inbox only** or **Off**, and Django refuses email without the inbox. Categories that are always sent are named in a note instead of shown as locked boxes. Only staff see **Change password**, because students sign in with Google. Any page left open after its session ends now switches to the sign-in message instead of showing the last person's page. Checked in the browser at 320, 390 and 1360 px as a student, publisher and signed out
  - Direct change, 23 December 2026, design chosen by the owner: a page that needs an account shows a drawing, what the page is for, **Sign in** and a link to the public announcements. Class card, Forms, Polls, Meetings, Your inbox and Preferences each have their own drawing; staff pages share one. Checked in the browser signed out, at 390 px on all of these, 320 px on Workspace and 1360 px on Meetings
  - Direct change, 23 December 2026, design chosen by the owner: the Announcements page shows up to three cards under **Needs your response**, then compact rows by day with an icon, one line of text and the due date. Kind is chosen with buttons instead of in the filter panel. Staff pick one of 20 Phosphor icons while writing, or keep the one suggested from the title. `Revision.icon` holds it, Django refuses anything else, and the one migration was regenerated. Checked in the browser at 320, 390, 800 and 1360 px as a visitor, student and publisher: suggesting, searching, picking, saving, publishing, filters, search, and confirming from a card
  - Direct change, 23 December 2026, phone design chosen by the owner: up to 600 px, the Announcements page shows search and filters (with sorting) as icons beside the title, **To do** cards to swipe sideways, and full-width announcements with 18 px titles and 16 px text. Wider screens and the other pages keep their layout. Checked in the browser at 320 and 390 px as a visitor and student, and at 800 and 1360 px as a student

- Seating plan and timetable import, 21 December 2026, branch `document-scanner`, migration `0023_document_import` (renumber it if another `0023` merges first). PostgreSQL ran 205 tests with two optional ClamAV tests skipped; ruff, migration drift, Django checks, TypeScript, the production build, `scripts/agent audit` and live HTTP contracts (now including document imports, details, calendar status and the student schedule) passed. Tests use only synthetic documents generated by `backend/tests/document_samples.py` (reportlab and openpyxl): three seating layouts, a room continuing onto a second page, wrapped and roll-first rolls, a stray note, a block painted row by row, a colour-only boundary, a shared break column, the `014:00` header typo and an overflowing label. Both readers return every seat and session exactly in both formats. The tests caught and fixed two accuracy bugs before release: .xlsx timetables assigned a batch's second sub-batch to the batch above, and version diffs compared UTC and local ISO text so every row looked changed. Calendar sync was tested against an in-process fake Calendar API (shared calendars once per lab group, idempotent retry after a lost create, deletes on replacement, backoff, failure reporting); **real Google Workspace access is unverified**. The two real sample PDFs were read locally only and never committed: the seating plan gave 753 seats in 13 rooms with the independent roll count matching on every page, and the timetable gave 97 sessions checked by hand against the page image. In the in-app browser at 1280 px the owner uploaded the synthetic seating PDF through S3 and ClamAV, saw 68 seats, 60 matched students and 8 not in the portal, highlighted the stray note in the PDF, set the exam details, acknowledged the warnings and published; exactly 60 recipients were created, the public body names no one, and the file-transport email for a student carries only that student's seat. The synthetic timetable mapped its batches and sub-batches automatically; moving it to another week raised the new `week_changed` warning; after publishing, a Gauss · Prime student at 390 px saw their seat and exactly their five sessions. That student received HTTP 403 from `/api/documents` and `/api/calendar/status`. The demo database `academic_portal_docscan` keeps the synthetic Gauss and Noether batches, 60 `syn-…` students and both published documents.

- Draft action permission feedback. In the live demo, a draft-only account activated Publish by keyboard and clicked Send for review and Approve exact revision on synthetic drafts. Each action displayed its permission message without changing the revision state. Chrome showed the enabled Publish button for the owner on the same announcement. TypeScript passed.

- Roles and permissions, 21 December 2026. Migration `0022_role_catalogue` was applied to the demo; it adds role descriptions, role archiving and audit details, and renames `announcement.topics.manage` to `categories.manage` in roles and overrides. Audit log, category sync, signed-in baseline overrides and email domains now each have a college-wide permission instead of being owner-only. The new owner-granted Administrator permission bypasses overrides only on a college-wide assignment and cannot be carried by an override. The Django data inspector stays owner-only. PostgreSQL ran 166 tests on this change alone with two optional ClamAV tests skipped; ruff, migration drift, Django checks, TypeScript and the production build also passed on it. The browser and live-contract checks below ran on a working tree that also held the Policy Library category work. The new `test_roles.py` checks that the batched resolver matches the previous algorithm for every seeded area, and covers each new permission at college and batch scope, Administrator grant rules, delete/archive, reorder, impact preview, required reasons and the rename migration. On the demo data, saving a role with one holder fell from 647 queries (0.9 s) to 15 queries (15 ms), and a delegation check from 213 to 5. The in-app browser at 1280 and 390 px exercised, as the owner, a role permission change with impact preview and reason, role creation, reorder, and assignment through the dialog. As a synthetic delegated manager without Administrator it showed the locked own role, the delegation lock on a role with permissions the manager lacks, only delegatable toggles on a new role, the permission checker and the activity log. A student received HTTP 403 from `/api/roles` and `/api/audit` and saw no Permissions link. Ruff, migration drift, Django checks, TypeScript, the production build and live HTTP contracts (now including roles, audit, impact and the checker) passed. The test roles were removed afterwards; the archived "Role manager" role and an inactive synthetic `demo.rolemanager` account remain in the demo database.

- Parallel agent lanes. `scripts/agent` and `agents/lanes.toml` were exercised against a sandbox bare remote on 21 December 2026: two simultaneous claims for one lane produced one winner, draft tasks and overlapping `touches` were refused, the path check rejected another lane's file and a duplicate migration number, and release refused the wrong agent. A lane worktree created its own database, bootstrapped, seeded and served Next.js on 3140 proxying Django on 8140. The GitHub Actions lane job has not run yet.

- Announcement date headings. Chrome verified at 1280 and 390 px that the date heading stays visible without a divider underneath.

- Announcement scan overrides. PostgreSQL ran 152 tests with two optional scanner tests skipped. Chrome exercised the override dialog, permission-based visibility, upload to simulated S3, publication, the public warning and byte-preserving download. The API tests cover missing permission or reason, scoped authorization, the audit entry and continued scan requirements for policies and forms.

- S3-only uploads. Django and the scanner use a private bucket and verify SHA-256 when reading uploaded bytes. PostgreSQL ran 150 tests with Moto simulating S3, including the real ClamAV cases. Chrome verified that an unconfigured bucket produces a clear attachment error and keeps the saved draft. TypeScript, production build, live HTTP contracts and Compose configuration validation passed. The Compose deployment rehearsal remains unverified.
- Live S3 demo. After restarting the local servers and refreshing ClamAV signatures, the in-app browser uploaded a synthetic PDF to the private S3 bucket in `ap-southeast-2`. The scan worker marked it clean, and the browser download matched the original SHA-256. The browser also verified the selected filename before saving, inline upload progress and confirmation, the attachment count after removal, and publish guidance for a draft-only account. Chrome showed Publish enabled for the owner on the scanned, unpublished draft.

- Announcement metadata and actions. Chrome at 1280 and 390 px verified the required notice above the title, three category tags below the byline, the separate form text link at the bottom, and navigation from the row. TypeScript passed.

- Duplicate announcement links. A PostgreSQL regression test reproduced the duplicate on draft save and passed after filtering repeated URLs at save and display. Chrome verified a real draft preview showed each link once in its original order and emitted no duplicate-key warning. Ruff checks passed.

- Workspace attachment picker. Chrome at 1280 and 390 px verified the styled file button, keyboard focus and filename selection.

- Announcement spacing. Removed two old announcement posts from the local demo and removed the preview fallback. Chrome at 1280 and 390 px verified the desktop action column, mobile stacking, action hit area, authored summary and Back. Ruff, TypeScript, live HTTP contracts and the production build passed.

- Draft layout and optional actions. Chrome at 1280 and 390 px saved drafts without an action link, verified the preview sits below the controls, and exercised pending attachment blocking, status refresh, a real ClamAV pass, re-enabled publishing and attachment removal. Local scanner definitions were refreshed. TypeScript, live HTTP contracts and the production build passed.

- Announcement noticeboard. Migration `0021_announcement_noticeboard` was applied to the local demo. New policy and exam publications appear in Announcements from their source revisions. Existing publications stay in their original sections. Chrome at 1280 and 390 px verified the Workspace audience picker, draft privacy, staff publishing, a linked reminder, exam and future-effective policy notices, direct actions, date groups, type filters and Back. PostgreSQL ran 149 tests with two optional scanner tests skipped. Ruff, TypeScript, live HTTP contracts and the production build passed.

- Audience filter options. Chrome verified the single All audiences option, reopening an existing audience link, and filtering when a second audience has published posts. TypeScript passed.
- Update filters. Chrome at 1280 and 390 px verified text search, sorting, effective-date ranges and invalid date feedback, audience selection, category search and inclusion/exclusion, reload and Back, and access to policy filters. TypeScript, live HTTP contracts, and the production build passed.

- Announcement rows. Chrome at 1280 and 390 px verified the title and date layout, dividers, whole-row activation, keyboard focus, and policy cards. A temporary batch announcement verified category filtering, audience text, and required and acknowledgement labels. TypeScript, live HTTP contracts, and the production build passed.

- Post detail navigation. Chrome at 1280 and 390 px verified the back arrow, top-right version history, opening a previous policy version, and returning to the policy list. TypeScript passed.
- Flat portal sections. Chromium at 1440 and 390 px verified the borderless Workspace editor and category fieldset, tab underline, table row separators, page dividers, keyboard selection, and saving an announcement draft. The production build passed.

- Shared categories. Chromium added a category from Policies, published an announcement and a reviewed policy using it, and verified both public filters at 1280 and 390 px. PostgreSQL covered optional categories, matching either selected category, approval integrity, and retained revision history and recipients. The suite ran 146 tests with two optional scanner tests skipped. TypeScript and the production build passed.

- Workspace editors follow their content tabs. Chromium saved an announcement and a policy in their respective unpublished lists, including opening old editor links that requested a different type. The production build passed.

- URL navigation and drafts. Chromium at 1280 and 390 px verified Back, Forward, and reload across public pages, academic tabs, reports, the publishing editor, and saved drafts. A saved exam draft reopened at its revision. Staff form versions and student form responses reopened from their URLs. The PostgreSQL suite ran 145 tests with two optional scanner cases skipped. TypeScript and the production build passed.

- White page surfaces and borderless post reading verified in Chromium at 1280 and 390 px across the overview, announcements, examinations, policies, and post detail.

- The Workspace hamburger button opens topic management in a dialog. Chromium verified keyboard opening, focus return on Escape, phone layout, and the full add-topic and publish flow. The production build passed.

- Announcement topic management. Staff with the college-wide `announcement.topics.manage` permission (renamed `categories.manage` by migration `0022_role_catalogue`) can add topics from Announcements in Workspace. Migration `0020_managed_announcement_topics` preserved the three original topic slugs. Chromium created a topic, selected it on a draft, published it, and filtered to the post as a guest on a phone-sized viewport.

- Announcement topics and dedicated pages. Chromium verified the public Announcements, Examinations, and Policies URLs, combined topic and search filters after refresh, return from an announcement with browser Back, and direct links to staff publication views at 1280 and 390 px. A revised topic list stayed on the draft while the published announcement kept its original topics. Migration `0019_announcement_revision_topics` was applied locally.

- Publishing workspace categories. Chromium at 1280 and 390 px verified separate content tabs, publication status filtering, return from Form studio, and the dedicated timetable path. A browser-created exam draft appeared under Exams → Unpublished. The PostgreSQL suite ran 142 tests with two optional scanner tests skipped, and TypeScript and the production build passed.

- Backdated batch membership. Chromium previewed a first batch assignment dated before the current academic period and confirmed a synthetic Year 3 roster import. PostgreSQL stored the chosen date at midnight in the college timezone. Group onboarding protects earlier and later placements for students who already have batch history.

- Minor allocations, 9 December 2026. Chromium created a minor without groups, assigned a Year 2 student, added two groups to the existing minor, and completed the pending allocation on a phone-sized viewport. PostgreSQL recorded the selected group. No schema migration was required.

- Study-year override spacing verified in Chromium at 1280 and 390 px, including opening and closing the study-year selector.


- Group onboarding intake selector, 9 December 2026. Chromium verified the 2024–2028 option maps to Year 3 in 2026–27, the custom admission year option, desktop CSV drag and drop, and the mobile file chooser. A confirmed synthetic roster saved a 2024 student into Year 3 Batch A in PostgreSQL. The demo seed includes the 2024 intake.

- Manual student placement, 9 December 2026. Chromium verified admission-year defaults and filtered batch choices at 1280 and 390 px. A browser-created Google-only student had the selected Year 1 batch in PostgreSQL. The database suite verified that a different study year requires explicit confirmation. All 140 tests ran with two optional ClamAV cases skipped. TypeScript and the production build passed.

- Shared portal pickers, 9 December 2026. Migration `0018_offering_academic_audience` was applied to the local demo. Chromium exercised the year, batch, and lab picker, manual batch placement, the announcement editor, and permission scope selection at 1280 and 390 px. Browser writes saved a lab offering, announcement draft, form draft, and scoped role assignment. Browser reads exercised meeting audience selection, permission-area lookup, and published report selection. An authenticated Student received HTTP 403 from academic administration. PostgreSQL ran 139 tests with two optional ClamAV cases skipped. TypeScript and the Next.js production build passed.

- College calendar, 9 December 2026. Chromium verified the default period in onboarding, student account setup, individual transfers, and subject offering setup at 1280 and 390 px. It also verified the past-record filter, the overlap error, and rollover period selection. The PostgreSQL suite ran 137 tests with two optional ClamAV cases skipped. TypeScript and the production build passed. The local demo required no schema change.

- Student picker and batch reuse, 9 December 2026. Chromium verified the empty state, search and selection, and editable lab defaults for existing batches at 1440 and 390 px. The production build passed. PostgreSQL ran 135 tests with two optional ClamAV engine tests skipped.
- Academic period labels, 9 December 2026. Chromium verified that onboarding, subject offerings, and rollover use the same academic period record. The production build passed. PostgreSQL ran 135 tests with two optional ClamAV engine tests skipped.
- Batch setup layout, 9 December 2026. Chromium reproduced the Remove button stretching to about 198 px. After the layout change it measured 40 px at 1440, 1024, and 390 px. Fields stayed inside the card, and removing the second draft by keyboard retained the first draft’s inputs. The production build passed. The PostgreSQL suite ran 135 tests with the two optional ClamAV engine tests skipped.
- Development cleanup, 9 December 2026. Groups & roster is the single roster import path. Migration `0017_remove_development_compatibility` dropped the retired import table and unused baseline role field. The local demo returns 404 for the retired routes. Chromium verified the current roster flow and role screen. All 135 PostgreSQL tests passed with ClamAV. Local backup dumps and their disposable restore databases were removed.
- Student group setup and progression, 9 December 2026. PostgreSQL passed all 134 tests with ClamAV, and the Next.js production build passed. Chromium verified Excel and CSV imports, redistribution, minor group assignment, scheduling a date override, and existing student access on an upgraded copy. Migration `0016_onboarding_groups` was then applied to the backed-up local demo in place. Before and after checks matched for existing accounts, students, cohorts, batches, placements, import history, and scheduled operations.
- Offline policies, 9 December 2026. The PostgreSQL suite passed 128 tests with ClamAV. TypeScript and the Next.js production build passed. Chromium verified installability, individual and whole-library saves, a simulated 31-day outage, unchanged checks, scheduled publication, history, withdrawal, missing local storage, a browser restart while offline, and a phone-sized offline view. Synthetic Student and Management sessions stored the same public fields. Physical phone installation remains unverified.
- Account onboarding and category separation, 8 December 2026. The PostgreSQL suite passed 126 tests, including the real ClamAV checks. Next.js type checking and the production build passed. Chromium exercised Management login, CSV error feedback, a two-batch import, and student recovery issuance and cancellation against an isolated synthetic database. The Google tests used signed fixture tokens and local mail. The college Google Workspace and SMTP pilot remains pending.
- Local PostgreSQL 18 application suite: 32 tests passed on the final code, including the concurrent request cases. Tests exercise the real Django application and database, including concurrent voting/publication requests. They are not browser tests.
- Clean source installation: exported the staged source into `/Volumes/Shared/academic-portal-install-check`, ran `scripts/bootstrap` with a new virtual environment, new node_modules and a separate empty PostgreSQL database, then seeded data. Type generation, TypeScript and the production build passed there. Live HTTP checks on that separate application passed for public reading, guest denial, CSRF login, acknowledgement and a persistent form response. Dependency downloads reused local caches. This does not validate a fresh operating system, Docker or a full fresh-install browser walkthrough.
- Restore rehearsal: `pg_dump` and `pg_restore` succeeded into `portal_restore_check`. Restored database check passed; five content items and one real browser-submitted form response were present. File restore and full disaster recovery were not exercised.
- Browser execution: guest overview/searchable feed and policy detail, current vs previous policy warning, student sign-in, current-version acknowledgement, form submission with a persisted receipt, anonymous-answer poll submission and small-group result suppression were exercised in the live local application.
- The sign-in-from-policy path exposed stale eligibility state. The code refreshes detail after authentication. Its final rerun is recorded below.
- TypeScript and Next.js production build passed during development. The final revision must pass again before commit.
- Ruff passes during development. `scripts/check` consolidates the final revision's checks.
- CI workflow is configured. A hosted CI result is separate evidence and must be reported as such.

## Delivery phases

These are implementation milestones, not a claim of production readiness. The remaining-work list below groups outstanding work by topic.

| Phase | Scope | Status |
| --- | --- | --- |
| Core portal | Public content, policies, forms, polls, permissions and notification persistence | Implemented locally |
| Academic administration | Structure, accounts, progression and pending-schedule corrections | Implemented locally |
| Management screens | Rules, scoped overrides, reports, exemptions, retries and poll reporting | Complete locally; evidence below |
| Account onboarding and recovery | CSV import, staff accounts and password-reset flow | Complete locally; evidence below |
| Public analytics | Anonymous aggregate views, clearly separated from account opens | Complete locally; evidence below |
| Google Meet connector | Organizer OAuth, space creation and attendance import | Verified with one real organizer account; college Workspace rollout pending |
| Upload scanning and previews | Real scanner, private/public files, retries and PDF.js | Complete locally; evidence below |
| Deployment and recovery | Compose startup, HTTPS and database/upload restore | Complete in rehearsal; college rollout pending |
| Mobile, keyboard and error recovery | Shared navigation and dialogs, staff tabs and tables, data-load and draft recovery | Complete for the verified local flows |
| Production readiness | College deployment, providers, broader accessibility testing and capacity | Target environment checks remain |

## Remaining work

1. Roll the Google Meet connector out on the college Workspace. T-004 verified consent, space creation, join/leave/rejoin and repeated identical imports with one real organizer account and a guest. Still unverified: Workspace domain policies, matching real student accounts and authorization expiry.
3. Configure and verify college SSO if selected. CSV import, nonstudent staff onboarding, invitations and password recovery are implemented locally. Academic setup, progression and empty-college initialization are also implemented. Do not deploy demo accounts.
5. Run the Compose scanner and signature updater with official definitions on the target infrastructure. Configure supervision, alerts and college retention and cleanup policies.
6. Verify the college hostname and certificate, edge/admin access controls, monitoring, backup schedule and recovery targets on the college infrastructure. Exercise college SMTP with a controlled recipient.
7. Run a broader accessibility review with assistive technology, additional browsers and real devices. The verified keyboard and recovery flows are recorded below.
8. Optimize public feed queries and permission evaluation against representative college data (task T-006 removes the per-row queries measured on 21 December 2026). No capacity, latency or cluster-load benchmark has been run.

Keep this list current. Do not describe the complete specification as delivered while these workflows remain unfinished.

### Awaiting faculty requirements

- [ ] Revise subject offerings and lab groups. Confirm how faculty assign lectures, split batches for labs, and assign teachers and rooms.
  - Agreed design. Minor allocations records students’ minor and optional group from Year 2 onward. Subject offerings reuse the shared subject catalogue and can target a batch, a minor, or a minor group. Each offering enrols students from its selected audience.
- [ ] Revise the timetable and class card. Confirm how faculty prepare each batch's timetable and publish one-off or recurring changes, including which students to notify.

## Final direct-development validation

- `scripts/check` passed: Ruff, Ruff format, Django checks, migration drift, **32 PostgreSQL tests**, TypeScript and Next.js production build.
- The policy sign-in regression was retested with `student2`: the acknowledgement button became eligible immediately after login, without a reload.
- A publisher created a new announcement through the browser, saved a draft and published it. The draft disappeared from the unpublished list.
- A publisher created a new visual form, renamed a required field, added a paragraph field, reordered the fields, previewed, saved and published it. A student opened that saved schema, submitted it and received a persisted response receipt.
- The first real form save exposed a date-input event issue. The deadline now commits through the input event as well as the change event. The same interaction was rerun successfully through save, publication and student submission after the fix.
- A 390-pixel viewport check showed no horizontal overflow on the student overview. Mobile navigation opened and closed through a selection. Keyboard Tab moved from the mobile navigation control to the inbox control. This is a representative check, not a complete accessibility audit.
- Container builds, production boot, live scanner/SMTP/Google access and full file restore remain unexecuted. No hosted CI result is implied by the local pass.

A final permission regression reproduced a category-unsync bypass with a real request: the new test failed with HTTP 200 instead of the required 403 before the fix. Synchronization changes now require the college-wide `overwrites.sync` permission (owner-only until 21 December 2026). Unsync copies existing restrictions before becoming independent. The same PostgreSQL-backed request test passed after the fix and verified that restrictions remain in effect.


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


## Management screens phase

The former remaining-work item 2 is complete locally. **Reports & controls** exposes content-version recipients, person-level reports, reasoned exemption/restoration, poll participation and authorized identified answers, delivery status and failed-delivery retry. Rules & permissions exposes category notification policies, scoped person/role/everyone Allow-Deny-Inherit overrides, expiry and category synchronization. The role editor and effective-permission inspector remain under Permissions.

Navigation includes narrow type-specific reporting and standalone poll/retry/rule/overwrite permissions. Exports appear only with their separate export capability. API read models enforce scope and privacy independently of the interface. Anonymous polls never return answer-level identity links; small-group aggregates remain suppressed. Published reading remains public.

Category changes apply to future publications. Exemptions retain the original recipients and acknowledgements; requirements can be restored with another reason. Invalid reasons cannot partially save rule or retry changes. Retrying queues work rather than claiming delivery. The delivery worker skips a queued reminder if its obligation has since been acknowledged, exempted or superseded. Reports include an explicit refresh action for worker updates.

### Verification for the management phase

- `scripts/check` passed with **73 PostgreSQL tests**, Ruff, formatting, migration drift, Django checks, TypeScript and the production build. The first full run exposed a new test's assumption that an area always had ID 1; it now uses the actual fixture ID, and the full suite was rerun.
- New application tests cover scoped type-only reports, independent export permission, guest/student denial, per-person filtering, rule/retry atomicity, exemption restoration, queued-reminder suppression, copy/sync inheritance and both poll privacy modes. An SMTP connection to a closed local port exercised a real transport failure; the retry was accepted by a local file transport. This is not evidence of external SMTP delivery.
- The invalid-reason regression test failed at its intended assertion against the preceding API implementation and passed with the fix.
- The live HTTP contract runner validates the actual frontend schemas for management overview, area controls, version recipients, per-person reports and poll reports in addition to the previous contracts.
- Desktop browser execution covered a policy exemption and restoration with pending count changes, per-person report, failed-delivery retry, worker-processed transport status after refresh, anonymous participation/non-voter filtering and suppression, identified answer reporting, category rule save, copied independent permissions and a scoped person denial. Test data remained synthetic; delivery used local files.
- A 390-pixel viewport check exercised anonymous poll filtering and reopening the saved scope override, with no horizontal page overflow. These are representative responsive slices, not full keyboard/a11y coverage or a complete mobile management walkthrough.
- No dependency or database schema changed. Validation used the existing local application and freshly migrated test databases; full clean installation, production deployment and external-provider checks were not rerun.

The next self-contained phase is account onboarding and recovery. Google OAuth/live attendance, college SSO, anonymous view analytics, real scanner/SMTP, deployment and the other production checks remain outstanding. Timed-assignment and editable-response configuration screens remain follow-up interface work outside this completed management list.


## Account onboarding and recovery phase

Academic administration now includes an Onboarding tab for batch-scoped CSV import, staff account creation/status, invitation history and resend. Imports preview all rows, require a reason and confirm within 30 minutes. They are atomic, revalidate conflicts and create accounts only once under concurrent retries. Staff and imported accounts have no usable initial password; invitation links establish one. No roles, staff privileges or Django admin access are granted by creating an account.

Recovery uses Django's token generator and SetPasswordForm. The UI checks a link before showing password fields, clears the fragment from the address bar and supports both initial loading and same-document fragment navigation. Tokens travel in fragments rather than page-request query strings. The trusted origin is configured, and requires HTTPS for production mail. Public recovery responses are generic. Password changes invalidate the token and old sessions; concurrent token consumption succeeds once.

Account mail has a persistent worker, failure/backoff state, credential-state checks and private local file transport. Invitation requests have timestamps, resend limits and supersession of older queued invitations. Public reset requests are not listed in staff invitation history. API login and recovery request limits use hashed keys in PostgreSQL and work across workers; a pruning command removes expired counters.

### Verification for account onboarding

- `scripts/check` passed with **87 PostgreSQL tests**, Ruff, formatting, migration drift, Django checks, TypeScript and the production build. Added tests cover invalid CSV/duplicates, atomic rollback after preview, safe retries, owner protection, privilege injection, invitation supersession/limits, CSRF, password strength/matching, token expiry/reuse, session invalidation, stale queued mail and trusted-origin configuration.
- Real PostgreSQL concurrency tests cover duplicate import confirmations, one-time token consumption and shared rate limits.
- The live contract runner includes the exact onboarding response schema used by the interface.
- The browser uploaded a synthetic CSV through the native file chooser, selected year/batch/cohort, previewed and created two accounts, then rejected a duplicate import with a row-level error. Staff creation, deactivation/reactivation, invitation resend/supersession and delivery refresh were exercised against the real application.
- Recovery browser execution covered the generic request response, fragment clearing, invalid-link explanation and requesting another link. Same-document fragment navigation failed before the handler change and passed on its exact rerun after the fix. Password entry and saving were not automated in the browser; valid activation/reset and reuse rejection were exercised through real HTTP requests and PostgreSQL tests.
- At 390-pixel width, the staff onboarding view had no horizontal page overflow. Desktop onboarding and recovery layouts were visually inspected. These are representative checks, not a full accessibility audit.
- Fresh database smoke: migrated a separate empty PostgreSQL database through `0008`, bootstrapped the owner with `DEBUG=0`, then ran loopback HTTP with development cookie settings. Created the academic structure, previewed/confirmed/retried an import, delivered a private file invitation, checked and consumed the token, rejected reuse, signed in as the student, verified private administration denial and queued recovery. This proves new-database initialization and the exercised HTTP path, not a new dependency installation, production HTTPS or Docker.
- No dependency was added. External SMTP, college SSO, Google account access and production deployment remain unverified. Local mail transport acceptance is not inbox delivery evidence.

Anonymous aggregate view analytics is now complete locally, as recorded below. College SSO, production mail/scanning/deployment, broader mobile/keyboard verification and capacity testing remain outstanding.


## Public analytics phase

Account onboarding and recovery was already marked complete before this phase. Public analytics is now complete locally. Signed-out detail views have separate version-specific daily buckets, lifetime totals, a 30-day UTC chart, an expandable daily table and a permission-protected CSV export. Named recipient opens and acknowledgements retain their existing meaning and denominator.

Counting accepts an explicit empty CSRF-protected POST. Public feed, search and detail GETs do not count. Authenticated requests, Do Not Track, Global Privacy Control and disabled collection do not count. Drafts, future-effective versions and withdrawn items are excluded. Deliberately opened historic versions retain separate counts. PostgreSQL atomic increments preserve concurrent events.

The counter stores no visitor identity, IP, fingerprint or individual event timestamp. The browser suppresses repeat openings within its mounted page; reloads may count again. Counts are not unique people or student-read evidence. Bots can inflate them; privacy controls, blocked requests and errors can reduce them. There is no historical backfill. `ANONYMOUS_VIEWS_ENABLED=0` stops collection after Django restarts and retains reports. Reverse-proxy and server logs require separate operational retention configuration.

### Verification for public analytics

- `scripts/check` passed with **95 PostgreSQL tests**, Ruff, formatting, migration drift, Django checks, TypeScript and the production build. New tests cover CSRF, rejected personal payloads, opt-outs, disabled collection, exact historic versions, publication eligibility, private reports, independent export permission, UTC midnight and the zero-filled window. Twelve concurrent events produced one bucket with twelve views.
- The live HTTP contract runner passed against Django with the actual frontend Zod schemas, including the extended version report.
- The existing local database migrated through `0009`. Fresh test databases also applied the migration. No dependency was added; a full clean dependency installation, production upgrade and Docker were not rerun.
- Browser execution inspected the private report with named opens and signed-out counts displayed separately, expanded daily totals and recorded a real signed-out policy view. Returning to the feed and reopening that version kept the database total at one; reloading the page increased it to two. No synthetic count was inserted into the local demo database.
- At a 390-pixel viewport, the report had no horizontal page overflow. Desktop and mobile layouts were visually inspected. This is a representative responsive check, not a full keyboard or accessibility audit.

The Google Meet connector implementation follows in the phase below. Production scanner/SMTP/deployment, college SSO, wider accessibility checks and capacity testing remain outstanding.


## Google Meet connector phase

Public analytics was already marked complete. The Meet connector is now implemented and tested locally. Organizer OAuth uses session-bound expiring one-time state, PKCE, verified matching email and optional Workspace hosted-domain validation. Existing HTTPX and cryptography dependencies provide the protocol client and encrypted refresh-token storage. Organizer revocation and staged encryption-key rotation are supported. Student identity connection requests no Meet scopes and grants no portal responsibilities.

The Meetings screen supports existing links, queued space creation/association, exact-conference discovery/import, connector status and private attendance reports. New meeting audiences are captured at save time. Legacy records retain dynamic scope behavior. The worker fetches every page and atomically replaces a completed conference import; failures preserve the preceding result. Reports merge overlapping devices/rejoins and separate unmatched participants. Missing imports are not absence, and duration is not proof of attention.

Identical operation retries are safe. Read-job failures retry with backoff. Uncertain creation cannot be safely retried automatically and requires reconciliation using an existing Google link. API permissions and worker-time permissions are enforced separately. Provider credentials, join links and attendance are excluded from public reading. Configuration, scheduling, key rotation, callback-log redaction and real-account acceptance steps are documented in [MEET.md](MEET.md).

### Verification for the Meet connector

- `scripts/check` passed with **108 PostgreSQL tests**, Ruff, formatting, migration drift, Django checks, TypeScript and the production build. Connector tests use real HTTP requests to a loopback protocol fixture. They cover OAuth session binding/expiry/reuse/cancellation, encrypted storage/refresh/key rotation/revocation, identity validation, CSRF, disabled configuration, private/scoped reports, creation retries, pending/stale jobs, paginated imports, exact-conference validation, active-call denial, partial-failure rollback, repeat imports and interval merging. Concurrent identical meeting creation records one meeting and audience.
- Browser execution used the real Next.js/Django application on a separate freshly migrated synthetic PostgreSQL database and a loopback provider fixture. It exercised organizer connection, new space creation, queued worker completion, conference discovery, exact-conference import and a private report with three overlapping/rejoined sessions merged into 40 minutes, plus an unmatched guest. Student screens showed the meeting without staff controls or attendance data. Test authentication and the student's verified identity were fixture setup, not evidence of a real Google student login.
- The first browser create request exposed rejection of an empty link for automatic space creation. The corresponding PostgreSQL-backed HTTP test failed with the intended 400-versus-200 assertion before the validation fix, then passed. The same browser save succeeded after the fix and continued through import/reporting.
- Desktop/student layouts and a 390-pixel management viewport were inspected. The responsive slice had no horizontal page overflow. This is not a full accessibility audit.
- Migrations `0010` and `0011` ran on the existing local database and new test/browser databases. No package was added. A clean dependency installation, production upgrade, external Google consent/creation/attendance and production deployment were not validated. The normal local preview was restored with API connection controls disabled because real credentials are absent.

Real Google-account acceptance remains pending, so this is not a claim that college Workspace integration is production-ready. That upload-scanning slice is completed below. SMTP, deployment/TLS, file/database restore, broader keyboard/accessibility checks and capacity testing remain outstanding.


## Upload scanning and attachment verification phase

Uploads now enter private quarantine and a separate worker scans them. Exit 0 is clean, exit 1 is rejection, and scanner errors/timeouts stay blocked with bounded retries. PostgreSQL row claims prevent duplicate concurrent scans. Missing/changed/symlinked files fail integrity checks; downloads serve the exact verified bytes. Draft writers can detach an attachment while retaining its stored record. Clients cannot set a clean result or override rejection.

Student upload references survive the wait for scanning. The UI shows pending/scanning/clean/rejected/error status, refresh and eligible retry actions. Submission is blocked while uploading and the server requires a clean file before accepting a response. `scripts/dev` starts a watching scan worker; production supervision and FreshClam scheduling remain operator responsibilities.

Public post PDFs now use locally bundled PDF.js 6.5.438 with responsive page rendering, navigation, readable page text and a direct-file fallback. The previous native iframe was blank in the actual browser; the replacement rendered the document correctly without loosening the file response security policy. Images remain inline and Word/Excel files download. The package, worker, fonts and codecs are locked and self-hosted; font notices and the separately installed ClamAV GPL license are retained.

### Verification for upload scanning

- `scripts/check` passed with **120 PostgreSQL tests and no skips when `PORTAL_TEST_SCAN_COMMAND` was set**, plus Ruff, formatting, migration drift, Django checks, TypeScript and the production build. The default suite skips the two opt-in ClamAV cases; that distinction also applies to hosted CI unless a scanner is provisioned.
- Actual ClamAV 1.5.5 scanned clean PDF, PNG, DOCX and XLSX files using official signature databases fetched and verified by FreshClam. It rejected the harmless standard EICAR file inside a DOCX archive. The same tests exercised real publication, private response submission, byte-preserving downloads and guest/private denials. Engine/signatures/temp files remain on mounted `/Volumes/Shared`, outside the source repository.
- Contract tests cover error versus detection, missing executables, timeouts, bounded retry, client status injection, unauthorized inspection, changed/missing/symlinked storage, post-scan mutation, rollback on write failure, rejected attachment removal and stale claims. A real concurrent-worker test records one scan attempt for one upload. Simulated processes in those cases test the worker protocol, not antivirus detection.
- The exit-2 regression test failed at its intended quarantine-versus-rejection assertion with the misclassification restored temporarily, then passed after restoring the fix. The first real-engine run exposed test cleanup closing Django's test connection; consuming the streamed response fixed that test harness issue. A PDF-prefixed EICAR string was not a valid standard test payload; the exact standard file inside an archive was then detected.
- Browser execution used a freshly migrated synthetic PostgreSQL database, the actual Django/Next application and the real scanner. A student uploaded a PDF, was blocked from submitting while pending, refreshed a passed result and received a persistent submission receipt. A publisher attached PDF/image files, observed successful scans and published them. Guest reading rendered the PDF content and inline image. A two-page document advanced to page two and returned to page one with the expected readable text. The mobile PDF view at 390 pixels had no horizontal page overflow. Authentication used test fixture sessions; it was not a new login test or full accessibility audit.
- A separate fresh frontend dependency installation ran `npm ci` and the new PDF asset postinstall successfully. The frontend Dockerfile now copies that helper before its install step; this was validated as a clean npm install stage, not an actual Docker build or container boot.
- Migration `0012` ran on the existing local database, fresh test databases and the synthetic browser database. Full clean OS/container installation, live SMTP, real Google-account acceptance, production scanner service deployment, complete file/database restore and capacity checks remain unexecuted. The normal preview is restored after isolated testing.

Setup and recovery are in [UPLOADS.md](UPLOADS.md). The next production-readiness slice is deployment startup and backup/restore rehearsal, including scanner worker configuration. Broader keyboard/accessibility verification, SMTP and external Google acceptance remain pending.

## Deployment and recovery phase

Compose gates startup on database readiness, successful migrations and static collection, and healthy web services. Caddy exposes the rehearsal gateway over loopback HTTPS with a local CA. The optional scanning profile defines a ClamAV worker and FreshClam updater. The college certificate, routing and provider credentials belong to the target environment.

The offline snapshot command captures PostgreSQL and private upload bytes in one bundle with checksums. The restore command requires a fresh destination and rejects a modified bundle. Operators pause the application and all scheduled writers during capture. The [operations guide](OPERATIONS.md#backup-and-restore) documents startup, backup, recovery and the checks to run before reopening access.

- Local `scripts/check` passed with all 120 PostgreSQL tests and real ClamAV configured, plus lint, migration drift, TypeScript and the production build.
- A native PostgreSQL rehearsal backed up a synthetic publication and submitted form, refused a populated destination and a damaged bundle, and restored to a new database and upload directory. Django verified the public file bytes, private file access for its student owner, signed-out denial and the preserved submission receipt.
- The hosted rehearsal passed a fresh Compose startup, college bootstrap, login over HTTPS, restart, and recovery of the database and uploaded files into a fresh stack. It verified that the restored submission receipt and attachment access matched the source. The container job also checked that the scanner image contains the ClamAV executable. [GitHub Actions run](https://github.com/KanishkRanjan/academic-notifications-portal/actions/runs/47695397339)

College deployment, live SMTP, real Google account access, deployment monitoring and load testing remain open. The mobile and keyboard phase follows below.

## Mobile, keyboard and error-recovery phase

The mobile menu moves keyboard focus into navigation when it opens, restores focus to its toggle on Escape, and moves focus to the main content when a view is selected. Sign-in, recovery, and password-change dialogs use native modal behavior with keyboard focus containment. The academic administration, onboarding, and reports tabs support arrow keys, Home, End, Enter, and Space. Staff tables can scroll independently of the page. Instructions, notices, errors, and table text use darker colors.

Academic administration and onboarding show retry controls when loading fails. A version report can be retried with the same version selected. Publishing shows draft-save errors beside the save control and preserves the entered text. The UI prevents a second save while a save is already pending.

### Verification for mobile, keyboard and error recovery

- Chrome exercised the production Next.js build against Django with a freshly migrated PostgreSQL fixture and real student and owner logins. The sampled views fit 320- and 390-pixel viewports. Browser checks covered keyboard focus, tab selection, modal dismissal, a password recovery request, horizontal scrolling inside a report, student policies and preferences, onboarding, transfers, permissions, reports, and publishing.
- The mobile menu regression failed on the original code with focus still on the toggle. The same test passed after the change. The browser also exposed a long CSV header that extended onboarding beyond the 320-pixel viewport. The header now wraps, and the repeated viewport assertion passed.
- Browser-controlled faults interrupted the academic, onboarding and draft requests. A simulated HTML gateway failure interrupted a version report. Retries went through to the real server. The report kept its version, and a retried draft saved once with the text the user had entered. The draft request was blocked before reaching Django. A response lost after a server commit was outside this rehearsal.
- All 120 PostgreSQL tests passed with ClamAV enabled. Ruff, Django and migration checks, TypeScript, and the production build passed.
- The [local demo guide](DEMO.md#check-keyboard-navigation-and-recovery) lists the checks. Keyboard execution and the Chrome accessibility tree cover the exercised flows. Assistive-technology, other-browser, and real-device reviews remain open.

The next application phase is to measure public feed and permission checks with representative college data, then address the bottlenecks the measurements identify.

## Grauity design update

Campus uses a selection of Grauity 3.5.9 light-theme tokens for neutral surfaces, status colors, borders, and control radii. The portal bundles Mona Sans locally. Buttons, fields and dropdowns are 40 pixels high, and 44 on phones. The rules for text, spacing, controls and wording are in [`DESIGN.md`](../DESIGN.md). Primary buttons use the darker brand shade for legible white labels. The overview gives the latest update, class card, policies, and forms their own entry points. [Grauity Storybook](https://grauity.newtonschool.co/) · [Grauity package](https://www.npmjs.com/package/@newtonschool/grauity/v/3.5.9)

Chrome verified the featured announcement link, search, policy detail, and sign-in against the running portal. The student policy and forms views fit 390 pixels. Reports and academic administration fit 320 pixels. The overview and publishing editor were inspected at 1440 pixels. The public overview and policy also worked on the production Next.js server.

Announcement cards open from the full card area. Each card exposes one link, and keyboard focus outlines the entire card. Chrome verified pointer and touch activation, Enter, and opening the stable post URL in a new tab.

The feed uses the full content width after removal of the duplicate Policy library box. Chrome verified the layout and policy navigation at 390 and 1440 pixels. TypeScript and the production build passed.

The sidebar uses the supplied Newton School of Technology mark and wordmark. The mark also appears on sign-in and in the browser tab. The sidebar no longer displays a degree badge. Chrome verified the sidebar and sign-in at 390 and 1440 pixels. TypeScript and the production build passed.

A clean `npm ci` installed the pinned font and generated the PDF preview assets. The full check passed all 120 PostgreSQL tests with ClamAV enabled, along with lint, migration checks, TypeScript, and the production build. The MIT token notice and SIL Open Font License are in [dependency licenses](LICENSES.md).

## Batch-specific class cards

The Class card page lists the signed-in student's current batch timetables. Publishing requires a batch audience. The latest effective revision opens by default, and prior revisions remain in the same card's history. Django checks batch membership on direct reads and attachments. Staff can preview cards for areas where they have publishing responsibilities. Pending class-card emails are skipped if the recipient has moved to another batch.

The running demo has a synthetic Year 2 Batch A timetable. Chrome confirmed that the demo student sees this card, cannot open Batch D's direct URL, and must sign in to use Class card. Staff could preview Batch D and select a specific batch when drafting a card. All 122 PostgreSQL tests passed with ClamAV, along with TypeScript and the production build. Regression tests cover effective membership changes, version history, attachment access, and pending delivery after transfer.

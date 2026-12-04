Academic notifications portal

Research findings and feature reference

B.Tech in CSIM | Version 1.7 | Revised 4 December 2026

## Purpose and scope

This report brings together the portal requirements, open-source project findings, licensing boundaries and feature behaviour. It covers academic announcements, a policy library with retained history, notification tracking, forms, polls and Google Meet links with attendance imports. It is a reference for sharing the research and understanding the application scope.

## Audience and public access

The college has one degree, B.Tech in CSIM, with study years and three or four batches per year. Students can move between years and batches. Published content is publicly readable; responses, acknowledgements, private records and administrative actions require login and the relevant permissions.

## Feature and research coverage

The feature reference includes Discord-inspired configurable permission roles, scoped overrides, both poll privacy modes, policy revisions and per-user notifications. Existing college platforms remain separate. Google Meet is the explicit integration for calls; policy history is native to this application.

The software comparison covers Frappe Framework, BookStack, Nextcloud, HumHub, Moodle and form-building components. The current implementation direction combines a Next.js student interface with Django, Django Admin and PostgreSQL. Tailwind CSS and shadcn/ui supply frontend building blocks; BuzzForm is the form-builder candidate pending integration validation. Frappe and Form.io remain researched alternatives. [S44-S46] No complete permissively licensed product matching the entire brief was established. The comparisons describe capabilities, gaps and licensing conditions alongside the current implementation direction. [S01-S24, S35-S36]

## Research basis

Research was checked on 2 December 2026; permission hooks, PDF.js, Google Meet API documentation and Discord permissions documentation were additionally checked on 3 December. Sources are linked in the appendix. No college application was built, deployed or tested. A narrow interaction in BuzzForm’s hosted editor was exercised: adding a text field, editing its label and inspecting JSON export. This does not establish a working Django integration. The report was reconciled with the interface research on 4 December.

PRODUCT SPECIFICATION

## Scope and homepage

| Area | Initial release |
| --- | --- |
| Content | Policies; general announcements for events, meetings and workshops; subject announcements for tests, projects, deadlines and required materials; exam announcements for syllabus and timetable releases. |
| Discovery | Search by title and body; filters for type, subject, academic period, study year and batch; current policies by default; full published history retained. |
| Homepage | Latest-announcement banner with title, date, type and direct link; buttons for each announcement type; a timetable/class-card button; clear audience labels. |
| Notifications | Mandatory/optional rules, student category preferences, per-user inbox and delivery attempts, email for important items, acknowledgements and pending lists. |
| Interaction | Authenticated audience-specific polls in both privacy modes; visual form creator, authenticated submissions and controlled exports. |
| Documents | Messages and links; inline images; embedded PDF preview with download fallback; Word and Excel download links. |
| Roster | Stable student identity; academic periods, year progression, batch reassignment, subject offerings and effective-dated membership. |
| Governance | Configurable permission roles and scoped overrides, policy draft/review/approval/publication, immutable revisions, audit trail and restricted operational reports. |

## Visual design

A professional, modern student interface is part of the initial product scope. Use a consistent navigation shell, clear typography and spacing, recognisable notice categories, prominent required actions and responsive layouts. Forms share the portal design system, including readable labels, inline validation and clear success states. Students do not use Django Admin. The current frontend direction is Next.js with Tailwind CSS and shadcn/ui; a polished interface still requires deliberate design and accessibility checks. [S44]

## Interpretation and boundaries

“Course-wise” is interpreted as subject/module organisation within the single B.Tech CSIM degree. Confirm the college vocabulary during discovery; do not add a multi-degree hierarchy by default. A subject offering belongs to an academic period and has its own enrolled audience.

The timetable/class card is maintained natively in this portal, initially as a page or uploaded document. There is no synchronization or navigation to another college platform. Announcing an event is in scope; ticketing, event management, results, LMS assignments, recordings, MCQs and anonymous feedback are outside scope. Content links may point to useful resources, but links to the other college platforms remain excluded by the standalone requirement.

Meetings and vivas use Google Meet. The portal creates or associates a Meet space, announces the session and opens its join link. It imports participant/session metadata for attendance reporting. Private slots and meeting controls require authentication. Self-hosted meetings, Jitsi, video streaming, media relays and recording storage are excluded from all planned releases. [S37-S40]

PRODUCT SPECIFICATION

## Public reading and trustworthy analytics

Every published announcement, policy and attached public document is readable by a guest. Course and batch targeting determines relevance, notification obligations and response eligibility; it does not make a post confidential. A public URL must never contain student responses, private viva slots or personal student records.

| Evidence | Definition and limit |
| --- | --- |
| Public views | Aggregate page-view events, labelled as views. They cannot establish unique students or identify students who have not read a post. Avoid identity guesses from device fingerprints or IP addresses. |
| Targeted students | A deduplicated recipient snapshot created from the intended audience at publication. Outsiders may read the public post but do not become recipients. |
| Authenticated opens | First observed full-page open for a signed-in student and published version. A student who read while signed out remains unobserved. Label the remainder “no authenticated open recorded”. |
| Acknowledged | A deliberate authenticated action tied to the exact published version. It establishes confirmation, not comprehension. Do not infer it from scrolling, a preview or an email open. |
| Delivery | Separate queued, attempted, accepted, failed and retried channel events. Email acceptance does not prove inbox delivery or reading. |
| Poll participation | An authenticated participation record, independent of public views. Identifies eligible non-voters without assuming they saw the poll. |

## Visibility of reports

Named open, acknowledgement and non-voter lists require distinct reporting permissions within the viewer’s scope. Public readers see content, not student analytics. Exports need their own permission and an audit event. Use historical year/batch membership for historical reports, with an explicitly labelled current-membership view if needed.

## Student experience

Guests can browse and search. Signing in adds the personal inbox, preferences, outstanding acknowledgements, eligible polls and forms. If a student opens a public post while signed out, invite sign-in for acknowledgement without blocking reading. Never claim complete student read coverage under this public-reading model.

RESEARCH AND DESIGN

## Discord permission model findings

Use Discord as the design reference for configurable roles that contain granular permissions. Users may hold multiple roles. No staff title, fixed staff hierarchy or prescribed staff responsibility assignment belongs in the product. The college defines its own role names and permission bundles. Discord is a reference only; there is no Discord login, bot or integration.

## What Discord actually does

Discord combines the base permissions of @everyone and all assigned roles. Channel overwrites apply in order: @everyone, combined role overwrites, then member-specific overwrites. At each stage, denies are applied before allows. An allow on one matching role therefore wins over a deny on another matching role at that stage. Member overwrites are applied last. Administrator bypasses channel overwrites. Role position does not generally determine these conflicts. [S41]

Discord also has category permissions with synced and unsynced channels. Synced channels follow their category settings; a channel with its own different settings stops following category permission changes until resynced. This is a useful model for managing many content areas without editing every area separately. [S42]

Role hierarchy constrains role management: a role manager manages roles below their highest role and cannot grant permissions they do not possess. The Administrator permission is unusually broad. These concepts are separate from ordinary channel permission resolution. [S43]

## Translation to the portal scope

| Discord concept | Portal interpretation |
| --- | --- |
| Server | The college portal. Platform-wide capabilities are separate from capabilities that can be overwritten in a content area. |
| Roles and @everyone | Administrator-created permission bundles; multiple roles per account; a baseline for signed-in accounts. Guests use a separate public-reading rule. |
| Category and channel | Permission category and content area, such as exam notices for Year 2 Batch B. This is a publishing scope, not a new chat feature. |
| Channel overwrites | Allow / Deny / Inherit for a role or an individual in an area. Inherit means no override at that stage; it does not mean deny. |
| Synced permissions | An area either uses its permission category settings or its own complete override set. Clearly label unsynced areas and preview changes when resyncing. |
| Administrator and hierarchy | An explicit powerful permission plus guarded role delegation. Role names and display colours confer no authority. |

The following pages define the portal adaptation. Scope constraints, public reading, workflow validation and anonymous poll privacy remain application rules, rather than claims about Discord features. Reuse the model and implement it within the college application; do not assume Discord source code is a permissively licensed backend.

IMPLEMENTATION REFERENCE

## Configurable roles and permission catalogue

Provide Settings > Roles with create, rename, reorder, duplicate and delete controls. Each role contains permission switches. A user can hold zero or more roles with effective dates and an assignment scope. Names such as “Timetable publisher” or “Policy editor” are optional examples, never seeded job requirements or authorization checks. Editing a role updates its active assignments immediately and records a before/after audit event.

| Permission group | Separate capabilities |
| --- | --- |
| Announcements | Create/edit drafts; publish general, subject or exam notices; schedule publication; correct or withdraw a published notice. |
| Timetable | Edit and publish timetable/class-card content independently of general announcements. |
| Policies | Draft, review, approve, publish, withdraw and require version-specific acknowledgements. Approval never follows automatically from editing authority. |
| Notifications | Set mandatory status; override optional-only rules with a reason; manage category rules; inspect delivery failures; resend permitted notices. |
| Analytics | View named opens; acknowledgements; pending lists; aggregate reports. Export is a separate capability within the same scope. |
| Polls | Create, publish, close; inspect participation; inspect identified answers; inspect anonymous aggregates; publish aggregate results. |
| Forms | Create/manage; publish; view responses and private files; export responses. Define ownership separately from authority. |
| Google Meet | Create/manage meeting links; import participant sessions; read attendance. No meeting hosting or video infrastructure. |
| Administration | Manage roster; manage areas and overrides; manage role definitions; assign roles; inspect audit events; configure the portal; Administrator. |

## Scope is separate from the role name

A role assignment contains user, role, academic scope, start/end dates, assigner and reason. Academic scope can cover the college, specific years/batches or subject offerings. A Batch B assignment never becomes college-wide because a role gains a new permission. Resolve authority separately for every targeted area; publishing to several batches requires authority in each. Roster membership determines student eligibility and relevance, not staff editing permission.

Keep sensitive platform-wide capabilities out of batch-scoped assignments. The schema marks which capabilities permit area overrides. Role assignment, roster management and Administrator are not granted through a content-area overwrite. Only the designated portal owner can grant Administrator or transfer ownership; protect the final recovery account from deletion.

## Public and authenticated actions

Published reading remains public for guests and students; an area deny cannot make a published announcement private. Draft reading, writes, private files and named reports use the permission engine. Poll/form responses require login and audience eligibility. Guests do not inherit account roles or receive private permissions from the signed-in baseline.

IMPLEMENTATION REFERENCE

## Permission resolution and delegation rules

Use one resolver for all privileged operations. Return both the decision and its explanation. Evaluate a single target area at a time; category and academic audience are distinct concepts. An area identifies its content type and academic audience, so the resolver never has to guess between conflicting parent scopes.

## Effective permissions in a content area

Filter role assignments by validity and academic scope before combining anything. Start with signed-in baseline permissions, then union base allows from applicable roles. A disabled base switch contributes no allow; it is not an explicit deny.

An owner or active full-portal Administrator bypasses permission overwrites. Otherwise choose the area’s effective overwrite set: its category set when synced, its own set when unsynced. Do not stack category and area as two extra conflict stages.

Apply baseline denies then baseline allows from that overwrite set. Collect all applicable role denies and allows; remove the denied permissions, then add the allowed ones. Role order does not break a tie.

Apply individual denies then individual allows last. Individual overrides have their own academic scope and expiry. The same permission cannot be both allowed and denied within one stored overwrite.

Require every capability for the operation and enforce application invariants. Recheck on every API, list/detail view, export, download and background job. Invalidate cached decisions when roles, assignments, overrides or membership change.

## Examples administrators must be able to preview

In the same batch area, one role denies exam publication and another allows it: the result is allow. An individual deny then makes it deny. Moving either role higher does not change that result. In a different batch outside the assignment scope, the same role supplies no authority. Administrator bypasses these permission overrides, but cannot fabricate an anonymous-answer identity link or skip required policy approval.

## Role management and escalation prevention

Separate role definition management, assignment management and area-overwrite management. A delegated manager can edit or assign only roles below their highest assigned role, within their delegated academic scope. They cannot grant a capability or wider scope they cannot delegate, reorder a role above their own, change their own assignments, or edit a role containing higher authority. Preview the users and scopes affected before changing a shared role. Reject indirect escalation through role edits and member overwrites as well as direct role assignment.

Policy authors cannot approve their own revision, including when holding Administrator. Approved content is immutable; editing invalidates approval. Administrator bypasses authorization restrictions, not these workflow or data-integrity rules. This is an intentional portal adaptation.

## Administration experience and evidence

Provide “View as user” and a permission inspector showing target area, applicable assignments, inherited/unsynced settings, each override stage, Administrator bypass and final decision. Audit role edits, assignments, overrides and ownership changes with actor, target, scope, reason and timestamp. Highlight direct individual exceptions so they can be reviewed and expired.

IMPLEMENTATION REFERENCE

## Policy publication and durable history

Each policy has a permanent public URL, owner, category and current-version pointer. Each published revision has its own immutable URL, text, document attachments, author, reviewer, approver, change summary, publication date and effective dates. Policy approvals bind to the exact revision and file hashes.

## Workflow

Draft: an authorised author writes content or uploads a policy document and identifies affected audiences.

Review: an authorised reviewer checks clarity, audience, effective date and notification/acknowledgement requirements.

Approval: an authorised approver approves the exact frozen revision. Editing it invalidates approval and returns it to review.

Publication: publish only an approved revision at its scheduled time; atomically update the current pointer and create audience/notification work. Retries must not duplicate obligations.

Effective date: a future-effective approved policy is shown separately until it becomes current. Do not make a future policy the default operative text early.

## Current and historical views

The stable policy URL opens the current operative version. Previous versions remain accessible through a secondary “Version history” control, excluded from default search and homepage listings. A historical page prominently says “Superseded policy”, shows effective dates and links to “View current policy”. Old revision URLs keep their original text and attachments. Published history is public under the latest brief; draft comments and internal review records remain private.

Students cannot acknowledge a superseded or future revision as the current policy. Store the exact version and timestamp for every acknowledgement. A substantive update can require a new acknowledgement; editorial corrections can preserve the existing obligation only with an explicit, audited decision. Do not copy acknowledgements silently to changed text.

## Changes and withdrawal

Show native text comparisons and who changed and approved each version. For uploaded PDF changes, retain both files and a human-written change summary; do not promise semantic PDF comparisons. Withdrawals retain a public status page and history, except a documented security/privacy takedown. Audit and restore procedures must handle that exception without silently rewriting published history.

IMPLEMENTATION REFERENCE

## Years batches and subject audiences

Use a stable student ID and admission cohort. Model academic period, study year and teaching batch separately. Batch labels such as A/B/C repeat, so identify a batch by its academic period and study year as well as its label. Keep effective-dated memberships rather than overwriting a student’s previous year and batch.

| Record or operation | Required behaviour |
| --- | --- |
| Student membership | student_id, academic_period, study_year, batch_id, effective_from, effective_to and status. Reject overlapping incompatible active assignments. |
| Subject offering/enrolment | Subject + academic period + intended years/batches; effective-dated student enrolments support electives and exceptions without adding another degree. |
| Bulk progression | Preview the proposed move into a new period/year; map old batches to new batches; list exceptions; validate counts; record who confirmed the operation. |
| Exceptions | Handle repeat year, deferment, leave, transfer, withdrawal and graduation explicitly. Do not advance everyone simply because a calendar date changes. |
| Batch reshuffling | Close the old membership and create the new one at the effective time. Preserve old membership for reports and past obligations. |
| Safe retries | Assign an operation ID to roster changes and imports. Retrying the same confirmed operation must not create duplicate memberships or notifications. |
| Historical obligations | Keep original recipient snapshots and response evidence. Transfers do not silently erase a pending acknowledgement or rewrite historical denominators. |

## New membership and outstanding work

At promotion or transfer, show a preview of current policies that apply to the new membership. Create version-specific obligations only where the policy requires them. Record exemptions or transfers of pending work with a reason. Do not retroactively add a student to a closed poll or an old notification denominator.

Audience rules are dynamic while drafting and become a snapshot when a poll/form/announcement opens or publishes. A controlled addendum can add recipients later, recording the time and reason. Category preferences belong to the student and survive batch changes; they never override mandatory obligations. Future notifications use the membership effective at publication.

IMPLEMENTATION REFERENCE

## Mandatory and optional delivery rules

“Always reaches every student” is implemented as an unavoidable portal inbox obligation for every eligible targeted student, plus configured delivery attempts. A college-wide mandatory notice targets the active college roster. A batch notice targets its batch. The application cannot force a device to receive push or force a mail provider to deliver email.

| Rule | Deterministic behaviour |
| --- | --- |
| Category configuration | A user with notification.rules.manage sets each category to forced mandatory, poster choice, or optional only. The most specific configured subcategory wins; otherwise inherit the parent rule. |
| Poster choice | Within a choice category, the author selects mandatory or optional. Selecting mandatory requires notification.mandatory as well as publication permission. |
| Override | A user with notification.mandatory can mark a permitted item mandatory with a reason. This overrides student category preferences, within their own audience scope. |
| Preferences | Students configure optional delivery by category and supported channel. For example, optional timetable updates may be disabled while exam notifications remain enabled. Public content remains visible. |
| Precedence | A forced-mandatory category wins over student preferences. An optional-only category requires an authorised, explicit audited override before mandatory publication. |
| Publication | Freeze resolved category, mandatory status, audience, revision and configuration version. Create one per-user inbox record and unique channel delivery jobs. |
| Changes | A material edit creates a revision and an explicit re-notification decision. A category-setting change affects future publications; it does not silently resend the entire archive. |

## Delivery operations

Use an outbox and background worker so publication and notification work cannot diverge. Deduplicate by item version, student, channel and notification reason. Retry temporary failures, expose permanent failures, and let authorised staff resend failed deliveries. Log attempts without treating acceptance as reading. Mandatory items cannot be removed from the inbox by preference changes.

Require roster accounts for personalised delivery, even though reading is public. Missing or invalid email addresses produce visible delivery exceptions, not a false success. In-app inbox and email are launch channels; browser push is optional later. This is message delivery support, not an integration with another college platform.

IMPLEMENTATION REFERENCE

## Polls with two explicit privacy modes

The creator chooses the privacy mode before opening the poll. Show it in the creator preview and immediately above the student’s vote control. Lock the mode when the poll opens. Do not convert existing anonymous responses into identified responses later.

| Mode | What is stored and visible |
| --- | --- |
| Identified answers | An eligible signed-in student submits an answer linked to their ID. Authorised staff can see the selected answer and participation. Exports require a separate permission. |
| Anonymous answers; participation tracked | The system records that a student participated, separately from the answer. Staff can see voters and non-voters, and permitted aggregate answers, but cannot join a student to a selected answer through the application. |

## Eligibility and integrity

Set an audience snapshot, opening/closing times, question(s), allowed choices and result visibility. Login and eligibility checks are enforced on submission. In a transaction, reject duplicate participation and record exactly one answer plus participation. Public visibility of a poll invitation does not grant outsiders voting rights. Keep results private by default; publishing aggregate results requires an explicit action.

## Anonymous-answer implementation contract

Use separate participation and answer records without a shared answer ID, user ID, per-vote token or precise timestamp that allows the two to be joined. Do not write identity plus choice to request logs, error traces, audit events, analytics or exports. Audit publication and participation separately from answer content. In anonymous mode, do not offer individual response retrieval or editing in the first release, since those features can recreate a link.

This provides application-level answer anonymity, not a cryptographic guarantee against a privileged operator observing live requests or database timing. Small groups and free-text answers can reveal identity through context. Default to hiding aggregate results below five responses, configurable by a privacy owner, and avoid identifiable free-text prompts. Higher-threat anonymity would require a separate security design.

## Staff reports and student wording

Use separate permissions for participation lists, identified answers and anonymous aggregates. Never place named answers on a public results page. Student wording: “Your participation is recorded; your answer is not linked to your identity in the application” for anonymous-answer polls. An anonymous poll here is not anonymous participation or a replacement for the college’s existing anonymous-feedback system.

IMPLEMENTATION REFERENCE

## Forms messages and document handling

## Visual form creator

Use a visual builder with a college-owned submission backend. BuzzForm is the current candidate because its MIT-licensed React components align with the modern frontend direction. Its hosted editor interaction was inspected, but local schema save/load, authenticated submissions and uploads remain unverified. [S45] Launch fields: short text, paragraph, number, date, single choice, multiple choice, dropdown, required checkbox and file upload through the college backend. Keep branching, payments, quizzes and anonymous feedback outside the initial scope. Freeze a form schema version when responses begin; major changes create a new version. [S18-S20]

Forms require login to submit, audience eligibility, server-side validation, opening/closing dates, a declared one-response or editable-response rule, and a receipt. Preserve original submissions and a revision trail for allowed edits. Only users with effective response-reading or export permission may perform those actions. Export CSV safely so spreadsheet software does not execute submitted formulas.

| Attachment | Presentation and access |
| --- | --- |
| Images | Show inline with alternative text and a download option. Validate decoded file type, dimensions and size; use safe raster formats initially. |
| PDF | Embed a self-hosted PDF.js viewer with page navigation and a download fallback. Treat preview failure separately from file availability. PDF.js is Apache 2.0. [S36] |
| Word / Excel | Show filename, type and size as download links. Do not preview, execute macros, or promise conversion. |
| Public post files | Published attachments inherit public reading. Author preview must clearly show that anyone with the URL can access them. |
| Response / private files | Form submissions, private meeting slots and internal draft files require authentication and file-specific authorization. Keep them outside public storage routes. |

## File lifecycle and search

Allow flexible document types through an administrator-managed allowlist and size limit. Scan and quarantine uploads before publication, generate safe download names, and serve appropriate content types. Keep each published file revision immutable. Sanitize message markup and links. Index policy text and readable PDF text; scanned-document OCR is a later option. Do not rely on client previews for validation or access control.

A form builder supplies editing and rendering, not the roster, privacy model, uploads, notification engine or response authorization. The current design excludes the Form.io server and browser library. BuzzForm must pass a real integration check before it is treated as an adopted dependency; pin matching editor, renderer and schema versions. Do not confuse developer code generation with a complete end-user form service.

IMPLEMENTATION REFERENCE

## Google Meet links and attendance import

Google hosts every call. The portal handles session metadata, notifications and imported attendance only. No audio/video packets pass through the college cluster. Google Meet is an explicit exception to the earlier standalone rule; it does not authorize integrations with the existing college portal, messaging or event systems.

## Create and join

An authorised staff member connects an organiser Google account through OAuth. Use the Meet REST API to create a meeting space and store its identifier and meeting URI. A Start or Join button opens Google Meet. Creating a space does not automatically begin a call or create a Calendar invitation; keep the scheduled time and intended audience in the portal. Calendar integration is outside this scope. [S37]

## Import attendance from Google

Use conference records and their participants/participantSessions to retrieve join/leave sessions. A space may host several conferences, so bind each attendance import to the exact conference record, not just a reusable link. Import after the call using a background job, retry temporary failures and deduplicate records. Google deletes conference records 30 days after a call ends; import promptly and retain the permitted attendance data under a college retention rule. [S38, S40]

Match signed-in Google user IDs to verified student identities. Do not match by display name alone or assume the Meet participant resource always includes email. Anonymous and dial-in users remain unmatched until reviewed. Merge overlapping intervals across devices and rejoins before calculating duration. Label missing imports as unavailable, not absent. Participation duration is evidence of connection, not proof of attention. [S38]

## Permissions and public reading

Include meeting.create, meeting.manage, meeting.attendance.import and meeting.attendance.read capabilities in configurable roles, with assignments scoped to the session audience. Public announcements can describe a meeting, while the join action checks login and eligibility before redirecting. Keep raw meeting URIs and student attendance out of public API responses and public attachments. Google admission controls must also restrict entry because a shared link can bypass the portal.

## Google access and operating limits

Use organiser user authorization with the narrowest suitable Meet scopes; protect refresh tokens server-side. API access follows the authorised Google account, independently of portal permissions. Validate the college tenant, account permissions, consent requirements and available metadata in a real test before promising automatic attendance. Google Meet is a hosted Google service governed by Google terms, not an open-source component. Review any reused client library separately. [S39]

Evaluation scenario: create a space, hold a real call, reconnect on two devices, include an unmatched guest, import sessions twice without duplication, test expired authorization, and verify that a public reader cannot obtain private join details or attendance. No such tenant test was performed for this report.

IMPLEMENTATION REFERENCE

## Architecture and core records

Use one college application with a public read surface, authenticated student actions and a permission-protected staff surface. Next.js provides the student interface; Django and Django REST framework own identity, API validation and the permission resolver. Django Admin supplies internal management screens. PostgreSQL stores application records. Self-host the frontend libraries and retain one account/session authority in Django. [S44, S46] Keep native content history in the application database and versioned file storage, with tested backups. No GitHub content repository is required. Google Meet is the sole meeting-service integration; the existing college systems remain separate.

## Frontend and backend boundary

Serve the frontend and Django API under one origin. Enforce session authentication, CSRF protection, academic scope and permission checks on the backend; hidden frontend controls are not enforcement. Keep private responses, join details and named analytics out of public endpoints and shared caches. Django’s standard permissions do not implement the full Discord override model, so both admin actions and API mutations must use the same custom resolver. Frappe remains a comparison candidate rather than a second running backend. [S46]

| Core records | Integrity rule |
| --- | --- |
| Person; Role; RolePermission; UserRoleAssignment; PermissionArea; PermissionOverwrite | Configurable bundles; scoped, dated assignments; category sync; role/member Allow-Deny-Inherit; ordered management hierarchy; audit. |
| AcademicPeriod; Batch; Membership; CourseOffering; Enrolment | Effective-dated student placement and subject audience. Preserve admission cohort separately. |
| ContentItem; ContentRevision; PublishedFile | Type, category, subject/audience labels, immutable published revisions and attachments; stable current URL. |
| PolicyApproval; Acknowledgement | Approval and acknowledgement bind to exact version. Draft approval is invalid after an edit. |
| AudienceAssignment; Notification; DeliveryAttempt; Preference | Snapshot recipients; deterministic mandatory rules; retries do not duplicate obligations. |
| Poll; Participation; IdentifiedAnswer; AnonymousAnswer | Privacy mode locked at opening; anonymous answer has no identity join. Participation unique per poll/student. |
| FormSchemaVersion; Submission; SubmissionRevision | Validate on server against published schema; private files and controlled exports. |
| Meeting; MeetConference; ImportedSession; IdentityMatch | Google identifiers and source timestamps; idempotent import; unmatched participants await review; attendance reports remain private. |
| AuditEvent; Outbox; RosterOperation | Record authority and reasons; atomic publication/outbox; idempotent roster imports and progression. |

Use a database transaction for state changes and an outbox for asynchronous email. Cache only public published content publicly; personalised pages and reports must never enter a shared public cache. Separate public search indexes from internal drafts and student data.

IMPLEMENTATION REFERENCE

## Implementation considerations

The feature set spans publishing, policy revisions, notifications, polls, forms and permissions. Representative evaluation scenarios include a student moving between batches and a user holding overlapping permission roles.

| Area | Evaluation coverage |
| --- | --- |
| Discovery and proof of concept | Agree terminology, roster quality, permissions and privacy wording. Demonstrate multi-role permissions, scoped overrides and safe delegation on the candidate framework, builder uploads, native policy history and both poll modes. |
| Core publishing pilot | Public homepage/search, categories, policy governance/history, media previews, roster changes and granular staff permissions work with representative data. |
| Delivery and interaction | Preferences/mandatory overrides, inbox/email failures, tracked acknowledgements, both poll modes and form responses pass real-application checks. |
| Operational release | Access review, dependency/license inventory, restore exercise, content migration checks, accessibility/mobile review and named operational ownership complete. |

## Planning estimate

A preliminary engineering allowance is 95–145 person-days: discovery/prototype 12–18; identity/roster/permissions 15–22; publishing/policy history 18–26; delivery/analytics 14–22; forms/polls 18–28; homepage/media/timetable 8–13; hardening/migration/operations 10–16. Allow a further 20–30 person-days of QA and acceptance support. These were preliminary planning estimates, not quotes or measured implementation results. The separate implementation roadmap and interface plan define the near-term demo scope. The React frontend, API boundary and replacement form-builder integration add work; no full production date is established.

The core estimate excludes the Google Meet connector. Provisionally allow another 8–15 engineering person-days and 3–5 QA person-days for OAuth, meeting creation, attendance import, identity matching and failure handling; re-estimate after testing the college Workspace tenant. Self-hosted video, livestream production and media storage are excluded from the product. The estimate also excludes a full scheduling engine, integrations with other college systems, advanced branching, OCR and strong cryptographic anonymous voting. Calendar duration depends on team experience, staffing and feedback speed.

## Operational responsibilities and unresolved details

Operational responsibilities include policy publication, roster imports, role and permission administration, delivery failures, response privacy and backups. Details still to be established include subject/course terminology, retention periods for private responses and logs, Google Workspace account access, roster identity mapping and review rules for ordinary announcements. Public reading and both poll modes are established requirements.

Useful evaluation measures include task completion, targeting accuracy after a batch move, pending-action accuracy, unresolved delivery exceptions and time to find the current policy. No baseline measurements or improvement percentages were established in this research.

IMPLEMENTATION REFERENCE

## Acceptance checks and release evidence

The implementation team must execute these checks against the real application with a guest, two students, a moved student, an author, an approver and staff with overlapping roles, expired assignments and member overrides. This report defines the checks; it does not claim they have passed.

| Check | Required result |
| --- | --- |
| Public reading | A signed-out browser can read published posts, current policies and public attachments. Drafts, private files, named analytics and submissions remain inaccessible through URLs, APIs, search and caches. |
| Discord-style permissions | Combine roles; test role allow vs deny, final member deny, role reordering, category sync/unsync, expired assignments and batch scope. Verify the inspector explains each decision; reject self-escalation and broader-scope delegation. |
| Approval/version history | Editing an approved draft invalidates approval. Current URL shows the operative policy; old URL shows original content with a superseded warning. Historical acknowledgement cannot satisfy a newer obligation. |
| Progression/reshuffling | Move a student into another year/batch; new posts target the new membership, old denominators remain intact, and retried operations create no duplicates. |
| Mandatory/preferences | Disable optional timetable delivery. Optional notices obey preferences; a permitted mandatory item creates inbox obligations for every target. Unauthorised overrides and audience expansion are rejected. |
| Delivery/analytics | Retry a failed email without duplication. Distinguish accepted mail from reading. Guest views never become named student opens or reliable non-reader lists. |
| Poll modes | Creator and voter see the locked mode. Reject outsiders and duplicate votes. Show non-voters correctly. For anonymous mode inspect schema, logs, exports and traces for identity-to-answer links; deny individual answer retrieval. |
| Forms/files | Validate responses on server; reject late/ineligible uploads. Images inline, PDFs embedded with fallback, Word/Excel download-only. Public files and private response files retain separate access rules. |
| Google Meet connector | Create and join a real Meet call; import participant sessions; verify identity matching, retries and private attendance access. Portal link clicks never establish attendance. |
| Restore and mobile | Restore database and files to a clean environment; verify history, role assignments, overrides and obligations. Exercise keyboard navigation, narrow screens and PDF failure fallback. |

Retain release version, environment, test inputs, observed results and failures. A syntax check, mock, existing-session check or partial test pass does not establish installation readiness or an entire end-to-end flow. Verify a fresh installation separately before release.

RESEARCH FINDINGS

## Existing platforms evaluated

The comparison prioritizes proprietary college modifications, audience accuracy, and the ability to reuse maintained software. "Additional work" below means the requirement was not established as a complete built-in workflow in the reviewed sources; it is not a claim that no extension exists.

| Candidate | What can be reused | Gaps and conditions |
| --- | --- | --- |
| Frappe Framework / MIT | Accounts, roles, record permissions, workflows, admin UI, web forms, jobs, and APIs. | Framework candidate. Requires a student UI and college-specific analytics, revision records, audiences, and native policy history. [S01-S05] |
| Nextcloud suite / AGPL components | Forms, group announcements, policy knowledge pages through Collectives, and Talk meetings. | Suite alternative with copyleft conditions. Exact acknowledgement analytics and native revision workflows need evaluation. Announcement Center states limited-effort maintenance. [S08-S12] |
| HumHub / AGPL or commercial | Social feed and spaces; an existing community interface for year and batch groups. | Provides a communications interface. Policy governance, Google Forms replacement, and immutable acknowledgements need more work. Some SSO and other modules are paid. [S13] |
| Moodle / GPL v3 family | Cohorts, feedback forms, and a policy tool with versions and consent percentages. | A standalone deployment option. Its LMS scope exceeds this application; cohort-targeted policy governance and native revision workflows need adaptation. [S14-S17] |
| BookStack / MIT | A dedicated document library, page revisions, search, attachments, and role-based content access. | Document-library option. It is not a complete announcements, forms, or acknowledgement product. Using it adds another service to operate. [S06-S07] |

## Fit against the updated brief

These products often use roles or groups. None is assumed to satisfy configurable permission roles, scoped assignments and area/member overrides, public reading with private reports, or both poll privacy modes without adaptation. A standalone product is an alternative deployment choice, not an integration into the existing college platforms.

## College-specific implementation gaps

A social feed or document wiki does not define the college's recipient snapshots, batch transfers, acknowledgement evidence, or rules for a changed policy. Those rules require an application layer regardless of the reused components. Combining several products also introduces record ownership and maintenance work.

Frappe Framework is MIT; ERPNext and other Frappe applications have their own licenses. The framework license does not establish the license of every Frappe product or application. [S01]

RESEARCH FINDINGS

## Form components evaluated

| Component | License finding | Scope and conditions |
| --- | --- | --- |
| BuzzForm | MIT license verified in the inspected repository. React/shadcn-oriented editor and renderer. | Current candidate for visual integration. Hosted field editing and JSON export were exercised; Django save/load, response validation and private uploads were not. [S45] |
| Form.io browser builder and renderer | formio.js / @formio/js is MIT. The separate Form.io server is OSL 3.0. Premium packages have separate terms. | Researched alternative. Not part of the current interface direction; MIT availability does not establish a visual or integration fit. [S18-S20] |
| SurveyJS | Form Library is MIT. Survey Creator, Dashboard, and PDF Generator require commercial developer licenses. | Commercial visual-creator option. The MIT renderer alone does not satisfy the creator requirement. [S21] |
| LimeSurvey Community Edition | GPL v2 or later. A complete self-hosted survey application. | Mature alternative if a separate GPL service is acceptable. More survey capability than the initial scope needs; prove authenticated response access and standalone operation. [S22] |
| OpnForm | AGPL core, with a separate enterprise directory license. | Visual reference. Reusing covered code in a proprietary combined application requires assessing AGPL obligations or obtaining appropriate commercial terms. Do not treat the entire repository as AGPL. [S23] |
| Formbricks | AGPL core, some MIT packages, and separate enterprise code. SSO, differentiated roles, and audit logs are listed as enterprise features. | Covered proprietary modifications require a separate licensing assessment. Public-link surveys alone do not establish required student authorization. [S24] |
| FormEngine | MIT Core renderer; the visual Designer is a separate commercial product. | Not established as a free end-user visual creator. Treat designer procurement separately. [S45] |
| bpmn.io form-js | The bpmn.io license adds a visible watermark requirement to MIT-style terms. | Editor option under modified MIT-style terms. Review the exact license and branding requirement first. [S30] |

## A form builder is not a complete forms service

Reusing the editor saves work on field placement and rendering. The college backend must still enforce login, target audience, server-side validation, one response rules, deadlines, attachment authorization, and exports. The vendor documents a custom submission endpoint pattern. [S18-S20]

The initial field list is short text, paragraph, number, date, single choice, multiple choice, dropdown, and required checkbox. Branching, anonymous feedback, quizzes, payments, and a full spreadsheet replacement are outside the first release.

RESEARCH FINDINGS

## License implications for a private application

College use is permitted by the licenses reviewed, subject to their conditions. Educational use does not remove notice, source, branding, or commercial-license obligations. This is a license screen for architecture selection, not a full dependency audit for a future deployment.

| License category | Practical consequence | Fit |
| --- | --- | --- |
| BSD 3-Clause | Permits proprietary use with retained notices and the stated conditions. | Django and Django REST framework use BSD-style terms; inspect their dependencies separately. [S46] |
| LGPL v3 | A library license with obligations distinct from both MIT and AGPL. Distribution conditions require attention. | Psycopg, the PostgreSQL driver, is an explicit LGPL dependency. Keep notices and required source information; using it does not automatically open the college application. [S46] |
| MIT | Allows modification and proprietary use. Retain copyright and license notices in copies or substantial portions. | Permits proprietary application and embedded-component use with retained notices. [S01, S18, S31] |
| Apache 2.0 | Allows proprietary use with license and applicable notice requirements; distributed modified files need change notices. Includes patent terms. | Suitable for PDF.js; inspect its dependencies too. [S36] |
| GPL | Running server software internally does not, by itself, require publishing all server changes. Distribution of covered software creates source and licensing duties. Browser-delivered code needs separate attention. | Possible for separate services, but outside the stated permissive preference. [S14, S22] |
| AGPL | A modified covered program used over a network must offer corresponding source to interacting users under its terms. It does not require publishing student data or automatically making a public GitHub repository. | Conflicts with keeping covered modifications proprietary. Do not reject it merely because the users are students. [S32] |
| OSL 3.0 | External deployment is treated as distribution under the license. It is not interchangeable with MIT. | The Form.io server has different obligations from the MIT browser library. [S19, S33] |
| Mixed or commercial | A public repository can contain code under several licenses. A visible source file does not imply unrestricted production rights. | Check component, directory, edition, and release. [S21, S23-S24, S30] |

## Required evidence before adoption

Pin released versions and record the exact license text, commit, dependency inventory, and third-party notices. Review frontend bundles, plugins, containers, fonts, PDF tools, database services, and Google API client libraries. A root MIT license does not make every bundled dependency MIT. Framework upgrades may change that inventory.

Keep college-authored code private under a clear ownership agreement. Store policy history in the application database and versioned files. Repository privacy does not remove reused-code license obligations. Review paid-component terms separately.

RESEARCH APPENDIX

## Primary sources

Checked 2 December 2026, with S35-S46 added on 3 December. Sources are upstream repositories, official documentation, and license publishers. Source identifiers in the report map to the links below. College-specific workflows and estimates describe the feature design and planning assumptions, not upstream feature claims.

[S01] Frappe licenses and product boundaries

Framework MIT license  |  Official license and trademark policy

[S02] Frappe account and permission capabilities

Users and permissions

[S03] Frappe workflow implementation in the MIT framework

Workflow source  |  Workflow record definition

[S04] Frappe architecture and web forms

Architecture  |  Web forms

[S05] Frappe background job execution

Background jobs

[S06] BookStack license and current project location

Official project mirror and Codeberg link  |  Inspected MIT license

[S07] BookStack document access and identity

Roles and permissions  |  Authentication documentation

[S08] Nextcloud server license

Server AGPL license text

[S09] Nextcloud Forms capabilities and license

Repository and README  |  App compatibility and releases

[S10] Nextcloud Announcement Center and maintenance caveat

README with limited-effort maintenance statement  |  Compatibility and releases

[S11] Nextcloud Collectives knowledge pages

README and AGPL notice

[S12] Nextcloud Talk

Talk repository and license

[S13] HumHub core and edition boundaries

Official license page  |  Editions and included modules  |  Current repository license declaration

[S14] Moodle license

Official license documentation  |  Project README

RESEARCH APPENDIX

## Primary sources continued

[S15] Moodle policy versions and user agreements

Policies documentation

[S16] Moodle cohorts

Cohorts documentation

[S17] Moodle feedback forms

Feedback activity documentation

[S18] Form.io browser builder and renderer

Repository  |  Browser MIT license  |  Embedding the form builder

[S19] Form.io server is separately licensed

Server OSL license

[S20] Form.io integration and component boundaries

Custom submission endpoint example  |  Basic components  |  Premium components and terms

[S21] SurveyJS separates MIT rendering from paid creation

Official licensing  |  Licensing FAQ and SaaS terms

[S22] LimeSurvey self-hosted survey alternative

License v2 or later  |  Repository and capabilities  |  Branching and validation

[S23] OpnForm mixed-license repository

License and enterprise exception  |  Repository

[S24] Formbricks mixed licenses and enterprise features

Root license exceptions  |  Self-hosted edition matrix

[S30] bpmn.io form-js watermark condition

Exact license text  |  Project and editor

[S31] MIT notice and proprietary-use terms

Open Source Initiative license text

[S32] AGPL network-use terms

AGPL text in Nextcloud upstream COPYING, section 13

[S33] OSL external deployment is distribution

Open Source Initiative OSL 3.0 text, section 5

RESEARCH APPENDIX

## Primary sources continued

[S35] Frappe custom permission hooks; checked 3 December

Document and query hooks, including get_all caveat

[S36] PDF.js viewer and license; checked 3 December

Getting started  |  Apache 2.0 license

[S37] Google Meet meeting creation; checked 3 December

Manage meeting spaces

[S38] Google Meet participant sessions and identity; checked 3 December

Work with participants

[S39] Google Meet OAuth and scopes; checked 3 December

Authenticate and authorize

[S40] Conference record expiry; checked 3 December

ConferenceRecord resource

[S41] Discord permission resolution; checked 3 December

Developer permission specification

[S42] Discord roles and category synchronization; checked 3 December

Setting Up Permissions FAQ

[S43] Discord hierarchy and delegation; checked 3 December

Discord Roles and Permissions

[S44] Current frontend components and licenses; checked 3 December

Next.js  |  Next.js MIT license  |  shadcn/ui MIT license  |  Tailwind CSS MIT license

[S45] Modern visual form-builder findings; checked 3 December

BuzzForm repository and license  |  Inspected hosted editor  |  FormEngine designer distinction in FAQ

[S46] Django backend and admin interfaces; checked 3 December

Django Admin  |  Django REST framework sessions and CSRF  |  Django BSD license  |  Psycopg LGPL license

## Research limits

This review inspected documentation, license text and selected repository snapshots, and exercised a narrow field-edit/export interaction in BuzzForm’s hosted editor. It did not run a locally integrated portal, test production security, audit all dependency licenses, measure performance or obtain commercial quotes. Search indexes and upstream branches change. Recheck the exact released packages during evaluation. BookStack's official website and GitHub mirror point to Codeberg; a current canonical Codeberg release was not directly retrieved in this review.

RESEARCH APPENDIX

## Repository snapshots and adoption checklist

The snapshots below identify the exact upstream code inspected on 2 December 2026. They identify inspected code and do not select releases for deployment. The implementation team must select supported stable releases and repeat the license review. Current branch activity and an unarchived repository are maintenance signals, not a guarantee of support or security.

| Repository | Commit prefix | Inspected files | Commit date UTC |
| --- | --- | --- | --- |
| frappe/frappe | 1dc57ad04c29 | LICENSE, frappe/model/workflow.py | 2026-12-02 |
| formio/formio.js | 90732a2192f3 | LICENSE.txt, package.json | 2026-10-14 |
| humhub/humhub | 0699083a4ab3 | LICENSE | 2026-12-01 |
| nextcloud/forms | dc231293a7ee | README.md | 2026-12-02 |
| nextcloud/announcementcenter | 395a31ee09fe | README.md | 2026-12-01 |
| nextcloud/spreed | 49e3dd4532ca | COPYING | 2026-12-02 |
| formbricks/formbricks | 608d30e220d8 | LICENSE | 2026-12-01 |
| OpnForm/OpnForm | 70f5497f8809 | LICENSE | 2026-12-01 |
| bpmn-io/form-js | c8b5c947df7d | LICENSE | 2026-11-30 |
| moodle/moodle | 7e0fe783245b | COPYING.txt | 2026-11-24 |
| LimeSurvey/LimeSurvey | a2c224c69b90 | License manual used | 2026-12-01 |

LimeSurvey's attempted COPYING path did not resolve in the snapshot fetch. Its license conclusion instead uses the official license manual [S22]. BookStack's MIT conclusion uses its current website and inspected GitHub mirror [S06]. HumHub's current declaration says AGPL-3.0-only; older indexed results can show a different suffix. Nextcloud app license suffixes also differ, so retain file-level SPDX notices.

## Evidence to retain with the eventual application

Supported release tags, exact commits, original license files, dependency lockfiles, and a software bill of materials.

A third-party notices file and recorded decisions on mixed-license or paid modules.

A real-application evaluation record for the proof of concept and the acceptance checks in this report.

A versioned implementation specification updated as requirements are clarified, plus college ownership and operations assignments.

No product build, deployment, or source-code publication was performed as part of this research.

Academic portal interface and forms plan

Modern visual design with a Python backend

Prepared 3 December 2026 | Companion to the implementation roadmap

## Architecture direction

Use Next.js and React for the student interface, styled with Tailwind CSS and shadcn/ui. Retain Django, Django Admin and PostgreSQL for identity, permissions, policy records, submissions and reporting. This replaces the roadmap’s Bootstrap student interface and Form.io form-builder selection. The domain rules and most application logic remain in Python.

Django is not a visual limitation. A Django template application can have a modern custom design. The reason for choosing a React frontend here is the desired interactive form editor and reusable React components, not a belief that Next.js automatically makes a website attractive. The selection adds a real TypeScript frontend and a separate build/runtime to maintain. [V1-V3]

## Comparison of the remaining architecture options

| Option | Visual potential | Project implications |
| --- | --- | --- |
| Django templates and Tailwind | High with a deliberate design system | Least JavaScript and one web application. Requires choosing/adapting a separate interactive builder UI. Still a valid choice if Python simplicity dominates. |
| Next.js frontend and Django API | High; direct use of React UI and form-builder components | Selected design direction. Retains Python business logic and admin while supporting the desired frontend interaction. Adds API, session integration and two runtimes. |
| All Next.js | High with the same UI components | Moves backend rules to TypeScript and loses Django Admin unless another product is added. Visual quality alone does not justify discarding the Python backend. |

## Visual quality is part of the first version

The student interface should have a consistent navigation shell, strong typography, clear spacing, restrained colour and purposeful content hierarchy. The homepage should make current notices, required actions and policies easy to distinguish. Forms should use the same field styling, validation messages and page layout as the rest of the portal. A narrow completed feature set can still look finished.

Django Admin remains an internal operations tool. Students will not see it. The form authoring screen is a separate React surface with a field palette, editing canvas, properties panel and mobile preview. Modern appearance is not limited to dark mode, rounded cards or animated gradients.

Core shadcn/ui and Tailwind CSS have MIT licenses. Commercial template packs and Tailwind Plus are separate products; do not assume a paid template is covered by those core licenses. Next.js also has an MIT license. Dependencies and selected registry components still need their own inventory. [V2-V4]

RESEARCH FINDINGS

## Form builder research and license findings

| Candidate | Evidence and fit | Disposition |
| --- | --- | --- |
| BuzzForm | MIT license verified. Its live builder supports adding a field, editing its label and exporting portable schema JSON. React/shadcn-oriented with control over rendering. [V5] | Leading candidate for an integration spike. Reuse its builder and renderer; do not claim it supplies authenticated submissions or college permissions. |
| OpnForm | Core is AGPL v3 with a separately licensed Enterprise directory. Attractive finished product, but PHP/Vue architecture and its own application records would require substantial adaptation. [V6] | Use as a visual reference. Copying its code into a closed application is not covered by a permissive license; commercial permission would need separate terms. |
| Formcn | Public repository found, but no root LICENSE file was present in the inspected commit; repository license metadata was empty. Its presentation emphasises generated developer forms. [V7] | Do not adopt without explicit license evidence. A public repository and an “open-source” description do not establish reuse rights. |
| KryptXBSA FormBuilder | MIT license file verified. Developer-facing form generation is a useful reference, but a college user needs stored runtime form definitions and a response service. [V8] | Secondary candidate. Runtime editor persistence and backend integration were not verified in this review. |
| Ikiform | Referenced repository returned 404 during direct repository/API checks. Third-party listings described an MIT product, but current source and license could not be obtained. | Unverified. Do not select from directory claims alone. |
| FormEngine | Core renderer is MIT, but the vendor states that the Designer is a separate commercial product. [V9] | Paid-designer option, not an established free visual-builder replacement. |
| Form.io / SurveyJS | Form.io’s MIT browser library is reusable, but its default presentation is not the selected visual direction. SurveyJS Creator requires commercial licensing. See previous report. | Remove Form.io from the planned implementation. Retain these as researched alternatives rather than active dependencies. |

## OpnForm licensing boundary

AGPL does not prohibit college use. It creates obligations for covered code, including source availability for modified network use under its terms. It does not automatically make unrelated Django code or student data public. A combined application that copies or adapts covered code needs a careful boundary assessment. For the stated goal of keeping college modifications proprietary, the MIT candidate is simpler. General layout ideas can inform an independently designed interface; do not copy OpnForm assets or code as though they were MIT. [V6]

IMPLEMENTATION DESIGN

## Next.js and Django integration

Use one public origin behind a reverse proxy. Route student pages to Next.js, API requests and the internal admin to Django, and file requests according to public/private access rules. Next.js can be self-hosted; a Vercel subscription is not required. Keep one account store, one session authority and one permission resolver in Django. [V10]

## Authentication and API boundary

Add Django REST framework for the frontend API. Browser mutations use the Django session cookie and CSRF protection, including login. Define public-read endpoints separately from authenticated actions. Do not introduce a second Next.js account system or duplicate policy permissions in server actions. A button may be hidden in React for usability, but Django must reject an unauthorised direct request. [V11]

If a Next.js server-rendered page fetches private data, forward the requesting user’s identity securely and disable shared caching for that data. Never reuse a privileged backend credential for ordinary students. Session cookies remain HttpOnly and secure in deployment; only the CSRF token needs browser access. Test logout, expired sessions, forbidden scope and public pages in separate browsers.

## BuzzForm editor integration

Adapt a pinned, licensed source snapshot into the frontend. Replace the demo’s save/export flow with schema save/load endpoints in Django. Store a versioned JSON definition, not exported TSX code. A student form renderer consumes the published schema. Django validates the supported field types and constraints again before saving a response; client-side validation alone is insufficient.

Start with text, paragraph, number, date, choice and checkbox controls. Hide unsupported controls and reject them on the server. Restrict editor expressions, remote sources and executable callbacks. Private uploads are a separate authorised Django flow. The presence of an Upload field in the editor does not prove storage permissions, scanning or submission handling.

## Source maturity and compatibility

The inspected BuzzForm repository includes legacy code and deprecated-package migration guidance. The current React package metadata declares React 18 or 19 support. The deployed demo, registry components and npm package must be matched to a tested source revision; do not combine examples indiscriminately. No formal support guarantee or production security assessment was established. [V5]

## What was actually exercised

In BuzzForm’s public live editor, a Text field was dragged onto the canvas, its label was changed to “Student name”, and the Export dialogue displayed schema JSON containing that field and label. The dark editor interface and property panels were visually inspected. This validates that narrow hosted-editor interaction only. No local fork, import round trip, save to Django, response submission, private upload or deployment was executed.

DELIVERY PLAN

## Visual requirements and revised demo scope

| Surface | Design and behaviour to implement |
| --- | --- |
| Student homepage | Consistent sidebar/top navigation, content-type navigation, latest-notice area, clear academic audience labels and an authenticated required-actions section. |
| Announcement and policy detail | Comfortable reading width, strong title/date hierarchy, visible document actions and a stable acknowledgement area. Current and historical policy states must look distinct. |
| Forms | Readable labels and help text, consistent control heights, clear required fields, inline errors and a deliberate success receipt. Match portal branding instead of inheriting an unrelated theme. |
| Authoring | Desktop-oriented field palette/canvas/properties layout. Remove developer-only export code and unsupported controls from the college user flow. |
| Responsive and accessible states | Keyboard focus, labelled controls, sufficient contrast, narrow-screen layouts, loading indicators, actionable failures and useful empty states. No animation may obscure an action or slow a basic task. |

## Revised schedule assumptions

The earlier 24–32-hour estimate covered a simpler Django-template demo. A custom React frontend and API integration add work. Reserve an additional provisional 8–16 focused hours for the shared visual shell, session/API integration and styling the core flows; this is an engineering allowance, not a measured estimate. Form-builder adaptation is additional and must be estimated after the integration spike.

For Monday, 7 December, limit the demonstration to polished announcement reading/acknowledgement and current-versus-historical policies, with real scoped authorization and database persistence. If those flows do not pass, use Monday as a design/development review and move the working demonstration to Tuesday or Thursday. Thursday, 10 December, is the safer target for the same core plus a completed basic form slice if the spike passes. No date is a commitment to every feature in the full report.

## First implementation checks

Run the selected builder source with the selected Next.js/React versions; create, reorder, save, reload and render a basic form through the Django API.

Submit valid and malformed responses, enforce login and audience eligibility, reject duplicates and verify that responses are visible only to authorised users.

Verify session/CSRF behaviour and private-page caching across guest, student and publisher sessions. Test direct requests rather than relying on hidden controls.

Review homepage, detail, form and error states together on desktop and mobile. Verify the design against a shared component and spacing system.

Inventory the actual shipped dependencies and retain source snapshots/notices. Inspect file-level license exceptions before adopting any copied component.

The feature report remains the domain reference. This interface plan changes the frontend and form-builder direction, while retaining year/batch history, public reading, privacy modes, native policy history and Google-hosted meetings. No website build or deployment was performed in this research update.

RESEARCH EVIDENCE

## Sources and repository inspection record

Checked 3 December 2026. Current branch contents and vendor terms can change. The exact production dependency set has not been selected or tested.

[V1] Next.js React client and server components | View reference

[V2] shadcn/ui MIT license | View reference

[V3] Tailwind CSS MIT license | View reference

[V4] Next.js MIT license | View reference

[V5] BuzzForm repository and MIT license | View reference

[V6] OpnForm core and Enterprise license boundary | View reference

[V7] Formcn inspected repository | View reference

[V8] KryptXBSA FormBuilder | View reference

[V9] FormEngine pricing distinction in FAQ | View reference

[V10] Self-hosting Next.js | View reference

[V11] Django REST framework sessions and CSRF | View reference

## Inspected source revisions

buildnbuzz/buzzform | Inspected revision

alibey-10/formcn | Inspected revision

KryptXBSA/FormBuilder | Inspected revision

OpnForm/OpnForm | Inspected revision

Repository snapshots and license copies are retained with the authoring files. Formcn had no root license file in its inspected revision; this is a reuse blocker, not a claim that no license could be obtained from the author. Ikiform could not be inspected through its referenced repository. BuzzForm was exercised only on its public hosted editor, not integrated with Django.

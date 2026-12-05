# Agent entry point

Start at the root `AGENTS.md`, then `README.md`, `docs/STATUS.md` and `docs/ARCHITECTURE.md`.

There is no factory harness, remote orchestration, MCP hook or autonomous review loop in this project. Do not reinstall one. Make changes directly and keep execution costs small.

Use `scripts/check` for the application checks. It needs the local PostgreSQL service. Use the existing browser preview for actual UI changes and record what you tested in `docs/STATUS.md`. Credentials and runtime data are ignored and must stay local.

Academic setup and account services live in `portal/academic.py`; rollover suggestions and scheduled membership confirmation live in `portal/roster.py`. Keep academic year, study year, intake cohort and batch distinct. UI placement selectors must filter year before batch. Promotion exceptions are explicit staff choices; never infer exam results or rewrite historical recipients. Pending changes can be corrected in Scheduled changes. Corrections preserve the original records and rebuild future enrolments; never target cancelled memberships or enrolments.

After changing API response shapes, run `npm run test:contracts` in `frontend` against a running loopback Django instance. It uses the actual Zod schemas and synthetic local credentials. A unit-test or build pass does not replace this check. New-database initialization uses `bootstrap_college`, not `seed_demo`.

The management phase is complete locally. `portal/management_views.py` owns permission-filtered read models and transactional rule/exemption/retry actions. `frontend/lib/management.ts` supplies the shared UI/contract schemas. Keep participation separate from anonymous answers, report/export permissions separate, and queued reminders conditional on an outstanding obligation. Consult the delivery-phases table in STATUS.md for the next milestone.

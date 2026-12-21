# Academic portal implementation

Read README.md, docs/SPECIFICATION.md, docs/reference/findings.md and docs/reference/interface-plan.md before implementing. The product has no fixed institutional staff roles; roles are configurable permission bundles, scoped by academic audience. Reading published content is public. Authorization and all validation belong in Django, including when the frontend hides an action.

Prefer maintained permissively licensed components. Retain third-party notices and lock dependencies. BuzzForm requires a version-matched editor and runtime JSON schema. Never use OpnForm's AGPL code as if MIT. Avoid premium components and undeclared hosted services. No Form.io server, self-hosted video, Slack, LMS, results or event-platform integrations.

Build complete flows with persistent data, not placeholder screens or fake successful submissions. Run real Django/API/DB tests and browser flows, plus lint/typecheck/build. Verify fresh installation separately. Database concurrency and transactional checks need PostgreSQL; label SQLite-only evidence accurately. Screenshots must cover student and privileged states. Never claim external email or Meet API worked without a real configured provider/account. Missing credentials should disable those connectors explicitly with documented configuration, not fabricate results.

Keep secrets out of commits, logs, screenshots and fixtures. Use synthetic data only. Public content and private uploaded responses must use separate authorization paths. Anonymous-answer polls must not retain an application-level join from participation to answer, including logs.

On this Mac keep all builds, caches and generated files on mounted /Volumes/Shared, never /Users/capnin/Documents/Codex. Verify the mount first. Do not force-push existing branches or alter unrelated repositories. The owner authorized publishing this source repository publicly on 5 December 2026. That does not authorize deploying the application or publishing credentials, student data, uploads, runtime files or backups. Do not contact anyone through Slack/email; product email testing must use a controlled test transport.

Use direct development in this repository. Do not start software-factory jobs or subagents unless the user asks. Read docs/STATUS.md before work and update it with actual verification evidence, except in a lane worktree. Use scripts/manage for Django and npm commands in frontend. Do not expose or commit .env or runtime files.

The portal is local development and demo software until the owner explicitly says it is in production. Implement requested replacements directly and remove superseded routes, screens, data models, and compatibility layers. A disposable demo database may be reset or reseeded when needed. Skip backups for routine demo changes unless the owner requests one. Keep production rollout planning separate until the owner changes this status.

## Parallel agents

When several agents work at once, follow agents/README.md. Claim a groomed task in agents/tasks with `scripts/agent claim`, work only in that task's lane worktree on its own database and ports, and stay inside the lane's paths, shared paths and the task's `touches`. Record evidence in the task file, not STATUS.md; the groom lane folds it in. Run `scripts/agent check` before opening a PR, and release the lane after the PR merges. Never take a lane another agent holds or edit a file another active claim owns.

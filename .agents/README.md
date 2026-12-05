# Agent entry point

Start at the root `AGENTS.md`, then `README.md`, `docs/STATUS.md` and `docs/ARCHITECTURE.md`.

There is no factory harness, remote orchestration, MCP hook or autonomous review loop in this project. Do not reinstall one. Make changes directly and keep execution costs small.

Use `scripts/check` for the application checks. It needs the local PostgreSQL service. Use the existing browser preview for actual UI changes and record what you tested in `docs/STATUS.md`. Credentials and runtime data are ignored and must stay local.

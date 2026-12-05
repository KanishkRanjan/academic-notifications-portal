<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## Project conventions

Read the root AGENTS.md and docs/STATUS.md. Django owns all authentication, authorization and persistence. Use lib/api.ts for same-origin requests, CSRF and Zod boundary parsing. Never add a second auth database or put a secret into NEXT_PUBLIC variables.

Keep responsive behavior and readable text sizes. Use local bundled fonts. Use npm run typecheck and npm run build, then verify changed interactions in the running application. Do not call a UI ready based only on the build.

BuzzForm builder-core supplies field insertion, ordering and deletion. The portal adapter supports a restricted, Python-validated schema. Unsupported BuzzForm expressions and remote sources are deliberately excluded.

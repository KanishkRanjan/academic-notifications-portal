# Academic Notifications Portal

A private college portal for B.Tech CSIM, implemented from the findings report in `docs/reference/` and the product specification in `docs/SPECIFICATION.md`.

## Product direction

- Next.js, React, TypeScript, Tailwind CSS and shadcn/ui for a professional, modern student experience.
- Django, Django REST framework, Django Admin and PostgreSQL own identity, permission enforcement, data and background processing.
- Public published content; authenticated acknowledgements, forms, polls, private files and reports.
- Configurable Discord-inspired permission bundles with scoped assignments and explicit overwrites.
- Native policy version history. Google Meet hosts meetings; no self-hosted video.
- BuzzForm is a reusable MIT candidate, subject to integration verification. Never substitute a hard-coded form for an end-user form creator.

The factory must deliver reproducible installation, migrations, seeded synthetic demonstration data, real application tests, browser screenshots and deployment documentation. No claim of readiness is implied by this initial specification-only commit.

## Source of truth

`docs/SPECIFICATION.md` is the normalized implementation contract. The source findings report supplies additional domain detail. The current visual direction supersedes older Bootstrap/Form.io/Frappe proposals. Do not integrate the college's other platforms.

## Storage

On the owner's Mac, checkouts, worktrees, builds, generated outputs, dependency caches and database files belong on mounted `/Volumes/Shared`. Never build under Codex document storage. Cloud sandboxes use their own ephemeral storage.

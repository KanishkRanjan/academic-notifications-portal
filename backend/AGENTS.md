# Django work

Use `scripts/manage` from the repository root. PostgreSQL is required. Run `scripts/manage test backend/tests` and migration drift checks after domain changes. During development keep the single regenerated `0001_initial.py` and no migration code; see the root `AGENTS.md`.

`portal/access.py` owns authorization. Service functions enforce transaction and domain rules. `portal/api.py` is the HTTP boundary. Do not trust hidden frontend controls, client-supplied role lists, audience membership or form required flags.

Published policy links resolve through `publishing.operative`. New edits create revisions. Never silently change existing published versions, audience snapshots, acknowledgements, form versions or poll privacy modes. Do not make the stock Django user/group editor a shortcut around delegation.

Anonymous participation and answers must remain separate. Do not introduce shared IDs, answer-level exports, correlated timestamps or request body logging. Keep tests isolated from local demo files and credentials.

Pending roster corrections must retain cancelled memberships and enrolments for history. Effective membership, audience, enrolment count and offering-setup queries must exclude `cancelled_at` records. Use the shared transaction lock; preserve original confirmed operations and publication snapshots.

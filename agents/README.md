# Parallel agents: lanes and tasks

Several agents can work on the portal at once. Each works in its own **lane** on one groomed **task**, in its own worktree, database and ports. `scripts/agent` enforces the rules. There is no harness or orchestrator: the remote Git repository holds the only shared state.

Read the root `AGENTS.md` first. Everything there still applies.

## Concepts

| Term | Meaning |
| --- | --- |
| Lane | A named area of the code in `agents/lanes.toml`. A lane **owns** paths; only its task branches may change them. One agent per lane at a time. |
| Shared paths | Monolith files such as `models.py`, `api.py`, migrations, `frontend/app/**` and `manage.tsx`. Any lane may edit them, following the merge rules below. |
| Task | A file `agents/tasks/T-NNN.md` on `main`. The `groom` lane writes it and merges it through a PR. Workers claim tasks; they never invent them. |
| Claim | A branch `claims/<lane>` on `origin` holding a JSON record of the task, agent and time. Git refuses to create an existing branch without a force push, so only one of two racing agents gets the lane. |

## Task file

```markdown
---
id: T-004
title: Short imperative title
lane: engagement
status: ready        # draft | ready | done
depends_on: [T-002]  # tasks that must be done on main first
touches: []          # extra paths outside the lane and shared paths
---

## Goal
## Context
## Acceptance
## Verification
## Evidence
```

- `draft` tasks are not claimable. Use them for work that awaits an owner or faculty decision.
- `touches` is granted by the groomer, not the worker. `scripts/agent check` reads it from `main`, so a worker cannot widen its own lane. A claim is refused while another active claim owns or touches the same non-shared file.
- The worker sets `status: done` and fills **Evidence** in the task file in its own PR. That is the only `agents/` file a worker may change.

## Worker flow

```bash
scripts/agent tasks                       # open tasks and whether their lane is free
scripts/agent claim T-002 --agent <name>  # claim lane, create worktree and branch task/T-002
cd /Volumes/Shared/academic-portal-worktrees/<lane>
scripts/agent env                         # .env with this lane's database and ports
scripts/bootstrap                         # venv, node_modules, migrations
scripts/manage seed_demo                  # synthetic demo data in the lane database
scripts/dev                               # Django and Next.js on the lane's ports
```

1. Implement only the task. Commit to `task/<id>`.
2. Run `scripts/check` and the task's browser verification on your own ports. Record evidence in the task file.
3. Run `scripts/agent check`. Then rebase on `origin/main`, push `task/<id>` and open a PR titled `T-NNN: <title>`.
4. After the PR merges, or if you abandon it, run `scripts/agent release <lane> --agent <name> --remove-worktree`.

If you find work outside your lane, do not do it. Describe it in the PR so the groomer can make a task.

## Groomer flow

```bash
scripts/agent claim groom --agent <name>   # branch groom/<timestamp> in the groom worktree
```

- Turn `docs/STATUS.md` remaining work, specification gaps and worker PR notes into task files. Each task names one lane, concrete acceptance criteria and how to verify it. Read the code to choose the lane and `touches`; keep `touches` small.
- Split work that spans lanes into tasks per lane, chained with `depends_on`. A backend API task in one lane can unblock a screen task in another.
- Fold `Evidence` from done tasks into `docs/STATUS.md`. Workers do not edit `STATUS.md`, which avoids constant merge conflicts.
- Keep `agents/lanes.toml` complete. `scripts/agent audit` must pass. When a new file appears in a lane's area, add it to that lane.
- Merge the groom PR, then release the `groom` lane.

## Shared-path merge rules

- Keep shared edits minimal and close to your feature. Do not reformat or reorganize shared files.
- **Migrations:** while the portal is in development there is one migration, `0001_initial.py`, and no migration code (see `AGENTS.md`). A task that changes models deletes `0001_initial.py` and runs `scripts/manage makemigrations portal` to regenerate it. Before you open the PR, and again before it merges, merge `origin/main`. If `main` changed models too, take main's models plus yours, then regenerate `0001_initial.py` again; never hand-merge the generated file. After pulling a regenerated migration, rebuild your lane database with `scripts/manage seed_demo --reset`.
- Merge PRs one at a time. After each merge, other open PRs rebase before they merge.
- The owner reviews and merges. Agents do not merge their own PRs or force-push `main`.

## Runtime isolation

Each lane's `slot` in `lanes.toml` gives it its own runtime. The main checkout uses slot 0.

| Lane | Database | Django | Next.js |
| --- | --- | --- | --- |
| groom | `academic_portal_groom` | 8110 | 3110 |
| publishing | `academic_portal_publishing` | 8120 | 3120 |
| academic | `academic_portal_academic` | 8130 | 3130 |
| access | `academic_portal_access` | 8140 | 3140 |
| engagement | `academic_portal_engagement` | 8150 | 3150 |
| files-meet | `academic_portal_files_meet` | 8160 | 3160 |
| platform | `academic_portal_platform` | 8170 | 3170 |

All lanes use the one local PostgreSQL server. Django test databases take the `test_` prefix of the lane database, so test runs do not collide. Worktrees live in `/Volumes/Shared/academic-portal-worktrees/<lane>`. Their `.env` copies the main checkout's settings and is never committed. Run `npm run test:contracts` with `PORTAL_BASE_URL=http://127.0.0.1:<django port>`.

## Inspecting and recovering

```bash
scripts/agent lanes      # holder, task and age of each claim
scripts/agent audit      # lanes.toml covers every tracked file; task files are valid
scripts/agent release <lane> --agent <you> --override   # abandoned claim only
```

A claim is abandoned when its holder has stopped and its branch has no recent commits. Release it with `--override` only with the owner's agreement. The lane's worktree and database are left in place for inspection.

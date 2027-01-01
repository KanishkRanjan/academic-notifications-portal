---
name: system-design
description: Decide how a feature of Campus should work under load and failure before building it. Use when a change adds stored data, a background job, a connection to another service, a new kind of request, or traffic from many students at once, or when somebody suggests a cache, a queue, Redis, a second server or a separate service.
---

# Designing for 4,000 people

Campus is for one college: **3,000 to 4,000 people at most**, on one server. It will never have millions. Design for its one hard moment: a notice reaches every phone, and everybody opens Campus within ten minutes. That is 7 openings or about 100 requests a second. `scripts/load-check` plays it.

## The parts there are

| Need | Use | Not |
| --- | --- | --- |
| Data, locks, uniqueness, exact counts | PostgreSQL | A second store |
| Work that may take long or fail | A row that a minute job picks up (`run_jobs`, `portal/jobs.py`) | Redis, Celery, a message queue |
| The same answer for everybody | `portal/shared.py`, in the memory of each worker | A cache server |
| Limits on requests | `portal/limits.py` and `account_recovery.allowed` (skill `rate-limits`) | A new library |
| Files | S3, after the scan | The disk of the server |
| Reading without a connection | `frontend/lib/saved.ts` and `public/sw.js` | A second copy of the data |

A new part has to be installed, updated, secured and backed up by one person at a college. Propose one only when `scripts/load-check` misses its goal and a query, an index or a shared list cannot fix it. Show both numbers.

## Questions to answer first

1. **Who** reads it and who changes it? Django decides, with the audience that `portal/audiences.py` gives.
2. **How many rows** after three years with 4,000 students? One row per student and post is already more than a million. Which index finds them?
3. **How many queries** does one page add? The same number for 10 and for 1,000 rows.
4. **Twice at once:** two people press the button together, or one person twice. What stops the second? A constraint or a lock in the database, not a check before it.
5. **Halfway:** the server stops in the middle. What is left, and who finishes it? Outside services are called from a job after the transaction, never inside it.
6. **Without the other service:** Google, S3 or the mail service is away for an hour. The rest of Campus goes on, and the page says what waits.
7. **Misuse:** what does a student gain from sending it 1,000 times, with another person's number, or with 20 MB?
8. **Private:** could it show, log or keep who answered an anonymous poll?
9. **Two workers:** is anything in memory that the other worker also has to know? Then it belongs in the database.
10. **Undo:** how does staff take it back, and what does the activity log say?

## Write it down

For anything larger than one page or one endpoint, put this in the pull request, in half a page:

```text
What people get:
Rows after three years, and the index that finds them:
Queries for each page:
What is shared between people, and when it is made again:
Twice at once / stopped halfway / other service away:
Limits:
What I left out, and the number that would change my mind:
```

## Prove it

- A test in `backend/tests/test_concurrency.py` for anything two people can do at once. It needs PostgreSQL.
- `assertNumQueries` with few and with many rows.
- `scripts/load-check --json FILE` before and after, on the same computer with nothing else running. Say that it is your computer and not the college's server.
- Update **Size and limits** in `docs/ARCHITECTURE.md` when a number there changes.

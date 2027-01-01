---
name: page-speed
description: Keep Campus pages quick to open and smooth to move between. Use when adding a page, a list, a dependency or a request the page makes, when a page feels slow, shows "Loading…" too often or jumps, or when reading the results of scripts/load-check.
---

# Quick pages

## What to stay within

| | At most |
| --- | --- |
| Queries for one request | 25 for students, 35 for staff, and the same number for 10 and 1,000 rows |
| One request of a student on a development computer | 50 ms |
| One request of staff | 500 ms. The reports for a whole college take 2 seconds, because they count more than a million rows |
| JavaScript a student downloads first | 320 KB compressed |
| 95% of answers in `scripts/load-check` | 1 second |

## The server

- Find queries in a loop with `CaptureQueriesContext`, and hold the number with `assertNumQueries`. Use `select_related`, `prefetch_related` or one query with a dictionary.
- **The same for everybody?** Make it once with `shared.posts().once(name, make)` in `backend/portal/shared.py`. **Different for one person?** Read it for that person each time. Never put somebody's unread marks, answers, seat or rights into the shared part. Never change a shared object: copy it first.
- The shared part is made again when the activity log has a new line. So a change by staff has to call `audit`, or it shows up to 15 seconds late.
- No filters in the address of a public list. Each one would be a list of its own to work out, and a way around the shared one. The page filters.

## The page

- **Go back at once.** Start the state from `visited(path, schema)` in `frontend/lib/visited.ts`, and then ask as usual. The page shows what it had and updates quietly. Anything saved empties that memory, so nobody sees their own change undone.
- Do not use `visited` for something a person edits: old values could be saved over new ones. Leave the editor waiting for the newest answer.
- **A page for staff** goes into `frontend/components/staff.tsx`, so that students do not download it. A page for students stays in the first download, because `public/sw.js` keeps exactly those files for reading without a connection.
- Import from the small file. One function from a staff component brings the whole component along. Shared helpers live in `frontend/lib`.
- Links inside Campus call the page's `navigate`. A plain `<a href>` loads everything again.
- Long lists use the paging in `components/interaction.tsx`.
- "Loading…" is for the first visit. Keep what is on the screen while it is read again.

## Measure

```sh
scripts/load-check --seconds 15 --json .runtime/load.json
```

It invents a college of 4,000 students in a database of its own and plays three things: a rush after a notice, as many openings as the server can answer, and the rush while one student floods it. Run it before and after on the same computer with nothing else running. `page ready` is what a student waits for. Results vary by a third between runs, so repeat a surprise before you believe it.

The size of the first download is the sum of the scripts named in `.next/server/app/index.html` after `npm run build`:

```sh
cd frontend && for f in $(grep -oE '/_next/static/[A-Za-z0-9_./~-]+\.js' .next/server/app/index.html | sort -u); do
  gzip -9c ".next/static/${f#/_next/static/}" | wc -c; done | awk '{ s += $1 } END { print s }'
```

Then look at it: as a student and as staff, at 390 and 1440 px, going back and forth between pages, and once without a connection.

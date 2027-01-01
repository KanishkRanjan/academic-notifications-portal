---
name: rate-limits
description: Choose and test limits for requests to Campus. Use when adding or changing an address under /api, a sign-in or password step, an upload, a download or export, anything that sends email or calls Google, or when somebody reports "Too many requests" or misuse.
---

# Limits on requests

Every address under `/api` is already covered by `LimitMiddleware` in `backend/portal/limits.py`. A new one needs more only when one request is **costly, guessable or reaches somebody else**.

## Which limit

| The request | Limit | Where |
| --- | --- | --- |
| Reads or saves like the others | Nothing to add | `REQUEST_LIMITS` in `backend/config/settings.py` |
| Guesses a secret: password, link, code | Exact, by account **and** by address | `account_recovery.allowed`, in the database |
| Sends email or a notification, or calls Google | Exact, by the person who asks and by who receives it | the same |
| Prepares a file to download | Under `export/…`, so it counts as a download: one at a time | `kind_of` in `portal/limits.py` |
| Takes a file or a large message | Size in `MESSAGE_LIMITS`, and how many per day | `settings.py`, `portal/files.py` |
| Makes rows without end | A maximum for each person, checked in the transaction | The service itself |

**In memory or in the database?** `portal/limits.py` counts in the memory of each worker. It costs nothing and is not exact: with two workers up to twice as much gets through, and a restart starts it again. Use it against floods. `allowed` is exact and costs a query and a lock. Use it where ten tries and twenty are not the same.

## Rules

1. **Count people once they are signed in.** A whole hostel shares one address. A limit by address has to let hundreds of students through, and never lock out a college because of one person.
2. **Get the address from `client_address(request)`**, never from a header. It trusts only the gateway and counts an IPv6 /64 as one.
3. **Never lock somebody out from outside.** If wrong passwords of a stranger can block the owner's account, the limit is the attack. See how `login` uses a cookie for a known browser.
4. **Refuse before the work**, not after the query or the upload.
5. **Say when to try again:** status 429, `Retry-After`, and one plain sentence. The page keeps what was typed. `frontend/lib/api.ts` repeats a refused reading once by itself and never a save.
6. **Log no person and no address.** Together with the time it could tell who answered an anonymous poll. One line a minute with the kind and the number is enough.
7. **Bound the memory.** A dictionary by address grows with every address somebody invents.

## Tests

Add them to `backend/tests/test_limits.py`, with `Clock` instead of waiting:

- One more than allowed is refused, and allowed again after `Retry-After`.
- Two people behind one address do not share a count.
- An invented `X-Client-Address` or `X-Forwarded-For` changes nothing.
- A refused request changed nothing in the database.

The test runner turns the limits off (`backend/config/testing.py`), so a test that needs one sets `REQUEST_LIMITS` itself. Then list the limit in **Protection against misuse** in `docs/OPERATIONS.md`. `deploy/rehearsal/attack.py` floods the real gateway in GitHub's checks.

No limit here stops a flood from thousands of computers. That needs protection in front of the server, such as Cloudflare. Say so instead of promising it.

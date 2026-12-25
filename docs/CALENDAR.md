# Google Calendar sync

Published seating plans and timetables can be pushed to students' Google Calendars. Sync is **off** until it is configured. The portal works fully without it: students see their seat and classes on their class card and in the notice, and staff see "Calendar sync is off" in **Academic administration → Seating plans**.

The connector has been tested with PostgreSQL against a fake Calendar API served through an in-process HTTP transport. A real Google Workspace, service account and Calendar API access have **not** been verified. Keep that distinction when demonstrating or deploying it.

## What it does

- **Classes.** Each lab group (sub-batch) gets one calendar owned by a Workspace account the college chooses. It is shared read-only with the group's current members and added to their calendar list. One event per class and date goes into that calendar, not one per student. Each run of the worker compares the readers with the group's current members. Whoever moved, left or was deactivated loses the calendar within a minute, and new members get it. A lab group that is added later gets its calendar with the classes that are already published, and a renamed batch or lab group renames its calendar.
- **Exams.** Each matched student gets one event in their own primary calendar, with the room as the location, the seat in the description and a 60-minute reminder. When a student gets a new college address, their coming exams move to the new account. If the old account no longer exists, Google refuses that part and it stays under the failures. An account that is deactivated before its event is written is skipped, and gets the event when it is active again.
- **Changes.** Publishing or taking down a timetable queues only the difference, from today on: classes that stay the same keep their events, and past ones are left alone. A replaced seating plan deletes the previous version's events and creates the new ones, and one that is taken down deletes its events. This is also remembered while sync is off, and done when it is on again.
- **Idempotency.** Every event carries the portal's id in `extendedProperties.private.portal`. Before creating an event, the connector looks for one with that id, so a create whose answer was lost is found on retry instead of repeated. A class calendar carries its id in the description for the same reason. Before a student gets access, the portal writes down their address, so access that Google gave without an answer is also taken back later. Unchanged events are not rewritten. A removal that is queued while an event is being written stays queued.
- **Retries.** Rate limits and 5xx answers are retried with exponential backoff (30 s, 60 s, 120 s …) up to six attempts; an unexpected problem counts as such an error and does not hold up the other jobs; other errors fail the job. An address that Google refuses does not keep a class calendar from the other students. Such a calendar counts as failed, says how many addresses were refused, and is tried again once a day. A failed class calendar is also tried again when somebody has to lose access to it, up to the same limit. **Retry failed** in the status panel requeues failed work. A job whose worker stopped in the middle is done again after 15 minutes, with the same limit of six attempts.
- Students whose email is outside `GOOGLE_CALENDAR_DOMAIN` are skipped and counted as such.

## Configure

1. In a college-controlled Google Cloud project, enable the **Google Calendar API** and create a service account. Create a JSON key and store it outside the repository with permissions 600.
2. In the Google Workspace Admin console, grant the service account's client ID **domain-wide delegation** for the scope `https://www.googleapis.com/auth/calendar`. Only a Workspace super administrator can do this.
3. Choose a Workspace account to own the class calendars (for example a timetable office account). The service account acts as that account when creating calendars and sharing them, and as each student when adding the calendar to their list or writing an exam event.
4. Set, in private environment configuration:

   ```sh
   GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE=/secure/path/calendar-service-account.json
   GOOGLE_CALENDAR_OWNER=timetable-office@college.example
   GOOGLE_CALENDAR_DOMAIN=college.example
   ```

   All three are required; if any is missing or the key file does not exist, sync stays off and nothing is added. Events that Google already has are still marked for removal when they stop counting. Restart Django afterwards.
5. Run the worker regularly with a scheduler or supervised process:

   ```sh
   ./scripts/manage process_calendar_jobs --limit 200
   ```

   It processes due jobs once and exits. Class calendars and their sharing are processed before events.

The status panel is shown to holders of the college-wide `calendar.manage` permission. "Synced" means Google accepted the change; it does not show whether a student opened the calendar.

## Limits

- Documents published while sync was off are not back-filled. Republish a corrected version after configuring if needed.
- Classes reach Google only through lab groups. A batch without lab groups gets no class calendar, and neither does a student without a lab group. The panel names the batches with classes but no lab groups.
- Students can hide a shared calendar in Google. The portal notice and class card remain the authoritative copy.
- Errors shown in the panel are Google's status code and reason only. Tokens, keys and request bodies are never logged.

# Google Meet connector

Google hosts the calls. The portal stores private join links and imports connection metadata. It does not carry video/audio, create Calendar events or store recordings.

The implementation has been exercised with PostgreSQL and a loopback HTTP provider fixture. A real Google account, Workspace consent and API access have **not** been verified. Keep that distinction when demonstrating or deploying it.

## Configure organizer access

1. Enable the Google Meet REST API in a college-controlled Google Cloud project. Configure a web application OAuth client and the consent audience/test users appropriate to the college. Meet readonly access may require Google verification or Workspace administrator approval.
2. Set `MEET_CLIENT_ID`, `MEET_CLIENT_SECRET` and `MEET_REDIRECT_URI` in private environment configuration. The callback must be exactly `/api/google/callback` on the portal's origin. Register the identical complete URI with Google. Production requires HTTPS. `DEBUG=1` permits loopback HTTP for local development.
3. Generate a Fernet key with `.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` and put it in private `MEET_TOKEN_KEY` configuration. Keep it out of Git and logs. Preserve it with separately protected backups; losing it makes existing credentials unreadable.
4. Set `MEET_ALLOWED_DOMAIN` to the college Workspace hosted domain if required. The server validates Google's `hd` response, not just an email suffix. Restart Django after configuration changes.
5. Open **Meetings → Google account → Connect as organizer** as a user with scoped `meeting.create` or `meeting.manage` permission. The selected Google account must have a verified email matching that portal account. Grant the requested access. Connection does not grant portal permissions.

The organizer requests `openid`, `email`, `meetings.space.created` and `meetings.space.readonly`. Readonly supports associating externally created spaces and their conference metadata. Student **Connect my Google account** requests only `openid` and `email`; it establishes an identity mapping, not SSO. No Drive, Calendar, recording or media scope is requested.

OAuth state is one-use, expires after ten minutes and is bound to the same signed-in Django session and user. PKCE protects the authorization-code exchange. Organizer tokens are encrypted at rest. Token refresh locks that organizer's row to avoid concurrent refresh overwrites. The UI never receives tokens. **Stop being organizer** asks Google to revoke the grant before removing local credentials. Identity and imported attendance remain stored. Changing an already bound identity requires a separately reviewed operational correction; there is no self-service identity reassignment.

## Create and share meetings

Choose the audience, title, start time and source:

- **Share an existing link** works without Google API configuration. It does not imply API access or attendance tracking.
- **Create a new Google space** saves the meeting and queues a worker job using the connected organizer's grant.
- **Associate and verify an existing space** requires both creation and management permission. Google verifies access before the portal stores the canonical space identifier.

New meetings capture the selected current student audience at save time. Later transfers do not rewrite that audience. Records created before this phase keep their previous dynamic-scope behavior. Meeting creators must review the intended audience before saving. Meeting notices do not automatically publish an announcement or send an invitation; announcements remain a separate content flow.

Run the worker regularly using a scheduler or supervised process:

```sh
./scripts/manage process_meet_jobs --limit 20
```

The command processes due jobs once and exits; it is not a persistent daemon. The Meetings page shows the recorded job status and updates by itself while a job is waiting or running. Queued is not completed. A job that breaks or is interrupted five times ends as failed. No join URL is available for a newly created space until Google returns one. API joins validate the session and captured audience or `meeting.manage` permission. The join action navigates to Google. Use Google's admission controls too, since copied links can bypass the portal.

Google space creation does not provide the request identifier needed for a safe automatic repeat after a lost response. An uncertain creation is therefore not automatically retried. Reconcile it in the organizer's Google account, then use **Check and use this link** on that existing portal meeting. Do not create another meeting merely to clear an error. That action can also enable API imports for an ordinary shared link. A verified space cannot be reassigned through this action.

## Import attendance

1. After a call, open the meeting and choose **Find calls**. Run the worker; the page updates by itself.
2. Select the exact conference by its start/end times. A reusable space can have multiple calls. Active conferences cannot be imported.
3. Choose **Import** and run the worker. Open **See attendance** with scoped `meeting.attendance.read` permission. Import permission alone does not grant report reading, and vice versa.

Discovery and imports fetch every page. An import checks that the exact conference belongs to that space and has ended. All sessions are fetched and validated before one database transaction replaces the preceding completed import. Partial failures leave the preceding result intact. Session resource names are unique; reimports replace the same conference's sessions rather than doubling them.

Transient discovery/import failures retry up to five attempts with exponential minute delays. Permanent authorization/configuration failures remain visible. Use **Find calls** or **Import again** after correcting the problem to queue a new attempt. A worker interruption older than ten minutes requeues a read job; interrupted creation becomes uncertain. Simultaneous workers claim jobs with PostgreSQL row locks. API operation UUIDs make identical retries safe and reject conflicting reuse.

Verified Google subjects match portal identities established through OAuth. Display names never establish identity. Anonymous, phone and unlinked signed-in participants remain unmatched. Reports merge overlapping intervals across devices and rejoins before calculating duration. An unmatched audience account is not automatically absent; duration is evidence of connection, not attention. A failed or missing import is unavailable attendance, not a zero-attendance result. Matching reflects the currently verified identity mapping; correcting a mapping requires review of historical reports.

[Google retains conference records for 30 days after the conference ends](https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords). Import promptly and set the college's retention policy for locally stored private records. The portal does not run automatic post-call discovery yet; staff must queue it and operate the worker. Use one portal meeting per Google space; a conference cannot be attached to two different portal meetings.

## Operate and verify

- Schedule the worker, monitor failed/uncertain jobs and keep encrypted database backups plus the encryption key protected separately. No new third-party Python package was added; existing locked HTTPX and cryptography dependencies are used.
- For key rotation, put a new key first in the comma-separated `MEET_TOKEN_KEY` list while retaining older keys. New or refreshed credentials use the first key. Retain older keys until all existing ciphertext has been re-encrypted or organizers have reconnected; adding a key alone does not rewrite every record.
- Redact callback query strings in reverse-proxy, load-balancer, APM and access logs. Django's `django.server` filter redacts callback codes/state, but it cannot configure infrastructure outside Django. Do not log HTTP bodies or Authorization headers. Production must use `DEBUG=0`.
- Record college consent, attendance retention and access policies before enabling real accounts. The portal does not infer attendance-based academic outcomes.
- Test with a real organizer, a student with a verified identity, an unmatched guest, a rejoin and two simultaneous devices. Exercise two conference records, repeated imports, denied/revoked scopes and refresh expiry. Confirm the public cannot obtain join details or attendance. No such real-account test has been claimed here.

## References

Implementation follows Google's [web-server OAuth flow](https://developers.google.com/identity/protocols/oauth2/web-server), [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect), [Meet scopes](https://developers.google.com/workspace/meet/api/guides/authenticate-authorize), [space creation](https://developers.google.com/workspace/meet/api/reference/rest/v2/spaces/create), [conference discovery](https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords/list) and [participants/session guide](https://developers.google.com/workspace/meet/api/guides/participants). API access remains subject to Google terms and the college's configuration. The implementation uses the documented protocol; it does not copy an upstream application or introduce a hosted service subscription.

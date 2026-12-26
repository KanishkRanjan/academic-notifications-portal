# Google Meet

Google hosts the calls. Campus makes the links, keeps them private and imports who was connected. It carries no video or audio, creates no Calendar events and stores no recordings.

One Google account of the college makes the links of all meetings. Staff create a meeting in Campus and never see Google. Without a connected account, staff paste links of their own.

**What has been checked.** The flow on this page was tested on PostgreSQL with a stand-in for Google. An earlier version was tried once with a real account: making a link, joining, and importing attendance twice. The following still has to be tried with real Google:

- an invited address from another domain joins without asking, and one that is not invited has to ask;
- staff who press **Join** have the controls of a co-host;
- two calls of the same account run at the same time.

## Connect the account

1. In a Google Cloud project of the college, enable the Google Meet REST API and create an OAuth client of the type "Web application". Set the app's publishing status to "In production". In "Testing", only the test users listed there can connect ("Access blocked", error 403), and Google ends the connection after seven days. "Internal" shuts out students whose accounts are in another domain. Google may show a page that says the app is not verified.
2. Set `MEET_CLIENT_ID`, `MEET_CLIENT_SECRET` and `MEET_REDIRECT_URI` in the private configuration. The callback is `/api/google/callback` on the portal's address, and Google must have exactly the same address. It has to be HTTPS; `DEBUG=1` also allows HTTP on this computer.
3. Make a key with `.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` and set it as `MEET_TOKEN_KEY`. Keep it out of Git and logs, and back it up apart from the database. Without it the stored permission cannot be read, and the account has to be connected again.
4. Restart Django. As someone with the college-wide permission **Connect the Google account for meetings**, open **Meetings → Google account for meetings** and press **Connect a Google account**. Choose the account that should own the calls. It does not have to belong to anybody in Campus, and `MEET_ALLOWED_DOMAIN` does not apply to it.
5. Set **People in one call**. Google does not tell Campus which plan an account has.

| Google plan | People in one call |
| --- | --- |
| Personal, Business Starter, Education Fundamentals | 100 |
| Business Standard | 150 |
| Business Plus, Enterprise Standard | 500 |
| Enterprise Plus, Education Plus | 1,000, of whom those after the first 500 can only watch |

Google changes its plans, so check yours. A personal account also ends group calls after 60 minutes.

**Use another account** makes the links of new meetings with the other one. The earlier account stays connected, so that attendance of its meetings can still be imported. **Remove** asks Google to end the permission and then forgets it; links that were already made keep working.

Campus asks this account only for `openid`, `email` and `meetings.space.created`: the calls that Campus itself made, and nothing else in the account. Students who connect their own account for attendance are asked only for `openid` and `email`; `MEET_ALLOWED_DOMAIN` can limit that to one Workspace domain. OAuth state works once, for ten minutes, in the same session and for the same person, and PKCE protects the exchange. Tokens are encrypted and never reach the browser.

## Create a meeting

Staff with **Create meetings** enter a title, who it is for, a start and who can join. A meeting may start now, and its students are told at once. A start more than ten minutes ago is refused. The students are captured when the meeting is saved, and later moves between batches do not change them.

- **Anyone with the link** is Google's `OPEN`. A link that somebody passes on works for everybody.
- **Only invited students** is Google's `RESTRICTED`. Campus puts the college email address of each invited student on the call's guest list. That sends those addresses to Google. Everybody else has to ask, and staff in the call let them in.

Campus asks Google for the link while the person waits, for up to four seconds. If Google does not answer, the minute job goes on with it: up to five attempts, each after a longer pause. A meeting without a link then says **No link yet** and offers **Try again** to whoever may change it, who can also enter a link of their own.

Google allows an account 10 new links and 100 other changes a minute. Campus uses 8 and 80, which leaves room for people who join. A list of 300 students takes about four minutes, and 1,000 about thirteen. The meeting's page shows staff how far it is and how many addresses Google refused. One refused address does not stop the others. When Google refuses because of the account itself, no address counts as refused: the job stops with that reason, and **Try again** goes on. The list goes on when whoever made the meeting has left. It stops when the meeting is cancelled or opened to everybody.

**Change meeting** can switch who can join. Until Google has done it, the page says who still gets in. If Google refuses, it offers **Try again**, and saving the same choice again also asks once more.

A student who gets a new college address through account recovery is put on the guest lists of today's and later calls again. For a call that is open to everybody, this happens when staff limit it to invited students again. Google keeps the old address on the list, because Campus only adds addresses. A deactivated student is not added, and is once the account is active again; somebody already on the list stays on it.

## Large meetings

A meeting with more students than one call takes is divided. Staff see the calls before anything is sent.

| Choice | Calls |
| --- | --- |
| As many batches as fit | Whole batches together, up to the limit. This is selected. |
| One batch, One lab group | One call for each |
| Everyone | One call. The page says about how many cannot join. |

A batch is never cut in half. One that is above the limit alone is divided into its lab groups, and its students without a lab group go into the smallest call. If a call is still too large, the page marks it. A call may invite as many students as the limit, on the assumption that not everybody comes; staff in the call count too.

The calls follow one another, so that one person can be in each, or start at the same time. Staff can move each one, and one that starts before another is over is marked. All of them have to end on the same day, at midnight at the latest. The server works the calls out again when the meeting is created, and saves all of them or none.

Each call has its own link, students, messages and attendance. A student sees only their own. **Change meeting** and **Cancel meeting** ask whether this call or all are meant. All means every call that is not over yet and that this person may change. A call with a length is over at its end. All calls move by the same time, and the calls of one day have to stay on one day. Saving sends only what was changed in the window, so calls with different titles keep them when all calls move, and two people who correct the same meeting do not undo each other's work.

## Who can join

An invited student, whoever created the meeting, and staff with **Join meetings** or **Manage meetings** for those students. When staff press **Join**, Campus adds the email address of their Campus account as a co-host at Google, so that they do not have to ask and can let others in. They have to be signed in to Google with that address. If Google refuses, they still get the link.

## Import attendance

Only for links that Campus made.

1. After a call, open the meeting and press **Find calls**.
2. Choose the call by its start and end. One link can have several. A call that is still going on cannot be imported.
3. Press **Import**, then **See attendance**. Importing and reading are separate permissions.

The minute job does the work and the page updates by itself. An import reads every page from Google and checks that the call belongs to the link and has ended, then replaces the earlier import in one transaction. A failure leaves the earlier one as it was, and importing twice does not double anything.

Attendance finds a person by the Google account they connected under **Meetings → Get your attendance counted**, never by a display name. A Google account that a student used before account recovery still counts for them. The report shows the roll number beside the name. Guests, phones and accounts that nobody connected stay unmatched. Time on several devices is merged. A student who is missing from the report was not always absent, and being connected does not prove attention. A missing import is not an attendance of zero.

[Google keeps its records for 30 days after the call](https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords). Decide how long the college keeps what was imported.

## Operate

- `scripts/dev` does not run the minute job. Run `./scripts/manage process_meet_jobs` there. In production the `jobs` service does it every minute.
- Campus notices that Google ended the permission at the next request to Google. Then the account line on Meetings opens by itself and offers **Connect again**. Until then staff can paste links.
- To replace the key, put the new one first in the comma-separated `MEET_TOKEN_KEY` and keep the old one until the account was connected again or its token was renewed.
- Remove the query string of the callback from the logs of proxies and monitoring. Django does this for its own log, and the supplied gateway writes no access log. Do not log request bodies or `Authorization` headers.
- Record the college's consent, retention and access rules before using attendance of real students.

## References

[OAuth for web servers](https://developers.google.com/identity/protocols/oauth2/web-server), [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect), [Meet scopes](https://developers.google.com/workspace/meet/api/guides/authenticate-authorize), [spaces](https://developers.google.com/workspace/meet/api/reference/rest/v2/spaces), [space members](https://developers.google.com/workspace/meet/api/reference/rest/v2/spaces.members), [usage limits](https://developers.google.com/workspace/meet/api/guides/limits), [conference records](https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords/list) and [participants](https://developers.google.com/workspace/meet/api/guides/participants).

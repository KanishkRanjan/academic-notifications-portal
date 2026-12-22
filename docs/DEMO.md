# Local demo walkthrough

Start the database and `scripts/dev`. Open http://127.0.0.1:3100. Use generated accounts from `.runtime/demo-credentials.txt`. All data is synthetic.

1. As a guest, browse the overview, search announcements and open the policy library. Open a category card and go back. Open the academic integrity policy. Expand history, open the previous version and verify the warning and current-policy link. Guests cannot access forms, polls, reports or acknowledgements.
2. Sign in as `student` from a policy page. Verify eligibility updates immediately. Acknowledge the current version and verify the recorded state. Open the inbox, then notification preferences. Mandatory policy notifications remain obligations even when optional preferences are off.
3. Open Forms, complete project checkpoint registration and submit. Verify a receipt. Return to the form and verify it is already answered. A second submission must not create another response.
4. Open Polls. The answer privacy mode is visible before voting. Vote in each mode and verify repeat voting is disabled. The anonymous-answer poll with fewer than five participants withholds results. Staff may inspect participation independently of anonymous answers.
5. Sign out and sign in as `publisher`. Open Workspace, create a general announcement, save and publish it. Sign out and verify it appears publicly. For a policy, choose a category and send for review; the author cannot approve it. Sign in as `owner` to approve; publish the approved version and verify its stable link and version history.
6. Create a form in the form studio. Add fields, rename labels, change required/choice settings and reorder fields. Check preview. Save, find the version in Workspace and publish it. As a targeted student, submit a response; export it as an authorized publisher.
7. As `owner`, inspect permissions, create a custom permission bundle and assign it within a scope. Direct requests by a student must still fail even if the UI is altered. Inspect effective permissions for a person and area.
8. As owner, open Academic administration. Create an academic year and its year-specific batches, then a subject and offering. Add a cohort and a synthetic student. At the student's first sign-in, private actions require replacing the initial password.
9. Open **Batches**. Choose a year and batch, tick students and press **Move…**. A move within the year needs only a batch, lab and reason. Then move one student to another year: the portal warns and asks a second time. Open **Recent moves**, undo it with a reason, and inspect the student's history in Students & accounts.
10. Choose a batch and press **Manage Batch**. Add two lab groups, check the suggested split and save; undo the split from Recent moves. Rename the batch and check that a post sent to it shows the new name. Then choose **Start new year → Prepare next year**. Check the dates, batches, labs and subjects copied from this year, then continue. Open a batch, tick a student and choose Repeat a year. Reload the page: the draft is kept. Confirm with a reason. The Batches page then shows the start date; **Next year** lists the plan, and moving a student there changes only their plan. Placements switch at midnight in the configured college timezone. Historical notification recipients stay unchanged.
11. Choose **Undo year change** and enter a reason. Everyone keeps their current batch, and students whose plan was changed separately are named. Verify the cancelled plan and its reason in Students & accounts.
12. Test attachments with a real configured scanner. Without one, verify quarantine and publication/submission rejection. Do not describe this as a successful clean upload test.
13. Link a Google Meet URL as staff. A targeted student can open it through an authenticated join action. There is no hosted video or attendance claim.
14. As `publisher`, open **Class card**. Choose a year and batch, step through the weeks and open a published class card. Open **Whole college** and switch between By time and By room. The demo data has no imported timetable, so publish one first under **Seating plans & timetables** to see classes. A student sees only their own batch.

Repeat the principal views at mobile width and with keyboard navigation. A build pass does not validate those interactions. Actual execution evidence and unfinished checks belong in STATUS.md.


For the management phase, open Reports & controls as owner. Select a published policy version, inspect recipients and a student report, exempt a pending recipient with a reason, and restore the requirement. Verify the pending count changes without deleting the original acknowledgement history. Use a controlled synthetic failed-delivery fixture to queue a retry, run the local file worker, and refresh the report to inspect transport acceptance. Do not use real email recipients.

Inspect poll participation and non-voters in both privacy modes. Anonymous reports must withhold small-group aggregates and must never show identified answers. In Rules & permissions, save a category rule, choose an area, copy category restrictions into independent permissions, and save a scoped test denial with a reason. Confirm only authorized export links appear. Use API tests for security-sensitive delegation combinations, and repeat representative views at mobile width.


For onboarding, open Academic administration → Onboarding. Select an academic year, study year, batch and intake cohort. Upload a small synthetic CSV with the exact documented headers; preview and confirm with a reason. Verify new students and their memberships, then preview the same file again and verify duplicate errors block creation. Create a synthetic staff account and verify no responsibilities were assigned. Exercise protected owner controls and staff deactivation/reactivation. Inspect invitation history, request a fresh invitation and run `deliver_account_mail` with the local file transport, then refresh statuses.

Use Forgot password or `/#recover` to request recovery and verify the generic response. An invalid or expired fragment link should explain the problem and offer another request. A human completes any password-entry browser walkthrough. Server and live HTTP tests exercise valid setup/reset, session invalidation and one-time use without displaying passwords or tokens. Do not publish private mail files or account links.

## Check keyboard navigation and recovery

Use a local demo with synthetic accounts. Set the browser viewport to 320 or 390 CSS pixels, then repeat at desktop width.

1. Press Tab from a fresh page and follow **Skip to content**. On mobile, open **Toggle navigation** with Enter. Focus moves into the menu. Press Escape to close it and return focus to the toggle. Select a view and verify focus moves to the main content.
2. Open **Sign in**. Press Tab and Shift+Tab through the dialog, then close it with Escape. Focus returns to the button that opened it. Sign in as a student and repeat with **Change password** from **Preferences**.
3. As the owner, open **Academic administration**. Use Left Arrow, Right Arrow, Home, and End to move among tabs. Press Enter or Space to select one. Press Tab to reach the active panel. Repeat in **Onboarding** and **Reports & controls**.
4. Select a published version in **Reports & controls**. Focus **Version recipients** with Tab. Use the arrow keys to scroll the table when it exceeds the available width. The surrounding page fits the viewport.
5. In browser testing tools, block `/api/academic`, `/api/onboarding`, or `/api/reports/content/*` before opening the corresponding page or report. Confirm the page reports the error. Unblock the request and choose **Try again**. For report details, verify the selected version stays selected.
6. In **Workspace**, enter a synthetic draft. Block the POST to `/api/posts` before it reaches the server, then choose **Save draft**. Confirm the error appears next to the save controls and your text remains. Unblock the request and save. Verify the draft appears in the list.

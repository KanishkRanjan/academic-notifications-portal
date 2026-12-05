# Local demo walkthrough

Start the database and `scripts/dev`. Open http://127.0.0.1:3100. Use generated accounts from `.runtime/demo-credentials.txt`. All data is synthetic.

1. As a guest, browse the overview, search announcements and open the policy library. Open the academic integrity policy. Expand history, open the previous version and verify the warning and current-policy link. Guests cannot access forms, polls, reports or acknowledgements.
2. Sign in as `student` from a policy page. Verify eligibility updates immediately. Acknowledge the current version and verify the recorded state. Open the inbox, then notification preferences. Mandatory policy notifications remain obligations even when optional preferences are off.
3. Open Forms, complete project checkpoint registration and submit. Verify a receipt. Return to the form and verify it is already answered. A second submission must not create another response.
4. Open Polls. The answer privacy mode is visible before voting. Vote in each mode and verify repeat voting is disabled. The anonymous-answer poll with fewer than five participants withholds results. Staff may inspect participation independently of anonymous answers.
5. Sign out and sign in as `publisher`. Open Workspace, create a general announcement, save and publish it. Sign out and verify it appears publicly. For a policy, send for review; the author cannot approve it. Sign in as `owner` to approve; publish the approved version and verify its stable link and version history.
6. Create a form in the form studio. Add fields, rename labels, change required/choice settings and reorder fields. Check preview. Save, find the version in Workspace and publish it. As a targeted student, submit a response; export it as an authorized publisher.
7. As `owner`, inspect permissions, create a custom permission bundle and assign it within a scope. Direct requests by a student must still fail even if the UI is altered. Inspect effective permissions for a person and area.
8. As owner, open Academic administration. Create an academic year and its year-specific batches, then a subject and offering. Add a cohort and a synthetic student. At the student's first sign-in, private actions require replacing the initial password.
9. Open Transfers & promotions. For an individual change, select the student, academic year, study year and batch in that order. Check that changing the year clears the batch. Review and confirm a synthetic transfer; inspect membership history in Students & accounts.
10. Create the next academic year's batches, then choose Annual rollover. Prepare the plan. Matching batches are suggested; unmatched destinations block scheduling. Set one student to Repeat study year and choose the appropriate batch. Existing future transfers are excluded. Review and schedule. Current placements remain active until midnight in the configured college timezone. Historical notification recipients stay unchanged.
11. Test attachments with a real configured scanner. Without one, verify quarantine and publication/submission rejection. Do not describe this as a successful clean upload test.
12. Link a Google Meet URL as staff. A targeted student can open it through an authenticated join action. There is no hosted video or attendance claim.

Repeat the principal views at mobile width and with keyboard navigation. A build pass does not validate those interactions. Actual execution evidence and unfinished checks belong in STATUS.md.

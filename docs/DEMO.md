# Local demo walkthrough

Start the database and `scripts/dev`. Open http://127.0.0.1:3100. Use generated accounts from `.runtime/demo-credentials.txt`. All data is synthetic.

1. As a guest, browse the overview, search announcements and open the policy library. Open the academic integrity policy. Expand history, open the previous version and verify the warning and current-policy link. Guests cannot access forms, polls, reports or acknowledgements.
2. Sign in as `student` from a policy page. Verify eligibility updates immediately. Acknowledge the current version and verify the recorded state. Open the inbox, then notification preferences. Mandatory policy notifications remain obligations even when optional preferences are off.
3. Open Forms, complete project checkpoint registration and submit. Verify a receipt. Return to the form and verify it is already answered. A second submission must not create another response.
4. Open Polls. The answer privacy mode is visible before voting. Vote in each mode and verify repeat voting is disabled. The anonymous-answer poll with fewer than five participants withholds results. Staff may inspect participation independently of anonymous answers.
5. Sign out and sign in as `publisher`. Open Workspace, create a general announcement, save and publish it. Sign out and verify it appears publicly. For a policy, send for review; the author cannot approve it. Sign in as `owner` to approve; publish the approved version and verify its stable link and version history.
6. Create a form in the form studio. Add fields, rename labels, change required/choice settings and reorder fields. Check preview. Save, find the version in Workspace and publish it. As a targeted student, submit a response; export it as an authorized publisher.
7. As `owner`, inspect permissions, create a custom permission bundle and assign it within a scope. Direct requests by a student must still fail even if the UI is altered. Inspect effective permissions for a person and area.
8. Open Academic roster. Choose a different batch or year for a student, preview and confirm. Confirming the same operation again is safe. Previous publication recipients do not change. Future publication targets use the new membership.
9. Test attachments with a real configured scanner. Without one, verify quarantine and publication/submission rejection. Do not describe this as a successful clean upload test.
10. Link a Google Meet URL as staff. A targeted student can open it through an authenticated join action. There is no hosted video or attendance claim.

Repeat the principal views at mobile width and with keyboard navigation. A build pass does not validate those interactions. Actual execution evidence and unfinished checks belong in STATUS.md.

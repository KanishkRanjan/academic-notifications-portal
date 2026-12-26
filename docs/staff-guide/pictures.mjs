// Takes the pictures of the staff guide by doing each task in a running portal with demo data.
// Run it with `scripts/staff-guide pictures`.
import { join } from "node:path";
import { day, monday, page, run } from "./browser.mjs";

const { GUIDE_WORK } = process.env;

const ADMIN = "/academic-administration?tab=";
const sheet = (name) => join(GUIDE_WORK, "sheets", name);
/** Chooses who receives something, through the list that opens. */
async function choose(open, ...names) {
  await page.press(open);
  for (const name of names) await page.press(name);
  await page.press("Done");
}

const chapters = {
  async start() {
    await page.signOut();
    await page.open("/");
    await page.press("Sign in");
    await page.see("Staff username");
    await page.picture("signing-in", { from: "dialog[open]", pad: 0 });
    await page.signIn();
    await page.open("/");
    await page.see("Waiting for you");
    await page.picture("finding-your-way", {
      from: "body",
      width: 1180,
      height: 700,
      pad: 0,
    });
  },
  async year() {
    await page.open(ADMIN + "calendar");
    await page.fill("Name", "2027–28");
    await page.fill("Starts on", "2027-07-01");
    await page.fill("Ends on", "2028-06-30");
    await page.picture("year-period", { from: "[id$=panel-calendar] > *" });
    await page.press("Add holiday");
    await page.fill("Name", "Spring break");
    await page.fill("First day", "2027-03-22");
    await page.fill("Last day", "2027-03-24");
    await page.see("will not show");
    await page.picture("year-holiday", { from: "dialog[open]", pad: 0 });
    await page.press("Go back");
    await page.open(ADMIN + "batches");
    await page.press("Year 1");
    await page.press("Add a batch");
    await page.fill("Name", "Darwin 2026");
    await page.fill("Size", "40");
    await page.fill("Lab groups", "Darwin 1, Darwin 2");
    await page.picture("year-batch", { from: "dialog[open]", pad: 0 });
    await page.press("Cancel");
  },
  async subjects() {
    await page.open(ADMIN + "structure");
    await page.fill("Subject name", "Statistics");
    await page.fill("Subject code", "MA102");
    await page.press("Create subject");
    await page.see("Subject created.");
    await page.fill("What would you like to create?", "Subject offering");
    await page.fill("Subject", "MA102");
    await choose("Choose…", "Year 1");
    await page.picture("subjects-offering", {
      from: "[id$=panel-structure] > .editor",
    });
    await page.press("Create subject offering");
    await page.see("MA102 Statistics 2026–27");
  },
  async domains() {
    await page.open(ADMIN + "accounts");
    await page.fill("Student domains", "students.college.example");
    await page.fill("Management domains", "college.example");
    await page.fill("Reason for change", "College addresses only");
    await page.picture("domains", { from: "form.editor:first-child" });
  },
  async staff() {
    await page.open(ADMIN + "onboarding&onboarding=staff");
    await page.fill("First name", "Rahul");
    await page.fill("Last name", "Mehta");
    await page.fill("Username", "rahul");
    await page.fill("College email", "rahul@example.invalid");
    await page.fill("Reason", "Runs the exam office");
    await page.picture("staff-create", {
      from: "[id$=panel-staff] h2",
      to: "[id$=panel-staff] form",
    });
    await page.press("Create staff account");
    await page.see("Staff account created.");
  },
  async students() {
    await page.open(ADMIN + "onboarding");
    await page.press("Choose when students joined");
    await page.press("2026–2030 · Year 1");
    await page.press("Add batch");
    await page.fill("Batch name", "Darwin 2026");
    await page.fill(
      "Lab groups, separated by commas (optional)",
      "Darwin 1, Darwin 2",
    );
    await page.upload(sheet("New students.xlsx"));
    await page.press("Preview group setup");
    await page.see("Group setup preview");
    await page.picture("students-preview", {
      from: "[id$=panel-groups] .panel.section-spaced",
    });
    await page.fill("Reason for setup", "New first-year students");
    await page.press("Confirm group setup");
    await page.see("Group setup applied for 6 students.");
    await page.open(ADMIN + "students");
    await page.press("Edit Taylor Ali");
    await page.fill("Last name", "Alvi");
    await page.fill("Reason", "Typing mistake in the sheet");
    await page.picture("students-edit", { from: "dialog[open]", pad: 0 });
    await page.press("Go back");
  },
  async minors() {
    await page.open(ADMIN + "minors");
    await page.press("Add minor");
    await page.fill("Minor name", "Finance");
    await page.press("Add group");
    await page.fill("Group 1 name", "Finance 1");
    await page.press("Add minor");
    await page.see("Finance");
  },
  async roles() {
    await page.open("/permissions");
    await page.press("Create role");
    await page.fill("Role name", "Exam office");
    await page.press("Permissions");
    for (const box of [
      "Examinations: Write",
      "Examinations: Publish",
      "Examinations: Reports",
    ])
      await page.press(box);
    await page.picture("roles-permissions", {
      from: ".roles-layout",
      height: 740,
      pad: 12,
    });
    await page.fill("Reason", "The exam office publishes its own notices");
    await page.press("Save changes");
    await page.see("0 people");
    await page.press("People");
    await page.press("Add role to someone");
    await page.press("Choose…");
    await page.press("Rahul Mehta");
    await page.press("Choose…");
    await page.press("Exam office");
    await page.fill("Reason", "Runs the exam office");
    await page.picture("roles-person", { from: "dialog[open]", pad: 0 });
    await page.press("Add role");
    await page.wait(800);
  },
  async exams() {
    await page.open(ADMIN + "documents");
    await page.fill("Title", "Calculus, end-semester");
    await page.upload(sheet("Seating plan.pdf"));
    await page.press("Upload and read");
    await page.see("to settle");
    await page.picture("seating-checks", {
      from: "[id$=panel-documents]",
      height: 1010,
    });
    await page.fill("Exam date", day(12));
    await page.fill("Starts", "10:00");
    await page.fill("Ends", "13:00");
    await page.press("Save details");
    for (const left of [3, 2, 1]) {
      await page.see(`${left} to settle`);
      await page.press("It’s fine");
      await page.press("Confirm");
    }
    await page.see("all settled");
    await page.picture("seating-publish", {
      from: "[aria-labelledby=document-publish-heading]",
      pad: 8,
    });
    await page.press("Publish and notify");
    await page.see("Published");

    await page.open("/workspace/examinations/unpublished");
    await page.press("New exam notice");
    await choose("Choose who receives this", "Year 1");
    await page.fill("Title", "End-semester exams start on 7 January");
    await page.fill(
      "Message",
      "Exams start at 10:00. Bring your college card.\n\nYou find your room and seat on the Examinations page once the seating plan is out.",
    );
    await page.fill("Change summary", "Dates of the end-semester exams");
    await page.press("Confirm they read it");
    await page.press("Save draft");
    await page.see("Draft saved");
    await page.press("Publish");
    await page.see("Published.");
  },
  async posts() {
    await page.open("/workspace/announcements/unpublished");
    await page.press("New announcement");
    await choose("Choose who receives this", "Year 1");
    await page.press("Hostel");
    await page.fill("Title", "Hostel stay during the winter break");
    await page.fill(
      "Message",
      "The hostel stays open from 26 December to 3 January.\n\nTell us whether you stay, so that the mess can plan meals.",
    );
    await page.fill("Short summary", "Tell us whether you stay");
    await page.fill("Deadline (optional)", `${day(5)}T18:00`);
    await page.press("Reply to a question");
    await page.fill("Question", "Will you stay in the hostel?");
    await page.fill("Options, one per line", "Yes, all days\nSome days\nNo");
    await page.picture("posts-editor", {
      from: "form.editor",
      height: 950,
    });
    await page.picture("posts-asking", { from: ".request-editor" });
    await page.press("Save draft");
    await page.see("Draft saved");
    await page.open("/workspace/announcements/unpublished");
    await page.press("Hostel stay during the winter break");
    await page.see("Delete draft");
    await page.picture("posts-drafts", { from: ".post-page", width: 1180 });
    await page.press("Publish");
    await page.see("Published.");

    await page.open("/workspace/announcements/published");
    // The demo names the Friday that comes next.
    await page.see("Campus closed on Friday");
    const [closed] = /Campus closed on Friday, \d+ \w+/.exec(await page.text());
    await page.press(closed);
    await page.press("New version");
    await page.fill("Title", closed.replace("closed", "is closed"));
    await page.press("Save draft");
    await page.see("Draft saved");
    await page.press("Publish");
    await page.picture("posts-correct", { from: "dialog[open]", pad: 0 });
    await page.press("Cancel");
    await page.press("Delete draft");
    await page.press("Delete");
    await page.see("Draft deleted.");

    await page.open("/workspace/announcements/published");
    await page.press("Cricket trials for the college team");
    await page.press("Take down");
    await page.fill("Reason", "The trials have moved to January");
    await page.picture("posts-take-down", { from: "dialog[open]", pad: 0 });
    await page.press("Cancel");

    await page.open("/workspace/subjects/unpublished");
    await page.press("New subject update");
    await page.open("/workspace/policies/unpublished");
    await page.press("New policy");
    await page.press("Close editor");
    await page.press("Attendance policy for lab courses");
    await page.see("Approve");
    await page.picture("posts-policy", { from: ".post-page", width: 1180 });
    await page.open("/workspace/policies/unpublished");
    await page.press("Manage categories");
    await page.see("Internships");
    await page.picture("posts-categories", { from: "dialog[open]", pad: 0 });
  },
  async forms() {
    await page.open("/form-studio");
    await page.fill("Form title", "Choose your sports for next term");
    await choose("Choose who receives this", "Expand College-wide", "Year 1");
    await page.fill("Deadline", `${day(9)}T18:00`);
    await page.fill(
      "What this form is for",
      "Tell us which two sports you like.",
    );
    await page.press("Single choice");
    await page.fill("Label", "First choice");
    await page.fill("Options, one per line", "Cricket\nFootball\nBadminton");
    await page.press("Short answer");
    await page.fill("Label", "Have you played in a team before?");
    await page.picture("forms-studio", { from: ".builder-grid" });
    await page.press("Save draft");
    await page.wait(1200);
    await page.open("/workspace/forms/unpublished");
    await page.see("Choose your sports for next term");

    await page.open("/polls");
    await page.press("Create a poll");
    await page.fill("Question", "When should the library close in exam weeks?");
    await page.fill("Options, one per line", "22:00\n23:00\nMidnight");
    await choose("Choose who receives this", "Expand College-wide", "Year 1");
    await page.fill("Closes at", `${day(6)}T18:00`);
    await page.picture("polls-create", { from: "main form" });
    await page.press("Open poll");
    await page.see("When should the library close");
    await page.press("When should the library close");
    await page.press("Change poll");
    await page.picture("polls-change", { from: "dialog[open]", pad: 0 });
    await page.press("Go back");
    await page.press("Close now");
    await page.see("Close poll");
    await page.press("Go back");

    await page.open("/meetings");
    await page.press("Create meeting");
    await page.fill("Title", "Mentor meeting for first year");
    await choose("Choose who receives this", "Expand College-wide", "Year 1");
    await page.fill("Starts", `${day(4)}T16:00`);
    await page.see("Divide into several calls");
    await page.picture("meetings-create", { from: ".meeting-creator" });
    await page.press("Create meeting");
    await page.see("Copy link");
    await page.press("Change meeting");
    await page.fill("Starts", `${day(5)}T16:00`);
    await page.see("get a message");
    await page.picture("meetings-change", { from: "dialog[open]", pad: 0 });
    await page.press("Go back");
    await page.press("Cancel meeting");
    await page.see("Reason for students");
    await page.press("Keep meeting");

    await page.open("/meetings");
    await page.press("Create meeting");
    await page.fill("Title", "Welcome to the new semester");
    await choose("Choose who receives this", "College-wide");
    await page.fill("Starts", `${day(6)}T10:00`);
    await page.see("Press a time to change it.");
    await page.picture("meetings-divide", { from: ".call-box", pad: 12 });
    await page.press("Create meeting");
    await page.see("4 calls");
    await page.picture("meetings-calls", {
      from: "section:has(> .call-list)",
      pad: 16,
    });
    await page.open("/meetings");
    await page.press("Google account for meetings");
    await page.see("People in one call");
    await page.picture("meetings-account", {
      from: ".fold[open]",
      pad: 12,
    });
  },
  async reports() {
    await page.open("/reports");
    await page.picture("reports-missing", {
      from: ".report-filters",
      height: 700,
      pad: 12,
    });
    await page.open("/reports?tab=posts");
    await page.press("Choose your elective");
    await page.see("What students were asked to do");
    await page.picture("reports-post", {
      from: "[id$=panel-posts]",
      pad: 12,
      height: 512,
    });
    await page.press("Remind 22 students");
    await page.fill("Note to these students", "The form closes on Saturday.");
    await page.picture("reports-remind", { from: "dialog[open]", pad: 0 });
    await page.press("Remind 22 students");
    await page.see("Reminded");
    await page.open("/reports?tab=forms");
    await page.press("Project checkpoint");
    await page.see("Answers to each question");
    await page.picture("answers-form", {
      from: "[id$=panel-forms]",
      height: 640,
      pad: 12,
    });
    await page.open("/reports?tab=delivery");
    await page.picture("emails-failed", {
      from: "[id$=panel-delivery]",
      pad: 12,
    });
    await page.press("Retry delivery");
    await page.fill("Reason", "The address was corrected");
    await page.press("Send again");
    await page.see("waiting to be sent again");
  },
  async moves() {
    await page.open(ADMIN + "batches");
    await page.press("Year 1");
    await page.press("Batch Raman 2026");
    await page.press("Neel Iyer");
    await page.press("Tushar Bose");
    await page.picture("moving-batches", {
      from: "[id$=panel-batches]",
      height: 760,
    });
    await page.press("Move…");
    await page.fill("New batch", "Batch Curie 2026");
    await page.fill("Lab group", "Curie 1");
    await page.wait(700);
    await page.fill("Reason", "Asked to change batch");
    await page.picture("moving-dialog", { from: "dialog[open]", pad: 0 });
    await page.press("Move 2 students");
    await page.wait(1200);
    await page.press("Recent moves");
    await page.see("Undo");
    await page.press("Undo");
    await page.fill("Reason", "Wrong students");
    await page.press("Undo move");
    await page.wait(1200);
    await page.picture("moving-recent", { from: "[id$=panel-batches]" });

    await page.open(ADMIN + "accounts");
    await page.press("Choose…");
    await page.press("Neel Iyer");
    await page.fill("Reason for recovery", "Lost the old Google account");
    await page.picture("sign-in-recovery", { from: "form.editor:last-child" });
    await page.press("Send recovery link");
    await page.see("A one-time recovery link has been queued.");
  },
  async newYear() {
    await page.open(ADMIN + "batches");
    await page.press("Start new year");
    await page.press("Prepare next year");
    await page.see("Batches and lab groups");
    await page.picture("new-year-setup", {
      from: ".batch-page",
      height: 760,
    });
    await page.press("Save and review students");
    await page.see("Everyone moves up with their batch.");
    await page.press("Year 1 · Batch Curie 2026");
    await page.see("Tick students to change them");
    await page.press("Arjun Rao");
    await page.fill("What happens", "Repeat");
    await page.press("Apply");
    await page.wait(600);
    await page.picture("new-year-review", {
      from: ".batch-page",
      height: 760,
    });
    await page.press("Continue to confirm");
    await page.see("Move up a year");
    await page.fill("Reason", "Results approved by the exam board");
    await page.picture("new-year-confirm", { from: ".batch-page" });
    await page.press("Confirm 2027–28");
    await page.see("Undo year change");
    await page.press("Undo year change");
    await page.fill("Reason", "Results changed");
    await page.press("Undo move");
    await page.see("Undone for");
  },
  async timetables() {
    await page.open("/workspace/timetables/published");
    await page.picture("timetables-list", {
      to: ".workspace-list > :nth-child(2)",
      below: 0,
    });

    // Typed in.
    await page.press("Add timetable");
    await page.see("How do you want to add it?");
    await page.press("Choose one or more batches");
    await page.press("Expand Year 1");
    await page.press("Batch Curie 2026");
    await page.press("Done");
    await page.fill("From", monday(1));
    await page.picture("timetables-dates", { from: ".timetable-editor" });
    await page.press("Continue to classes");
    await page.see("Every week");
    const typed = [
      ["Monday", "09:00", "10:00", "Calculus", "Lecture", "101"],
      ["Monday", "11:00", "13:00", "Programming", "Lab", "204", "Curie 1"],
      ["Tuesday", "10:00", "11:00", "Physics", "Lecture", "102"],
      ["Wednesday", "09:00", "10:00", "Calculus", "Tutorial", "103"],
    ];
    for (const [
      index,
      [weekday, starts, ends, subject, type, room, group],
    ] of typed.entries()) {
      await page.press("Add class");
      await page.fill("Day", weekday);
      await page.fill("Starts", starts);
      await page.fill("Ends", ends);
      await page.fill("Subject", subject);
      await page.fill("Type", type);
      await page.fill("Room", room);
      if (group) {
        await page.press("Whole batch");
        await page.press(group);
      }
      if (index === 0)
        await page.picture("timetables-class", {
          from: "dialog[open]",
          pad: 0,
        });
      await page.press("Save");
      await page.wait(500);
    }
    await page.picture("timetables-classes", {
      from: ".timetable-editor > :first-child",
      to: ".timetable-day:nth-child(3)",
      below: 0,
    });
    await page.press("Continue to publish");
    await page.see("Ready to publish?");
    await page.fill(
      "Note to students",
      "Monday’s lab is in room 204, on the second floor.",
    );
    await page.picture("timetables-publish", { from: ".timetable-editor" });
    await page.press("Publish and notify");
    await page.see("Published.");
  },
  async timetableSheet() {
    await page.open("/workspace/timetables/unpublished?timetable=new");
    await page.press("Upload a sheet");
    await page.upload(join(GUIDE_WORK, "sheets", "Year 1 timetable.pdf"));
    await page.press("Upload and read");
    await page.see("Names in the sheet");
    await page.see("1 to settle");
    await page.picture("timetables-sheet", {
      from: ".timetable-editor > :first-child",
      to: "section[aria-labelledby=document-issues-heading]",
    });
    await page.fill("Which lab group is", "Raman 2");
    await page.see("Which lab group is");
    await page.press("It’s fine");
    await page.see("all settled");
    await page.press("Continue to publish");
    await page.see("Ready to publish?");
    await page.press("Publish and notify");
    await page.see("Published.");
  },
  async timetableChanges() {
    // One different week: a copy of the published timetable, for that week only, without one class.
    await page.open("/workspace/timetables/published");
    await page.press("Change Year 1 · Batch Curie 2026");
    await page.press("1. Batches and dates");
    await page.fill("From", monday(3));
    await page.fill("To", day(27 - ((new Date().getDay() + 6) % 7)));
    if (!(await page.text()).includes("A day without classes"))
      await page.press("Days off (optional)");
    await page.fill(
      "A day without classes",
      day(22 - ((new Date().getDay() + 6) % 7)),
    );
    await page.press("Add day off");
    await page.press("Save and check classes");
    await page.see("No Tuesday between these dates has classes");
    await page.press("It’s fine");
    await page.see("Every week");
    await page.press("Edit Calculus on Monday");
    await page.fill("Room", "105");
    await page.press("Save");
    await page.press("Continue to publish");
    await page.see("Replaces");
    await page.press("Publish and notify");
    await page.see("Published.");
    await page.press("Take down Year 4 · Batch Lovelace 2023");
    await page.see("Take down this timetable");
    await page.press("Cancel");
  },
  async classCard() {
    await page.open(`/class-card?view=college&by=room&date=${monday(4)}`);
    await page.picture("timetables-rooms", {
      to: ".room-list > :nth-child(3)",
      below: 0,
    });
  },
};

const asked = process.argv.slice(2);
await run(
  Object.entries(chapters)
    .filter(([name]) => !asked.length || asked.includes(name))
    .map(([, task]) => task),
);

// Check the exact frontend response schemas against a running local Django instance.
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import ts from "typescript";
const frontend = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
);
const base = new URL(process.env.PORTAL_BASE_URL || "http://127.0.0.1:8100");
if (
  !["127.0.0.1", "localhost", "[::1]"].includes(base.hostname) ||
  base.username ||
  base.password
)
  throw new Error("Contract tests require a loopback development server.");
const output = path.join(frontend, ".next", "contract-check");
await fs.mkdir(output, { recursive: true });
async function schemas(name) {
  const source = await fs.readFile(
    path.join(frontend, "lib", name + ".ts"),
    "utf8",
  );
  const compiled = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.ES2022,
      target: ts.ScriptTarget.ES2022,
    },
  });
  const file = path.join(output, name + ".mjs");
  await fs.writeFile(
    file,
    compiled.outputText.replace(/from "\.\/(\w+)"/g, 'from "./$1.mjs"'),
  );
  return import(pathToFileURL(file).href);
}
// The ones below import these.
await schemas("duration");
await schemas("visited");
await schemas("saved");
const documents = await schemas("documents");
const client = await schemas("api");
const academic = await schemas("academic");
const management = await schemas("management");
const onboarding = await schemas("onboarding");
const meetings = await schemas("meetings");
const uploads = await schemas("uploads");
const audiences = await schemas("audiences");
const reporting = await schemas("reports");
const cookies = new Map();
let csrf = "";
async function request(route, schema, body) {
  const response = await fetch(new URL("/api/" + route, base), {
    method: body === undefined ? "GET" : "POST",
    headers: {
      Cookie: [...cookies].map(([key, value]) => `${key}=${value}`).join("; "),
      ...(body === undefined
        ? {}
        : {
            "Content-Type": "application/json",
            "X-CSRFToken": csrf,
            Origin: base.origin,
          }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  for (const cookie of response.headers.getSetCookie()) {
    const pair = cookie.split(";")[0];
    const split = pair.indexOf("=");
    cookies.set(pair.slice(0, split), pair.slice(split + 1));
  }
  // It asks faster than a person, so the portal may tell it to wait.
  if (response.status === 429) {
    await response.arrayBuffer();
    const seconds = Number(response.headers.get("Retry-After")) || 1;
    await new Promise((done) => setTimeout(done, seconds * 1000));
    return request(route, schema, body);
  }
  if (!response.ok) throw new Error(`${route}: HTTP ${response.status}`);
  const data = schema.parse(await response.json());
  return data;
}
let session = await request("session", client.sessionSchema);
csrf = session.csrf;
await request("public/audiences", audiences.readingNodeSchema.array());
const posts = await request("public/posts", client.postSchema.array());
const announcements = await request(
  "public/announcements",
  client.postSchema.array(),
);
for (const notice of announcements.filter((entry) => entry.announcement_notice))
  await request(
    `public/posts/${notice.id}?revision=${notice.revision_id}&notice=1`,
    client.detailSchema,
  );
for (const post of posts)
  await request("public/posts/" + post.id, client.detailSchema);
const username = process.env.PORTAL_TEST_USERNAME || "owner";
let password = process.env.PORTAL_TEST_PASSWORD;
if (!password) {
  const credentials = await fs.readFile(
    path.join(frontend, "..", ".runtime", "demo-credentials.txt"),
    "utf8",
  );
  password = credentials
    .split("\n")
    .find((line) => line.startsWith(username + ": "))
    ?.slice(username.length + 2);
}
if (!password)
  throw new Error("Set PORTAL_TEST_PASSWORD or seed local demo credentials.");
await request("login", client.okSchema, { username, password });
session = await request("session", client.sessionSchema);
csrf = session.csrf;
await request("announcement-topics", client.topicCountsSchema);
// Saving a category as it is changes nothing.
for (const { id, label, usage } of session.announcement_topics.slice(0, 1))
  await request(
    `announcement-topics/${encodeURIComponent(id)}`,
    client.announcementTopicSchema,
    { label, usage },
  );
const workspace = await request("workspace", client.workspaceSchema);
for (const revision of [...workspace.drafts, ...workspace.published])
  for (const attachment of revision.attachments)
    await request(`files/${attachment.id}/status`, uploads.uploadStatusSchema);
await request("post-requests/choices?key=college", client.requestChoicesSchema);
await request("academic", academic.academicSchema);
await request("onboarding", onboarding.onboardingSchema);
await request("google/status", meetings.googleStatusSchema);
await request("meetings", meetings.meetingsSchema);
const batches = await request("roster/batches", academic.batchDirectorySchema);
for (const batch of batches.batches)
  await request(
    "roster/students?batch=" + batch.id,
    academic.batchStudentsSchema,
  );
await request("roster/students?unplaced=1", academic.batchStudentsSchema);
if (batches.batches[0]) {
  const [batch] = batches.batches;
  await request("roster/batch/labs-check", academic.labsCheckSchema, {
    batch: batch.id,
    labs: batch.labs.map(({ id, name }) => ({ id, name })),
    removed: [],
    split: "everyone",
  });
  await request("roster/batch/removal", academic.batchRemovalSchema, {
    batch: batch.id,
  });
}
const found = await request(
  "roster/students?q=a",
  academic.batchStudentsSchema,
);
if (found.students[0])
  await request("roster/move-check", academic.moveCheckSchema, {
    students: [found.students[0].id],
    status: "withdraw",
  });
await request("roster/moves", academic.recentMovesSchema);
// Reads an open year change; never starts one, since that would leave a draft behind.
const year = await request("roster/year", academic.yearReplySchema);
if (year.draft?.groups[0])
  await request(
    "roster/year/students?batch=" + year.draft.groups[0].batch,
    academic.yearStudentsSchema,
  );
const controls = await request("management", management.managementSchema);
await request("management/deliveries?status=sent", management.deliveriesSchema);
await request("reports/choices", reporting.choicesSchema);
const overview = await request("reports/overview", reporting.overviewSchema);
for (const student of overview.students)
  await request(
    "reports/students/" + student.user_id,
    reporting.studentReportSchema,
  );
await request("reports/students?since=30", reporting.studentsSchema);
for (const post of await request(
  "reports/posts?since=all",
  reporting.postsSchema,
))
  await request("reports/posts/" + post.id, reporting.postReportSchema);
const asked = await request("reports/forms", reporting.formsSchema);
for (const form of asked.forms)
  await request("reports/forms/" + form.id, reporting.formReportSchema);
for (const poll of asked.polls)
  await request("reports/polls/" + poll.id, reporting.pollReportSchema);
function places(nodes) {
  return nodes.flatMap((node) => [
    ...node.sections.map(
      (section) => `scope=${node.id}&section=${encodeURIComponent(section)}`,
    ),
    ...places(node.children),
  ]);
}
for (const place of places(controls.scope_tree))
  await request("management/areas?" + place, management.controlsSchema);
const roles = await request("roles", management.rolesSchema);
await request("audit", management.auditSchema);
for (const role of roles.roles)
  await request(`roles/${role.id}/impact`, management.impactSchema, {
    capabilities: role.capabilities,
  });
if (roles.users[0])
  for (const place of places(roles.scope_tree))
    await request(
      `permissions?${place}&user=${roles.users[0].id}`,
      management.explainSchema,
    );
for (const kind of [
  "general",
  "exam",
  "policy",
  "subject",
  "form",
  "poll",
  "meeting",
]) {
  const tree = await request(
    "audiences?kind=" + kind,
    audiences.audienceNodeSchema.array(),
  );
  const first = tree.flatMap(function keyed(node) {
    return node.key ? [node.key] : node.children.flatMap(keyed);
  })[0];
  if (first)
    await request(
      `audiences/count?kind=${kind}&key=${encodeURIComponent(first)}`,
      audiences.audienceCountSchema,
    );
}
await request("overview", reporting.homeSchema);
await request("forms", client.formSchema.array());
await request("polls", client.pollSchema.array());
const imports = await request(
  "documents?kind=seating",
  documents.documentSummarySchema.array(),
);
for (const entry of imports)
  await request("documents/" + entry.id, documents.documentDetailSchema);
const classTimetables = await request(
  "documents?kind=timetable",
  documents.timetableSummarySchema.array(),
);
for (const entry of classTimetables)
  await request("documents/" + entry.id, documents.timetableDetailSchema);
const published = classTimetables.find((entry) => entry.state === "now");
if (published) {
  // A copy of a published timetable is a draft nobody else sees; it is discarded again.
  const copy = await request(
    `documents/${published.id}/copy`,
    documents.timetableDetailSchema,
    {},
  );
  await request(`documents/${copy.id}/plan`, documents.timetablePlanSchema);
  await request(
    `documents/${copy.id}/discard`,
    documents.timetableDetailSchema,
    { reason: "Contract check" },
  );
}
await request("calendar/status", documents.calendarStatusSchema);
await request("my-schedule", documents.scheduleSchema);
const timetables = await request(
  "timetables",
  documents.timetableDirectorySchema,
);
for (const { id } of timetables.batches.slice(0, 1))
  await request(`timetables/batch/${id}`, documents.batchWeekSchema);
await request("timetables/day", documents.collegeDaySchema);
await request("logout", client.okSchema, {});
console.log(
  "Live HTTP contracts passed: session, categories, current posts, policy histories, workspace, academics, batches, move checks, recent moves, year change, management controls, reports on posts, students, forms and polls, roles/audit/permission checker, onboarding, meetings, Google configuration, audience trees and counts, forms, polls, forms and polls a post can ask for, seating plans, timetables, staff class cards, overview and calendar status.",
);

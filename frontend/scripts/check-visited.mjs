// A page that was open before shows what it had, until somebody saves something or signs out.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

registerHooks({
  resolve: (name, context, next) =>
    next(/^\.\/[\w-]+$/.test(name) ? name + ".ts" : name, context),
});

const page = new EventTarget();
Object.assign(page, {
  location: { pathname: "/", search: "" },
  setTimeout: (run, after) => setTimeout(run, after).unref(),
  clearTimeout,
});
const given = {
  window: page,
  document: new EventTarget(),
  navigator: { onLine: true },
  localStorage: {},
};
for (const [name, value] of Object.entries(given))
  Object.defineProperty(globalThis, name, { value, configurable: true });

let asked = [];
let person = 1;
/** Answers that wait until they are let go, by address. */
const held = new Map();
let refuse = null;
let value = "first";
globalThis.fetch = async (address, { method }) => {
  const path = address.replace("/api/", "");
  asked.push(`${method} ${path}`);
  const now = value;
  if (held.has(path)) await held.get(path);
  if (refuse) {
    const answer = refuse;
    refuse = null;
    return answer;
  }
  if (path === "gone") return Response.json({ detail: "x" }, { status: 404 });
  if (path === "session")
    return Response.json({
      csrf: "c",
      google_signin: false,
      can_manage_announcement_topics: false,
      announcement_topics: [],
      user: person && {
        id: person,
        name: "A",
        username: "a",
        category: "student",
        super_admin: false,
      },
      areas: [],
      categories: [],
      integrations: { email: "", meet: "", phone: "" },
    });
  return Response.json({ ok: true, value: now });
};
const { z } = await import("zod");
const { api, loadSession } = await import("../lib/api.ts");
const { visited, remember, recall, nowVisiting } =
  await import("../lib/visited.ts");
const schema = z.object({ value: z.string() });
const seen = (path) => visited(path, schema)?.value ?? null;

await loadSession();
assert.equal(seen("overview"), null);
await api("overview", schema);
assert.equal(seen("overview"), "first");
// An answer that does not fit what the page needs is not shown.
assert.equal(visited("overview", z.object({ other: z.number() })), null);

// Two parts of a page that need the same thing at the same moment ask once.
asked = [];
await Promise.all([api("meetings", schema), api("meetings", schema)]);
assert.deepEqual(asked, ["GET meetings"]);
await api("meetings", schema);
assert.equal(asked.length, 2);

// Opening a post changes nothing that is worth waiting for. Saving does.
await api("revisions/5/open", z.any(), {});
await api("revisions/5/open-link", z.any(), {});
await api("public/revisions/5/view", z.any(), {});
assert.equal(seen("overview"), "first");
await api("revisions/5/confirm", z.any(), {});
assert.equal(seen("overview"), null);

// An answer from before something was saved does not come back after it.
let go;
held.set("overview", new Promise((resolve) => (go = resolve)));
const early = api("overview", schema);
value = "second";
await api("revisions/5/confirm", z.any(), {});
held.clear();
const late = api("overview", schema);
go();
assert.equal((await early).value, "first");
assert.equal((await late).value, "second");
assert.equal(seen("overview"), "second");

// What is gone from the portal is gone here. What the page itself holds is not held twice.
remember("gone", { value: "old" }, nowVisiting());
await assert.rejects(api("gone", schema));
assert.equal(seen("gone"), null);
await api("inbox", schema);
assert.equal(seen("inbox"), null);

// A copy of this device never takes the place of a newer answer.
recall("overview", { value: "kept" }, nowVisiting());
assert.equal(seen("overview"), "second");

// Only so many, and nothing for the next person or after signing out.
for (let i = 0; i < 100; i++) remember(`p${i}`, { value: "x" }, nowVisiting());
assert.equal(seen("p39"), null);
assert.equal(seen("p40"), "x");
person = 2;
await loadSession();
assert.equal(seen("p99"), null);
await api("overview", schema);
await api("logout", z.any(), {});
assert.equal(seen("overview"), null);

// A reading that is refused waits and is tried once more. What somebody saves is not sent twice.
const tooMuch = (seconds) =>
  Response.json(
    { detail: "Too many requests." },
    { status: 429, headers: { "Retry-After": String(seconds) } },
  );
asked = [];
refuse = tooMuch(1);
assert.equal((await api("overview", schema)).value, "second");
assert.equal(asked.length, 2);
asked = [];
refuse = tooMuch(1);
await assert.rejects(api("inbox/read", schema, {}), /Too many/);
refuse = tooMuch(30);
await assert.rejects(api("overview", schema), /Too many/);
assert.equal(asked.length, 2);
console.log(
  "Pages that were open before show at once, and never what is out of date.",
);
process.exit(0);

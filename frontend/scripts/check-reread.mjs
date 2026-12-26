// The page says that it may show old records only as long as that is true.
import assert from "node:assert/strict";

const page = new EventTarget();
page.location = { pathname: "/meetings" };
globalThis.window = page;
const { readMissed, reread, wasRead } = await import("../lib/reread.ts");

let works = false;
let reads = 0;
const list = async () => {
  reads++;
  if (!works) throw new Error("Not reached");
};
/** Whether trying again reads something. */
const missing = async () => {
  const before = reads;
  await readMissed();
  return reads > before;
};
const open = (pathname) => {
  page.location.pathname = pathname;
  page.dispatchEvent(new Event("portal-location-change"));
};

// It stays until the list was read, by trying again or by something else.
await reread(list);
open("/meetings");
assert.ok(await missing());
works = true;
assert.ok(await missing());
assert.ok(!(await missing()));
works = false;
await reread(list, () => {});
wasRead(() => {});
assert.ok(await missing());
wasRead(list);
assert.ok(!(await missing()));

// It goes with the page and with the person.
await reread(list);
open("/polls");
assert.ok(!(await missing()));
await reread(list);
wasRead();
assert.ok(!(await missing()));

// A reading that ends on another page says nothing there.
const slow = reread(list);
open("/inbox");
await slow;
assert.ok(!(await missing()));
console.log("A page says that it shows old records only while it does.");

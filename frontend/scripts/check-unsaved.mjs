// A page with typed work asks before it is left, and only then.
import assert from "node:assert/strict";

const stack = [{ href: "https://portal.example/workspace", state: null }];
let place = 0;
let answer = false;
let asked = 0;
const page = new EventTarget();
const open = (state, address) => ({
  href: new URL(address, stack[place].href).href,
  state,
});
const browser = {
  get location() {
    return new URL(stack[place].href);
  },
  confirm() {
    asked++;
    return answer;
  },
  history: {
    get state() {
      return stack[place].state;
    },
    pushState(state, _, address) {
      const next = open(state, address);
      stack.splice(++place, Infinity, next);
    },
    replaceState(state, _, address) {
      stack[place] = open(state, address);
    },
    go(steps) {
      place += steps;
      page.dispatchEvent(new Event("popstate", { cancelable: true }));
    },
  },
};
globalThis.window = Object.defineProperties(
  page,
  Object.getOwnPropertyDescriptors(browser),
);
const { guard, mayLeave, returnToPortalList, updatePortalLocation } =
  await import("../lib/portal-location.ts");
const here = () => window.location.pathname + window.location.search;

assert.ok(updatePortalLocation("/workspace?compose=new", false, 1));
assert.equal(asked, 0);
let kept = true;
guard(() => (kept = false));
// Noting the audience in the address does not leave the editor.
assert.ok(updatePortalLocation("/workspace?compose=new&audience=a", true));
assert.equal(asked, 0);
const release = guard(() => (kept = false));

// Staying keeps the page, whether a link, the list or the browser's Back leads away.
let heard = 0;
page.addEventListener("popstate", () => heard++);
assert.equal(updatePortalLocation("/inbox"), false);
returnToPortalList("/workspace");
window.history.go(-1);
assert.deepEqual([asked, heard, kept], [3, 0, true]);
assert.equal(here(), "/workspace?compose=new&audience=a");
const reload = new Event("beforeunload", { cancelable: true });
page.dispatchEvent(reload);
assert.ok(reload.defaultPrevented);

// Leaving asks once and gives up what was kept.
answer = true;
returnToPortalList("/workspace");
assert.deepEqual([asked, heard, kept], [4, 1, false]);
assert.equal(here(), "/workspace");
release();
assert.ok(updatePortalLocation("/inbox"));
assert.ok(mayLeave());
assert.equal(asked, 4);
console.log("A page with typed work asks before it is left.");

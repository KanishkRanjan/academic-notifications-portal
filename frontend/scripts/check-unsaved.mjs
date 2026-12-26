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
const {
  agreesToLeave,
  guard,
  mayLeave,
  returnToPortalList,
  updatePortalLocation,
} = await import("../lib/portal-location.ts");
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

// A link to a part of the page stays on it, so it does not ask. The page may still hear of it.
window.history.pushState(null, "", "#main");
window.history.go(0);
assert.deepEqual([asked, heard, kept], [3, 1, true]);
window.history.go(-1);
assert.deepEqual([asked, heard, kept], [3, 2, true]);
heard = 0;

// Saying yes to signing out gives up nothing yet, because that may still fail.
answer = true;
assert.ok(agreesToLeave());
assert.deepEqual([asked, kept], [4, true]);
asked = 3;

// Leaving asks once and gives up what was kept.
returnToPortalList("/workspace");
assert.deepEqual([asked, heard, kept], [4, 0, false]);
assert.equal(here(), "/workspace");
release();
assert.ok(updatePortalLocation("/inbox"));
assert.ok(mayLeave());
assert.equal(asked, 4);
// After staying, the link back leads to the list, however far away that is now.
answer = false;
updatePortalLocation("/workspace");
updatePortalLocation("/workspace?draft=1", false, 1);
updatePortalLocation("/workspace?draft=1&compose=edit", false, 2);
updatePortalLocation("/meetings");
window.history.go(-1);
guard(() => {});
window.history.go(1);
assert.equal(here(), "/workspace?draft=1&compose=edit");
guard(null);
returnToPortalList("/workspace");
assert.equal(here(), "/workspace");
console.log("A page with typed work asks before it is left.");

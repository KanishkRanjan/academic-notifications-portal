// An open portal moves to a newer version by itself, but never while somebody is working in it.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

registerHooks({
  resolve: (name, context, next) =>
    next(/^\.\/[\w-]+$/.test(name) ? name + ".ts" : name, context),
});

const now = Date.now;
let later = 0;
Date.now = () => now() + later;
const page = new EventTarget();
const portal = new EventTarget();
let loads = 0;
let dialog = null;
let names = ["/_next/static/chunks/one.js"];
const stored = new Map();
Object.assign(page, {
  location: { pathname: "/inbox", search: "", hash: "", reload: () => loads++ },
  history: { state: null },
  setTimeout: (run) => run(),
  clearTimeout() {},
});
Object.assign(portal, {
  visibilityState: "visible",
  documentElement: { innerHTML: '<script src="/_next/static/chunks/one.js">' },
  querySelector: () => dialog,
});
const worker = {
  active: { postMessage: (_, [port]) => port.postMessage(names) },
  update: async () => {},
};
for (const [name, value] of Object.entries({
  window: page,
  document: portal,
  navigator: {
    onLine: true,
    serviceWorker: { ready: Promise.resolve(worker) },
  },
  sessionStorage: {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, value),
  },
}))
  Object.defineProperty(globalThis, name, { value, configurable: true });

const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
const wake = async () => {
  later += 3_600_000;
  portal.dispatchEvent(new Event("visibilitychange"));
  await settle();
};
const open = async (pathname) => {
  page.location.pathname = pathname;
  page.dispatchEvent(new Event("portal-location-change"));
  await settle();
};
let build = 0;
/** The portal as it is right after it opened, and then a newer version of it. */
const start = async (work = () => {}) => {
  const { followNewest } = await import(`../lib/newest.ts?${++build}`);
  loads = 0;
  names = ["/_next/static/chunks/one.js"];
  const stop = followNewest();
  await settle();
  await wake();
  assert.equal(loads, 0, "The same version opened again");
  await work();
  names = [`/_next/static/chunks/new-${build}.js`];
  return stop;
};

let stop = await start();
await wake();
assert.equal(loads, 1);
// If the page is still the old one after that, it is not opened again and again.
await wake();
await open("/polls");
assert.equal(loads, 1);
stop();

stop = await start(() => portal.dispatchEvent(new Event("input")));
await wake();
assert.equal(loads, 0, "Typed text was lost");
await open("/forms");
assert.equal(loads, 1);
stop();

dialog = {};
stop = await start();
await wake();
await open("/inbox");
assert.equal(loads, 0, "An open window was closed");
dialog = null;
await wake();
assert.equal(loads, 1);
stop();
console.log("An open portal moves to a newer version, but not during work.");

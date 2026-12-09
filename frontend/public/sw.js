const shellCache = "campus-policy-shell-v1";
const snapshotCache = "campus-public-policies-v1";
const snapshotKey = "/offline-policies/snapshot-v1";
const reader = "/offline-policies.html";
const shellFiles = [reader, "/offline-policies.css", "/offline-policies.js"];
let pending = Promise.resolve();

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(shellCache).then((cache) => cache.addAll(shellFiles)),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const key of await caches.keys()) {
        if (key.startsWith("campus-policy-shell-") && key !== shellCache) {
          await caches.delete(key);
        }
      }
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || request.method !== "GET") return;

  if (shellFiles.includes(url.pathname)) {
    event.respondWith(
      (async () => {
        const shell = await caches.open(shellCache);
        return (await shell.match(url.pathname)) ?? fetch(request);
      })(),
    );
  } else if (
    (url.pathname === "/" || url.pathname === "/policies") &&
    request.mode === "navigate"
  ) {
    event.respondWith(
      (async () => {
        try {
          return await fetch(request, { cache: "no-store" });
        } catch {
          const shell = await caches.open(shellCache);
          return (await shell.match(reader)) ?? Response.error();
        }
      })(),
    );
  }
});

self.addEventListener("message", (event) => {
  const port = event.ports[0];
  const message = event.data;
  if (
    !port ||
    !message ||
    !["read", "refresh", "save-library", "save-policy"].includes(message.type)
  ) {
    return;
  }
  if (
    message.type === "save-policy" &&
    (!Number.isSafeInteger(message.id) || message.id < 1)
  ) {
    return;
  }
  const task = pending.then(() => handle(message));
  pending = task.catch(() => {});
  event.waitUntil(
    task.then(
      (snapshot) => port.postMessage({ ok: true, snapshot }),
      () => port.postMessage({ ok: false }),
    ),
  );
});

async function handle(message) {
  const cache = await caches.open(snapshotCache);
  const response = await cache.match(snapshotKey);
  const saved = response ? await response.json() : null;
  if (message.type === "read" || (message.type === "refresh" && !saved)) {
    return saved;
  }

  const library = message.type === "save-library" || (saved?.library ?? false);
  const ids = new Set(saved?.policies.map((policy) => policy.id));
  const needsNewText =
    (message.type === "save-library" && !saved?.library) ||
    (message.type === "save-policy" && !ids.has(message.id) && !saved?.library);
  if (message.type === "save-policy") ids.add(message.id);

  const result = await fetch("/api/public/offline-policies", {
    credentials: "omit",
    cache: "no-store",
    headers: saved && !needsNewText ? { "If-None-Match": saved.etag } : {},
    signal: AbortSignal.timeout(8000),
  });
  if (result.status !== 304 && !result.ok)
    throw new Error("Policy catalogue unavailable");
  const checkedAt = result.headers.get("X-Policies-Checked-At");
  const etag = result.headers.get("ETag");
  if (!checkedAt || !Number.isFinite(Date.parse(checkedAt)) || !etag) {
    throw new Error("Invalid policy catalogue metadata");
  }
  const policies =
    result.status === 304
      ? saved.policies
      : (await result.json()).filter((policy) => library || ids.has(policy.id));
  const snapshot = { library, policies, etag, checkedAt };
  await cache.put(snapshotKey, Response.json(snapshot));
  return snapshot;
}

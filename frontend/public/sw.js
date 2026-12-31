// Opens the portal without a connection. Every address of the portal is the same page, which holds
// nothing personal, so one copy of it and its files is enough. What a person sees in it is kept by
// lib/saved.ts.
const CACHE = "campus-app";
const PAGE = "/";
const PATIENCE = 3000;
const EXTRAS = [
  "/manifest.webmanifest",
  "/newton-school-mark.svg",
  "/campus-192.png",
];
const FILES = /\/_next\/static\/[\w./~%@-]+\.(?:js|css|woff2)/g;

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(renew());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys())
        if (
          name.startsWith("campus-") &&
          ![CACHE, "campus-saved"].includes(name)
        )
          await caches.delete(name);
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (origin !== self.location.origin || request.method !== "GET") return;
  if (request.mode === "navigate") {
    if (!/^\/(api|admin|static)(\/|$)|\.\w+$/.test(pathname))
      event.respondWith(page(event));
  } else if (pathname.startsWith("/_next/static/") || EXTRAS.includes(pathname))
    event.respondWith(file(request, pathname));
});

/** A new post or a reminder. The browser requires that every message from the portal is shown. */
self.addEventListener("push", (event) => {
  let notice = {};
  try {
    notice = event.data.json();
  } catch {
    // Shown without its words rather than not at all.
  }
  const { title = "Campus", body = "Something new for you", url, tag } = notice;
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      tag,
      renotify: !!tag,
      icon: "/campus-192.png",
      data: { url: url ?? "/inbox" },
    }),
  );
});

/** Opens the post, in the portal that is open already or in a new one. */
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const { url } = event.notification.data;
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: "window" });
      const portal = windows.find((one) => one.focused) ?? windows[0];
      const shown = await portal?.focus().catch(() => null);
      if (shown) shown.postMessage({ open: url });
      else await self.clients.openWindow(url);
    })(),
  );
});

/** An open portal asks which files the newest page has. By the answer they are all on this device. */
self.addEventListener("message", (event) => {
  if (!event.data?.newest) return;
  event.waitUntil(
    renew()
      .then(async () => {
        const page = await (await caches.open(CACHE)).match(PAGE);
        const names = (await page.text()).match(FILES) ?? [];
        event.ports[0].postMessage(
          names.filter((name) => !name.endsWith(".woff2")),
        );
      })
      .catch(() => {}),
  );
});

/** The page from the portal, or the kept one when the portal does not answer in time. */
async function page(event) {
  const cache = await caches.open(CACHE);
  const kept = await cache.match(PAGE);
  const answer = fetch(event.request);
  event.waitUntil(
    answer.then(
      (response) => response.ok && renew(),
      () => {},
    ),
  );
  if (!kept) return answer;
  const first = await Promise.race([
    answer.catch(() => null),
    new Promise((resolve) => setTimeout(resolve, PATIENCE, null)),
  ]);
  return first && ![502, 503, 504].includes(first.status) ? first : kept;
}

/** Names under _next/static change with their content, so a kept one is always right. */
async function file(request, pathname) {
  const kept = await (await caches.open(CACHE)).match(pathname);
  if (!kept) return fetch(request);
  if (pathname.startsWith("/_next/static/")) return kept;
  return fetch(request).catch(() => kept);
}

let renewing = null;
/** Keeps the newest page. It replaces the old one only when all of its files are here. */
function renew() {
  renewing ??= keepNewest().finally(() => (renewing = null));
  return renewing;
}

async function keepNewest() {
  const cache = await caches.open(CACHE);
  const fresh = await fetch(PAGE, { cache: "no-store" });
  if (!fresh.ok || fresh.redirected) throw new Error("No page to keep");
  const html = await fresh.clone().text();
  const before = await cache.match(PAGE);
  const old = before ? await before.text() : "";
  if (html === old) return;
  const files = await keepFiles(cache, html);
  for (const path of EXTRAS) await cache.add(path);
  await cache.put(PAGE, fresh);
  // A tab that is still open may use the files of the page before this one.
  const needed = new Set([
    PAGE,
    ...EXTRAS,
    ...files,
    ...(await list(cache, old)),
  ]);
  for (const request of await cache.keys())
    if (!needed.has(new URL(request.url).pathname)) await cache.delete(request);
}

/** The files a page names, and the fonts that its styles name. */
async function list(cache, html) {
  const files = new Set(html.match(FILES) ?? []);
  for (const path of [...files])
    if (path.endsWith(".css")) {
      const styles = await cache.match(path);
      for (const font of await fonts(path, styles)) files.add(font);
    }
  return files;
}

async function fonts(path, styles) {
  if (!styles) return [];
  const text = await styles.clone().text();
  return [...text.matchAll(/url\(["']?([^"')]+\.woff2)/g)].map(
    ([, url]) => new URL(url, new URL(path, self.location.origin)).pathname,
  );
}

async function keepFiles(cache, html) {
  const add = (paths) =>
    Promise.all(
      paths.map(async (path) => (await cache.match(path)) || cache.add(path)),
    );
  await add(html.match(FILES) ?? []);
  const files = await list(cache, html);
  await add([...files]);
  return files;
}

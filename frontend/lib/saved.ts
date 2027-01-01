/**
 * What this device saw last, so that the portal can be read without a connection.
 *
 * Copies belong to one person. They go when that person signs out, when somebody else or nobody is
 * signed in, and after two weeks. Answers that were sent, files and everything only staff see are
 * never kept. Answers to a form that is not sent yet stay until it is, under the same rules.
 */
import { useSyncExternalStore } from "react";
import { z } from "zod";
import { forgetVisit, nowVisiting, recall } from "./visited";

const CACHE = "campus-saved";
const DAY = 86_400_000;
const LONGEST = 14 * DAY;
const MOST = 80;

const PUBLIC =
  /^(session|public\/(posts|announcements|audiences|posts\/\d+(\?.*)?))$/;
const OWN =
  /^(inbox|forms|polls|overview|meetings|google\/status|preferences|my-schedule(\?week=[\d-]+)?)$/;
/** What the portal reads when it opens. Other pages read their own part when they are opened. */
const FIRST = [
  "session",
  "public/posts",
  "public/announcements",
  "public/audiences",
  "inbox",
  "forms",
  "polls",
];

// --- the connection -----------------------------------------------------------------------------

type Connection = {
  offline: boolean;
  /** When the content on the page was read, or null when none is on this device. */
  updated: number | null;
};
const CONNECTED: Connection = { offline: false, updated: null };
let connection = CONNECTED;
const listeners = new Set<() => void>();
const returning = new Set<(own: boolean) => void>();
/** When the content on this page was read, by its address. */
const read = new Map<string, number>();
let timer: number | undefined;
let wait = 5000;
let returned = 0;

function publish() {
  const first = FIRST.flatMap((path) => read.get(path) ?? []);
  const own = [...read].flatMap(([path, at]) =>
    FIRST.includes(path) ? [] : [at],
  );
  const times = own.length ? own : first;
  const updated = times.length ? Math.min(...times) : null;
  if (updated === connection.updated) return;
  connection = { ...connection, updated };
  listeners.forEach((listener) => listener());
}

export function noteRead(path: string, at: number) {
  read.set(path, at);
  publish();
}

/** The portal could not be reached. Asks again by itself, less often if it keeps failing. */
export function lost() {
  if (!connection.offline) {
    connection = { ...connection, offline: true };
    listeners.forEach((listener) => listener());
    wait = Date.now() - returned < 60_000 ? Math.min(wait * 2, 30_000) : 5000;
  }
  if (timer === undefined) timer = window.setTimeout(probe, wait);
}

async function probe() {
  window.clearTimeout(timer);
  timer = undefined;
  if (!connection.offline) return;
  if (document.visibilityState !== "visible") return lost();
  const reached = await fetch("/api/health", {
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  }).then(
    ({ ok }) => ok,
    () => false,
  );
  if (!connection.offline) return;
  if (!reached) {
    wait = Math.min(wait * 2, 30_000);
    return lost();
  }
  returned = Date.now();
  const own = [...read.keys()].some((path) => !FIRST.includes(path));
  connection = { ...connection, offline: false };
  listeners.forEach((listener) => listener());
  returning.forEach((listener) => listener(own));
}

if (typeof window !== "undefined") {
  const here = () =>
    window.location.pathname +
    (new URLSearchParams(window.location.search).get("post") ?? "");
  let page = here();
  const moved = () => {
    const next = here();
    if (next === page) return;
    page = next;
    for (const path of read.keys())
      if (!FIRST.includes(path)) read.delete(path);
    publish();
  };
  window.addEventListener("portal-location-change", moved);
  window.addEventListener("popstate", moved);
  window.addEventListener("offline", lost);
  if (!navigator.onLine) lost();
  window.addEventListener("online", () => void probe());
  document.addEventListener("visibilitychange", () => void probe());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export function useConnection() {
  return useSyncExternalStore(
    subscribe,
    () => connection,
    () => CONNECTED,
  );
}

export const isOffline = () => connection.offline;

/**
 * Runs when the portal can be reached again. `own` says that the page read something for
 * itself, apart from what the portal reads when it opens.
 */
export function onReturn(listener: (own: boolean) => void) {
  returning.add(listener);
  return () => void returning.delete(listener);
}

// --- the copies ---------------------------------------------------------------------------------

/** Whose copies these are: a person's number, 0 for a visitor, null until the portal has said. */
let owner: number | null = null;
let student = false;

const whoSchema = z.object({
  user: z.object({ id: z.number(), category: z.string() }).nullable(),
});
const idsSchema = z.array(z.object({ id: z.number() }));
const metaSchema = z.object({ owner: z.number(), at: z.number() });

export const keeps = (path: string) =>
  PUBLIC.test(path) || (student && OWN.test(path));
/** Whether a page that was opened once can be read later. Staff pages cannot. */
export const keepsPages = () => owner === 0 || student;

// A page that is not served over https has no store, and keeps nothing.
const open = async () =>
  typeof caches === "undefined" ? null : caches.open(CACHE);
const clear = async () =>
  typeof caches === "undefined" ? false : caches.delete(CACHE);
const key = (path: string) => `/saved/${path}`;
const meta = (response: Response) => {
  const parsed = metaSchema.safeParse(
    JSON.parse(response.headers.get("X-Saved") ?? "null"),
  );
  return parsed.success && Date.now() - parsed.data.at < LONGEST
    ? parsed.data
    : null;
};

/** Keeps no key to the account and nothing the student answered. */
const scrub = (name: string, value: unknown) =>
  name === "csrf" ? "" : name === "answers" || name === "reply" ? null : value;

/** Who is asking, taken before a request leaves, so that a late answer is not kept for another person. */
export const asking = () => owner;

export async function save(path: string, data: unknown, asked: number | null) {
  try {
    if (path === "session") {
      const { user } = whoSchema.parse(data);
      const next = user?.id ?? 0;
      const cache = await open();
      // The kept session says whose copies these are. Without it nobody knows, so they go.
      const before = await cache?.match(key(path));
      if (!before || meta(before)?.owner !== next) await clear();
      owner = next;
      // A session that ended by itself keeps what was typed until its owner signs in again.
      if (next) dropDrafts(next);
      student = user?.category === "student";
      asked = next;
      void tidy();
    }
    if (asked === null || asked !== owner || !keeps(path)) return;
    const cache = await open();
    if (path === "public/posts") {
      // A post that left the list was taken down, so its page goes too.
      const now = new Set(idsSchema.parse(data).map(({ id }) => id));
      const before = idsSchema.safeParse((await copyOf(path))?.data);
      for (const { id } of before.data ?? [])
        if (!now.has(id)) await drop(`public/posts/${id}`);
    }
    await cache?.put(
      key(path),
      new Response(JSON.stringify(data, scrub), {
        headers: {
          "Content-Type": "application/json",
          "X-Saved": JSON.stringify({ owner, at: Date.now() }),
        },
      }),
    );
  } catch {
    // A full or closed store only means that nothing is kept.
  }
}

/** Removes the copy of an address, whatever comes after its question mark. */
export async function drop(path: string) {
  try {
    const cache = await open();
    await cache?.delete(key(path.split("?")[0]), { ignoreSearch: true });
  } catch {
    // Without a store nothing was kept.
  }
}

/** The copy of one address, with the time it was read. */
export async function copyOf(path: string) {
  try {
    if (!PUBLIC.test(path) && !OWN.test(path)) return null;
    const cache = await open();
    const response = await cache?.match(key(path));
    const about = response && meta(response);
    if (!response || !about) return null;
    const data: unknown = await response.json();
    if (path === "session") {
      const { user } = whoSchema.parse(data);
      owner = user?.id ?? 0;
      student = user?.category === "student";
    }
    return about.owner === owner ? { data, at: about.at } : null;
  } catch {
    return null;
  }
}

// --- a form that is not sent yet, and work in an editor that is not saved ------------------------

const DRAFT = "campus-form-";
const draftSchema = z.object({
  owner: z.number(),
  at: z.number(),
  /** When the answers it started from were sent. Empty when none were. */
  seen: z.string().default(""),
  values: z.record(z.string(), z.unknown()),
});

function readDraft(name: string) {
  const parsed = draftSchema.safeParse(
    JSON.parse(localStorage.getItem(name) ?? "null"),
  );
  return parsed.success && Date.now() - parsed.data.at < LONGEST
    ? parsed.data
    : null;
}

/** Removes every form that was not sent, except those of one person that are not too old. */
function dropDrafts(keep?: number) {
  try {
    for (const name of Object.keys(localStorage))
      if (
        name.startsWith(DRAFT) &&
        (keep === undefined || readDraft(name)?.owner !== keep)
      )
        localStorage.removeItem(name);
  } catch {
    // Without a store nothing was kept.
  }
}

/**
 * The answers this person gave to a form before leaving its page, or null. `sent` is when their
 * answers that count were sent: a draft from before that, perhaps on another device, is out of date.
 */
export function draftOf(
  version: number | string,
  person: number,
  sent: string,
) {
  try {
    const draft = readDraft(DRAFT + version);
    return draft?.owner === person && draft.seen === sent ? draft.values : null;
  } catch {
    return null;
  }
}

/** Keeps the answers given so far. Says whether they are kept. Null removes them. */
export function keepDraft(
  version: number | string,
  person: number,
  values: Record<string, unknown> | null,
  seen = "",
) {
  try {
    if (!values) localStorage.removeItem(DRAFT + version);
    else
      localStorage.setItem(
        DRAFT + version,
        JSON.stringify({ owner: person, at: Date.now(), seen, values }),
      );
    return true;
  } catch {
    return false;
  }
}

/** Removes everything kept on this device. */
export async function forget() {
  owner = null;
  student = false;
  read.clear();
  forgetVisit();
  dropDrafts();
  await clear().catch(() => {});
}

/** Removes copies that are too old, and the oldest when there are many. */
async function tidy() {
  const cache = await open();
  if (!cache) return;
  const all = [];
  for (const request of await cache.keys()) {
    const response = await cache.match(request);
    const at = response && meta(response)?.at;
    if (at) all.push({ request, at });
    else await cache.delete(request);
  }
  all.sort((a, b) => b.at - a.at);
  for (const { request } of all.slice(MOST)) await cache.delete(request);
}

/**
 * Reads pages a student has not opened today, so that they are there without a connection. What is
 * here already is remembered for this visit, so that those pages open at once.
 */
export async function keepReady(
  paths: string[],
  read: (path: string) => Promise<boolean>,
) {
  if (!student || connection.offline) return;
  for (const path of paths) {
    const visit = nowVisiting();
    const copy = await copyOf(path);
    if (copy && Date.now() - copy.at < DAY / 4) recall(path, copy.data, visit);
    else if (!(await read(path))) return;
  }
}
